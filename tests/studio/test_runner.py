from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.db.session import Base
from app.db.models import StudioIndex
from app.services.story_studio_store import StudioStore
from studio_worker.runner import run_story


class FakeProvider:
    calls = []
    def __init__(self, *args, **kwargs):
        pass
    def embed(self, texts, model):
        return [[1., 0.] for _ in texts]
    def generate(self, step, messages):
        self.calls.append(step)
        return {
            "outline": {"outline": "An original family reunion", "hooks": ["a", "b", "c"], "selected_hook": 0},
            "draft": {"title": "The letter", "story": "Why was the letter unopened?\n\nShe finally understood.", "caption": "Why was the letter unopened?"},
            "summarize_draft": {"summary": "letter reunited family"},
            "qa_hook": {"question": "Why was it unopened?", "issue": ""},
            "qa_story": {"status": "pass", "issues": [], "rebuild": False},
            "qa_opening": {"status": "pass", "issues": []},
        }[step]


def test_completed_graph_survives_worker_restart(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("studio_worker.runner.StudioProvider", FakeProvider)
    FakeProvider.calls = []
    engine = create_engine(f"sqlite:///{tmp_path}/db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(StudioIndex(id="idx", settings={"account_id": "fake", "embedding_model": "test"},
                           entries=[{"id": "one", "technique": "A habit changes", "vector": [1, 0]}],
                           source_entries=[{"id": "source", "summary": "A different plot", "vector": [1, 0]}]))
        db.commit()
        store = StudioStore(db)
        run = store.create_run("req", {"brief": "Two sisters", "language": "English", "target_words": 900}, "idx")
        run_story(db, run.id)
        assert store.get_run(run.id).status == "awaiting_review"
        run_story(db, run.id)
        assert store.get_run(run.id).draft_version == 1
        assert FakeProvider.calls.count("draft") == 1
        assert FakeProvider.calls == ["outline", "draft", "qa_opening"]


def test_user_revision_generates_new_version_preserving_first(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("studio_worker.runner.StudioProvider", FakeProvider)
    engine = create_engine(f"sqlite:///{tmp_path}/db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(StudioIndex(id="idx", settings={"account_id": "fake", "embedding_model": "test"},
                          entries=[{"id": "one", "technique": "Habit", "vector": [1, 0]}],
                          source_entries=[{"id": "source", "summary": "Other", "vector": [1, 0]}]))
        db.commit()
        store = StudioStore(db)
        run = store.create_run("req", {"brief": "Family", "language": "English", "target_words": 900}, "idx")
        run_story(db, run.id)
        store.review(run.id, 1, "revise", "Make ending warmer", "review1")
        run_story(db, run.id)
        assert len(store.revisions(run.id)) == 2
        assert run.draft_version == 2


def test_review_resumes_persisted_graph_without_model_calls(tmp_path, monkeypatch):
    from studio_worker.runner import resume_saved_review
    from langgraph.checkpoint.sqlite import SqliteSaver
    import sqlite3
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("studio_worker.runner.StudioProvider", FakeProvider)
    engine = create_engine(f"sqlite:///{tmp_path}/db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(StudioIndex(id="idx", settings={"account_id": "fake", "embedding_model": "test"},
                          entries=[{"id": "one", "technique": "Habit", "vector": [1, 0]}],
                          source_entries=[{"id": "source", "summary": "Other", "vector": [1, 0]}]))
        db.commit()
        store = StudioStore(db)
        run = store.create_run("req", {"brief": "Family", "language": "English", "target_words": 900}, "idx")
        run_story(db, run.id)
        before = len(FakeProvider.calls)
        assert resume_saved_review(run.id, 1, {"decision": "approve"})
        assert not resume_saved_review(run.id, 1, {"decision": "approve"})
        assert len(FakeProvider.calls) == before


def test_selected_writing_account_is_separate_from_pinned_embedding_account(tmp_path, monkeypatch):
    from app.db.models import AppSetting
    monkeypatch.chdir(tmp_path)
    seen = []
    class SelectedProvider(FakeProvider):
        def __init__(self, db, account_id, run_id):
            self.account_id = account_id
        def generate(self, step, messages):
            seen.append(("text", self.account_id))
            return super().generate(step, messages)
        def embed(self, texts, model):
            seen.append(("embedding", self.account_id))
            return super().embed(texts, model)
    monkeypatch.setattr("studio_worker.runner.StudioProvider", SelectedProvider)
    engine = create_engine(f"sqlite:///{tmp_path}/db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(StudioIndex(id="idx", settings={"account_id": "old-gemini", "embedding_model": "test"},
                          entries=[{"id": "one", "technique": "Habit", "vector": [1, 0]}],
                          source_entries=[{"id": "source", "summary": "Other", "vector": [1, 0]}]))
        db.add(AppSetting(key="studio_settings", value={"account_id": "paid-deepseek"}))
        db.commit()
        run = StudioStore(db).create_run("req", {"brief": "Family", "language": "English", "target_words": 900}, "idx")
        run_story(db, run.id)
        assert all(account == "paid-deepseek" for kind, account in seen if kind == "text")
        assert all(account == "old-gemini" for kind, account in seen if kind == "embedding")


def test_opening_qa_is_blind_and_repairs_only_prefix_with_fresh_recheck(tmp_path, monkeypatch):
    import json
    from app.api.routes.story_studio import detail
    monkeypatch.chdir(tmp_path)
    seen = []
    body = "\n\nBODY_SECRET: She finally understood.\n  Untouched spacing."
    class OpeningProvider(FakeProvider):
        def generate(self, step, messages):
            seen.append((step, messages))
            if step == "draft":
                return {"title": "Weak", "story": "a" + body, "caption": "a"}
            if step == "qa_opening":
                checks = sum(name == step for name, _ in seen)
                if checks == 1:
                    return {"status": "issues", "issues": [{"field": "title", "code": "generic",
                        "quote": "Weak", "reason": "REVIEW_SECRET", "fix": "Use a concrete event"}]}
                return {"status": "pass", "issues": []}
            if step == "repair_opening":
                return {"title": "The letter beside my sister's empty chair", "hook": "Why was her chair empty?"}
            return super().generate(step, messages)
    monkeypatch.setattr("studio_worker.runner.StudioProvider", OpeningProvider)
    engine = create_engine(f"sqlite:///{tmp_path}/db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(StudioIndex(id="idx", settings={"account_id": "fake", "embedding_model": "test"},
                          entries=[{"id": "one", "technique": "RAG_SECRET", "vector": [1, 0]}]))
        db.commit()
        store = StudioStore(db)
        run = store.create_run("req", {"brief": "BRIEF_SECRET", "language": "English", "target_words": 900}, "idx")
        run_story(db, run.id)
        final = store.revisions(run.id)[-1].content
        assert final["story"] == "Why was her chair empty?" + body
        assert final["caption"] == "Why was her chair empty?"
        assert final["title"] == "The letter beside my sister's empty chair"
        assert final["qa"]["status"] == "pass"
        assert [step for step, _ in seen] == ["outline", "draft", "qa_opening", "repair_opening", "qa_opening"]
        reviews = [messages for step, messages in seen if step == "qa_opening"]
        assert reviews[0][0] == reviews[1][0]
        for messages in reviews:
            text = json.dumps(messages)
            assert all(secret not in text for secret in ["BODY_SECRET", "RAG_SECRET", "BRIEF_SECRET", "REVIEW_SECRET"])
            assert len(messages) == 2
            assert set(json.loads(messages[1]["content"])) == {"title", "hook", "language"}
        history = detail(run.id, db)["qa_history"]
        assert [item["qa"]["status"] for item in history] == ["issues", "pass"]
        before = len(seen)
        run_story(db, run.id)
        assert len(seen) == before


def test_opening_repairs_are_bounded_and_residual_issues_are_internal(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    seen = []
    class PersistentIssueProvider(FakeProvider):
        def generate(self, step, messages):
            seen.append(step)
            if step == "qa_opening":
                return {"status": "issues", "issues": [{"field": "hook", "code": "vague",
                    "quote": "a", "reason": "Unclear relationship", "fix": "Specify the relationship"}]}
            if step == "repair_opening":
                return {"title": "The letter", "hook": "A letter from my sister arrived."}
            return super().generate(step, messages)
    monkeypatch.setattr("studio_worker.runner.StudioProvider", PersistentIssueProvider)
    engine = create_engine(f"sqlite:///{tmp_path}/db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(StudioIndex(id="idx", settings={"account_id": "fake", "embedding_model": "test"},
                          entries=[{"id": "one", "technique": "Habit", "vector": [1, 0]}]))
        db.commit()
        store = StudioStore(db)
        run = store.create_run("req", {"brief": "Family", "language": "English"}, "idx")
        run_story(db, run.id)
        assert seen.count("repair_opening") == 2
        assert seen.count("qa_opening") == 3
        assert run.status == "awaiting_review"
        assert store.revisions(run.id)[-1].content["qa"]["status"] == "issues"


def test_failed_opening_check_resumes_without_rewriting(tmp_path, monkeypatch):
    import pytest
    monkeypatch.chdir(tmp_path)
    seen = []
    class InterruptedProvider(FakeProvider):
        def generate(self, step, messages):
            seen.append(step)
            if step == "qa_opening" and seen.count(step) == 1:
                raise RuntimeError("network interruption")
            return super().generate(step, messages)
    monkeypatch.setattr("studio_worker.runner.StudioProvider", InterruptedProvider)
    engine = create_engine(f"sqlite:///{tmp_path}/db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(StudioIndex(id="idx", settings={"account_id": "fake", "embedding_model": "test"},
                          entries=[{"id": "one", "technique": "Habit", "vector": [1, 0]}]))
        db.commit()
        store = StudioStore(db)
        run = store.create_run("req", {"brief": "Family", "language": "English"}, "idx")
        with pytest.raises(RuntimeError, match="network interruption"):
            run_story(db, run.id)
        assert store.revisions(run.id) == []
        run_story(db, run.id)
        assert run.status == "awaiting_review"
        assert seen == ["outline", "draft", "qa_opening", "qa_opening"]


def test_legacy_review_checkpoint_still_resumes(tmp_path, monkeypatch):
    import sqlite3
    from langgraph.checkpoint.sqlite import SqliteSaver
    from studio_worker.graph import create_graph
    from studio_worker.runner import resume_saved_review
    monkeypatch.chdir(tmp_path)
    (tmp_path / "var").mkdir()
    def node(state):
        return {"draft": {"title": "Legacy", "story": "Old story"}}
    with sqlite3.connect("var/studio-checkpoints.db", check_same_thread=False) as connection:
        graph = create_graph(*([node] * 6), needs_repair=lambda state: False).compile(
            checkpointer=SqliteSaver(connection))
        result = graph.invoke({"run_id": "old"}, {"configurable": {"thread_id": "old:0"}})
        assert result["__interrupt__"]
    assert resume_saved_review("old", 1, {"decision": "approve"})
    assert not resume_saved_review("old", 1, {"decision": "approve"})
