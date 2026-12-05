"""Durable input boundary for article workflows; execution stays in the shared service."""
import hashlib
from dataclasses import replace
from datetime import datetime

from sqlalchemy.orm import Session

from app.domain.workflow_runner import WorkflowGroup
from app.integrations.ai.quota import AIAccountSnapshot, normalize_concurrency, quota_identity
from app.services.account_service import DEFAULT_AI_BASE_URL
from app.db import models
from app.domain.settings_manager import SettingsManager
from app.domain.translation_prompts import TRANSLATION_PROMPT_VERSION
from app.domain.translation_settings import resolve_translation_chunk_size


def has_article_body(draft, recovery):
    if recovery and (recovery.artifacts or {}).get('assembled'):
        return True
    return bool(draft.title and draft.content and draft.state in {
        'ready_for_review', 'publish_failed', 'publish_unknown', 'wordpress_created'
    })


def account_queue_group(account):
    if account is None or account.type != 'ai':
        return None
    config = account.config or {}
    key = quota_identity(config.get('base_url') or DEFAULT_AI_BASE_URL, config.get('api_key'))
    return WorkflowGroup(key, normalize_concurrency(config.get('max_concurrency', 2)),
                         owner=account.id, account=AIAccountSnapshot.from_account(account))


def article_queue_group(db, draft):
    recovery = db.get(models.WorkflowRecovery, draft.id)
    manifest = (recovery.manifest or {}) if recovery else {}
    pipeline = db.get(models.Pipeline, draft.pipeline_id)
    if not (manifest.get('language', pipeline.language) or '').strip():
        return None
    if has_article_body(draft, recovery):
        return None
    accounts = manifest.get('step_accounts', pipeline.step_accounts or {})
    account = db.get(models.Account, accounts['ai']) if accounts.get('ai') else None
    if account is None or account.type != 'ai':
        return None
    group = account_queue_group(account)
    if manifest.get('translation_mode') == 'parallel':
        group = replace(group, exclusive=True)
    return group


def prepare_article_queue(db, job_id, draft, **options):
    if db.get(models.WorkflowRecovery, draft.id) is None:
        db.add(models.WorkflowRecovery(draft_id=draft.id, active_job_id=job_id,
            manifest=build_article_manifest(db, draft, **options), artifacts={}, revision=0))
        db.flush()
    group = article_queue_group(db, draft)
    if group:
        db.get(models.Job, job_id).current_step = 'Waiting for AI account slot'
    db.commit()
    return group


def build_article_manifest(db: Session, draft: models.ContentDraft, *, mode: str,
                           source_kind: str = 'url', use_proxy: bool = False,
                           use_enrichment: bool = False, app_config=None, frozen=None) -> dict:
    pipeline = db.get(models.Pipeline, draft.pipeline_id)
    accounts = dict((frozen or {}).get('step_accounts', pipeline.step_accounts or {}))
    account = db.get(models.Account, accounts.get('ai')) if accounts.get('ai') else None
    config = SettingsManager().config if app_config is None else app_config
    return {
        'source_kind': source_kind, 'source_url': draft.source_url,
        'mode': mode, 'language': pipeline.language, 'step_accounts': accounts,
        'category_id': draft.category_id, 'use_proxy': use_proxy, 'use_enrichment': use_enrichment,
        'text_model': (account.config or {}).get('text_model') if account else None,
        'chunk_size': resolve_translation_chunk_size(account.config if account else {}, config),
        'translation_mode': 'sequential',
        'prompt_version': TRANSLATION_PROMPT_VERSION,
    }


def create_manual_article_attempt(db: Session, *, pipeline_id: str, mode: str,
                                  title: str, content: str, image_kind=None, image_source=None):
    # Browser multipart forms use CRLF; match the LF text produced by URL fetch.
    content = content.replace('\r\n', '\n').replace('\r', '\n')
    if mode not in {'v1', 'v2'} or not title.strip() or not content.strip():
        raise ValueError('A title, content and valid V1/V2 mode are required')
    pipeline = db.get(models.Pipeline, pipeline_id)
    if not pipeline or not pipeline.is_active:
        raise LookupError('Active pipeline not found')
    for role, label in [('ai', 'AI'), ('wp', 'WordPress')]:
        account_id = (pipeline.step_accounts or {}).get(role)
        account = db.get(models.Account, account_id) if account_id else None
        if not account or account.type != role:
            raise ValueError(f'Selected pipeline has no valid {label} account')
    draft = models.ContentDraft(
        kind=f'article_{mode}', pipeline_id=pipeline.id,
        wp_account_id=pipeline.step_accounts['wp'], source_url=None,
        language=pipeline.language, category_id=(pipeline.settings or {}).get('wp_category_id'),
        wp_status='publish', state='generating', image_kind=image_kind, image_source=image_source,
    )
    db.add(draft)
    db.flush()
    job = models.Job(pipeline_id=pipeline.id, draft_id=draft.id, workflow_type=f'article_{mode}',
                     status='queued', progress=0, input_type='prompt', input_text=title, logs=[], outputs={})
    db.add(job)
    db.flush()
    source = {'title': title, 'content': content, 'image_url': image_source if image_kind == 'url' else '',
              'source_url': None, 'image_kind': image_kind, 'image_source': image_source}
    manifest = build_article_manifest(db, draft, mode=mode, source_kind='manual')
    db.add(models.WorkflowRecovery(draft_id=draft.id, active_job_id=job.id, manifest=manifest,
        artifacts={'source': source, 'source_hash': hashlib.sha256(content.encode()).hexdigest()}, revision=0))
    db.commit()
    return job, draft


def create_article_retry(db: Session, old_job: models.Job, draft: models.ContentDraft, *, mode: str):
    """Claim retry and insert its job in one transaction, leaving saved input untouched."""
    job_id = models.generate_uuid()
    claimed = db.query(models.Job).filter(models.Job.id == old_job.id,
        models.Job.rerun_job_id.is_(None), models.Job.status.in_(['failed', 'cancelled'])).update(
            {'rerun_at': datetime.utcnow(), 'rerun_job_id': job_id}, synchronize_session=False)
    if claimed != 1:
        db.rollback()
        raise ValueError('This job already has a retry')
    active = db.query(models.Job.id).filter(models.Job.draft_id == draft.id,
                                           models.Job.status.in_(['queued', 'running'])).first()
    if active:
        db.rollback()
        raise ValueError('This draft already has an active attempt')
    job = models.Job(id=job_id, pipeline_id=old_job.pipeline_id, workflow_type=f'article_{mode}',
                     draft_id=draft.id, input_text=old_job.input_text, input_type=old_job.input_type,
                     status='queued', progress=0, logs=[], outputs={})
    db.add(job)
    db.commit()
    return job
