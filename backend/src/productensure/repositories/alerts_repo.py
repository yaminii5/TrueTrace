"""Tenant-isolated repository for manufacturer read-only alerts and scan events."""

import uuid
from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from productensure.core.pagination import DecodedCursor
from productensure.core.tenancy import TenantContext
from productensure.models.enums import AlertStatus, AlertType
from productensure.models.verification import FraudAlert, ScanEvent


class AlertsRepository:
    """Tenant repository strictly scoping alerts and scan events to `ctx.company_id`."""

    @staticmethod
    def list_brand_alerts(
        db: Session,
        ctx: TenantContext,
        *,
        status: AlertStatus | None,
        alert_type: AlertType | None,
        limit: int,
        cursor: DecodedCursor | None,
    ) -> list[FraudAlert]:
        """List brand alerts ordered `detected_at DESC, id DESC` (§8.1)."""
        stmt = select(FraudAlert).where(FraudAlert.company_id == ctx.company_id)
        if status is not None:
            stmt = stmt.where(FraudAlert.status == status)
        if alert_type is not None:
            stmt = stmt.where(FraudAlert.alert_type == alert_type)
        if cursor is not None:
            stmt = stmt.where(
                or_(
                    FraudAlert.detected_at < cursor.sort_value,
                    and_(
                        FraudAlert.detected_at == cursor.sort_value,
                        FraudAlert.id < cursor.row_id,
                    ),
                )
            )
        stmt = stmt.order_by(FraudAlert.detected_at.desc(), FraudAlert.id.desc()).limit(limit + 1)
        return list(db.scalars(stmt).all())

    @staticmethod
    def get_brand_alert(
        db: Session,
        ctx: TenantContext,
        *,
        alert_id: uuid.UUID,
    ) -> FraudAlert | None:
        """Fetch single brand alert returning None when absent or owned by another brand (§8.2)."""
        return db.execute(
            select(FraudAlert).where(
                FraudAlert.id == alert_id,
                FraudAlert.company_id == ctx.company_id,
            )
        ).scalar_one_or_none()

    @staticmethod
    def list_brand_scan_events(
        db: Session,
        ctx: TenantContext,
        *,
        qr_unit_id: uuid.UUID | None,
        dt_from: datetime | None,
        dt_to: datetime | None,
        limit: int,
        cursor: DecodedCursor | None,
    ) -> list[ScanEvent]:
        """List brand scan events ordered `created_at DESC, id DESC` (§8.3)."""
        stmt = select(ScanEvent).where(ScanEvent.company_id == ctx.company_id)
        if qr_unit_id is not None:
            stmt = stmt.where(ScanEvent.qr_unit_id == qr_unit_id)
        if dt_from is not None:
            stmt = stmt.where(ScanEvent.created_at >= dt_from)
        if dt_to is not None:
            stmt = stmt.where(ScanEvent.created_at <= dt_to)
        if cursor is not None:
            stmt = stmt.where(
                or_(
                    ScanEvent.created_at < cursor.sort_value,
                    and_(
                        ScanEvent.created_at == cursor.sort_value,
                        ScanEvent.id < cursor.row_id,
                    ),
                )
            )
        stmt = stmt.order_by(ScanEvent.created_at.desc(), ScanEvent.id.desc()).limit(limit + 1)
        return list(db.scalars(stmt).all())
