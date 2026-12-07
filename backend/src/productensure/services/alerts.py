"""Manufacturer read-only brand alerts and sanitized scan-events views (api-spec §8.1–8.3)."""

import uuid
from datetime import date, datetime

from sqlalchemy.orm import Session

from productensure.core.config import Settings
from productensure.core.errors import AppError
from productensure.core.pagination import decode_cursor, encode_cursor, parse_date_bound
from productensure.core.tenancy import TenantContext
from productensure.models.enums import AlertStatus, AlertType, CompanyType
from productensure.models.verification import FraudAlert
from productensure.repositories.alerts_repo import AlertsRepository
from productensure.schemas.alerts import BrandAlertResponse, BrandScanEventResponse


def _serialize_brand_alert(alert: FraudAlert) -> BrandAlertResponse:
    return BrandAlertResponse(
        id=alert.id,
        alert_type=alert.alert_type,
        severity=alert.severity,
        confidence=alert.confidence,
        status=alert.status,
        qr_unit_id=alert.qr_unit_id,
        shipment_id=alert.shipment_id,
        detected_at=alert.detected_at,
        resolved_at=alert.resolved_at,
    )


def list_brand_alerts(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    status: AlertStatus | None,
    alert_type: AlertType | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[BrandAlertResponse], str | None]:
    """List redacted fraud alerts belonging to the active brand manufacturer (§8.1)."""
    if ctx.company_type != CompanyType.MANUFACTURER:
        raise AppError("COMPANY_TYPE_FORBIDDEN")

    filters = {
        "cid": str(ctx.company_id),
        "status": status.value if status else "",
        "type": alert_type.value if alert_type else "",
    }
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = AlertsRepository.list_brand_alerts(
        db,
        ctx,
        status=status,
        alert_type=alert_type,
        limit=limit,
        cursor=decoded,
    )
    has_more = len(rows) > limit
    items = [_serialize_brand_alert(row) for row in rows[:limit]]
    next_cursor = (
        encode_cursor(
            settings,
            sort_value=rows[limit - 1].detected_at,
            row_id=rows[limit - 1].id,
            filters=filters,
        )
        if has_more and rows[:limit]
        else None
    )
    return items, next_cursor


def get_brand_alert(
    db: Session,
    ctx: TenantContext,
    *,
    alert_id: uuid.UUID,
) -> BrandAlertResponse:
    """Fetch single redacted fraud alert scoped strictly to `ctx.company_id` (§8.2)."""
    if ctx.company_type != CompanyType.MANUFACTURER:
        raise AppError("COMPANY_TYPE_FORBIDDEN")
    alert = AlertsRepository.get_brand_alert(db, ctx, alert_id=alert_id)
    if alert is None:
        raise AppError("NOT_FOUND")
    return _serialize_brand_alert(alert)


def list_brand_scan_events(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    qr_unit_id: uuid.UUID | None,
    dt_from: str | datetime | date | None,
    dt_to: str | datetime | date | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[BrandScanEventResponse], str | None]:
    """List sanitized scan events for brand manufacturer without hashes/exclusion (§8.3)."""
    if ctx.company_type != CompanyType.MANUFACTURER:
        raise AppError("COMPANY_TYPE_FORBIDDEN")

    from_ts = parse_date_bound(dt_from, field="from", end_of_day=False)
    to_ts = parse_date_bound(dt_to, field="to", end_of_day=True)
    if from_ts is not None and to_ts is not None and from_ts > to_ts:
        raise AppError(
            "VALIDATION_FAILED",
            detail="`from` must be earlier than or equal to `to`.",
            errors=[{"field": "from", "message": "Start bound must not exceed end bound."}],
        )

    filters = {
        "cid": str(ctx.company_id),
        "unit_id": str(qr_unit_id) if qr_unit_id else "",
        "from": from_ts.isoformat() if from_ts else "",
        "to": to_ts.isoformat() if to_ts else "",
    }
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = AlertsRepository.list_brand_scan_events(
        db,
        ctx,
        qr_unit_id=qr_unit_id,
        dt_from=from_ts,
        dt_to=to_ts,
        limit=limit,
        cursor=decoded,
    )
    has_more = len(rows) > limit
    page = rows[:limit]
    items = [
        BrandScanEventResponse(
            created_at=row.created_at,
            scan_result=row.scan_result,
            counted=row.counted,
            region_code=row.region_code,
        )
        for row in page
    ]
    next_cursor = (
        encode_cursor(
            settings,
            sort_value=page[-1].created_at,
            row_id=page[-1].id,
            filters=filters,
        )
        if has_more and page
        else None
    )
    return items, next_cursor
