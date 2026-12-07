"""Retailer POS scan-to-sell and sales history routes (api-spec.md §7.3–7.4)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy.orm import Session

from productensure.core.config import Settings, get_settings
from productensure.core.database import get_db
from productensure.core.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from productensure.core.tenancy import TenantContext, require_tenant
from productensure.models.enums import CompanyRole, CompanyType
from productensure.schemas.common import PageResponse
from productensure.schemas.sales import CreateSaleRequest, SaleResponse
from productensure.services.idempotency import execute_idempotent
from productensure.services.sales import create_sale, list_sales

router = APIRouter(prefix="/sales", tags=["sales"])

RetailerAny = Annotated[
    TenantContext,
    Depends(require_tenant(allowed_types=(CompanyType.RETAILER,))),
]
RetailerActor = Annotated[
    TenantContext,
    Depends(
        require_tenant(
            allowed_types=(CompanyType.RETAILER,),
            allowed_roles=(CompanyRole.COMPANY_ADMIN, CompanyRole.MANAGER, CompanyRole.STAFF),
        )
    ),
]


@router.get("", response_model=PageResponse[SaleResponse])
def list_sales_route(
    ctx: RetailerAny,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    dt_from: Annotated[str | None, Query(alias="from")] = None,
    dt_to: Annotated[str | None, Query(alias="to")] = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[SaleResponse]:
    """List POS sales recorded by the active retailer ordered `sold_at DESC, id DESC` (§7.4)."""
    items, next_cursor = list_sales(
        db,
        ctx,
        settings=settings,
        dt_from=dt_from,
        dt_to=dt_to,
        limit=limit,
        cursor=cursor,
    )
    return PageResponse(items=items, next_cursor=next_cursor)


@router.post("", response_model=SaleResponse, status_code=201)
async def create_sale_route(
    body: CreateSaleRequest,
    request: Request,
    ctx: RetailerActor,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Atomically verify and lock an `AT_RETAILER` unit as `SOLD` [I] (§7.3)."""

    def _action() -> tuple[int, dict[str, Any]]:
        created = create_sale(
            db,
            ctx,
            settings=settings,
            qr_code=body.qr_code,
        )
        return 201, created.model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=ctx.user_id,
        company_id=ctx.company_id,
        idempotency_key_header=idempotency_key,
        action=_action,
        location_builder=lambda b: f"/api/v1/sales/{b['id']}",
    )
