from __future__ import annotations

import asyncio
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime

from app.integrations.ai.quota import AIAccountSnapshot
from app.integrations.ai.scheduler import ai_request_scheduler

from app.db import models
from app.db.session import SessionLocal
from app.services.job_retention_service import JobRetentionService
from app.services.workflow_job_service import WorkflowJobService
from app.services.error_sanitizer import sanitize_error


@dataclass(frozen=True)
class WorkflowGroup:
    key: str
    limit: int = 1
    owner: str | None = None
    exclusive: bool = False
    account: AIAccountSnapshot | None = field(default=None, repr=False, compare=False)

    def resolve(self):
        if self.owner is None:
            return self
        key, limit, account = ai_request_scheduler.resolve_account(self.owner, self.key, self.limit, self.account)
        if key is None:
            return None  # Let the service report the deleted account.
        return WorkflowGroup(key, limit, self.owner, self.exclusive, account)


_release_article = ContextVar("release_article", default=None)
_account_snapshot = ContextVar("admitted_account", default=None)


def admitted_account():
    return _account_snapshot.get()


def finish_article_ai():
    release = _release_article.get()
    if release:
        release()


def _next_ready(queue, running):
    seen = set()
    for index, (_, _, queued_group) in enumerate(queue):
        group = queued_group.resolve() if queued_group else None
        if group is None:
            return index, None
        if group.key in seen:
            continue
        seen.add(group.key)
        peers = [active for active in running if active.key == group.key]
        if not peers or (not group.exclusive and not any(p.exclusive for p in peers)
                         and len(peers) < group.limit):
            return index, group
    return None, None


class WorkflowRunner:
    def __init__(self):
        self.active_jobs = {}
        self._article_groups = {}
        self.queue = []
        self.worker_task = None
        self._wake = None

    def start(self, job_id, operation, *, group=None):
        self.queue.append((job_id, operation, group))
        if self.worker_task is None or self.worker_task.done():
            self._wake = asyncio.Event()
            self.worker_task = asyncio.create_task(self._drain_queue())
        self._wake.set()
        return self.worker_task

    async def _drain_queue(self):
        loop = asyncio.get_running_loop()
        with ai_request_scheduler.on_account_change(lambda: loop.call_soon_threadsafe(self._wake.set)):
            await self._dispatch()

    async def _dispatch(self):
        pending = set()
        while self.queue or pending:
            while self.queue and len(pending) < 8:
                index, admitted = _next_ready(self.queue, self._article_groups.values())
                if index is None:
                    break
                job_id, operation, _ = self.queue.pop(index)
                if admitted:
                    self._article_groups[job_id] = admitted
                task = asyncio.create_task(self._run(job_id, operation, admitted))
                self.active_jobs[job_id] = task
                pending.add(task)
            if pending:
                self._wake.clear()
                wake_task = asyncio.create_task(self._wake.wait())
                done, _ = await asyncio.wait(pending | {wake_task}, return_when=asyncio.FIRST_COMPLETED)
                if wake_task not in done:
                    wake_task.cancel()
                    try:
                        await wake_task
                    except asyncio.CancelledError:
                        pass
                done.discard(wake_task)
                for task in done:
                    pending.remove(task)
                    if not task.cancelled():
                        error = task.exception()
                        if error:
                            import logging
                            logging.getLogger(__name__).error("Workflow operation failed", exc_info=(type(error), error, error.__traceback__))

    async def _run(self, job_id, operation, group=None):
        loop = asyncio.get_running_loop()
        if group:
            _release_article.set(lambda: loop.call_soon_threadsafe(self._release_group, job_id))
        try:
            _account_snapshot.set(group.account if group else None)
            await operation()
        except asyncio.CancelledError:
            self._mark_cancelled(job_id)
            raise
        except Exception as exc:
            # Admission/setup can fail before the service's own error handler
            # starts. Never leave that job queued forever.
            with SessionLocal() as db:
                job = db.get(models.Job, job_id)
                if job and job.status in {"queued", "running"}:
                    draft = db.get(models.ContentDraft, job.draft_id) if job.draft_id else None
                    if draft and draft.state == "generating":
                        draft.state = "generation_failed"
                        draft.error = sanitize_error(str(exc))[:500]
                    WorkflowJobService(db).fail(job_id, sanitize_error(str(exc)))
            raise
        finally:
            self._release_group(job_id)
            self.active_jobs.pop(job_id, None)

    def _release_group(self, job_id):
        if self._article_groups.pop(job_id, None):
            self._wake.set()

    def _mark_cancelled(self, job_id):
        with SessionLocal() as db:
            job = db.query(models.Job).filter(models.Job.id == job_id).first()
            if job and job.status in {"queued", "running"}:
                outputs = dict(job.outputs or {})
                if job.workflow_type == "model_benchmark":
                    outputs["results"] = [
                        {**row, "status": "cancelled"} if row.get("status") in {"waiting", "running"} else row
                        for row in outputs.get("results", [])
                    ]
                if job.current_step:
                    outputs["cancelled_step"] = job.current_step
                job.status = "cancelled"
                job.current_step = "Cancelled"
                job.outputs = outputs
                job.end_time = datetime.utcnow()
                logs = list(job.logs or [])
                logs.append({"timestamp": job.end_time.isoformat(), "step_name": "Cancelled",
                             "progress": job.progress, "event": "cancelled",
                             "detail": "Workflow cancelled. An in-flight network request may retain its slot until it finishes or times out; no further AI retries will start."})
                job.logs = logs[-120:]
                if job.draft_id:
                    draft = db.query(models.ContentDraft).filter(models.ContentDraft.id == job.draft_id).first()
                    if draft and draft.state == "generating":
                        draft.state = "generation_failed"
                        draft.error = "Generation was cancelled"
                db.commit()
                JobRetentionService(db).prune()

    async def cancel(self, job_id):
        task = self.active_jobs.get(job_id)
        if not task:
            queued = next((item for item in self.queue if item[0] == job_id), None)
            if not queued:
                return None
            self.queue.remove(queued)
            if self._wake:
                self._wake.set()
            self._mark_cancelled(job_id)
            return {"status": "cancelled"}
        if job_id in self._article_groups:
            # The service observes the persisted cancellation. Its real worker
            # retains the article slot until the in-flight call unwinds.
            self._mark_cancelled(job_id)
            return {"status": "cancelled"}
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        self._mark_cancelled(job_id)
        return {"status": "cancelled"}


workflow_runner = WorkflowRunner()
