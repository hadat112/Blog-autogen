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
