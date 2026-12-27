"""Cryptographic QR reservation, async unit minting, PDF generation & cleanup services."""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from productensure.core.config import Settings, get_settings
from productensure.core.database import get_session_factory
from productensure.core.errors import AppError
from productensure.core.pagination import decode_cursor, encode_cursor
from productensure.core.tenancy import TenantContext
from productensure.models.audit import UnitStatusEvent
from productensure.models.catalog import Batch, Product, QrGenerationJob, QrUnit
from productensure.models.enums import (
    ActorType,
    JobStatus,
    UnitAction,
    UnitStatus,
)
from productensure.repositories.catalog_repo import CatalogRepository
from productensure.schemas.catalog import (
    ConfirmPrintedResponse,
    CreateQrJobResponse,
    CustomLabelConfig,
    LabelFormat,
    QrJobResponse,
)
from productensure.schemas.packaging import PackagingConfigInput
from productensure.services.audit import record_audit_log
from productensure.services.cdp_generator import (
    EmbeddingProfile,
    generate_embedded_qr,
    resolve_printer_profile,
    select_cdp_key,
)
from productensure.services.pdf_labels import (
    QrLabelItem,
    render_qr_labels_pdf,
    resolve_label_layout,
)
from productensure.services.qr_crypto import generate_qr_token_and_url
from productensure.services.storage import (
    StorageProvider,
    clamp_presigned_ttl,
    get_storage_provider,
)

logger = logging.getLogger(__name__)

DEFAULT_QR_CHUNK_SIZE = 500


def serialize_qr_job(
    job: QrGenerationJob,
    storage: StorageProvider,
    *,
    now: datetime | None = None,
) -> QrJobResponse:
    """Serialize ORM `QrGenerationJob` into api-spec §5.2 response with live PDF status."""
    ref_now = now or datetime.now(UTC)
    pdf_available = False
    if (
        job.status == JobStatus.COMPLETED
        and job.pdf_deleted_at is None
        and job.output_pdf_key is not None
        and job.pdf_expires_at is not None
        and job.pdf_expires_at > ref_now
    ):
        pdf_available = storage.exists(job.output_pdf_key)

    return QrJobResponse(
        job_id=job.id,
        batch_id=job.batch_id,
        status=job.status,
        label_format=job.label_format,
        embedding_profile=job.embedding_profile,
        printer_profile_id=job.printer_profile_id,
        progress=job.progress,
        requested_units=job.requested_units,
        failure_reason=job.failure_reason,
        created_at=job.created_at,
        completed_at=job.completed_at,
        pdf_available=pdf_available,
        pdf_expires_at=job.pdf_expires_at,
    )


def list_qr_jobs(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    storage: StorageProvider,
    batch_id: uuid.UUID,
    limit: int,
    cursor: str | None,
) -> tuple[list[QrJobResponse], str | None]:
    """List QR generation jobs for an owned production batch."""
    if CatalogRepository.get_batch(db, ctx, batch_id=batch_id) is None:
        raise AppError("NOT_FOUND")

    filters = {"batch_id": str(batch_id)}
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = CatalogRepository.list_qr_jobs(
        db, ctx, batch_id=batch_id, limit=limit, cursor=decoded
    )
    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = (
        encode_cursor(
            settings,
            sort_value=items[-1].created_at,
            row_id=items[-1].id,
            filters=filters,
        )
        if has_more and items
        else None
    )
    return [serialize_qr_job(row, storage) for row in items], next_cursor


def get_qr_job(
    db: Session,
    ctx: TenantContext,
    *,
    storage: StorageProvider,
    job_id: uuid.UUID,
) -> QrJobResponse:
    """Fetch status of one owned QR generation job (api-spec §5.2)."""
    job = CatalogRepository.get_qr_job(db, ctx, job_id=job_id)
    if job is None:
        raise AppError("NOT_FOUND")
    return serialize_qr_job(job, storage)


def reserve_qr_job(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings | None = None,
    batch_id: uuid.UUID,
    requested_units: int,
    label_format: LabelFormat,
    label_config: CustomLabelConfig | None,
    show_product_name: bool,
    packaging_config: PackagingConfigInput | None = None,
    embedding_profile: EmbeddingProfile = "A0",
    printer_profile_id: str | None = None,
) -> CreateQrJobResponse:
    """Validate layout, reserve batch capacity under lock, and queue QR job (api-spec §5.1)."""
    raw_cfg: dict[str, Any] | None = label_config.model_dump() if label_config is not None else None
    resolve_label_layout(
        label_format=label_format,
        label_config=raw_cfg,
        show_product_name=show_product_name,
    )

    resolved_printer_profile: str | None = None
    cdp_key_version: int | None = None
    if embedding_profile in ("A1", "A2"):
        resolved_printer_profile = printer_profile_id or "LASER_600DPI_20MM"
        resolve_printer_profile(resolved_printer_profile)
        cfg = settings or get_settings()
        try:
            active_cdp = select_cdp_key(cfg)
            cdp_key_version = active_cdp.cv
        except RuntimeError as exc:
            raise AppError(
                "VALIDATION_FAILED",
                detail=(
                    f"{exc}. Configure CDP_KEYS_JSON with an ACTIVE key "
                    "to generate A1/A2 embedded QR codes."
                ),
            ) from exc

    batch = CatalogRepository.get_batch(db, ctx, batch_id=batch_id, for_update=True)
    if batch is None:
        raise AppError("NOT_FOUND")
    if batch.revoked_at is not None:
        raise AppError(
            "ALREADY_REVOKED",
            detail="Cannot generate QR codes for a revoked batch.",
        )

    available = max(0, batch.total_units - batch.generated_units)
    if requested_units > available:
        raise AppError("UNITS_EXCEED_BATCH", extra={"available": available})

    persisted_cfg: dict[str, Any] | None
    if label_format == "CUSTOM" and raw_cfg is not None:
        persisted_cfg = {**raw_cfg, "show_product_name": show_product_name}
    elif show_product_name:
        persisted_cfg = {"show_product_name": True}
    else:
        persisted_cfg = None

    batch.generated_units += requested_units
    now = datetime.now(UTC)
    job = QrGenerationJob(
        id=uuid.uuid4(),
        company_id=ctx.company_id,
        batch_id=batch.id,
        requested_units=requested_units,
        label_format=label_format,
        embedding_profile=embedding_profile,
        printer_profile_id=resolved_printer_profile,
        cdp_key_version=cdp_key_version,
        label_config=persisted_cfg,
        packaging_config=packaging_config.model_dump() if packaging_config is not None else None,
        status=JobStatus.PENDING,
        progress=0,
        retry_count=0,
        created_by=ctx.user_id,
        created_at=now,
    )
    db.add(job)
    db.flush()

    record_audit_log(
        db,
        actor_user_id=ctx.user_id,
        actor_type=ActorType.USER,
        company_id=ctx.company_id,
        action="QR_JOB_CREATED",
        entity_type="qr_generation_job",
        entity_id=job.id,
        new_value={
            "batch_id": str(batch.id),
            "requested_units": requested_units,
            "label_format": label_format,
            "embedding_profile": embedding_profile,
            "printer_profile_id": resolved_printer_profile,
        },
    )

    return CreateQrJobResponse(
        job_id=job.id,
        status=job.status,
        requested_units=job.requested_units,
        label_format=job.label_format,
        embedding_profile=job.embedding_profile,
        printer_profile_id=job.printer_profile_id,
    )


def prepare_qr_pdf_download(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    storage: StorageProvider,
    job_id: uuid.UUID,
) -> str:
    """Validate completed non-expired PDF, audit access, and issue <=5m signed URL (§5.3)."""
    job = CatalogRepository.get_qr_job(db, ctx, job_id=job_id)
    if job is None:
        raise AppError("NOT_FOUND")
    if job.status != JobStatus.COMPLETED:
        raise AppError("JOB_NOT_COMPLETED")

    now = datetime.now(UTC)
    if (
        job.pdf_deleted_at is not None
        or job.output_pdf_key is None
        or job.pdf_expires_at is None
        or job.pdf_expires_at <= now
        or not storage.exists(job.output_pdf_key)
    ):
        raise AppError("PDF_EXPIRED")

    ttl = clamp_presigned_ttl(settings.pdf_presigned_ttl_seconds)
    signed_url = storage.create_presigned_download_url(job.output_pdf_key, ttl_seconds=ttl)

    record_audit_log(
        db,
        actor_user_id=ctx.user_id,
        actor_type=ActorType.USER,
        company_id=ctx.company_id,
        action="QR_PDF_DOWNLOAD",
        entity_type="qr_generation_job",
        entity_id=job.id,
        new_value={"batch_id": str(job.batch_id), "ttl_seconds": ttl},
    )
    db.commit()
    return signed_url


def confirm_qr_job_printed(
    db: Session,
    ctx: TenantContext,
    *,
    storage: StorageProvider,
    job_id: uuid.UUID,
) -> ConfirmPrintedResponse:
    """Immediately purge generated PDF from object storage upon print confirmation (§5.4)."""
    job = CatalogRepository.get_qr_job(db, ctx, job_id=job_id, for_update=True)
    if job is None:
        raise AppError("NOT_FOUND")
    if job.status != JobStatus.COMPLETED:
        raise AppError("JOB_NOT_COMPLETED")

    if job.output_pdf_key is not None:
        storage.delete_pdf(job.output_pdf_key)
    if job.pdf_deleted_at is None:
        job.pdf_deleted_at = datetime.now(UTC)

    record_audit_log(
        db,
        actor_user_id=ctx.user_id,
        actor_type=ActorType.USER,
        company_id=ctx.company_id,
        action="QR_PDF_CONFIRMED_PRINTED",
        entity_type="qr_generation_job",
        entity_id=job.id,
        new_value={"batch_id": str(job.batch_id)},
    )
    return ConfirmPrintedResponse(pdf_available=False)


def _auto_pack_minted_units(
    db: Session,
    *,
    settings: Settings,
    company_id: uuid.UUID,
    product_id: uuid.UUID,
    batch_id: uuid.UUID,
    unit_ids: list[uuid.UUID],
    units_per_inner_box: int,
    inner_boxes_per_master_carton: int | None,
) -> None:
    """Group newly minted batch units into INNER_BOX (and optional MASTER_CARTON) packages."""
    from productensure.services.packaging import auto_pack_units_into_boxes_and_cartons

    auto_pack_units_into_boxes_and_cartons(
        db,
        settings=settings,
        brand_company_id=company_id,
        holder_company_id=company_id,
        product_id=product_id,
        batch_id=batch_id,
        unit_ids=unit_ids,
        units_per_inner_box=units_per_inner_box,
        inner_boxes_per_master_carton=inner_boxes_per_master_carton,
    )


def _persist_qr_chunk(
    db: Session,
    *,
    settings: Settings,
    job_id: uuid.UUID,
    company_id: uuid.UUID,
    batch_id: uuid.UUID,
    created_by: uuid.UUID,
    count: int,
    new_progress: int,
    out_unit_ids: list[uuid.UUID] | None = None,
    embedding_profile: EmbeddingProfile = "A0",
    printer_profile_id: str | None = None,
    cdp_secret: str | None = None,
    cdp_key_version: int | None = None,
) -> list[QrLabelItem]:
    """Mint one atomic batch of cryptographic QR units and initial GENERATE events."""
    now = datetime.now(UTC)
    chunk_items: list[QrLabelItem] = []
    unit_rows: list[QrUnit] = []
    event_rows: list[UnitStatusEvent] = []
    resolved_profile = printer_profile_id or "LASER_600DPI_20MM"

    for _ in range(count):
        _token, token_hash, key_version, verify_url = generate_qr_token_and_url(settings)
        unit_id = uuid.uuid4()
        template_hash: str | None = None
        if embedding_profile in ("A1", "A2"):
            artifact = generate_embedded_qr(
                verify_url=verify_url,
                unit_id=unit_id,
                profile=embedding_profile,
                printer_profile_id=resolved_profile,
                cdp_secret=cdp_secret,
                key_version=cdp_key_version,
            )
            template_hash = artifact.template_hash
        unit_rows.append(
            QrUnit(
                id=unit_id,
                company_id=company_id,
                batch_id=batch_id,
                public_token_hash=token_hash,
                key_version=key_version,
                template_hash=template_hash,
                status=UnitStatus.MANUFACTURED,
                current_holder_id=company_id,
                current_shipment_id=None,
                created_at=now,
                updated_at=now,
            )
        )
        event_rows.append(
            UnitStatusEvent(
                id=uuid.uuid4(),
                qr_unit_id=unit_id,
                previous_status=None,
                new_status=UnitStatus.MANUFACTURED,
                action=UnitAction.GENERATE,
                actor_type=ActorType.SYSTEM,
                actor_user_id=created_by,
                company_id=company_id,
                created_at=now,
            )
        )
        chunk_items.append(
            QrLabelItem(
                verify_url=verify_url,
                unit_id=str(unit_id),
                embedding_profile=embedding_profile,
                printer_profile_id=resolved_profile,
                cdp_secret=cdp_secret,
                cdp_key_version=cdp_key_version,
            )
        )
        if out_unit_ids is not None:
            out_unit_ids.append(unit_id)

    db.add_all(unit_rows)
    db.flush()
    db.add_all(event_rows)

    job_row = db.execute(
        select(QrGenerationJob).where(QrGenerationJob.id == job_id).with_for_update()
    ).scalar_one()
    job_row.progress = new_progress
    db.flush()
    return chunk_items


def _refund_failed_job(job_id: uuid.UUID, *, reason: str) -> None:
    """Atomically transition failed job to FAILED and refund unminted reserved batch units."""
    session_factory = get_session_factory()
    with session_factory() as db:
        job = db.execute(
            select(QrGenerationJob).where(QrGenerationJob.id == job_id).with_for_update()
        ).scalar_one_or_none()
        if job is None or job.status == JobStatus.COMPLETED:
            return
        batch = db.execute(
            select(Batch)
            .where(Batch.company_id == job.company_id, Batch.id == job.batch_id)
            .with_for_update()
        ).scalar_one()
        refund = max(0, job.requested_units - job.progress)
        batch.generated_units = max(0, batch.generated_units - refund)
        job.status = JobStatus.FAILED
        job.retry_count += 1
        job.failure_reason = reason[:240]
        db.commit()


def run_qr_generation_job(
    job_id: uuid.UUID,
    *,
    chunk_size: int = DEFAULT_QR_CHUNK_SIZE,
) -> None:
    """Async worker task minting serialized QR units and rendering downloadable label PDF."""
    settings = get_settings()
    storage = get_storage_provider()
    session_factory = get_session_factory()
    label_items: list[QrLabelItem] = []

    try:
        with session_factory() as db:
            job = db.execute(
                select(QrGenerationJob).where(QrGenerationJob.id == job_id).with_for_update()
            ).scalar_one_or_none()
            if job is None or job.status not in (JobStatus.PENDING, JobStatus.PROCESSING):
                return

            batch = db.execute(
                select(Batch).where(
                    Batch.company_id == job.company_id,
                    Batch.id == job.batch_id,
                )
            ).scalar_one()
            product = db.execute(
                select(Product).where(
                    Product.company_id == job.company_id,
                    Product.id == batch.product_id,
                )
            ).scalar_one()

            cfg = dict(job.label_config) if job.label_config else None
            show_product_name = bool(cfg.get("show_product_name", False)) if cfg else False
            layout = resolve_label_layout(
                label_format=job.label_format,
                label_config=cfg,
                show_product_name=show_product_name,
            )

            company_id = job.company_id
            batch_id = job.batch_id
            batch_number = batch.batch_number
            sku = product.sku
            product_name = product.name
            requested_units = job.requested_units
            created_by = job.created_by
            packaging_cfg = dict(job.packaging_config) if job.packaging_config else None
            product_id = batch.product_id
            embedding_profile: EmbeddingProfile = (
                job.embedding_profile
                if job.embedding_profile in ("A0", "A1", "A2")
                else "A0"  # type: ignore[assignment]
            )
            printer_profile_id = job.printer_profile_id
            cdp_key_version = job.cdp_key_version
            cdp_secret: str | None = None
            if embedding_profile in ("A1", "A2"):
                cdp_key = select_cdp_key(settings, key_version=cdp_key_version)
                cdp_secret = cdp_key.secret
                cdp_key_version = cdp_key.cv
            job.status = JobStatus.PROCESSING
            job.progress = 0
            db.commit()

        minted = 0
        minted_unit_ids: list[uuid.UUID] = []
        while minted < requested_units:
            batch_count = min(chunk_size, requested_units - minted)
            with session_factory() as db:
                chunk = _persist_qr_chunk(
                    db,
                    settings=settings,
                    job_id=job_id,
                    company_id=company_id,
                    batch_id=batch_id,
                    created_by=created_by,
                    count=batch_count,
                    new_progress=minted + batch_count,
                    out_unit_ids=minted_unit_ids,
                    embedding_profile=embedding_profile,
                    printer_profile_id=printer_profile_id,
                    cdp_secret=cdp_secret,
                    cdp_key_version=cdp_key_version,
                )
                db.commit()
                label_items.extend(chunk)
            minted += batch_count

        if packaging_cfg and packaging_cfg.get("units_per_inner_box"):
            with session_factory() as db:
                _auto_pack_minted_units(
                    db,
                    settings=settings,
                    company_id=company_id,
                    product_id=product_id,
                    batch_id=batch_id,
                    unit_ids=minted_unit_ids,
                    units_per_inner_box=int(packaging_cfg["units_per_inner_box"]),
                    inner_boxes_per_master_carton=(
                        int(packaging_cfg["inner_boxes_per_master_carton"])
                        if packaging_cfg.get("inner_boxes_per_master_carton")
                        else None
                    ),
                )
                db.commit()

        pdf_bytes = render_qr_labels_pdf(
            items=label_items,
            sku=sku,
            batch_number=batch_number,
            product_name=product_name,
            layout=layout,
        )
        pdf_key = f"qr-pdfs/{company_id}/{batch_id}/{job_id}.pdf"
        storage.put_pdf(pdf_key, pdf_bytes)

        completed_at = datetime.now(UTC)
        with session_factory() as db:
            job = db.execute(
                select(QrGenerationJob).where(QrGenerationJob.id == job_id).with_for_update()
            ).scalar_one()
            job.status = JobStatus.COMPLETED
            job.progress = requested_units
            job.output_pdf_key = pdf_key
            job.completed_at = completed_at
            job.pdf_expires_at = completed_at + timedelta(days=settings.pdf_retention_days)
            job.failure_reason = None
            db.commit()
    except Exception as exc:
        logger.exception("QR generation job %s failed", job_id)
        safe_reason = f"{type(exc).__name__}: failed during QR PDF generation"
        _refund_failed_job(job_id, reason=safe_reason)
    finally:
        label_items.clear()


def purge_expired_qr_pdfs(
    db: Session,
    *,
    storage: StorageProvider,
    now: datetime | None = None,
    company_id: uuid.UUID | None = None,
) -> int:
    """Delete PDF files past configured retention deadline and mark `pdf_deleted_at`."""
    ref_now = now or datetime.now(UTC)
    stmt = select(QrGenerationJob).where(
        QrGenerationJob.status == JobStatus.COMPLETED,
        QrGenerationJob.pdf_deleted_at.is_(None),
        QrGenerationJob.output_pdf_key.is_not(None),
        QrGenerationJob.pdf_expires_at.is_not(None),
        QrGenerationJob.pdf_expires_at <= ref_now,
    )
    if company_id is not None:
        stmt = stmt.where(QrGenerationJob.company_id == company_id)

    expired_jobs = list(db.scalars(stmt.with_for_update(skip_locked=True)).all())

    purged = 0
    for job in expired_jobs:
        if job.output_pdf_key is not None:
            storage.delete_pdf(job.output_pdf_key)
        job.pdf_deleted_at = ref_now
        purged += 1
    if purged:
        db.flush()
    return purged
