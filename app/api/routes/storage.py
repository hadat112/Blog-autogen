"""Explicit storage maintenance; no GET or policy save removes user content."""
from fastapi import APIRouter, Depends, HTTPException
from sqlite3 import Error as SQLiteError
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.storage_cleanup_service import CleanupConflict, CleanupPolicy, StorageCleanup

router = APIRouter(prefix='/settings/storage', tags=['storage'])


class CleanupInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    token: str = Field(min_length=1, max_length=100)
    confirm_failed_deletion: bool = False


class AgeCleanupInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    older_than_days: int = Field(ge=0, le=3650)
    include_failed: bool = False


@router.get('')
def info(db: Session = Depends(get_db)):
    return StorageCleanup(db).info()


@router.put('/policy')
def save_policy(policy: CleanupPolicy, db: Session = Depends(get_db)):
    return StorageCleanup(db).save_policy(policy)


@router.post('/preview')
def preview(policy: CleanupPolicy, db: Session = Depends(get_db)):
    return StorageCleanup(db).preview(policy)


@router.post('/cleanup')
def cleanup(body: CleanupInput, db: Session = Depends(get_db)):
    try:
        return StorageCleanup(db).execute(body.token, confirm_failed_deletion=body.confirm_failed_deletion)
    except CleanupConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except OperationalError as exc:
        raise HTTPException(409, 'Database is busy or unavailable. Nothing was cleaned; try previewing again.') from exc
    except (OSError, SQLiteError) as exc:
        raise HTTPException(503, 'Backup could not be completed. Nothing was cleaned. Check free disk space and folder permissions.') from exc


@router.post('/preview-by-age')
def preview_by_age(body: AgeCleanupInput, db: Session = Depends(get_db)):
    return StorageCleanup(db).preview_by_age(body.older_than_days, include_failed=body.include_failed)
