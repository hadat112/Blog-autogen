"""Publish each destination once; save/reconcile receipts independently of translations."""
from datetime import datetime
from uuid import NAMESPACE_URL, uuid4, uuid5
from sqlalchemy import case, select, update
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
from app.db.models import Account, ContentDraft, StudioDelivery, StudioTranslation
from app.integrations.wordpress.destination import AmbiguousWordPressResult
from app.services.story_studio_publishing import StudioWordPressGateway, site_url
from app.services.story_studio_store import Conflict, StudioStore
from app.services.wordpress_publishing_service import WordPressPublishingService, plain_text_to_html
from app.services.error_sanitizer import sanitize_error
from app.services import studio_job_progress as progress


def finish(db, row, draft):
    row.status = 'published' if draft.wp_status == 'publish' else 'wordpress_created'
    row.error = None
    operation = 'delivered:' + row.id
    from app.db.models import StudioAudit
    if not db.scalar(select(StudioAudit.id).where(StudioAudit.operation_id == operation)):
        StudioStore(db)._audit(row.run_id, operation, 'delivery_completed',
            {'delivery_id': row.id, 'translation_id': row.translation_id,
             'source_revision_id': row.source_revision_id, 'destination': row.destination,
             'wp_post_id': draft.wp_post_id, 'wp_url': draft.wp_url})
    db.commit()
    if not (row.progress or {}).get('finished_at'):
        progress.finish_job(db, row, 'done', progress.words(draft.content))


def pinned_gateway(db, row):
    account = db.get(Account, row.destination['wp_account_id'])
    if not account or account.type != 'wp':
        raise ValueError('WordPress account is unavailable')
    if site_url(account.config or {}) != row.destination.get('site_url'):
        raise Conflict('The WordPress site URL changed after this destination was pinned')
    return StudioWordPressGateway({**account.config, 'url': row.destination['site_url']})


def update_post(db, row, draft, guard):
    guard()
    previous = db.get(StudioDelivery, row.previous_delivery_id)
    old = db.get(ContentDraft, previous.draft_id) if previous and previous.draft_id else None
    if not old or not old.wp_post_id or previous.status not in {'published', 'wordpress_created'}:
        raise Conflict('A confirmed earlier publication receipt is required for an update')
    gateway = pinned_gateway(db, row)
    # Read before update: a failed read cannot create an uncertain write outcome.
    response = gateway.session.get(f'{gateway.url}/wp-json/wp/v2/posts/{int(old.wp_post_id)}',
        auth=gateway.auth, params={'context': 'edit'}, timeout=30)
    gateway._raise_for_status(response)
    post = response.json()
    current_content = post.get('content', {}).get('raw', '').replace('\r\n', '\n').strip()
    current_title = post.get('title', {}).get('raw', '').strip()
    if current_content == plain_text_to_html(draft.content).strip() and current_title == draft.title.strip():
        # A previous update may have reached WordPress before its receipt was saved.
        pass
    else:
        if current_content != plain_text_to_html(old.content).strip() or current_title != old.title.strip():
            raise Conflict('The existing WordPress post changed outside Studio. Check it before replacing its content.')
        payload = {'title': draft.title, 'content': plain_text_to_html(draft.content), 'status': 'publish'}
        if draft.category_id:
            payload['categories'] = [int(draft.category_id)]
        guard()
        draft.state = 'publishing'
        db.commit()
        guard()
        import requests
        try:
            response = gateway.session.post(f'{gateway.url}/wp-json/wp/v2/posts/{int(old.wp_post_id)}',
                auth=gateway.auth, json=payload, timeout=30)
            if response.status_code >= 500:
                raise AmbiguousWordPressResult('WordPress update result is uncertain; verify the existing post')
            gateway._raise_for_status(response)
            post = response.json()
            if str(post.get('id')) != str(old.wp_post_id) or not post.get('link') or not post.get('status'):
                raise AmbiguousWordPressResult('WordPress did not return a usable update receipt')
        except requests.HTTPError:
            draft.state = 'publish_failed'
            db.commit()
            raise
        except (requests.RequestException, ValueError, KeyError, TypeError) as error:
            raise AmbiguousWordPressResult('WordPress update result is uncertain; verify the existing post') from error
    draft.wp_post_id, draft.wp_url, draft.wp_status = str(post['id']), post['link'], post['status']
    draft.state, draft.wordpress_created_at = 'wordpress_created', datetime.utcnow()
    db.commit()


def publish(db, row):
    progress.ensure_active(db, row, 'publishing')
    progress.start_step(db, row, 'prepare', 'Prepare publication copy')
    translation = db.get(StudioTranslation, row.translation_id)
    if not translation or translation.status != 'ready':
        raise Conflict('The translation is not ready')
    gateway = pinned_gateway(db, row)
    content = translation.content
    draft_id = str(uuid5(NAMESPACE_URL, 'studio-delivery:' + row.id))
    draft = db.get(ContentDraft, draft_id)
    if draft and draft.wp_post_id:
        progress.finish_step(db, row, 'prepare', progress.words(draft.content), cached=True)
        progress.plan_steps(db, row, [('prepare', 'Use confirmed publication receipt')])
        finish(db, row, draft)
        return
    if draft and draft.state in {'publishing', 'publish_unknown'}:
        row.status, row.error = 'unknown', 'Check WordPress before creating another post'
        db.commit()
        return
    destination = row.destination
    category = str(destination['category_id']) if destination.get('category_id') else None
    if draft is None:
        draft = ContentDraft(id=draft_id, kind='studio', pipeline_id=row.pipeline_id,
            wp_account_id=destination['wp_account_id'], category_id=category,
            language=translation.language, title=content['title'], content=content['story'],
            caption=content['caption'], content_format='plain', wp_status='publish', state='ready_for_review')
        db.add(draft)
        db.flush()
    else:
        expected = {'kind': 'studio', 'title': content['title'], 'content': content['story'],
                    'caption': content['caption'], 'content_format': 'plain', 'wp_status': 'publish',
                    'wp_account_id': destination['wp_account_id'], 'category_id': category}
        if any(getattr(draft, field) != value for field, value in expected.items()):
            raise Conflict('The publication copy differs from the pinned translation')
    row.draft_id = draft.id
    progress.ensure_active(db, row, 'publishing')
    StudioStore(db)._audit(row.run_id, 'delivery-attempt:' + str(uuid4()), 'delivery_started',
                          {'delivery_id': row.id, 'draft_id': draft.id})
    db.commit()
    progress.finish_step(db, row, 'prepare', progress.words(draft.content))
    progress.start_step(db, row, 'wordpress', 'Update WordPress post' if row.publish_mode == 'update' else 'Publish to WordPress', progress.words(draft.content))
    def guard():
        try:
            progress.ensure_active(db, row, 'publishing')
        except InterruptedError:
            # This guard is called only before a write, never after a sent write.
            if draft.state == 'publishing' and not draft.wp_post_id:
                draft.state = 'ready_for_review'
                db.commit()
            raise
    guard()
    if row.publish_mode == 'update':
        update_post(db, row, draft, guard)
    else:
        WordPressPublishingService(db, gateway_factory=lambda config: gateway).publish(draft.id, confirmed=True, guard=guard)
    db.refresh(draft)
    progress.finish_step(db, row, 'wordpress', progress.words(draft.content))
    progress.start_step(db, row, 'receipt', 'Save publication receipt')
    finish(db, row, draft)


def delivery_tick(db):
    # Reconcile readiness locally even for Translate only requests.
    db.execute(update(StudioDelivery).where(StudioDelivery.status == 'waiting_translation',
        StudioDelivery.translation_id.in_(select(StudioTranslation.id).where(StudioTranslation.status == 'ready'))
    ).values(status=case((StudioDelivery.publish_mode == 'update',
        case((StudioDelivery.auto_publish.is_(True), 'ready'), else_='update_required')),
        else_='ready'), updated_at=datetime.utcnow()))
    db.commit()
    row = db.scalar(select(StudioDelivery).where(StudioDelivery.status == 'ready',
        StudioDelivery.auto_publish.is_(True)).order_by(StudioDelivery.created_at))
    if row is None:
        return False
    claimed = db.execute(update(StudioDelivery).where(StudioDelivery.id == row.id,
        StudioDelivery.status == 'ready', StudioDelivery.auto_publish.is_(True)
    ).values(status='publishing', error=None, updated_at=datetime.utcnow())).rowcount
    db.commit()
    if not claimed:
        return True
    with trace.get_tracer(__name__).start_as_current_span('studio.delivery', record_exception=False, set_status_on_exception=False) as span:
        span.set_attribute('studio.run_id', row.run_id)
        span.set_attribute('studio.delivery_id', row.id)
        try:
            translation = db.get(StudioTranslation, row.translation_id)
            progress.start_job(db, row, progress.words((translation.content or {}).get('story')))
            progress.plan_steps(db, row, [('prepare', 'Prepare publication copy'),
                ('wordpress', 'Send to WordPress'), ('receipt', 'Save publication receipt')])
            publish(db, row)
            db.refresh(row)
            if row.status == 'unknown':
                progress.finish_job(db, row, 'failed')
        except Exception as error:
            db.rollback()
            db.refresh(row)
            draft = db.get(ContentDraft, row.draft_id) if row.draft_id else None
            if draft and draft.wp_post_id:
                finish(db, row, draft)
                return True
            uncertain = isinstance(error, AmbiguousWordPressResult) or bool(draft and draft.state in {'publishing', 'publish_unknown'})
            cancelled = isinstance(error, InterruptedError) or row.status in {'cancelling', 'cancelled'}
            status = 'unknown' if uncertain else 'cancelled' if cancelled else 'failed'
            message = 'Result uncertain. Check WordPress and reconcile its post ID before retrying.' if uncertain else None if cancelled else sanitize_error(str(error))[:450]
            db.execute(update(StudioDelivery).where(StudioDelivery.id == row.id,
                StudioDelivery.status.in_(['publishing', 'cancelling'])).values(
                status=status if uncertain else case((StudioDelivery.status == 'cancelling', 'cancelled'), else_=status),
                error=message if uncertain else case((StudioDelivery.status == 'cancelling', None), else_=message)))
            db.refresh(row)
            if draft and uncertain:
                draft.state = 'publish_unknown'
            StudioStore(db)._audit(row.run_id, 'delivery-failure:' + str(uuid4()), 'delivery_failed',
                {'delivery_id': row.id, 'status': row.status, 'error': row.error})
            if row.status != 'cancelled':
                span.set_status(Status(StatusCode.ERROR, row.status))
            db.commit()
            progress.finish_job(db, row, 'cancelled' if row.status == 'cancelled' else 'failed')
    return True


def recover_distribution(db):
    interrupted = db.scalars(select(StudioTranslation).where(StudioTranslation.status.in_(['translating', 'cancelling']))).all()
    db.execute(update(StudioTranslation).where(StudioTranslation.status == 'cancelling').values(status='cancelled', error=None))
    db.execute(update(StudioTranslation).where(StudioTranslation.status == 'translating').values(
        status='failed', error='Worker stopped during translation. Retry this language to resume saved chunks.'))
    for row in db.scalars(select(StudioDelivery).where(StudioDelivery.status.in_(['publishing', 'cancelling']))).all():
        draft = db.get(ContentDraft, row.draft_id) if row.draft_id else None
        if draft and draft.wp_post_id:
            finish(db, row, draft)
        else:
            uncertain = bool(draft and draft.state in {'publishing', 'publish_unknown'})
            row.status = 'unknown' if uncertain else 'cancelled' if row.status == 'cancelling' else 'failed'
            row.error = None if row.status == 'cancelled' else 'Publishing was interrupted. Check WordPress before retrying.'
            if draft and uncertain:
                draft.state = 'publish_unknown'
            db.commit()
            if (row.progress or {}).get('started_at') and not (row.progress or {}).get('finished_at'):
                progress.finish_job(db, row, 'cancelled' if row.status == 'cancelled' else 'failed')
    db.commit()
    for row in interrupted:
        db.refresh(row)
        if (row.progress or {}).get('started_at') and not (row.progress or {}).get('finished_at'):
            progress.finish_job(db, row, 'cancelled' if row.status == 'cancelled' else 'failed')
    # A crash can also occur just after saving ready content but before closing its timer.
    for row in db.scalars(select(StudioTranslation).where(StudioTranslation.status == 'ready')).all():
        if (row.progress or {}).get('started_at') and not (row.progress or {}).get('finished_at'):
            progress.finish_job(db, row, 'done', progress.words((row.content or {}).get('story')))


def reconcile(db, delivery_id, post_id, request_id):
    row = db.get(StudioDelivery, delivery_id)
    if not row:
        raise LookupError('Destination not found')
    draft = db.get(ContentDraft, row.draft_id) if row.draft_id else None
    if not draft or row.status != 'unknown':
        raise Conflict('Only uncertain publications can be reconciled')
    gateway = pinned_gateway(db, row)
    response = gateway.session.get(f'{gateway.url}/wp-json/wp/v2/posts/{int(post_id)}',
        auth=gateway.auth, params={'context': 'edit'}, timeout=30)
    gateway._raise_for_status(response)
    post = response.json()
    title = post.get('title', {}).get('raw', '').strip()
    body = post.get('content', {}).get('raw', '').replace('\r\n', '\n').strip()
    matches_new = title == draft.title.strip() and body == plain_text_to_html(draft.content).strip()
    if row.publish_mode == 'update':
        previous = db.get(StudioDelivery, row.previous_delivery_id)
        old = db.get(ContentDraft, previous.draft_id) if previous and previous.draft_id else None
        if not old or str(post_id) != str(old.wp_post_id):
            raise Conflict('Verify the exact existing post ID pinned to this update')
        if not matches_new and title == old.title.strip() and body == plain_text_to_html(old.content).strip():
            # Retrying the same post ID is safe even if a delayed update later completes.
            changed = db.execute(update(StudioDelivery).where(StudioDelivery.id == row.id,
                StudioDelivery.status == 'unknown').values(status='failed',
                error='The existing post still matches the previous version. Retry this same-post update.')).rowcount
            if changed != 1:
                db.rollback()
                raise Conflict('Destination status changed. Reload before reconciling.')
            draft.state = 'publish_failed'
            StudioStore(db)._audit(row.run_id, 'delivery-reconcile:' + request_id, 'delivery_update_not_applied',
                                  {'delivery_id': row.id, 'wp_post_id': str(post_id)}, actor='user')
            db.commit()
            return {'id': row.id, 'status': row.status}
    if not matches_new:
        raise Conflict('That WordPress post does not match this saved publication copy')
    claimed = db.execute(update(StudioDelivery).where(StudioDelivery.id == row.id,
        StudioDelivery.status == 'unknown').values(status='publishing')).rowcount
    if claimed != 1:
        db.rollback()
        raise Conflict('Destination status changed. Reload before reconciling.')
    draft.wp_post_id, draft.wp_url = str(post['id']), post['link']
    draft.wp_status, draft.state = post['status'], 'wordpress_created'
    StudioStore(db)._audit(row.run_id, 'delivery-reconcile:' + request_id, 'delivery_reconciled',
                          {'delivery_id': row.id, 'wp_post_id': draft.wp_post_id}, actor='user')
    finish(db, row, draft)
    return {'id': row.id, 'status': row.status}
