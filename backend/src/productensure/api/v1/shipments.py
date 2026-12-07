"""Multi-tier shipment dispatch, cancel, accept, rejection & missing-resolution routes (§6)."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy.orm import Session

from productensure.core.config import Settings, get_settings
from productensure.core.database import get_db
from productensure.core.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from productensure.core.tenancy import TenantContext, require_tenant
from productensure.models.enums import CompanyRole, CompanyType, ShipmentStatus
from productensure.schemas.common import PageResponse
from productensure.schemas.custody import (
    AcceptShipmentRequest,
    AcceptShipmentResponse,
    CreateShipmentRequest,
    ResolveMissingResponse,
    ShipmentDetailResponse,
    ShipmentRejectionResponse,
    ShipmentResponse,
)
from productensure.schemas.tenancy import ReasonRequest
from productensure.services.custody import (
    accept_shipment,
    cancel_shipment,
    create_shipment,
    get_shipment_detail,
    list_shipment_rejections,
    list_shipments,
    resolve_missing_lost,
)
from productensure.services.idempotency import execute_idempotent

router = APIRouter(prefix="/shipments", tags=["shipments"])

AnyB2BTenant = Annotated[TenantContext, Depends(require_tenant())]
DispatchActor = Annotated[
    TenantContext,
    Depends(
        require_tenant(
            allowed_roles=(CompanyRole.COMPANY_ADMIN, CompanyRole.MANAGER, CompanyRole.STAFF)
        )
    ),
]
CancelActor = Annotated[
    TenantContext,
    Depends(
        require_tenant(
            allowed_types=(
                CompanyType.MANUFACTURER,
                CompanyType.DISTRIBUTOR,
                CompanyType.SUPPLIER,
                CompanyType.DEALER,
            ),
            allowed_roles=(CompanyRole.COMPANY_ADMIN, CompanyRole.MANAGER),
        )
    ),
]
AcceptActor = Annotated[
    TenantContext,
    Depends(
        require_tenant(
            allowed_types=(
                CompanyType.DISTRIBUTOR,
                CompanyType.SUPPLIER,
                CompanyType.DEALER,
                CompanyType.RETAILER,
            ),
            allowed_roles=(CompanyRole.COMPANY_ADMIN, CompanyRole.MANAGER, CompanyRole.STAFF),
        )
    ),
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


@router.get("", response_model=PageResponse[ShipmentResponse])
def list_shipments_route(
    ctx: AnyB2BTenant,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    status: ShipmentStatus | None = None,
    direction: Literal["incoming", "outgoing"] | None = None,
    brand_id: uuid.UUID | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[ShipmentResponse]:
    """List tenant-scoped shipments (§6.1)."""
    items, next_cursor = list_shipments(
        db,
        ctx,
        settings=settings,
        status=status,
        direction=direction,
        brand_id=brand_id,
        limit=limit,
        cursor=cursor,
    )
    return PageResponse(items=items, next_cursor=next_cursor)


@router.post("", response_model=ShipmentDetailResponse, status_code=201)
async def create_shipment_route(
    body: CreateShipmentRequest,
    request: Request,
    ctx: DispatchActor,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Dispatch held or manufactured units strictly downstream [I] (§6.2)."""

    def _action() -> tuple[int, dict[str, object]]:
        created = create_shipment(
            db,
            ctx,
            settings=settings,
            receiver_company_id=body.receiver_company_id,
            qr_codes=body.qr_codes,
            batch_id=body.batch_id,
            count=body.count,
        )
        return 201, created.model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=ctx.user_id,
        company_id=ctx.company_id,
        idempotency_key_header=idempotency_key,
        action=_action,
        location_builder=lambda b: f"/api/v1/shipments/{b['id']}",
    )


@router.get("/{shipment_id}", response_model=ShipmentDetailResponse)
def get_shipment_route(
    shipment_id: uuid.UUID,
    ctx: AnyB2BTenant,
    db: Annotated[Session, Depends(get_db)],
) -> ShipmentDetailResponse:
    """Fetch shipment summary & `qr_unit_id`-ordered items visible to party (§6.3)."""
    return get_shipment_detail(db, ctx, shipment_id=shipment_id)


@router.post("/{shipment_id}/cancel", response_model=ShipmentResponse)
async def cancel_shipment_route(
    shipment_id: uuid.UUID,
    request: Request,
    ctx: CancelActor,
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Cancel a `DISPATCHED` shipment by its sender and restore custody [I] (§6.4)."""

    def _action() -> tuple[int, dict[str, object]]:
        res = cancel_shipment(db, ctx, shipment_id=shipment_id)
        return 200, res.model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=ctx.user_id,
        company_id=ctx.company_id,
        idempotency_key_header=idempotency_key,
        action=_action,
    )


@router.post("/{shipment_id}/accept", response_model=AcceptShipmentResponse)
async def accept_shipment_route(
    shipment_id: uuid.UUID,
    body: AcceptShipmentRequest,
    request: Request,
    ctx: AcceptActor,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Atomically accept scanned delivery units and log missing/rejections [I] (§6.5)."""

    def _action() -> tuple[int, dict[str, object]]:
        res = accept_shipment(
            db,
            ctx,
            settings=settings,
            shipment_id=shipment_id,
            qr_codes=body.qr_codes,
            confirm_missing=body.confirm_missing,
        )
        return 200, res.model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=ctx.user_id,
        company_id=ctx.company_id,
        idempotency_key_header=idempotency_key,
        action=_action,
    )


@router.post(
    "/{shipment_id}/items/{qr_unit_id}/resolve-lost",
    response_model=ResolveMissingResponse,
)
async def resolve_missing_lost_route(
    shipment_id: uuid.UUID,
    qr_unit_id: uuid.UUID,
    body: ReasonRequest,
    request: Request,
    ctx: MfrManager,
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Resolve a `MISSING` shipment unit as lost and revoke it (`Mfr` CA/MG) [I] (§6.6)."""

    def _action() -> tuple[int, dict[str, object]]:
        res = resolve_missing_lost(
            db,
            ctx,
            shipment_id=shipment_id,
            unit_id=qr_unit_id,
            reason=body.reason,
        )
        return 200, res.model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=ctx.user_id,
        company_id=ctx.company_id,
        idempotency_key_header=idempotency_key,
        action=_action,
    )


@router.get("/{shipment_id}/rejections", response_model=PageResponse[ShipmentRejectionResponse])
def list_shipment_rejections_route(
    shipment_id: uuid.UUID,
    ctx: AnyB2BTenant,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[ShipmentRejectionResponse]:
    """List delivery scan rejections; exposes `qr_unit_id` only to owning brand (§6.7)."""
    items, next_cursor = list_shipment_rejections(
        db,
        ctx,
        settings=settings,
        shipment_id=shipment_id,
        limit=limit,
        cursor=cursor,
    )
    return PageResponse(items=items, next_cursor=next_cursor)
