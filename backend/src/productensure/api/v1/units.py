"""Tenant-isolated QR unit inspection, lookup, and brand revocation routes (api-spec.md §4)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy.orm import Session

from productensure.core.config import Settings, get_settings
from productensure.core.database import get_db
from productensure.core.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from productensure.core.tenancy import TenantContext, require_tenant
from productensure.models.enums import CompanyRole, CompanyType, UnitStatus
from productensure.schemas.catalog import UnitDetailResponse, UnitLookupRequest, UnitResponse
from productensure.schemas.common import PageResponse
from productensure.schemas.tenancy import ReasonRequest
from productensure.services.catalog import (
    get_unit_detail,
    list_units,
    lookup_unit_by_qr,
    revoke_unit,
)
from productensure.services.idempotency import execute_idempotent

router = APIRouter(prefix="/units", tags=["units"])

AnyActiveTenant = Annotated[TenantContext, Depends(require_tenant())]
MfrManager = Annotated[
    TenantContext,
    Depends(
        require_tenant(
            allowed_types=(CompanyType.MANUFACTURER,),
            allowed_roles=(CompanyRole.COMPANY_ADMIN, CompanyRole.MANAGER),
        )
    ),
]


@router.get("", response_model=PageResponse[UnitResponse])
def list_units_route(
    ctx: AnyActiveTenant,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    batch_id: uuid.UUID | None = None,
    status: UnitStatus | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[UnitResponse]:
    """List paginated serialized units visible to active brand or holder (§4.1)."""
    items, next_cursor = list_units(
        db,
        ctx,
        settings=settings,
        batch_id=batch_id,
        status=status,
        limit=limit,
        cursor=cursor,
    )
    return PageResponse(items=items, next_cursor=next_cursor)


@router.post("/lookup", response_model=UnitResponse)
def lookup_unit_route(
    body: UnitLookupRequest,
    ctx: AnyActiveTenant,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> UnitResponse:
    """Validate scanned QR payload and return visible unit (422 invalid, 404 invisible, §4.3)."""
    return lookup_unit_by_qr(db, ctx, settings=settings, qr_code=body.qr_code)


@router.get("/{unit_id}", response_model=UnitDetailResponse)
def get_unit_route(
    unit_id: uuid.UUID,
    ctx: AnyActiveTenant,
    db: Annotated[Session, Depends(get_db)],
) -> UnitDetailResponse:
    """Fetch visible unit summary + chronological tenant-filtered lifecycle history (§4.2)."""
    return get_unit_detail(db, ctx, unit_id=unit_id)


@router.post("/{unit_id}/revoke", response_model=UnitResponse)
async def revoke_unit_route(
    unit_id: uuid.UUID,
    body: ReasonRequest,
    request: Request,
    ctx: MfrManager,
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Revoke an individual serialized unit owned by the active manufacturer [I] (§4.4)."""

    def _action() -> tuple[int, dict[str, object]]:
        unit = revoke_unit(db, ctx, unit_id=unit_id, reason=body.reason)
        return 200, unit.model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=ctx.user_id,
        company_id=ctx.company_id,
        idempotency_key_header=idempotency_key,
        action=_action,
    )
