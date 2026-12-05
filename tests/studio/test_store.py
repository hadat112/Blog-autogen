import pytest
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import sessionmaker

from app.db.session import Base
from app.services.story_studio_store import StudioStore, Conflict
from app.db.models import StudioAudit


@pytest.fixture
def store(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/studio.db")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as db:
        yield StudioStore(db)


def test_create_idempotency_and_changed_payload(store):
    payload = {"brief": "Two sisters reunite", "language": "English", "target_words": 1000}
    first = store.create_run("req1", payload, "idx1")
    assert store.create_run("req1", payload, "idx1").id == first.id
    with pytest.raises(Conflict):
        store.create_run("req1", dict(payload, brief="different"), "idx1")
    assert store.db.scalar(select(func.count()).select_from(StudioAudit)) == 1


def test_review_version_and_duplicate(store):
    run = store.create_run("req1", {"brief": "Family"}, "idx1")
    store.save_draft(run.id, {"title": "Title", "story": "Story"})
    run = store.get_run(run.id)
    assert run.draft_version == 1
    with pytest.raises(Conflict):
        store.review(run.id, 0, "approve", "", "old")
    accepted = store.review(run.id, 1, "approve", "", "review1")
    assert accepted.status == "approved"
    assert store.review(run.id, 1, "approve", "", "review1").status == "approved"
    with pytest.raises(Conflict):
        store.review(run.id, 1, "revise", "Change end", "review2")


def test_audit_failure_rolls_back_decision(store, monkeypatch):
    run = store.create_run("req1", {"brief": "Family"}, "idx1")
    store.save_draft(run.id, {"story": "text"})
    def fail(*args, **kwargs):
        raise RuntimeError("disk failure")
    monkeypatch.setattr(store, "_audit", fail)
    with pytest.raises(RuntimeError):
        store.review(run.id, 1, "approve", "", "review1")
    store.db.expire_all()
    assert store.get_run(run.id).status == "awaiting_review"


def test_revision_preserves_previous_draft(store):
    run = store.create_run("req", {"brief": "Family"}, "idx1")
    store.save_draft(run.id, {"story": "first"})
    store.review(run.id, 1, "revise", "Change ending", "review1")
    store.save_draft(run.id, {"story": "second"})
    assert [r.content["story"] for r in store.revisions(run.id)] == ["first", "second"]


def test_two_sessions_cannot_review_same_version(store):
    run = store.create_run("req", {"brief": "Family"}, "idx1")
    store.save_draft(run.id, {"story": "first"})
    other_db = sessionmaker(bind=store.db.get_bind())()
    other = StudioStore(other_db)
    try:
        other.get_run(run.id)  # stale tab loads the draft before first approval
        store.review(run.id, 1, "approve", "", "first-tab")
        with pytest.raises(Conflict):
            other.review(run.id, 1, "approve", "", "second-tab")
    finally:
        other_db.close()


def test_migration_adds_tables_to_existing_database(tmp_path):
    from sqlalchemy import inspect, text
    from app.db.migrations import run_migrations
    engine = create_engine(f"sqlite:///{tmp_path}/legacy.db")
    run_migrations(engine, Base.metadata)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE studio_attempts"))
        conn.execute(text("DELETE FROM schema_migrations WHERE version = 13"))
    run_migrations(engine, Base.metadata)
    assert "studio_attempts" in inspect(engine).get_table_names()
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM schema_migrations WHERE version=13")) == 1
