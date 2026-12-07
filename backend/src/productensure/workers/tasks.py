"""Celery task entrypoints for QR PDF generation and scheduled retention cleanup."""

import logging
import uuid

from productensure.core.database import get_session_factory
from productensure.services.idempotency import purge_expired_idempotency_records
from productensure.services.qr_jobs import (
    DEFAULT_QR_CHUNK_SIZE,
    purge_expired_qr_pdfs,
    run_qr_generation_job,
)
from productensure.services.storage import get_storage_provider
from productensure.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="productensure.generate_qr_job", max_retries=0)
def generate_qr_job_task(job_id: str, chunk_size: int = DEFAULT_QR_CHUNK_SIZE) -> None:
    """Execute serialized QR generation & PDF upload in a Celery worker process."""
    run_qr_generation_job(uuid.UUID(job_id), chunk_size=chunk_size)


@celery_app.task(name="productensure.purge_expired_qr_pdfs")
def purge_expired_qr_pdfs_task() -> int:
    """Periodic Beat task purging QR PDFs past the configured retention deadline."""
    storage = get_storage_provider()
    session_factory = get_session_factory()
    with session_factory() as db:
        purged = purge_expired_qr_pdfs(db, storage=storage)
        db.commit()
    if purged:
        logger.info("Purged %d expired QR PDFs", purged)
    return purged


@celery_app.task(name="productensure.purge_expired_idempotency")
def purge_expired_idempotency_task() -> int:
    """Periodic Beat task purging expired 24-hour idempotency records."""
    session_factory = get_session_factory()
    with session_factory() as db:
        purged = purge_expired_idempotency_records(db)
        db.commit()
    if purged:
        logger.info("Purged %d expired idempotency records", purged)
    return purged
