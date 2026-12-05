import pytest
from studio_worker.worker import worker_lock


def test_only_one_worker_can_claim_local_runtime(tmp_path):
    with worker_lock(tmp_path / "worker-lock.db"):
        with pytest.raises(RuntimeError, match="already running"):
            with worker_lock(tmp_path / "worker-lock.db"):
                pass
    with worker_lock(tmp_path / "worker-lock.db"):
        pass


def test_restart_marks_inflight_usage_unknown_and_preserves_saved_artifacts(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.db.session import Base
    from app.db.models import StudioRun, StudioIndex, StudioAttempt
    from studio_worker.worker import recover_interrupted
    engine = create_engine(f"sqlite:///{tmp_path}/restart.db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(StudioRun(id="r", request_id="request", payload={}, index_version="idx",
                        status="running", artifacts={"outline": {"plot": "saved"}}))
        db.add(StudioIndex(id="idx", status="running", settings={}, entries=[{"id": "saved"}]))
        db.add(StudioAttempt(id="attempt", run_id="r", operation_id="call", step="draft", model="fake"))
        db.commit()
        recover_interrupted(db)
        assert db.get(StudioRun, "r").status == "failed"
        assert db.get(StudioRun, "r").artifacts == {"outline": {"plot": "saved"}}
        assert db.get(StudioAttempt, "attempt").status == "unknown"
        assert db.get(StudioIndex, "idx").status == "failed"
        assert db.get(StudioIndex, "idx").entries == [{"id": "saved"}]
