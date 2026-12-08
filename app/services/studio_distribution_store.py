"""Persist immutable translation requests and independently authorized destinations."""
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.db.models import (Account, ContentDraft, StudioAudit, StudioAttempt,
                           StudioDelivery, StudioRevision, StudioTranslation)
from app.domain.ai_usage import prompt_cache_usage
from app.services.story_studio_publishing import pipeline_snapshot
from app.services.story_studio_store import Conflict, StudioStore
from app.services.studio_source import components, digest, language_key

TRANSLATION_VERSION = 'studio-translation-v1'


def profile_for(account):
    config = account.config or {}
    return {'model': config.get('text_model'), 'base_url': config.get('base_url'),
            'prompt_version': TRANSLATION_VERSION, 'locale_profile': 'faithful-v1'}


class DistributionStore:
    def __init__(self, db):
        self.db = db
        self.studio = StudioStore(db)

    def source(self, run_id, version):
        run = self.studio.get_run(run_id)
        revision = self.db.scalar(select(StudioRevision).where(
            StudioRevision.run_id == run_id, StudioRevision.version == version))
        if not revision:
            raise LookupError('Source version not found')
        return run, revision

    def submit(self, run_id, version, pipeline_ids, account_id, action, request_id):
        run, source = self.source(run_id, version)
        data = {'draft_version': version, 'pipeline_ids': sorted(set(pipeline_ids)),
                'translation_account_id': account_id, 'action': action}
        operation = 'distribution:' + request_id
        prior = self.db.scalar(select(StudioAudit).where(StudioAudit.operation_id == operation))
        if prior:
            if prior.run_id != run_id or prior.data != data:
                raise Conflict('Request ID already used with a different distribution request')
            return self.view(run_id, version)
        if run.draft_version != version:
            raise Conflict('The source changed. Finalize the latest version before starting new distribution work.')
        finalized = self.db.scalars(select(StudioAudit).where(
            StudioAudit.run_id == run_id, StudioAudit.event == 'source_finalized')).all()
        if not any(row.data.get('source_revision_id') == source.id for row in finalized):
            raise Conflict('Finalize this source before selecting destinations')
        account = self.db.get(Account, account_id)
        if not account or account.type != 'ai' or not (account.config or {}).get('text_model'):
            raise ValueError('Choose an AI account with a configured text model')
        profile = profile_for(account)
        snapshots = [pipeline_snapshot(self.db, key) for key in data['pipeline_ids']]
        if not snapshots:
            raise ValueError('Select at least one publishing pipeline')
        source_hash = digest(components(source.content))
        # Validate all existing destinations before mutating any row.
        existing = {row.pipeline_id: row for row in self.db.scalars(select(StudioDelivery).where(
            StudioDelivery.source_revision_id == source.id)).all()}
        for destination in snapshots:
            row = existing.get(destination['id'])
            if row:
                if row.status == 'cancelling':
                    raise Conflict('Wait for cancellation to finish before starting this destination again')
                translation = self.db.get(StudioTranslation, row.translation_id)
                if translation.account_id != account_id or translation.profile != profile:
                    raise Conflict('A selected destination already uses another translation profile. Reuse its original AI account.')
                if row.destination != destination:
                    raise Conflict('A selected pipeline changed after it was pinned. Its saved destination cannot be silently replaced.')
        try:
            for destination in snapshots:
                language = language_key(destination['language'])
                identity = digest({'source_revision': source.id, 'source_hash': source_hash,
                                   'language': language, 'account': account_id, 'profile': profile})
                translation = self.db.scalar(select(StudioTranslation).where(StudioTranslation.identity == identity))
                if translation is None:
                    translation = StudioTranslation(run_id=run_id, source_revision_id=source.id,
                        source_hash=source_hash, language=language, account_id=account_id,
                        profile=profile, identity=identity)
                    self.db.add(translation)
                    self.db.flush()
                if translation.status == 'cancelling':
                    raise Conflict('Wait for the current translation request to stop before resuming')
                if translation.status == 'cancelled':
                    translation.status, translation.error = 'queued', None
                delivery = existing.get(destination['id'])
                if delivery is None:
                    previous_delivery = self.db.scalar(select(StudioDelivery).where(
                        StudioDelivery.run_id == run_id, StudioDelivery.pipeline_id == destination['id'],
                        StudioDelivery.source_revision_id != source.id,
                        StudioDelivery.status != 'superseded').order_by(StudioDelivery.created_at.desc()))
                    delivery = StudioDelivery(run_id=run_id, source_revision_id=source.id,
                        translation_id=translation.id, pipeline_id=destination['id'], destination=destination,
                        previous_delivery_id=previous_delivery.id if previous_delivery else None,
                        publish_mode='update' if previous_delivery else 'create',
                        auto_publish=action == 'translate_publish' and previous_delivery is None)
                    self.db.add(delivery)
                elif delivery.status == 'cancelled':
                    delivery.status, delivery.error = 'waiting_translation', None
                    delivery.auto_publish = action == 'translate_publish' and not delivery.previous_delivery_id
                    if translation.status == 'cancelled':
                        translation.status, translation.error = 'queued', None
                elif action == 'translate_publish' and not delivery.previous_delivery_id:
                    delivery.auto_publish = True
                    # Failed/unknown external work still needs an explicit per-destination retry.
            self.studio._audit(run_id, operation, 'distribution_requested', data, actor='user')
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            return self.submit(run_id, version, pipeline_ids, account_id, action, request_id)
        except Exception:
            self.db.rollback()
            raise
        return self.view(run_id, version)

    def view(self, run_id, version):
        run, source = self.source(run_id, version)
        translations = self.db.scalars(select(StudioTranslation).where(
            StudioTranslation.source_revision_id == source.id).order_by(StudioTranslation.created_at)).all()
        deliveries = self.db.scalars(select(StudioDelivery).where(
            StudioDelivery.source_revision_id == source.id).order_by(StudioDelivery.created_at)).all()
        attempts = self.db.scalars(select(StudioAttempt).where(
            StudioAttempt.run_id == run_id, StudioAttempt.step.like('translation:%'))).all()
        usage_by_id = {}
        for row in translations:
            calls = [item for item in attempts if item.step.startswith('translation:' + row.id + ':')]
            usage_by_id[row.id] = {
                'calls': len(calls),
                'input_tokens': sum((a.usage or {}).get('prompt_tokens', (a.usage or {}).get('input_tokens', 0)) for a in calls),
                'output_tokens': sum((a.usage or {}).get('completion_tokens', (a.usage or {}).get('output_tokens', 0)) for a in calls),
                'cached_input_tokens': sum(prompt_cache_usage(a.usage)['hit_tokens'] for a in calls),
                'unknown_calls': sum(a.usage is None for a in calls)}
        translated = [{'id': row.id, 'language': row.language, 'status': row.status, 'error': row.error,
                       'account_id': row.account_id, 'model': row.profile.get('model'),
                       'content': row.content, 'progress': row.progress or {'source_words': len(source.content['story'].split()), 'output_words': len((row.content or {}).get('story', '').split())}, 'usage': usage_by_id[row.id]} for row in translations]
        destinations = []
        for row in deliveries:
            draft = self.db.get(ContentDraft, row.draft_id) if row.draft_id else None
            destinations.append({'id': row.id, 'translation_id': row.translation_id,
                'pipeline_id': row.pipeline_id, 'pipeline_name': row.destination['name'],
                'language': row.destination['language'], 'status': row.status, 'error': row.error,
                'progress': row.progress or {'source_words': len(source.content['story'].split()), 'output_words': len(draft.content.split()) if draft and draft.wp_post_id else 0}, 'auto_publish': row.auto_publish, 'requires_update': bool(row.previous_delivery_id and not row.auto_publish), 'wp_url': draft.wp_url if draft else None,
                'wp_post_id': draft.wp_post_id if draft else None, 'wp_status': draft.wp_status if draft else None})
        return {'run_id': run_id, 'draft_version': version, 'latest_version': run.draft_version,
                'source_title': source.content['title'], 'source_language': run.payload['language'],
                'source_hash': digest(components(source.content)), 'translations': translated, 'deliveries': destinations,
                'translation_usage': {key: sum(value[key] for value in usage_by_id.values()) for key in
                                      ('calls', 'input_tokens', 'output_tokens', 'cached_input_tokens', 'unknown_calls')}}

    def retry_translation(self, translation_id, request_id):
        row = self.db.get(StudioTranslation, translation_id)
        if not row:
            raise LookupError('Translation not found')
        self._action(row.run_id, 'translation-retry:' + request_id, {'translation_id': row.id}, lambda:
            self.db.execute(update(StudioTranslation).where(StudioTranslation.id == row.id,
                StudioTranslation.status.in_(['failed', 'needs_review', 'cancelled'])).values(status='queued', error=None)))
        return {'id': row.id}

    def _assert_latest_delivery(self, row):
        source = self.db.get(StudioRevision, row.source_revision_id)
        newer = self.db.scalar(select(StudioDelivery.id).join(
            StudioRevision, StudioRevision.id == StudioDelivery.source_revision_id).where(
            StudioDelivery.run_id == row.run_id, StudioDelivery.pipeline_id == row.pipeline_id,
            StudioDelivery.status != 'superseded', StudioRevision.version > source.version))
        if newer:
            raise Conflict('A newer destination version exists. Open its distribution page instead.')
        return source

    def publish_delivery(self, delivery_id, request_id):
        row = self.db.get(StudioDelivery, delivery_id)
        if not row:
            raise LookupError('Destination not found')
        self._assert_latest_delivery(row)
        if row.previous_delivery_id and not row.auto_publish:
            raise Conflict('An earlier destination version exists. Use Update previous version explicitly.')
        if row.status == 'cancelling':
            raise Conflict('Wait for the current publication request to stop before resuming')
        if row.status == 'superseded':
            raise Conflict('A newer source version replaced this destination')
        if row.status == 'unknown':
            raise Conflict('Check WordPress and reconcile its receipt before retrying an uncertain result')
        expected_status = row.status
        def change():
            claimed = self.db.execute(update(StudioDelivery).where(StudioDelivery.id == row.id,
                StudioDelivery.status == expected_status).values(auto_publish=True)).rowcount
            if claimed != 1:
                raise Conflict('Destination status changed. Reload before resuming.')
            self.db.refresh(row)
            translation = self.db.get(StudioTranslation, row.translation_id)
            if translation.status == 'cancelling':
                raise Conflict('Wait for the current translation request to stop before resuming')
            if translation.status == 'cancelled':
                translation.status, translation.error = 'queued', None
            row.auto_publish = True
            if row.status in {'failed', 'cancelled'}:
                translation = self.db.get(StudioTranslation, row.translation_id)
                row.status = 'ready' if translation.status == 'ready' else 'waiting_translation'
                row.error = None
        self._action(row.run_id, 'delivery-publish:' + request_id, {'delivery_id': row.id}, change)
        return {'id': row.id}

    def update_delivery(self, delivery_id, request_id):
        row = self.db.get(StudioDelivery, delivery_id)
        if not row:
            raise LookupError('Destination not found')
        def change():
            claimed = self.db.execute(update(StudioDelivery).where(
                StudioDelivery.id == row.id,
                StudioDelivery.status.in_(['waiting_translation', 'update_required', 'ready', 'failed', 'cancelled'])
            ).values(auto_publish=True)).rowcount
            if claimed != 1:
                raise Conflict('Destination is already being processed or its result needs reconciliation')
            source = self._assert_latest_delivery(row)
            previous = self.db.scalars(select(StudioDelivery).join(
                StudioRevision, StudioRevision.id == StudioDelivery.source_revision_id).where(
                StudioDelivery.run_id == row.run_id, StudioDelivery.pipeline_id == row.pipeline_id,
                StudioRevision.version < source.version).order_by(StudioRevision.version.desc())
                .execution_options(populate_existing=True)).all()
            if any(item.status in {'publishing', 'cancelling', 'unknown'} for item in previous):
                raise Conflict('Resolve the earlier publication result before replacing it')
            published = next((item for item in previous if item.status in {'published', 'wordpress_created'}), None)
            if published:
                if published.destination.get('site_url') != row.destination.get('site_url'):
                    raise Conflict('The earlier post belongs to a different website; it cannot be updated here')
                row.previous_delivery_id, row.publish_mode = published.id, 'update'
            else:
                row.publish_mode = 'create'
            for item in previous:
                if item.status in {'waiting_translation', 'update_required', 'ready', 'failed', 'cancelled'}:
                    item.status, item.auto_publish = 'superseded', False
            translation = self.db.get(StudioTranslation, row.translation_id)
            if translation.status == 'cancelling':
                raise Conflict('Wait for the current translation request to stop before resuming')
            if translation.status == 'cancelled':
                translation.status, translation.error = 'queued', None
            row.status = 'ready' if translation.status == 'ready' else 'waiting_translation'
            row.auto_publish, row.error = True, None
        self._action(row.run_id, 'delivery-update:' + request_id, {'delivery_id': row.id}, change)
        return {'id': row.id}

    def _action(self, run_id, operation, data, action):
        prior = self.db.scalar(select(StudioAudit).where(StudioAudit.operation_id == operation))
        if prior:
            if prior.run_id != run_id or prior.data != data:
                raise Conflict('Request ID already used')
            return
        action()
        self.studio._audit(run_id, operation, 'distribution_action', data, actor='user')
        self.db.commit()
