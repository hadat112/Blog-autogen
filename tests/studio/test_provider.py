from types import SimpleNamespace
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from app.db.session import Base
from app.db.models import Account, StudioAttempt
from studio_worker.providers import StudioProvider


def test_usage_and_missing_usage(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Account(id="ai", name="test", type="ai", config={}))
        db.commit()
        client = SimpleNamespace(chat_with_meta=lambda messages, **kwargs: SimpleNamespace(
            content='{"hook":"test"}', model="fake", usage={}, finish_reason="stop"))
        provider = StudioProvider(db, "ai", "run1", client=client)
        assert provider.generate("hook", [{"role": "user", "content": "secret"}]) == {"hook": "test"}
        attempt = db.scalar(select(StudioAttempt))
        assert attempt.usage is None
        assert attempt.status == "completed"


def test_output_cutoff_records_failure(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Account(id="ai", name="test", type="ai", config={}))
        db.commit()
        client = SimpleNamespace(chat_with_meta=lambda messages, **kwargs: SimpleNamespace(
            content='{}', model="fake", usage={"completion_tokens": 5}, finish_reason="length"))
        provider = StudioProvider(db, "ai", "run1", client=client)
        with pytest.raises(ValueError, match="cut off"):
            provider.generate("draft", [{"role": "user", "content": "secret"}])
        assert db.scalar(select(StudioAttempt)).status == "failed"
        assert db.scalar(select(StudioAttempt)).error == "output_truncated"


def test_embedding_usage_is_persisted(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Account(id="ai", name="test", type="ai", config={}))
        db.commit()
        response = SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            "data": [{"index": 0, "embedding": [3, 4]}], "usage": {"prompt_tokens": 2}})
        monkeypatch.setattr("studio_worker.providers.requests.post", lambda *a, **k: response)
        provider = StudioProvider(db, "ai", "run", client=object())
        assert provider.embed(["test"], "embed")[0] == pytest.approx([.6, .8])
        attempt = db.scalar(select(StudioAttempt))
        assert attempt is not None
        assert attempt.usage == {"prompt_tokens": 2}


def test_web_provider_disclaimer_is_removed_without_accepting_arbitrary_trailing_text(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Account(id="ai", name="test", type="ai", config={}))
        db.commit()
        client = SimpleNamespace(chat_with_meta=lambda messages, **kwargs: SimpleNamespace(
            content='{"ok":true}This response is AI-generated, for reference only.',
            model="fake", usage={}, finish_reason="stop"))
        assert StudioProvider(db, "ai", "run", client=client).generate("draft", [{}]) == {"ok": True}


def test_gemini_embedding_response_without_index_uses_response_order(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Account(id="ai", name="test", type="ai", config={}))
        db.commit()
        response = SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            "data": [{"embedding": [1, 0]}, {"embedding": [0, 1]}]})
        monkeypatch.setattr("studio_worker.providers.requests.post", lambda *a, **k: response)
        assert StudioProvider(db, "ai", "run", client=object()).embed(["a", "b"], "embed") == [[1., 0.], [0., 1.]]


def test_identical_duplicated_provider_json_is_normalized(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Account(id="ai", name="test", type="ai", config={}))
        db.commit()
        client = SimpleNamespace(chat_with_meta=lambda messages, **kwargs: SimpleNamespace(
            content='{"ok":true}{"ok":true}', model="fake", usage={}, finish_reason="stop"))
        assert StudioProvider(db, "ai", "run", client=client).generate("draft", [{}]) == {"ok": True}


def test_embedding_bridge_omits_only_zero_index(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Account(id="ai", name="test", type="ai", config={}))
        db.commit()
        response = SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            "data": [{"embedding": [1, 0]}, {"index": 1, "embedding": [0, 1]}]})
        monkeypatch.setattr("studio_worker.providers.requests.post", lambda *a, **k: response)
        assert StudioProvider(db, "ai", "run", client=object()).embed(["a", "b"], "embed") == [[1., 0.], [0., 1.]]


def test_synthesis_accepts_array_envelope_but_preserves_strict_json(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Account(id="ai", name="test", type="ai", config={}))
        db.commit()
        client = SimpleNamespace(chat_with_meta=lambda messages, **kwargs: SimpleNamespace(
            content='[{"id":"one","technique":"habit"}]', model="fake", usage={}, finish_reason="stop"))
        assert StudioProvider(db, "ai", "run", client=client).generate("index_synthesis", [{}]) == {
            "cards": [{"id": "one", "technique": "habit"}]}


def test_embedding_requests_are_batched_with_one_attempt_per_request(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/db")
    Base.metadata.create_all(engine)
    sizes = []
    def post(*args, **kwargs):
        count = len(kwargs["json"]["input"])
        sizes.append(count)
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            "data": [{"index": i, "embedding": [1, 0]} for i in range(count)]})
    monkeypatch.setattr("studio_worker.providers.requests.post", post)
    with Session(engine) as db:
        db.add(Account(id="ai", name="test", type="ai", config={}))
        db.commit()
        vectors = StudioProvider(db, "ai", "run", client=object()).embed(["x"] * 70, "embed")
        assert len(vectors) == 70
        assert sizes == [32, 32, 6]
        assert len(db.scalars(select(StudioAttempt)).all()) == 3
