"""Fail-closed, manual SQLite maintenance. Final content is never a cleanup target."""
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from typing import Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, text

from app.db.models import (AppSetting, ContentDraft, Job, StudioDelivery, StudioIndex,
                           StudioRun, TextStoryComposition, WorkflowRecovery)


Category = Literal['workflow_intermediates', 'job_logs', 'unused_indexes', 'old_jobs', 'published_draft_bodies', 'failed_drafts']


class CleanupPolicy(BaseModel):
    model_config = ConfigDict(extra='forbid')
    older_than_days: int = Field(default=30, ge=7, le=3650)
    keep_newest: int = Field(default=100, ge=1, le=100000)
    max_records: int = Field(default=100, ge=1, le=500)
    max_stored_jobs: int = Field(default=500, ge=1, le=100000)
    max_full_successful_drafts: int = Field(default=100, ge=1, le=100000)
    max_failed_drafts: int = Field(default=50, ge=0, le=50)
    automatic_retention: bool = False
    categories: list[Category] = Field(default_factory=lambda: ['workflow_intermediates'], min_length=1, max_length=6)


class CleanupConflict(ValueError):
    pass


class AgeCleanupPolicy(CleanupPolicy):
    older_than_days: int = Field(default=1, ge=0, le=3650)


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode('utf-8')


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def intermediate_key(key):
    # Unknown keys and every publication receipt remain intact.
    return key in {'assembled', 'translation:chunks', 'rewrite:chunks'} or bool(
        re.fullmatch(r'(translation|rewrite):chunk:\d+', key))


class StorageCleanup:
    def __init__(self, db):
        self.db = db

    def setting(self, key, default=None):
        row = self.db.get(AppSetting, key)
        return row.value if row else default

    def put(self, key, value):
        row = self.db.get(AppSetting, key)
        if row:
            row.value = value
        else:
            self.db.add(AppSetting(key=key, value=value))

    def policy(self):
        return CleanupPolicy.model_validate(self.setting('storage_cleanup_policy', {}))

    def save_policy(self, policy):
        self.put('storage_cleanup_policy', policy.model_dump())
        row = self.db.get(AppSetting, 'storage_cleanup_preview')
        if row:
            self.db.delete(row)
        self.db.commit()
        return policy.model_dump()

    def info(self):
        engine = self.db.get_bind()
        path = Path(engine.url.database) if engine.url.database and engine.url.database != ':memory:' else None
        sqlite = engine.dialect.name == 'sqlite'
        result = {'size_bytes': path.stat().st_size if path and path.is_file() else None,
                  'free_bytes': None, 'tables': [], 'cleanup_available': bool(sqlite and path and path.is_file()),
                  'policy': self.policy().model_dump(), 'last_cleanup': self.setting('storage_cleanup_last'),
                  'checkpoint_bytes': 0, 'wal_bytes': 0, 'backup_bytes': 0, 'backup_count': 0}
        if sqlite:
            page_size = self.db.scalar(text('PRAGMA page_size'))
            result['free_bytes'] = page_size * self.db.scalar(text('PRAGMA freelist_count'))
            try:
                result['tables'] = [{'name': name, 'size_bytes': size} for name, size in self.db.execute(
                    text('SELECT name, SUM(pgsize) FROM dbstat GROUP BY name ORDER BY SUM(pgsize) DESC'))]
            except Exception:
                result['tables'] = []  # dbstat is optional in Windows SQLite builds.
        if path:
            wal = Path(str(path) + '-wal')
            if wal.is_file():
                result['wal_bytes'] = wal.stat().st_size
            backups = path.parent / 'backups'
            if backups.is_dir():
                for backup in backups.glob('*.db'):
                    if backup.is_file():
                        result['backup_count'] += 1
                        result['backup_bytes'] += backup.stat().st_size
        for suffix in ('', '-wal'):
            checkpoint = Path('var/studio-checkpoints.db' + suffix)
            if checkpoint.is_file():
                result['checkpoint_bytes'] += checkpoint.stat().st_size
        return result

    def _safe_draft(self, draft, jobs, deliveries):
        return bool(draft and draft.kind != 'studio' and
                    draft.state in {'wordpress_created', 'published'} and
                    draft.wp_post_id and draft.wp_url and draft.content and
                    all(job.status == 'success' for job in jobs) and
                    all(row.status in {'published', 'wordpress_created'} for row in deliveries))

    def _failed_candidates(self, drafts, jobs, by_draft, deliveries):
        recoveries = {row.draft_id: row for row in self.db.scalars(select(WorkflowRecovery))}
        compositions = {row.draft_id: row for row in self.db.scalars(select(TextStoryComposition))}
        all_jobs = {job.id: job for job in jobs}

        def has_receipt(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    if child and (key.endswith('_pending') or key in {
                        'wordpress', 'facebook', 'telegram', 'wp_post_id', 'wp_url', 'wp_media_id',
                        'media_id', 'post_id', 'post_url', 'receipt', 'receipts', 'wordpress_created_at',
                        'fb_post_id', 'fb_comment_id', 'facebook_post_id', 'facebook_comment_id',
                        'tg_status', 'tg_message_id', 'telegram_message_id', 'message_id', 'comment_id'}):
                        return True
                    if has_receipt(child):
                        return True
            elif isinstance(value, list):
                return any(has_receipt(child) for child in value)
            elif isinstance(value, str):
                return bool(re.search(r'WP Success:|FB Success:|TG Success:|Facebook Success|Telegram Success|wordpress_created|publish_unknown', value, re.I))
            return False

        def values(row):
            return {column.key: getattr(row, column.key) for column in row.__table__.columns} if row else None

        for draft in drafts.values():
            if (draft.kind not in {'generated', 'rewrite', 'text_story', 'manual', 'article_workflow', 'article_v1', 'article_v2'} or
                draft.state not in {'generation_failed', 'publish_failed'} or draft.wp_post_id or draft.wp_url or
                draft.wp_media_id or draft.wordpress_created_at or deliveries.get(draft.id)):
                continue
            related = by_draft.get(draft.id, [])
            if any(job.status not in {'failed', 'cancelled'} for job in related):
                continue
            ids = {job.id for job in related}
            recovery = recoveries.get(draft.id)
            artifacts = recovery.artifacts or {} if recovery else {}
            if artifacts.get('complete') or has_receipt(artifacts) or any(has_receipt(job.logs) or has_receipt(job.outputs) for job in related):
                continue
            if recovery and recovery.active_job_id in all_jobs and recovery.active_job_id not in ids:
                continue
            if any(job.id not in ids and (job.parent_job_id in ids or job.rerun_job_id in ids) for job in jobs):
                continue
            if any(row.draft_id != draft.id and row.active_job_id in ids for row in recoveries.values()):
                continue
            composition = compositions.get(draft.id)
            before = {'draft': values(draft), 'recovery': values(recovery),
                      'composition': values(composition), 'jobs': [values(job) for job in sorted(related, key=lambda row: row.id)]}
            dates = [draft.updated_at, draft.created_at]
            if recovery:
                dates.append(recovery.updated_at)
            if composition:
                dates.append(composition.updated_at)
            for job in related:
                dates.extend([job.start_time, job.end_time])
            yield {'category': 'failed_drafts', 'id': draft.id, 'when': max(date for date in dates if date),
                   'fingerprint': digest(before), 'after': None,
                   'estimated_bytes': len(encoded(before)),
                   'bundle': {'job_ids': sorted(ids), 'recovery': recovery is not None, 'composition': composition is not None}}

    def candidates(self, policy, *, age_only=False):
        cutoff = datetime.utcnow() - timedelta(days=policy.older_than_days)
        jobs = list(self.db.scalars(select(Job)))
        drafts = {row.id: row for row in self.db.scalars(select(ContentDraft))}
        by_draft = {}
        for job in jobs:
            by_draft.setdefault(job.draft_id, []).append(job)
        deliveries = {}
        for row in self.db.scalars(select(StudioDelivery)):
            deliveries.setdefault(row.draft_id, []).append(row)
        groups = {name: [] for name in policy.categories}

        def add(category, key, when, before, after):
            if when is not None:
                groups[category].append({'category': category, 'id': key, 'when': when,
                    'fingerprint': digest(before), 'after': after,
                    'estimated_bytes': max(0, len(encoded(before)) - len(encoded(after)))})

        if 'workflow_intermediates' in groups:
            for row in self.db.scalars(select(WorkflowRecovery)):
                related = by_draft.get(row.draft_id, [])
                artifacts = row.artifacts or {}
                owner = next((job for job in related if job.id == row.active_job_id), None)
                if (not owner or owner.status != 'success' or artifacts.get('complete') is not True or
                    any(value for key, value in artifacts.items() if key.endswith('_pending')) or
                    not self._safe_draft(drafts.get(row.draft_id), related, deliveries.get(row.draft_id, []))):
                    continue
                after = {key: value for key, value in artifacts.items() if not intermediate_key(key)}
                when = max(filter(None, [row.updated_at, drafts[row.draft_id].updated_at,
                                         owner.end_time, owner.start_time]))
                add('workflow_intermediates', row.draft_id, when, artifacts, after)

        if 'job_logs' in groups:
            for row in jobs:
                if row.status != 'success' or not row.end_time:
                    continue
                if not row.draft_id:
                    continue  # Legacy logs may contain the sole publication receipt.
                if any(child.status != 'success' for child in jobs if child.parent_job_id == row.id):
                    continue
                if row.draft_id and not self._safe_draft(drafts.get(row.draft_id),
                    by_draft.get(row.draft_id, []), deliveries.get(row.draft_id, [])):
                    continue
                add('job_logs', row.id, row.end_time, row.logs, [])

        if 'unused_indexes' in groups:
            indexes = list(self.db.scalars(select(StudioIndex)))
            active = self.setting('studio_active_index', {})
            if isinstance(active, dict) and active.get('id') in {row.id for row in indexes} and not any(
                row.status in {'queued', 'running'} for row in indexes):
                protected = {active['id']}
                protected.update(self.db.scalars(select(StudioRun.index_version)))
                def references(value):
                    if isinstance(value, str):
                        protected.add(value)
                    elif isinstance(value, dict):
                        for item in value.values():
                            references(item)
                    elif isinstance(value, list):
                        for item in value:
                            references(item)
                for row in indexes:
                    references(row.settings)
                for row in self.db.scalars(select(AppSetting)):
                    references(row.value)
                for row in indexes:
                    if row.status == 'completed' and row.id not in protected:
                        add('unused_indexes', row.id, row.created_at,
                            {'settings': row.settings, 'entries': row.entries, 'source_entries': row.source_entries}, None)

        if 'old_jobs' in groups:
            protected_jobs = {row.active_job_id for row in self.db.scalars(select(WorkflowRecovery))}
            protected_jobs.update(row.parent_job_id for row in jobs)
            protected_jobs.update(row.rerun_job_id for row in jobs)
            for row in jobs:
                if row.status != 'success' or row.id in protected_jobs:
                    continue
                if row.draft_id:
                    draft = drafts.get(row.draft_id)
                    if not self._safe_draft(draft, by_draft.get(row.draft_id, []), deliveries.get(row.draft_id, [])):
                        continue
                    if row.input_text and row.input_text != draft.source_url:
                        continue
                    redundant = {'draft_id': draft.id, 'wp_post_id': draft.wp_post_id,
                                 'wp_url': draft.wp_url, 'wp_status': draft.wp_status}
                    if any(name not in redundant or value != redundant[name] for name, value in (row.outputs or {}).items()):
                        continue  # Preserve unique input/output even on a published draft.
                elif row.logs or row.outputs or row.input_text:
                    continue  # Keep legacy receipts, unique output and original input.
                add('old_jobs', row.id, row.end_time or row.start_time,
                    {'logs': row.logs, 'outputs': row.outputs, 'input_text': row.input_text,
                     'pipeline_id': row.pipeline_id, 'workflow_type': row.workflow_type, 'id': row.id}, None)

        if 'published_draft_bodies' in groups:
            from app.services.draft_content_archive import pack_content
            for row in drafts.values():
                recovery = self.db.get(WorkflowRecovery, row.id)
                if not self._safe_draft(row, by_draft.get(row.id, []), deliveries.get(row.id, [])) or not recovery:
                    continue
                artifacts = recovery.artifacts or {}
                if artifacts.get('complete') is not True or any(value for key, value in artifacts.items() if key.endswith('_pending')):
                    continue
                before = {'content': row.content, 'caption': row.caption}
                archive = pack_content(before)
                add('published_draft_bodies', row.id, max(row.updated_at, recovery.updated_at), before, archive)

        if 'failed_drafts' in groups:
            groups['failed_drafts'].extend(self._failed_candidates(drafts, jobs, by_draft, deliveries))

        selected = []
        for category in dict.fromkeys(policy.categories):
            ordered = sorted(groups[category], key=lambda item: (item['when'], item['id']), reverse=True)
            keep = 0 if age_only else policy.keep_newest
            if not age_only and category == 'old_jobs':
                newest = {row.id for row in sorted(jobs, key=lambda row: (row.start_time or datetime.min, row.id), reverse=True)[:policy.max_stored_jobs]}
                ordered = [item for item in ordered if item['id'] not in newest]
                keep = 0
            elif not age_only and category == 'published_draft_bodies':
                keep = policy.max_full_successful_drafts
            elif not age_only and category == 'failed_drafts':
                keep = policy.max_failed_drafts
            eligible = [item for item in ordered[keep:]
                        if (item['when'] < cutoff or category == 'failed_drafts' and not age_only) and item['estimated_bytes'] > 0]
            selected.extend(reversed(eligible))
        return selected[:policy.max_records]

    def _snapshot(self, candidates):
        return [{**{key: value for key, value in item.items() if key != 'after'},
                 'display': self._describe(item)} for item in candidates]

    def _describe(self, item):
        """List the exact reviewed record and changes without exposing story bodies or secrets."""
        category, key = item['category'], item['id']
        changes = []
        retained = []
        if category == 'failed_drafts':
            draft = self.db.get(ContentDraft, key)
            recovery = self.db.get(WorkflowRecovery, key)
            source = (recovery.artifacts or {}).get('source') if recovery else None
            source_title = source.get('title') if isinstance(source, dict) else None
            title = draft.title or (source_title if isinstance(source_title, str) else None) or f'Bài lỗi #{key[:8]}'
            operation = 'delete_failed_draft'
            changes = [{'kind': 'failed_draft', 'count': 1}, {'kind': 'failed_content', 'count': 1},
                       {'kind': 'job_record', 'count': len(item['bundle']['job_ids'])}]
            if item['bundle']['recovery']:
                changes.append({'kind': 'recovery_data', 'count': 1})
            if item['bundle']['composition']:
                changes.append({'kind': 'story_composition', 'count': 1})
            retained = ['source_articles', 'accounts', 'published_stories']
        elif category in {'workflow_intermediates', 'published_draft_bodies'}:
            draft = self.db.get(ContentDraft, key)
            title = draft.title or f'Bài #{key[:8]}'
            retained = ['original_input', 'final_story', 'publication_receipts']
            if category == 'published_draft_bodies':
                operation = 'compress_body'
                changes = [{'kind': 'compressed_story', 'count': 1}]
            else:
                operation = 'clear_intermediates'
                artifacts = self.db.get(WorkflowRecovery, key).artifacts or {}
                if 'assembled' in artifacts:
                    changes.append({'kind': 'assembled_copy', 'count': 1})
                for prefix, kind in [('translation:chunk:', 'translated_chunks'), ('rewrite:chunk:', 'rewritten_chunks')]:
                    count = sum(intermediate_key(name) and name.startswith(prefix) for name in artifacts)
                    if count:
                        changes.append({'kind': kind, 'count': count})
                for name in ['translation:chunks', 'rewrite:chunks']:
                    if name in artifacts:
                        changes.append({'kind': 'chunk_list', 'count': 1})
        elif category in {'job_logs', 'old_jobs'}:
            job = self.db.get(Job, key)
            draft = self.db.get(ContentDraft, job.draft_id) if job.draft_id else None
            title = draft.title if draft and draft.title else f'Job #{key[:8]}'
            operation = 'clear_logs' if category == 'job_logs' else 'delete_job'
            changes = [{'kind': 'log_entries', 'count': len(job.logs or [])}]
            if category == 'old_jobs':
                changes.insert(0, {'kind': 'job_record', 'count': 1})
                if job.input_text:
                    changes.append({'kind': 'job_input', 'count': 1})
                if job.outputs:
                    changes.append({'kind': 'job_outputs', 'count': 1})
                retained = ['original_input', 'final_story', 'publication_receipts']
            else:
                retained = ['job_record', 'job_outputs', 'publication_receipts']
        else:
            index = self.db.get(StudioIndex, key)
            config = index.settings or {}
            title = str(config.get('name') or config.get('embedding_model') or f'Thư viện #{key[:8]}')
            operation = 'delete_index'
            changes = [{'kind': 'library_version', 'count': 1},
                       {'kind': 'technique_vectors', 'count': len(index.entries or [])},
                       {'kind': 'source_vectors', 'count': len(index.source_entries or [])}]
            retained = ['source_articles', 'active_library', 'final_story']
        return {'record_id': key, 'category': category, 'title': title,
                'operation': operation, 'occurred_at': item['when'].isoformat() + 'Z',
                'estimated_bytes': item['estimated_bytes'], 'changes': changes, 'retained': retained}

    def _summary(self, candidates):
        return {'total_records': len(candidates),
                'estimated_bytes': sum(item['estimated_bytes'] for item in candidates),
                'categories': [{'category': name, 'records': sum(item['category'] == name for item in candidates),
                    'estimated_bytes': sum(item['estimated_bytes'] for item in candidates if item['category'] == name)}
                    for name in ['workflow_intermediates', 'job_logs', 'unused_indexes', 'old_jobs', 'published_draft_bodies', 'failed_drafts']]}

    def preview_by_age(self, days, *, include_failed=False):
        categories = ['workflow_intermediates', 'job_logs', 'unused_indexes', 'old_jobs', 'published_draft_bodies']
        if include_failed:
            categories.append('failed_drafts')
        policy = AgeCleanupPolicy(older_than_days=days, max_records=500,
            categories=categories)
        return self.preview(policy, age_only=True)

    def preview(self, policy, *, age_only=False):
        candidates = self.candidates(policy, age_only=age_only)
        snapshot = self._snapshot(candidates)
        token = str(uuid.uuid4())
        expires = (datetime.utcnow() + timedelta(minutes=10)).isoformat()
        mode = 'age_only' if age_only else 'retention'
        self.put('storage_cleanup_preview', {'token': token, 'expires_at': expires,
            'mode': mode, 'policy': policy.model_dump(), 'digest': digest(snapshot)})
        self.db.commit()
        return {**self._summary(candidates), 'token': token, 'expires_at': expires,
                'mode': mode, 'older_than_days': policy.older_than_days,
                'requires_failed_confirmation': any(item['category'] == 'failed_drafts' for item in candidates),
                'items': [item['display'] for item in snapshot]}

    def _backup(self):
        engine = self.db.get_bind()
        if engine.dialect.name != 'sqlite' or not engine.url.database or engine.url.database == ':memory:':
            raise CleanupConflict('Cleanup requires a local SQLite database file.')
        source = Path(engine.url.database).resolve()
        if not source.is_file():
            raise CleanupConflict('Database file is unavailable.')
        folder = source.parent / 'backups'
        folder.mkdir(exist_ok=True)
        target = folder / f'storage-cleanup-{datetime.utcnow():%Y%m%dT%H%M%S}-{uuid.uuid4().hex}.db'
        target.touch(mode=0o600, exist_ok=False)
        # A separate reader sees the stable committed snapshot while our reserved
        # writer lock prevents other processes from changing it during backup.
        with sqlite3.connect(source.as_uri() + '?mode=ro', uri=True) as src:
            with sqlite3.connect(target) as dst:
                src.backup(dst)
                if dst.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                    raise OSError('Backup verification failed; cleanup was cancelled.')
        return str(target)

    def execute(self, token=None, *, automatic_policy=None, confirm_failed_deletion=False):
        self.db.rollback()  # Discard stale read snapshots before locking.
        try:
            if self.db.get_bind().dialect.name != 'sqlite':
                raise CleanupConflict('Cleanup requires SQLite.')
            self.db.connection().exec_driver_sql('BEGIN IMMEDIATE')
            self.db.expire_all()
            if automatic_policy is None:
                preview = self.setting('storage_cleanup_preview')
                if not preview or preview.get('token') != token or datetime.fromisoformat(preview['expires_at']) <= datetime.utcnow():
                    raise CleanupConflict('Preview expired or was replaced. Preview again before cleaning.')
                age_only = preview.get('mode') == 'age_only'
                policy = (AgeCleanupPolicy if age_only else CleanupPolicy).model_validate(preview['policy'])
                candidates = self.candidates(policy, age_only=age_only)
                if digest(self._snapshot(candidates)) != preview['digest']:
                    raise CleanupConflict('Data changed since preview. Nothing was cleaned; preview again.')
            else:
                # Automatic hooks can only run the two explicitly configured count rules.
                policy = self.policy()
                if not policy.automatic_retention:
                    self.db.rollback()
                    return None
                categories = ['old_jobs', 'published_draft_bodies']
                # Existing automatic settings predate destructive failure cleanup.
                # Require an explicit save of the new quota before including it.
                if 'max_failed_drafts' in self.setting('storage_cleanup_policy', {}):
                    categories.append('failed_drafts')
                policy = policy.model_copy(update={'categories': categories})
                candidates = self.candidates(policy)
            if not candidates:
                if automatic_policy is not None:
                    self.db.rollback()
                    return None
                raise CleanupConflict('No eligible data to clean.')
            if automatic_policy is None and any(item['category'] == 'failed_drafts' for item in candidates) and not confirm_failed_deletion:
                raise CleanupConflict('Confirm abandoning the listed failed drafts before deletion.')
            backup = self._backup()
            for item in candidates:
                if item['category'] == 'workflow_intermediates':
                    row = self.db.get(WorkflowRecovery, item['id'])
                    # Other categories may have just added a lossless final-body
                    # archive in this transaction. Remove keys from live state.
                    row.artifacts = {key: value for key, value in (row.artifacts or {}).items()
                                     if not intermediate_key(key)}
                    row.revision += 1
                elif item['category'] == 'job_logs':
                    self.db.get(Job, item['id']).logs = []
                elif item['category'] == 'unused_indexes':
                    self.db.delete(self.db.get(StudioIndex, item['id']))
                elif item['category'] == 'old_jobs':
                    self.db.delete(self.db.get(Job, item['id']))
                elif item['category'] == 'failed_drafts':
                    self.db.execute(delete(TextStoryComposition).where(TextStoryComposition.draft_id == item['id']))
                    self.db.execute(delete(WorkflowRecovery).where(WorkflowRecovery.draft_id == item['id']))
                    if item['bundle']['job_ids']:
                        self.db.execute(delete(Job).where(Job.id.in_(item['bundle']['job_ids'])))
                    self.db.delete(self.db.get(ContentDraft, item['id']))
                else:
                    draft = self.db.get(ContentDraft, item['id'])
                    recovery = self.db.get(WorkflowRecovery, item['id'])
                    recovery.artifacts = {**recovery.artifacts, 'final_content_archive': item['after']}
                    recovery.revision += 1
                    draft.content, draft.caption = '', None
            result = {**self._summary(candidates), 'backup_path': backup,
                      'completed_at': datetime.utcnow().isoformat(), 'automatic': automatic_policy is not None}
            self.put('storage_cleanup_last', result)
            preview_row = self.db.get(AppSetting, 'storage_cleanup_preview')
            if preview_row:
                self.db.delete(preview_row)
            self.db.commit()
            return result
        except Exception:
            self.db.rollback()
            raise
