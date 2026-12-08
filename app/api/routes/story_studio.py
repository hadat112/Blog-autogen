"""Browser-facing Studio operations."""
import os
from datetime import datetime
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, defer
from app.db.session import get_db
from app.db.models import Account, AppSetting, StudioRun, StudioIndex, StudioAttempt, StudioAudit
from app.services.story_studio_store import StudioStore, Conflict
from app.domain.ai_usage import prompt_cache_usage
from app.services.story_studio_publishing import StudioPublishingService, StudioPublishError, pipeline_snapshot

router = APIRouter(prefix="/api/story-studio", tags=["story-studio"])


class Settings(BaseModel):
    account_id: str
    embedding_account_id: str | None = None
    embedding_model: str = Field(min_length=1, max_length=200)


class Request(BaseModel):
    request_id: str = Field(min_length=1, max_length=100)


class Start(Request):
    brief: str = Field(min_length=1, max_length=10000)
    language: str | None = Field(default=None, min_length=1, max_length=80)
    pipeline_id: str | None = None
    target_words: int = Field(gt=0, le=10000)


class Review(Request):
    draft_version: int = Field(gt=0)
    decision: Literal["approve", "revise"]
    note: str = Field(default="", max_length=10000)


class Publish(Request):
    draft_version: int = Field(gt=0)
    pipeline_id: str | None = None


class HookEdit(Request):
    draft_version: int = Field(gt=0)
    hook: str = Field(min_length=1, max_length=6000)


@router.post("/runs/{run_id}/hook")
def save_hook(run_id: str, body: HookEdit, db: Session = Depends(get_db)):
    try:
        return serialize(StudioStore(db).save_hook(run_id, body.draft_version, body.hook, body.request_id))
    except LookupError:
        raise HTTPException(404, "Run not found")
    except Conflict as exc:
        raise HTTPException(409, str(exc))
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post("/runs/{run_id}/finalize")
def finalize(run_id: str, body: Publish, db: Session = Depends(get_db)):
    try:
        return serialize(StudioStore(db).finalize(run_id, body.draft_version, body.request_id))
    except LookupError:
        raise HTTPException(404, "Run not found")
    except Conflict as exc:
        raise HTTPException(409, str(exc))
    except ValueError as exc:
        raise HTTPException(422, str(exc))


def setting(db, key):
    row = db.get(AppSetting, key)
    return row.value if row else {}


def configuration(db):
    config = dict(setting(db, "studio_settings"))
    if not config.get("embedding_account_id"):
        active_id = setting(db, "studio_active_index").get("id")
        snapshot = db.scalar(select(StudioIndex.settings).where(StudioIndex.id == active_id)) if active_id else None
        snapshot = snapshot or {}
        config["embedding_account_id"] = snapshot.get("embedding_account_id") or snapshot.get("account_id") or config.get("account_id")
    return config


def serialize(run):
    return {"id": run.id, "status": run.status, "step": run.step,
            "draft_version": run.draft_version, "payload": run.payload,
            "index_version": run.index_version, "error": run.error,
            "created_at": run.created_at}


@router.get("/status")
def status(db: Session = Depends(get_db)):
    latest = db.execute(select(StudioIndex.id, StudioIndex.status, StudioIndex.error, StudioIndex.settings["coverage"].label("coverage")).order_by(StudioIndex.created_at.desc())).first()
    return {"trace_ui_url": os.getenv("STUDIO_TRACE_UI_URL"),
            "settings": configuration(db),
            "active_index_version": setting(db, "studio_active_index").get("id"),
            "worker": setting(db, "studio_worker"),
            "latest_build": {"id": latest.id, "status": latest.status, "error": latest.error, "coverage": latest.coverage or {}} if latest else None}


@router.put("/settings")
def settings(body: Settings, db: Session = Depends(get_db)):
    account = db.get(Account, body.account_id)
    if not account or account.type != "ai":
        raise HTTPException(422, "Choose an AI account")
    embedding_id = body.embedding_account_id or configuration(db).get("embedding_account_id") or body.account_id
    embedding_account = db.get(Account, embedding_id)
    if not embedding_account or embedding_account.type != "ai":
        raise HTTPException(422, "Choose an embedding account")
    config = {**body.model_dump(), "embedding_account_id": embedding_id}
    row = db.get(AppSetting, "studio_settings")
    if row:
        row.value = config
    else:
        db.add(AppSetting(key="studio_settings", value=config))
    db.commit()
    return config


@router.post("/index-builds", status_code=202)
def build(body: Request, db: Session = Depends(get_db)):
    row = db.get(StudioIndex, body.request_id)
    if not row:
        config = configuration(db)
        if not config.get("account_id") or not config.get("embedding_model"):
            raise HTTPException(409, "Configure AI account and embedding model first")
        row = StudioIndex(id=body.request_id, settings=config)
        db.add(row)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            row = db.get(StudioIndex, body.request_id)
            if row is None:
                raise
    return {"id": row.id, "status": row.status}


@router.get("/index-builds/{index_id}")
def get_build(index_id: str, db: Session = Depends(get_db)):
    row = db.get(StudioIndex, index_id)
    if not row:
        raise HTTPException(404, "Build not found")
    return {"id": row.id, "status": row.status, "error": row.error, "entries": len(row.entries)}


@router.post("/runs", status_code=202)
def start(body: Start, db: Session = Depends(get_db)):
    if not body.brief.strip():
        raise HTTPException(422, "A story idea is required")
    # New masters always start in English; destinations belong to distribution.
    payload = {"brief": body.brief, "language": "English", "target_words": body.target_words,
               "workflow": "english_master_v1"}
    existing = db.scalar(select(StudioRun).where(StudioRun.request_id == body.request_id))
    if existing:
        if any(existing.payload.get(key) != value for key, value in payload.items()):
            raise HTTPException(409, "Request ID already used with different input")
        return serialize(existing)
    if not existing:
        heartbeat = setting(db, "studio_worker").get("heartbeat")
        try:
            ready = heartbeat and (datetime.utcnow() - datetime.fromisoformat(heartbeat)).total_seconds() < 30
        except (ValueError, TypeError):
            ready = False
        if not ready:
            raise HTTPException(503, "Studio worker is offline. Restart the application to resume.")
    index = setting(db, "studio_active_index").get("id")
    if not index:
        raise HTTPException(409, "Build a narrative index first")
    try:
        run = StudioStore(db).create_run(body.request_id, payload, index)
    except Conflict as exc:
        raise HTTPException(409, str(exc))
    return serialize(run)


@router.get("/runs")
def list_runs(page: int = Query(1, ge=1), db: Session = Depends(get_db)):
    return [serialize(r) for r in db.scalars(select(StudioRun).options(defer(StudioRun.artifacts)).order_by(
        StudioRun.created_at.desc()).offset((page - 1) * 20).limit(20))]


@router.get("/runs/{run_id}")
def detail(run_id: str, db: Session = Depends(get_db)):
    store = StudioStore(db)
    try:
        run = store.get_run(run_id)
    except LookupError:
        raise HTTPException(404, "Run not found")
    attempts = db.scalars(select(StudioAttempt).where(StudioAttempt.run_id == run_id,
        ~StudioAttempt.step.like("translation:%"))).all()
    usage = {
        "calls": len(attempts),
        "input_tokens": sum((a.usage or {}).get("prompt_tokens", (a.usage or {}).get("input_tokens", 0)) for a in attempts),
        "output_tokens": sum((a.usage or {}).get("completion_tokens", (a.usage or {}).get("output_tokens", 0)) for a in attempts),
        "unknown_calls": sum(a.usage is None for a in attempts),
    }
    cache_reports = [prompt_cache_usage(attempt.usage) for attempt in attempts]
    cached_tokens = sum(report["hit_tokens"] for report in cache_reports)
    uncached_tokens = sum(report["miss_tokens"] for report in cache_reports)
    reported_tokens = cached_tokens + uncached_tokens
    usage.update({
        "cached_input_tokens": cached_tokens, "uncached_input_tokens": uncached_tokens,
        "cache_reported_calls": sum(report["reported"] for report in cache_reports),
        "cache_hit_rate": cached_tokens / reported_tokens if reported_tokens else None,
    })
    qa_history = []
    for key, artifact in (run.artifacts or {}).items():
        parts = key.split(":")
        if len(parts) == 3 and parts[1] in {"story_qa", "opening_qa"} and isinstance(artifact, dict):
            qa_history.append({"revision": int(parts[0]) + 1, "iteration": int(parts[2]),
                               "qa": artifact.get("qa", {})})
    qa_history.sort(key=lambda item: (item["revision"], item["iteration"]))
    return {**serialize(run), "usage": usage, "qa_history": qa_history,
            "publication": (run.artifacts or {}).get("_publication"),
            "versions": (run.artifacts or {}).get("_versions", {}),
            "revisions": [{"version": r.version, "content": r.content} for r in store.revisions(run_id)],
            "attempts": [{"id": a.id, "step": a.step, "model": a.model, "status": a.status,
                          "usage": a.usage, "duration_ms": a.duration_ms, "error": a.error} for a in attempts],
            "audit": [{"event": a.event, "data": a.data, "actor": a.actor, "created_at": a.created_at}
                      for a in db.scalars(select(StudioAudit).where(StudioAudit.run_id == run_id)
                                          .order_by(StudioAudit.created_at))]}


@router.post("/runs/{run_id}/reviews")
def review(run_id: str, body: Review, db: Session = Depends(get_db)):
    try:
        result = StudioStore(db).review(run_id, body.draft_version, body.decision, body.note, body.request_id)
        from studio_worker.runner import sync_review_decisions
        sync_review_decisions(db, run_id)
        return serialize(result)
    except LookupError:
        raise HTTPException(404, "Run not found")
    except Conflict as exc:
        raise HTTPException(409, str(exc))
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post("/runs/{run_id}/publish")
def publish(run_id: str, body: Publish, db: Session = Depends(get_db)):
    try:
        run = StudioPublishingService(db).publish(run_id, body.draft_version, body.request_id, body.pipeline_id)
    except LookupError as exc:
        raise HTTPException(404, "Run not found") from exc
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except StudioPublishError as exc:
        raise HTTPException(502, str(exc)) from exc
    from studio_worker.runner import sync_review_decisions
    sync_review_decisions(db, run_id)
    return {**serialize(run), "publication": (run.artifacts or {}).get("_publication")}


@router.post("/runs/{run_id}/retry")
def retry(run_id: str, body: Request, db: Session = Depends(get_db)):
    store = StudioStore(db)
    try:
        run = store.get_run(run_id)
    except LookupError:
        raise HTTPException(404, "Run not found")
    previous = db.scalar(select(StudioAudit).where(StudioAudit.operation_id == f"retry:{body.request_id}"))
    if previous:
        if previous.run_id != run_id:
            raise HTTPException(409, "Request ID already used")
        return serialize(run)
    if run.status != "failed":
        raise HTTPException(409, "Only failed runs can be retried")
    changed = db.execute(update(StudioRun).where(
        StudioRun.id == run_id, StudioRun.status == "failed"
    ).values(status="queued", error=None)).rowcount
    if changed != 1:
        db.rollback()
        prior = db.scalar(select(StudioAudit).where(StudioAudit.operation_id == f"retry:{body.request_id}"))
        if prior and prior.run_id == run_id:
            return serialize(store.get_run(run_id))
        raise HTTPException(409, "Run has already resumed")
    store._audit(run_id, f"retry:{body.request_id}", "retry", {}, "user")
    db.commit()
    return serialize(run)


@router.post("/settings/test")
def test_settings(body: Settings, db: Session = Depends(get_db)):
    from studio_worker.providers import StudioProvider
    try:
        vectors = StudioProvider(db, body.embedding_account_id or configuration(db).get("embedding_account_id") or body.account_id, "settings-test").embed(
            ["A familiar routine changes"], body.embedding_model
        )
    except Exception:
        raise HTTPException(502, "Embedding check failed. Verify the account endpoint, key and model.")
    return {"ok": True, "dimensions": len(vectors[0])}


@router.post("/index-builds/{index_id}/retry")
def retry_build(index_id: str, body: Request, db: Session = Depends(get_db)):
    row = db.get(StudioIndex, index_id)
    if not row:
        raise HTTPException(404, "Build not found")
    operation_id = "index-retry:" + body.request_id
    previous = db.scalar(select(StudioAudit).where(StudioAudit.operation_id == operation_id))
    if previous:
        if previous.run_id != index_id:
            raise HTTPException(409, "Request ID already used")
        return {"id": row.id, "status": row.status}
    config = configuration(db)
    if not config.get("account_id") or not config.get("embedding_model"):
        raise HTTPException(409, "Configure the AI account and embedding model first")
    updated = db.execute(update(StudioIndex).where(
        StudioIndex.id == index_id, StudioIndex.status == "failed"
    ).values(status="queued", error=None, settings={**row.settings, **config})).rowcount
    if updated != 1:
        db.rollback()
        prior = db.scalar(select(StudioAudit).where(StudioAudit.operation_id == operation_id))
        if prior and prior.run_id == index_id:
            current = db.get(StudioIndex, index_id)
            return {"id": current.id, "status": current.status}
        raise HTTPException(409, "Only a failed build can be retried")
    StudioStore(db)._audit(index_id, operation_id, "index_retry", config, actor="user")
    db.commit()
    return {"id": index_id, "status": "queued"}
