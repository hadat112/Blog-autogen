"""Transactional persistence for Studio runs and human decisions."""
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.db.models import StudioRun, StudioRevision, StudioAudit


PROMPT_VERSION = "studio-v5.3"
RUBRIC_VERSION = "studio-opening-qa-v1"


class Conflict(ValueError):
    pass


class StudioStore:
    def __init__(self, db):
        self.db = db

    def get_run(self, run_id):
        run = self.db.get(StudioRun, run_id)
        if run is None:
            raise LookupError("Run not found")
        return run

    def _audit(self, run_id, operation_id, event, data, actor="system"):
        self.db.add(StudioAudit(
            run_id=run_id, operation_id=operation_id,
            event=event, data=data, actor=actor,
        ))

    def create_run(self, request_id, payload, index_version):
        existing = self.db.scalar(select(StudioRun).where(StudioRun.request_id == request_id))
        if existing:
            if existing.payload != payload:
                raise Conflict("Request ID already used with different input")
            return existing
        run = StudioRun(
            request_id=request_id, payload=payload, index_version=index_version,
            artifacts={"_versions": {"prompt": PROMPT_VERSION, "rubric": RUBRIC_VERSION}},
        )
        try:
            self.db.add(run)
            self.db.flush()
            self._audit(run.id, f"create:{request_id}", "created", {
                "index_version": index_version, "draft_version": 0,
                "prompt_version": PROMPT_VERSION, "rubric_version": RUBRIC_VERSION,
            })
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            return self.create_run(request_id, payload, index_version)
        except Exception:
            self.db.rollback()
            raise
        return run

    def revisions(self, run_id):
        return self.db.scalars(select(StudioRevision).where(
            StudioRevision.run_id == run_id
        ).order_by(StudioRevision.version)).all()

    def save_draft(self, run_id, content):
        run = self.get_run(run_id)
        version = run.draft_version + 1
        try:
            result = self.db.execute(update(StudioRun).where(
                StudioRun.id == run_id, StudioRun.draft_version == run.draft_version
            ).values(draft_version=version, status="awaiting_review", step="review",
                     updated_at=datetime.utcnow()))
            if result.rowcount != 1:
                raise Conflict("Draft changed during generation")
            self.db.add(StudioRevision(run_id=run_id, version=version, content=content))
            self._audit(run_id, f"draft:{run_id}:{version}", "draft_saved", {"version": version})
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

    def review(self, run_id, draft_version, decision, note, request_id):
        if decision not in {"approve", "revise"} or (decision == "revise" and not note.strip()):
            raise ValueError("Revision requires a note")
        operation_id = f"review:{request_id}"
        data = {"draft_version": draft_version, "decision": decision, "note": note}
        previous = self.db.scalar(select(StudioAudit).where(StudioAudit.operation_id == operation_id))
        if previous:
            if previous.run_id != run_id or previous.data != data:
                raise Conflict("Review request ID already used")
            return self.get_run(run_id)
        try:
            result = self.db.execute(update(StudioRun).where(
                StudioRun.id == run_id, StudioRun.draft_version == draft_version,
                StudioRun.status.in_(["awaiting_review", "publish_failed"]),
            ).values(status="approved" if decision == "approve" else "queued",
                     step="approved" if decision == "approve" else "revision",
                     updated_at=datetime.utcnow()))
            if result.rowcount != 1:
                self.db.rollback()
                prior = self.db.scalar(select(StudioAudit).where(StudioAudit.operation_id == operation_id))
                if prior and prior.run_id == run_id and prior.data == data:
                    return self.get_run(run_id)
                raise Conflict("Draft changed or has already been reviewed")
            self._audit(run_id, operation_id, "reviewed", data, actor="user")
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.get_run(run_id)
