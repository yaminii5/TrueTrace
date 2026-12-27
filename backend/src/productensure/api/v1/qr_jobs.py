"""Manufacturer cryptographic QR generation job routes (api-spec.md §5.1–§5.4)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from productensure.core.config import Settings, get_settings
from productensure.core.database import get_db
from productensure.core.jobs import JobRunner, get_job_runner
from productensure.core.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from productensure.core.tenancy import TenantContext, require_tenant
from productensure.models.enums import CompanyRole, CompanyType
from productensure.schemas.catalog import (
    ConfirmPrintedResponse,
    CreateQrJobRequest,
    CreateQrJobResponse,
    QrJobResponse,
)
from productensure.schemas.common import PageResponse
from productensure.services.idempotency import execute_idempotent
from productensure.services.qr_jobs import (
    confirm_qr_job_printed,
    get_qr_job,
    list_qr_jobs,
    prepare_qr_pdf_download,
    reserve_qr_job,
    run_qr_generation_job,
)
from productensure.services.storage import StorageProvider, get_storage_provider

router = APIRouter(tags=["qr-jobs"])

MfrAny = Annotated[
    TenantContext,
    Depends(require_tenant(allowed_types=(CompanyType.MANUFACTURER,))),
]
MfrManager = Annotated[
    TenantContext,
    Depends(
        require_tenant(
            allowed_types=(CompanyType.MANUFACTURER,),
            allowed_roles=(CompanyRole.COMPANY_ADMIN, CompanyRole.MANAGER),
        )
    ),
]


@router.get("/batches/{batch_id}/qr-jobs", response_model=PageResponse[QrJobResponse])
def list_batch_qr_jobs_route(
    batch_id: uuid.UUID,
    ctx: MfrAny,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[StorageProvider, Depends(get_storage_provider)],
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[QrJobResponse]:
    """List QR generation jobs for a manufacturer batch."""
    items, next_cursor = list_qr_jobs(
        db,
        ctx,
        settings=settings,
        storage=storage,
        batch_id=batch_id,
        limit=limit,
        cursor=cursor,
    )
    return PageResponse(items=items, next_cursor=next_cursor)


@router.post("/batches/{batch_id}/qr-jobs", response_model=CreateQrJobResponse, status_code=202)
async def create_qr_job_route(
    batch_id: uuid.UUID,
    body: CreateQrJobRequest,
    request: Request,
    ctx: MfrManager,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    job_runner: Annotated[JobRunner, Depends(get_job_runner)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Reserve batch QR units atomically and schedule async PDF generation [I] (§5.1)."""
    created_job_id: uuid.UUID | None = None

    def _action() -> tuple[int, dict[str, object]]:
        nonlocal created_job_id
        created = reserve_qr_job(
            db,
            ctx,
            settings=settings,
            batch_id=batch_id,
            requested_units=body.requested_units,
            label_format=body.label_format,
            label_config=body.label_config,
            show_product_name=body.show_product_name,
            packaging_config=body.packaging_config,
            embedding_profile=body.embedding_profile,
            printer_profile_id=body.printer_profile_id,
        )
        created_job_id = created.job_id
        return 202, created.model_dump(mode="json")

    response = await execute_idempotent(
        request,
        db,
        user_id=ctx.user_id,
        company_id=ctx.company_id,
        idempotency_key_header=idempotency_key,
        action=_action,
        location_builder=lambda b: f"/api/v1/qr-jobs/{b['job_id']}",
    )
    if created_job_id is not None:
        job_runner.enqueue(run_qr_generation_job, created_job_id)
    return response


@router.get("/qr-jobs/{job_id}", response_model=QrJobResponse)
def get_qr_job_route(
    job_id: uuid.UUID,
    ctx: MfrAny,
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[StorageProvider, Depends(get_storage_provider)],
) -> QrJobResponse:
    """Fetch progress and PDF retention status for one QR generation job (§5.2)."""
    return get_qr_job(db, ctx, storage=storage, job_id=job_id)


@router.get("/qr-jobs/{job_id}/pdf")
def download_qr_job_pdf_route(
    job_id: uuid.UUID,
    ctx: MfrManager,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[StorageProvider, Depends(get_storage_provider)],
) -> RedirectResponse:
    """Audit PDF download and redirect 302 to short-lived signed storage URL (§5.3)."""
    signed_url = prepare_qr_pdf_download(
        db,
        ctx,
        settings=settings,
        storage=storage,
        job_id=job_id,
    )
    return RedirectResponse(
        url=signed_url,
        status_code=302,
        headers={"Cache-Control": "no-store, private"},
    )


@router.post("/qr-jobs/{job_id}/confirm-printed", response_model=ConfirmPrintedResponse)
async def confirm_printed_route(
    job_id: uuid.UUID,
    request: Request,
    ctx: MfrManager,
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[StorageProvider, Depends(get_storage_provider)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Delete generated PDF immediately after printing confirmation [I] (§5.4)."""

    def _action() -> tuple[int, dict[str, object]]:
        res = confirm_qr_job_printed(db, ctx, storage=storage, job_id=job_id)
        return 200, res.model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=ctx.user_id,
        company_id=ctx.company_id,
        idempotency_key_header=idempotency_key,
        action=_action,
    )
