"""Holder custody inventory & FEFO batch summary routes (api-spec.md §7.1–7.2)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from productensure.core.config import Settings, get_settings
from productensure.core.database import get_db
from productensure.core.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from productensure.core.tenancy import TenantContext, require_tenant
from productensure.models.enums import CompanyType, InventoryStatus
from productensure.schemas.common import PageResponse
from productensure.schemas.custody import InventoryItemResponse, InventorySummaryResponse
from productensure.services.custody import list_inventory, list_inventory_summary

router = APIRouter(prefix="/inventory", tags=["inventory"])

HolderAny = Annotated[
    TenantContext,
    Depends(
        require_tenant(
            allowed_types=(
                CompanyType.DISTRIBUTOR,
                CompanyType.SUPPLIER,
                CompanyType.DEALER,
                CompanyType.RETAILER,
            )
        )
    ),
]


@router.get("", response_model=PageResponse[InventoryItemResponse])
def list_inventory_route(
    ctx: HolderAny,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    status: InventoryStatus | None = None,
    brand_id: uuid.UUID | None = None,
    batch_id: uuid.UUID | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[InventoryItemResponse]:
    """List serialized inventory units held by active downstream partner or retailer (§7.1)."""
    items, next_cursor = list_inventory(
        db,
        ctx,
        settings=settings,
        status=status,
        brand_id=brand_id,
        batch_id=batch_id,
        limit=limit,
        cursor=cursor,
    )
    return PageResponse(items=items, next_cursor=next_cursor)


@router.get("/summary", response_model=PageResponse[InventorySummaryResponse])
def list_inventory_summary_route(
    ctx: HolderAny,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    brand_id: uuid.UUID | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[InventorySummaryResponse]:
    """List FEFO batch inventory summary ordered by `exp_date ASC, batch_id ASC` (§7.2)."""
    items, next_cursor = list_inventory_summary(
        db,
        ctx,
        settings=settings,
        brand_id=brand_id,
        limit=limit,
        cursor=cursor,
    )
    return PageResponse(items=items, next_cursor=next_cursor)
