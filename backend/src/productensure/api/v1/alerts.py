"""Manufacturer read-only fraud alerts & sanitized scan-event routes (api-spec.md §8)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from productensure.core.config import Settings, get_settings
from productensure.core.database import get_db
from productensure.core.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from productensure.core.tenancy import TenantContext, require_tenant
from productensure.models.enums import AlertStatus, AlertType, CompanyType
from productensure.schemas.alerts import BrandAlertResponse, BrandScanEventResponse
from productensure.schemas.common import PageResponse
from productensure.services.alerts import (
    get_brand_alert,
    list_brand_alerts,
    list_brand_scan_events,
)

router = APIRouter(tags=["manufacturer-fraud-views"])

MfrAny = Annotated[
    TenantContext,
    Depends(require_tenant(allowed_types=(CompanyType.MANUFACTURER,))),
]


@router.get("/alerts", response_model=PageResponse[BrandAlertResponse])
def list_brand_alerts_route(
    ctx: MfrAny,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    status: AlertStatus | None = None,
    alert_type: AlertType | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[BrandAlertResponse]:
    """List redacted fraud alerts for the active brand manufacturer (§8.1)."""
    items, next_cursor = list_brand_alerts(
        db,
        ctx,
        settings=settings,
        status=status,
        alert_type=alert_type,
        limit=limit,
        cursor=cursor,
    )
    return PageResponse(items=items, next_cursor=next_cursor)


@router.get("/alerts/{alert_id}", response_model=BrandAlertResponse)
def get_brand_alert_route(
    alert_id: uuid.UUID,
    ctx: MfrAny,
    db: Annotated[Session, Depends(get_db)],
) -> BrandAlertResponse:
    """Inspect a single redacted brand fraud alert (§8.2)."""
    return get_brand_alert(db, ctx, alert_id=alert_id)


@router.get("/scan-events", response_model=PageResponse[BrandScanEventResponse])
def list_brand_scan_events_route(
    ctx: MfrAny,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    qr_unit_id: uuid.UUID | None = None,
    dt_from: Annotated[str | None, Query(alias="from")] = None,
    dt_to: Annotated[str | None, Query(alias="to")] = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[BrandScanEventResponse]:
    """List sanitized brand scan events without device/IP hashes or exclusions (§8.3)."""
    items, next_cursor = list_brand_scan_events(
        db,
        ctx,
        settings=settings,
        qr_unit_id=qr_unit_id,
        dt_from=dt_from,
        dt_to=dt_to,
        limit=limit,
        cursor=cursor,
    )
    return PageResponse(items=items, next_cursor=next_cursor)
