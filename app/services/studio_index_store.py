"""Immutable index requests and safe retry, independent of model execution."""
from copy import deepcopy
from datetime import datetime
import hashlib
import json
from sqlalchemy import select, update
from sqlalchemy.orm import defer
from app.db.models import Account, AppSetting, StudioIndex, StudioAudit
from app.services.account_service import DEFAULT_AI_BASE_URL
from app.services.story_studio_store import Conflict, StudioStore


def clean_material(entries):
    return [{key: deepcopy(value) for key, value in entry.items() if key != 'vector'} for entry in entries]


def material_hash(cards, sources):
    return hashlib.sha256(json.dumps({'cards': clean_material(cards), 'sources': clean_material(sources)},
        ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def embedding_profile(db, account_id, model):
    account = db.get(Account, account_id) if account_id else None
    if not account or account.type != 'ai' or not (model or '').strip():
        raise ValueError('Choose an embedding account and model')
    return {'account_id': account.id, 'model': model.strip(),
            'base_url': ((account.config or {}).get('base_url') or DEFAULT_AI_BASE_URL).rstrip('/')}


def active_id(db):
    row = db.get(AppSetting, 'studio_active_index')
    return (row.value or {}).get('id') if row else None


def serialize_index(index):
    config = index.settings or {}
    return {'id': index.id, 'status': index.status, 'error': index.error,
            'mode': config.get('operation', 'rebuild'),
            'source_index_version': config.get('source_index_version'),
            'embedding_model': config.get('embedding_model'),
            'embedding_account_id': config.get('embedding_account_id') or config.get('account_id'),
            'coverage': config.get('coverage', {}), 'progress': config.get('embedding_progress', {})}


def queue_index(db, request_id, mode, configuration, account_id=None, model=None, source_version=None):
    db.execute(update(AppSetting).where(AppSetting.key == 'studio_settings').values(value=AppSetting.value))
    target = embedding_profile(db, account_id or configuration.get('embedding_account_id') or configuration.get('account_id'),
                               model or configuration.get('embedding_model'))
    binding = {'mode': mode, 'target': target, 'source_version': source_version}
    operation_id = 'index-prepare:' + request_id
    previous = db.scalar(select(StudioAudit).where(StudioAudit.operation_id == operation_id))
    if previous:
        if previous.data != binding:
            raise Conflict('Request ID already used for a different library preparation')
        row = db.get(StudioIndex, previous.run_id)
        db.rollback()
        return row
    row = _queue_index(db, request_id, mode, configuration, account_id, model, source_version)
    StudioStore(db)._audit(row.id, operation_id, 'index_prepared', binding, actor='user')
    db.commit()
    return row


def _queue_index(db, request_id, mode, configuration, account_id=None, model=None, source_version=None):
    # SQLite's write lock serializes the active-job check and insertion.
    db.execute(update(AppSetting).where(AppSetting.key == 'studio_settings').values(value=AppSetting.value))
    automatic = mode == 'auto'
    previous = db.get(StudioIndex, request_id)
    if mode == 'auto':
        mode = (previous.settings.get('operation', 'rebuild') if previous else
                'reembed' if active_id(db) else 'rebuild')
    target = embedding_profile(db, account_id or configuration.get('embedding_account_id') or configuration.get('account_id'),
                               model or configuration.get('embedding_model'))
    if previous:
        settings = previous.settings or {}
        if (settings.get('operation', 'rebuild') != mode or settings.get('embedding_model') != target['model'] or
            (settings.get('embedding_account_id') or settings.get('account_id')) != target['account_id'] or
            settings.get('embedding_profile', target) != target or
            source_version is not None and settings.get('source_index_version') != source_version):
            raise Conflict('Request ID already used for a different index operation or target')
        return previous
    if db.scalar(select(StudioIndex.id).where(StudioIndex.status.in_(['queued', 'running']))):
        raise Conflict('An index operation is already queued or running. Wait for it to finish or retry its failed job.')
    current_id = active_id(db)
    if source_version is not None and current_id != source_version:
        raise Conflict('The active library changed. Reload before preparing new vectors.')
    current = db.get(StudioIndex, current_id) if current_id else None
    if automatic or mode == 'rebuild':
        failures = db.scalars(select(StudioIndex).options(
            defer(StudioIndex.entries), defer(StudioIndex.source_entries)
        ).where(StudioIndex.status == 'failed').order_by(StudioIndex.created_at.desc()))
        for failed in failures:
            if (failed.settings.get('embedding_profile') == target and
                failed.settings.get('source_index_version') == current_id and
                (automatic or failed.settings.get('operation', 'rebuild') == mode)):
                return retry_index(db, failed.id, request_id, commit=False)
    if automatic and mode == 'reembed' and current and current.status == 'completed':
        current_config = current.settings
        if (current_config.get('embedding_model') == target['model'] and
            (current_config.get('embedding_account_id') or current_config.get('account_id')) == target['account_id'] and
            current_config.get('embedding_profile') == target):
            return current
    settings = {**configuration, 'last_requested_at': datetime.utcnow().isoformat(sep=' '), 'operation': mode, 'source_index_version': current_id,
        'embedding_account_id': target['account_id'], 'embedding_model': target['model'], 'embedding_profile': target}
    cards, sources = [], []
    if mode == 'reembed':
        source = db.get(StudioIndex, current_id) if current_id else None
        if not source or source.status != 'completed' or not source.entries:
            raise Conflict('Build the narrative library once before using re-embed only')
        cards, sources = clean_material(source.entries), clean_material(source.source_entries)
        settings.update(material_fingerprint=material_hash(cards, sources), compiled_ready=True,
                        coverage={'techniques': len(cards), 'sources': len(sources)})
    else:
        writer = db.get(Account, configuration.get('account_id')) if configuration.get('account_id') else None
        if not writer or writer.type != 'ai':
            raise ValueError('Choose a writing account before rebuilding the narrative library')
    row = StudioIndex(id=request_id, settings=settings, entries=cards, source_entries=sources)
    db.add(row)
    StudioStore(db)._audit(row.id, 'index-request:' + row.id, 'index_requested',
        {'mode': mode, 'source_index_version': current_id, 'embedding_model': target['model'],
         'embedding_account_id': target['account_id']}, actor='user')
    db.flush()
    return row


def retry_index(db, index_id, request_id, commit=True):
    db.execute(update(AppSetting).where(AppSetting.key == 'studio_settings').values(value=AppSetting.value))
    row = db.get(StudioIndex, index_id)
    if not row:
        raise LookupError('Index job not found')
    operation_id = 'index-retry:' + request_id
    prior = db.scalar(select(StudioAudit).where(StudioAudit.operation_id == operation_id))
    if prior:
        if prior.run_id != index_id:
            raise Conflict('Request ID already used')
        if commit:
            db.rollback()
        return row
    if row.status != 'failed':
        raise Conflict('Only a failed index job can be retried')
    if db.scalar(select(StudioIndex.id).where(StudioIndex.status.in_(['queued', 'running']))):
        raise Conflict('Another index operation is queued or running')
    if 'source_index_version' in row.settings and row.settings['source_index_version'] != active_id(db):
        raise Conflict('A newer library is active. Create a new re-embed job instead of retrying this old one.')
    row.status, row.error = 'queued', None
    row.settings = {**row.settings, 'last_requested_at': datetime.utcnow().isoformat(sep=' ')}
    StudioStore(db)._audit(index_id, operation_id, 'index_retry', {'mode': row.settings.get('operation', 'rebuild')}, actor='user')
    if commit:
        db.commit()
    return row
