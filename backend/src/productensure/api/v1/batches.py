"""Manufacturer production batch routes (api-spec.md §3.6–3.9)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy.orm import Session

from productensure.core.config import Settings, get_settings
from productensure.core.database import get_db
from productensure.core.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from productensure.core.tenancy import TenantContext, require_tenant
from productensure.models.enums import CompanyRole, CompanyType
from productensure.schemas.catalog import BatchResponse, CreateBatchRequest
from productensure.schemas.common import PageResponse
from productensure.schemas.tenancy import ReasonRequest
from productensure.services.catalog import create_batch, get_batch, list_batches, revoke_batch
from productensure.services.idempotency import execute_idempotent

router = APIRouter(prefix="/batches", tags=["batches"])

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
MfrAdmin = Annotated[
    TenantContext,
    Depends(
        require_tenant(
            allowed_types=(CompanyType.MANUFACTURER,),
            allowed_roles=(CompanyRole.COMPANY_ADMIN,),
        )
    ),
]


@router.get("", response_model=PageResponse[BatchResponse])
def list_batches_route(
    ctx: MfrAny,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    product_id: uuid.UUID | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[BatchResponse]:
    """List paginated production batches for the active manufacturer (§3.6)."""
    items, next_cursor = list_batches(
        db,
        ctx,
        settings=settings,
        product_id=product_id,
        limit=limit,
        cursor=cursor,
    )
    return PageResponse(items=items, next_cursor=next_cursor)


@router.post("", response_model=BatchResponse, status_code=201)
async def create_batch_route(
    body: CreateBatchRequest,
    request: Request,
    ctx: MfrManager,
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Create a production batch under an owned product [I] (§3.7)."""

    def _action() -> tuple[int, dict[str, object]]:
        batch = create_batch(
            db,
            ctx,
            product_id=body.product_id,
            batch_number=body.batch_number,
            mfg_date=body.mfg_date,
            exp_date=body.exp_date,
            total_units=body.total_units,
        )
        return 201, batch.model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=ctx.user_id,
        company_id=ctx.company_id,
        idempotency_key_header=idempotency_key,
        action=_action,
        location_builder=lambda b: f"/api/v1/batches/{b['id']}",
    )


@router.get("/{batch_id}", response_model=BatchResponse)
def get_batch_route(
    batch_id: uuid.UUID,
    ctx: MfrAny,
    db: Annotated[Session, Depends(get_db)],
) -> BatchResponse:
    """Fetch one production batch owned by the active manufacturer (§3.8)."""
    return get_batch(db, ctx, batch_id=batch_id)


@router.post("/{batch_id}/revoke", response_model=BatchResponse)
async def revoke_batch_route(
    batch_id: uuid.UUID,
    body: ReasonRequest,
    request: Request,
    ctx: MfrAdmin,
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Revoke entire batch on one row (`COMPANY_ADMIN` only, 0 unit event rows) [I] (§3.9)."""

    def _action() -> tuple[int, dict[str, object]]:
        batch = revoke_batch(db, ctx, batch_id=batch_id, reason=body.reason)
        return 200, batch.model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=ctx.user_id,
        company_id=ctx.company_id,
        idempotency_key_header=idempotency_key,
        action=_action,
    )
