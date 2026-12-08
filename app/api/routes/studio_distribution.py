"""Queue translations and publication; GET never performs external work."""
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.db.session import get_db
from app.services.story_studio_store import Conflict
from app.services.studio_distribution_store import DistributionStore

router = APIRouter(prefix='/api/story-studio', tags=['story-studio'])


class Request(BaseModel):
    request_id: str = Field(min_length=1, max_length=100)


class Submit(Request):
    draft_version: int = Field(gt=0)
    pipeline_ids: list[str] = Field(min_length=1, max_length=100)
    translation_account_id: str
    action: Literal['translate', 'translate_publish']


def perform(action):
    try:
        return action()
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except Conflict as exc:
        raise HTTPException(409, str(exc))
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get('/runs/{run_id}/distribution')
def view(run_id: str, draft_version: int = Query(gt=0), db: Session = Depends(get_db)):
    return perform(lambda: DistributionStore(db).view(run_id, draft_version))


@router.post('/runs/{run_id}/distribution', status_code=202)
def submit(run_id: str, body: Submit, db: Session = Depends(get_db)):
    return perform(lambda: DistributionStore(db).submit(run_id, body.draft_version, body.pipeline_ids,
        body.translation_account_id, body.action, body.request_id))


@router.post('/translations/{translation_id}/retry', status_code=202)
def retry(translation_id: str, body: Request, db: Session = Depends(get_db)):
    return perform(lambda: DistributionStore(db).retry_translation(translation_id, body.request_id))


@router.post('/deliveries/{delivery_id}/publish', status_code=202)
def publish(delivery_id: str, body: Request, db: Session = Depends(get_db)):
    return perform(lambda: DistributionStore(db).publish_delivery(delivery_id, body.request_id))


class Receipt(Request):
    post_id: int = Field(gt=0)


@router.post('/deliveries/{delivery_id}/reconcile')
def reconcile(delivery_id: str, body: Receipt, db: Session = Depends(get_db)):
    from app.services.studio_delivery_publishing import reconcile as reconcile_receipt
    return perform(lambda: reconcile_receipt(db, delivery_id, body.post_id, body.request_id))


@router.post('/deliveries/{delivery_id}/update', status_code=202)
def update_previous(delivery_id: str, body: Request, db: Session = Depends(get_db)):
    return perform(lambda: DistributionStore(db).update_delivery(delivery_id, body.request_id))


class CancelDistribution(Request):
    draft_version: int = Field(gt=0)


@router.post('/runs/{run_id}/distribution/cancel')
def cancel_distribution(run_id: str, body: CancelDistribution, db: Session = Depends(get_db)):
    from app.services.studio_cancellation import cancel
    return perform(lambda: cancel(db, run_id=run_id, version=body.draft_version, request_id=body.request_id))


@router.post('/translations/{translation_id}/cancel')
def cancel_translation(translation_id: str, body: Request, db: Session = Depends(get_db)):
    from app.services.studio_cancellation import cancel
    return perform(lambda: cancel(db, translation_id=translation_id, request_id=body.request_id))


@router.post('/deliveries/{delivery_id}/cancel')
def cancel_delivery(delivery_id: str, body: Request, db: Session = Depends(get_db)):
    from app.services.studio_cancellation import cancel
    return perform(lambda: cancel(db, delivery_id=delivery_id, request_id=body.request_id))
