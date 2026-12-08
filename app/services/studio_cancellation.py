"""Cancel a distribution snapshot, retaining shared results and external receipts."""
from sqlalchemy import case, select, update
from app.db.models import StudioAudit, StudioDelivery, StudioRevision, StudioTranslation
from app.services.story_studio_store import Conflict, StudioStore

DELIVERY_ACTIVE = ('waiting_translation', 'ready', 'update_required', 'publishing')
TRANSLATION_ACTIVE = ('queued', 'translating')


def _cancel_deliveries(db, ids):
    if ids:
        db.execute(update(StudioDelivery).where(StudioDelivery.id.in_(ids),
            StudioDelivery.status.in_(DELIVERY_ACTIVE)).values(auto_publish=False,
            status=case((StudioDelivery.status == 'publishing', 'cancelling'), else_='cancelled'), error=None))


def _cancel_translations(db, ids):
    if ids:
        db.execute(update(StudioTranslation).where(StudioTranslation.id.in_(ids),
            StudioTranslation.status.in_(TRANSLATION_ACTIVE)).values(
            status=case((StudioTranslation.status == 'translating', 'cancelling'), else_='cancelled'), error=None))


def cancel(db, *, request_id, run_id=None, version=None, translation_id=None, delivery_id=None):
    if run_id:
        revision = db.scalar(select(StudioRevision).where(StudioRevision.run_id == run_id, StudioRevision.version == version))
        if not revision:
            raise LookupError('Source version not found')
        data = {'run_id': run_id, 'draft_version': version}
    elif translation_id:
        row = db.get(StudioTranslation, translation_id)
        if not row:
            raise LookupError('Translation not found')
        run_id = row.run_id
        data = {'translation_id': translation_id}
    else:
        row = db.get(StudioDelivery, delivery_id)
        if not row:
            raise LookupError('Destination not found')
        run_id = row.run_id
        data = {'delivery_id': delivery_id}
    operation = 'distribution-cancel:' + request_id
    previous = db.scalar(select(StudioAudit).where(StudioAudit.operation_id == operation))
    if previous:
        if previous.run_id != run_id or previous.data != data:
            raise Conflict('Cancellation request ID already used')
        return {'status': 'cancellation_requested'}
    try:
        # Acquire the SQLite write lock before reading shared consumers/claim states.
        db.execute(update(StudioTranslation).where(StudioTranslation.run_id == run_id).values(
            updated_at=StudioTranslation.updated_at))
        if version is not None:
            translations = db.scalars(select(StudioTranslation.id).where(StudioTranslation.source_revision_id == revision.id)).all()
            deliveries = db.scalars(select(StudioDelivery.id).where(StudioDelivery.source_revision_id == revision.id)).all()
        elif translation_id:
            translations = [translation_id]
            deliveries = db.scalars(select(StudioDelivery.id).where(StudioDelivery.translation_id == translation_id)).all()
        else:
            deliveries = [delivery_id]
            translation = db.scalar(select(StudioDelivery.translation_id).where(StudioDelivery.id == delivery_id))
            translations = [translation]
        _cancel_deliveries(db, deliveries)
        # One cancelled website must not cancel a translation still used by another.
        for translation in translations:
            consumer = db.scalar(select(StudioDelivery.id).where(StudioDelivery.translation_id == translation,
                StudioDelivery.status.in_(DELIVERY_ACTIVE)))
            if not consumer:
                _cancel_translations(db, [translation])
        StudioStore(db)._audit(run_id, operation, 'distribution_cancel_requested', data, actor='user')
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {'status': 'cancellation_requested'}
