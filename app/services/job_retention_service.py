"""Configured automatic count retention, with protected work and verified backups."""
import logging
from sqlalchemy.orm import sessionmaker

MAX_STORED_JOBS = 500
MAX_FULL_SUCCESSFUL_DRAFTS = 100


class JobRetentionService:
    def __init__(self, db):
        self.db = db

    def prune(self, limit=None):
        from app.services.storage_cleanup_service import StorageCleanup
        # A separate session never commits or rolls back the caller's workflow.
        try:
            with sessionmaker(bind=self.db.get_bind())() as session:
                service = StorageCleanup(session)
                if not service.policy().automatic_retention:
                    return 0
                result = service.execute(automatic_policy=True)
                return next((row['records'] for row in result['categories'] if row['category'] == 'old_jobs'), 0) if result else 0
        except Exception:
            # Maintenance must not turn a successfully completed job into a failure.
            logging.getLogger(__name__).exception('Automatic retention skipped; no cleanup was committed')
            return 0
