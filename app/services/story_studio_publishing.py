"""Publish an immutable Studio revision through its pinned WordPress destination."""
from datetime import datetime
from uuid import NAMESPACE_URL, uuid4, uuid5

import requests
from urllib.parse import urlsplit
from sqlalchemy import select, update

from app.db.models import Account, ContentDraft, Pipeline, StudioAudit, StudioRevision, StudioRun
from app.integrations.wordpress.destination import AmbiguousWordPressResult, WordPressDestinationGateway
from app.services.error_sanitizer import sanitize_error
from app.services.story_studio_store import Conflict, StudioStore
from app.services.wordpress_publishing_service import WordPressPublishingService


def site_url(config):
    value = (config.get('url') or '').strip().rstrip('/')
    parsed = urlsplit(value)
    if parsed.scheme not in {'http', 'https'} or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError('WordPress account needs a valid HTTP(S) site URL without credentials or query parameters')
    return parsed._replace(scheme=parsed.scheme.lower(), netloc=parsed.netloc.lower()).geturl()


def pipeline_snapshot(db, pipeline_id, language=None):
    pipeline = db.get(Pipeline, pipeline_id)
    if not pipeline or not pipeline.is_active or not (pipeline.language or '').strip():
        raise ValueError('Choose an active pipeline with a story language')
    if language and pipeline.language.strip().casefold() != language.strip().casefold():
        raise ValueError('Choose a pipeline matching this story language; a new pipeline does not translate an existing story')
    account = db.get(Account, (pipeline.step_accounts or {}).get('wp'))
    if not account or account.type != 'wp':
        raise ValueError('This pipeline needs an available WordPress account')
    return {'id': pipeline.id, 'name': pipeline.name, 'language': pipeline.language,
            'wp_account_id': account.id, 'site_url': site_url(account.config or {}), 'category_id': (pipeline.settings or {}).get('wp_category_id')}


class StudioWordPressGateway(WordPressDestinationGateway):
    def create_post(self, *args, **kwargs):
        try:
            return super().create_post(*args, **kwargs)
        except requests.HTTPError as error:
            if error.response is not None and error.response.status_code >= 500:
                raise AmbiguousWordPressResult('WordPress returned a server error; check whether the post was created before retrying') from error
            raise
        except requests.RequestException as error:
            raise AmbiguousWordPressResult('The WordPress request did not finish reliably; check the site before retrying') from error
        except (ValueError, KeyError, TypeError) as error:
            raise AmbiguousWordPressResult('WordPress did not return a usable receipt; check the site before retrying') from error


class StudioPublishError(RuntimeError):
    pass


class StudioPublishingService:
    def __init__(self, db):
        self.db = db
        self.store = StudioStore(db)

    def _receipt(self, run, draft, destination):
        receipt = {'draft_id': draft.id, 'draft_version': run.draft_version,
                   'pipeline_id': destination['id'], 'pipeline_name': destination['name'],
                   'wp_post_id': draft.wp_post_id, 'wp_url': draft.wp_url, 'wp_status': draft.wp_status,
                   'state': draft.state}
        run.artifacts = {**(run.artifacts or {}), '_publication': receipt}
        return receipt

    def _complete(self, run, draft, destination):
        final_status = 'published' if draft.wp_status == 'publish' else 'wordpress_created'
        changed = self.db.execute(update(StudioRun).where(
            StudioRun.id == run.id, StudioRun.draft_version == run.draft_version,
            StudioRun.status.in_(['awaiting_review', 'approved', 'publishing', 'published',
                                 'wordpress_created', 'publish_unknown', 'publish_failed'])
        ).values(status=final_status, step=final_status, error=None, updated_at=datetime.utcnow())).rowcount
        if changed != 1:
            self.db.rollback()
            raise Conflict('The story changed while saving the publication receipt. Reload before continuing.')
        self._receipt(run, draft, destination)
        for operation, event, data in [
            (f'published:{run.id}:{run.draft_version}', 'published', dict(run.artifacts['_publication'])),
            (f'publish-review:{run.id}:{run.draft_version}', 'reviewed',
             {'draft_version': run.draft_version, 'decision': 'approve', 'note': ''}),
        ]:
            if not self.db.scalar(select(StudioAudit.id).where(StudioAudit.operation_id == operation)):
                self.store._audit(run.id, operation, event, data, actor='user')
        self.db.commit()
        return run

    def publish(self, run_id, draft_version, request_id, pipeline_id=None):
        run = self.store.get_run(run_id)
        self.db.refresh(run)
        if run.draft_version != draft_version:
            raise Conflict('The story has changed. Reload the latest version before publishing.')
        revision = self.db.scalar(select(StudioRevision).where(
            StudioRevision.run_id == run_id, StudioRevision.version == draft_version))
        if not revision:
            raise Conflict('The story is not ready to publish')
        draft_id = str(uuid5(NAMESPACE_URL, f'story-studio:{run_id}:{draft_version}'))
        draft = self.db.get(ContentDraft, draft_id)
        publication = (run.artifacts or {}).get('_publication') or {}
        destination = (run.payload or {}).get('pipeline_snapshot')
        if not destination and draft and publication.get('draft_id') == draft_id:
            destination = {'id': publication['pipeline_id'], 'name': publication['pipeline_name'],
                           'language': draft.language, 'wp_account_id': draft.wp_account_id,
                           'category_id': draft.category_id}
        if destination:
            if pipeline_id and pipeline_id != destination['id']:
                raise Conflict('This story already has a pinned publishing pipeline')
        else:
            if not pipeline_id:
                raise ValueError('Choose a publishing pipeline for this story')
            destination = pipeline_snapshot(self.db, pipeline_id, run.payload['language'])
        request_operation = f'publish-request:{request_id}'
        request_data = {'draft_version': draft_version, 'pipeline_id': destination['id']}
        previous = self.db.scalar(select(StudioAudit).where(StudioAudit.operation_id == request_operation))
        if previous and (previous.run_id != run_id or previous.data != request_data):
            raise Conflict('Publish request ID already used for a different story or destination')
        if draft and draft.wp_post_id:
            return self._complete(run, draft, destination)
        if draft and draft.state in {'publishing', 'publish_unknown'}:
            raise Conflict('Publication is in progress or its result is uncertain. Check WordPress before sending again.')
        if draft:
            expected = {'kind': 'studio', 'title': revision.content['title'], 'content': revision.content['story'],
                        'caption': revision.content.get('caption'), 'content_format': 'plain', 'wp_status': 'publish',
                        'pipeline_id': destination['id'], 'wp_account_id': destination['wp_account_id'],
                        'language': run.payload['language'],
                        'category_id': str(destination['category_id']) if destination.get('category_id') else None}
            if any(getattr(draft, field) != value for field, value in expected.items()):
                raise Conflict('The publication copy differs from the saved Studio revision. Do not retry this copy.')
        claimed = self.db.execute(update(StudioRun).where(
            StudioRun.id == run_id, StudioRun.draft_version == draft_version,
            StudioRun.status.in_(['awaiting_review', 'approved', 'publish_failed'])
        ).values(status='publishing', step='publishing', error=None, updated_at=datetime.utcnow())).rowcount
        if claimed != 1:
            self.db.rollback()
            raise Conflict('This story is already being processed. Reload its current status.')
        if draft is None:
            content = revision.content
            if not content.get('title', '').strip() or not content.get('story', '').strip():
                self.db.rollback()
                raise ValueError('Title and story are required')
            draft = ContentDraft(id=draft_id, kind='studio', pipeline_id=destination['id'],
                wp_account_id=destination['wp_account_id'], category_id=str(destination['category_id']) if destination.get('category_id') else None,
                language=run.payload['language'], title=content['title'], content=content['story'],
                caption=content.get('caption'), content_format='plain', wp_status='publish', state='ready_for_review')
            self.db.add(draft)
            self.db.flush()
        run.payload = {**run.payload, 'pipeline_id': destination['id'], 'pipeline_snapshot': destination}
        self._receipt(run, draft, destination)
        if not previous:
            self.store._audit(run.id, request_operation, 'publish_requested', request_data, actor='user')
        self.store._audit(run.id, 'publish-attempt:' + str(uuid4()), 'publish_started', {'draft_id': draft.id})
        self.db.commit()
        try:
            WordPressPublishingService(self.db, gateway_factory=StudioWordPressGateway).publish(draft.id, confirmed=True)
        except Exception as error:
            self.db.rollback()
            self.db.refresh(run)
            self.db.refresh(draft)
            uncertain = isinstance(error, AmbiguousWordPressResult) or draft.state in {'publishing', 'publish_unknown'}
            run.status = 'publish_unknown' if uncertain else 'publish_failed'
            run.step = run.status
            run.error = ('Publication result is uncertain. Check WordPress before sending again.' if uncertain
                         else 'Publication failed: ' + sanitize_error(str(error))[:450])
            if uncertain:
                draft.state = 'publish_unknown'
                draft.error = run.error
            self._receipt(run, draft, destination)
            self.store._audit(run.id, 'publish-failure:' + str(uuid4()), 'publication_failed',
                              {'draft_id': draft.id, 'state': run.status, 'error': run.error})
            self.db.commit()
            raise StudioPublishError(run.error) from error
        self.db.refresh(draft)
        return self._complete(run, draft, destination)


def recover_studio_publications(db):
    """Reconcile interrupted publishing without sending any external request."""
    service = StudioPublishingService(db)
    for run in db.scalars(select(StudioRun).where(StudioRun.status == 'publishing')).all():
        publication = (run.artifacts or {}).get('_publication') or {}
        draft = db.get(ContentDraft, publication.get('draft_id')) if publication.get('draft_id') else None
        destination = run.payload.get('pipeline_snapshot')
        if draft and draft.wp_post_id and destination:
            service._complete(run, draft, destination)
            continue
        uncertain = draft is None or draft.state in {'publishing', 'publish_unknown'}
        run.status = 'publish_unknown' if uncertain else 'publish_failed'
        run.step = run.status
        run.error = ('Publishing was interrupted. Check WordPress before sending again.' if uncertain
                     else 'Publishing was interrupted before a confirmed post was created. You can retry Publish.')
        if draft and uncertain:
            draft.state = 'publish_unknown'
            draft.error = run.error
        if draft and destination:
            service._receipt(run, draft, destination)
        service.store._audit(run.id, 'publish-recovery:' + str(uuid4()), 'publication_recovered', {'state': run.status})
        db.commit()
