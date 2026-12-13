"""Local durable worker. Run with uv run python -m studio_worker.worker."""
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
import time
import threading
import uuid
from datetime import datetime, timedelta
from sqlalchemy import select, update
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
from app.db.models import AppSetting, StudioRun, StudioIndex, StudioAttempt
from app.db.session import SessionLocal, Base, engine
from app.db.migrations import run_migrations
from studio_worker.telemetry import configure, event
from app.services.story_studio_store import StudioStore
from studio_worker.runner import run_story, sync_review_decisions
from studio_worker.indexing import build_index


@contextmanager
def worker_lock(path):
    """SQLite holds a process lock that the OS releases after a crash."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path), timeout=0)
    try:
        try:
            connection.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as exc:
            raise RuntimeError("Studio worker is already running") from exc
        yield
    finally:
        connection.close()


def heartbeat_value(now=None):
    return {"heartbeat": (now or datetime.utcnow()).isoformat(), "pid": os.getpid(),
            "instance_id": os.getenv("STORY_AUTOGEN_WORKER_INSTANCE_ID")}


def tick():
    owner = str(uuid.uuid4())
    now = datetime.utcnow()
    with SessionLocal() as db:
        heartbeat = db.get(AppSetting, "studio_worker")
        value = heartbeat_value(now)
        if heartbeat:
            heartbeat.value = value
        else:
            db.add(AppSetting(key="studio_worker", value=value))
        db.commit()
        sync_review_decisions(db)
        index = db.scalar(select(StudioIndex).where(StudioIndex.status == "queued")
                          .order_by(StudioIndex.created_at))
        if index:
            claimed = db.execute(update(StudioIndex).where(
                StudioIndex.id == index.id, StudioIndex.status == "queued"
            ).values(status="running")).rowcount
            db.commit()
            if claimed:
                try:
                    with trace.get_tracer(__name__).start_as_current_span(
                        "studio.index", record_exception=False, set_status_on_exception=False
                    ) as span:
                        span.set_attribute("studio.index_id", index.id)
                        try:
                            build_index(db, index.id)
                        except Exception:
                            span.set_status(Status(StatusCode.ERROR, "index_failed"))
                            raise
                except Exception:
                    db.rollback()
                    index = db.get(StudioIndex, index.id)
                    index.status = "failed"
                    index.error = "Could not prepare the library. Check the embedding account/model, then continue; completed batches are retained."
                    from studio_worker.index_vectors import now as index_now
                    progress = index.settings.get("embedding_progress", {})
                    index.settings = {**index.settings, "embedding_progress": {**progress, "phase": "failed", "finished_at": index_now()}}
                    StudioStore(db)._audit(index.id, "index-failure:" + str(uuid.uuid4()),
                                           "index_failed", {"index_version": index.id})
                    db.commit()
                return True
        run = db.scalar(select(StudioRun).where(StudioRun.status == "queued")
                        .order_by(StudioRun.created_at))
        if not run:
            from app.services.studio_delivery_publishing import delivery_tick
            from studio_worker.translation import translation_tick
            return delivery_tick(db) or translation_tick(db)
        claimed = db.execute(update(StudioRun).where(
            StudioRun.id == run.id, StudioRun.status == "queued"
        ).values(status="running", lease_owner=owner,
                 lease_until=now + timedelta(minutes=30))).rowcount
        db.commit()
        if not claimed:
            return False
        try:
            with trace.get_tracer(__name__).start_as_current_span(
                "studio.run", record_exception=False, set_status_on_exception=False
            ) as span:
                span.set_attribute("studio.run_id", run.id)
                try:
                    run_story(db, run.id)
                except Exception:
                    span.set_status(Status(StatusCode.ERROR, "generation_failed"))
                    raise
        except Exception as error:
            db.rollback()
            current = db.get(StudioRun, run.id)
            current.status = "failed"
            latest = db.scalar(select(StudioAttempt).where(
                StudioAttempt.run_id == run.id
            ).order_by(StudioAttempt.created_at.desc()))
            code = latest.error if latest and latest.status == 'failed' else 'invalid_story_output' if isinstance(error, ValueError) else 'generation_failed'
            detail = str(error) if code == 'invalid_story_output' else ''
            current.error = f"Generation failed at {current.step} ({code}). " + (detail or 'Check the model and retry the saved step.')
            StudioStore(db)._audit(run.id, "failure:" + str(uuid.uuid4()),
                                   "failed", {"step": current.step, "error_code": code, "detail": detail})
            db.commit()
            event("run.failed", run_id=run.id, error_code="generation_failed")
        return True


def heartbeat_loop():
    while True:
        try:
            with SessionLocal() as db:
                row = db.get(AppSetting, "studio_worker")
                value = heartbeat_value()
                if row:
                    row.value = value
                else:
                    db.add(AppSetting(key="studio_worker", value=value))
                db.commit()
        except Exception:
            event("heartbeat.failed", error_code="database_error")
        time.sleep(5)


def recover_interrupted(db):
    from app.services.story_studio_publishing import recover_studio_publications
    recover_studio_publications(db)
    from app.services.studio_delivery_publishing import recover_distribution
    recover_distribution(db)
    db.execute(update(StudioAttempt).where(StudioAttempt.status == "started").values(
        status="unknown", error="Worker stopped before a response was saved"
    ))
    db.execute(update(StudioRun).where(StudioRun.status == "running").values(
        status="failed", error="Worker stopped during generation. Retry to resume saved steps."
    ))
    db.execute(update(StudioIndex).where(StudioIndex.status == "running").values(
        status="failed", error="Worker stopped during preparation. Continue to reuse completed batches."
    ))
    db.commit()


def serve():
    configure()
    run_migrations(engine, Base.metadata)
    threading.Thread(target=heartbeat_loop, daemon=True).start()
    # A single local worker owns runtime execution. Explicit retry preserves artifacts.
    with SessionLocal() as db:
        recover_interrupted(db)
    while True:
        if not tick():
            time.sleep(2)


def main():
    database = engine.url.database or "var/story_autogen.db"
    with worker_lock(str(Path(database).with_suffix(".studio-worker-lock.db"))):
        serve()


if __name__ == "__main__":
    main()
