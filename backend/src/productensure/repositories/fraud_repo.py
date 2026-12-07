"""Platform Admin repository for investigation alerts, device blocklist, and fraud reports."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from productensure.core.pagination import DecodedCursor, DecodedStringCursor
from productensure.models.audit import DeviceBlocklist
from productensure.models.auth import User
from productensure.models.enums import AlertStatus, AlertType, ReportStatus, Severity
from productensure.models.tenancy import Company
from productensure.models.verification import FraudAlert, FraudReport, ScanEvent


class FraudAdminRepository:
    """Data-access layer for `/api/v1/admin/alerts`, `device-blocklist`, and `fraud-reports`."""

    @staticmethod
    def list_alerts(
        db: Session,
        *,
        company_id: uuid.UUID | None,
        status: AlertStatus | None,
        alert_type: AlertType | None,
        severity: Severity | None,
        limit: int,
        cursor: DecodedCursor | None,
    ) -> list[tuple[FraudAlert, str]]:
        stmt = (
            select(FraudAlert, Company.name)
            .join(Company, Company.id == FraudAlert.company_id)
        )
        if company_id is not None:
            stmt = stmt.where(FraudAlert.company_id == company_id)
        if status is not None:
            stmt = stmt.where(FraudAlert.status == status)
        if alert_type is not None:
            stmt = stmt.where(FraudAlert.alert_type == alert_type)
        if severity is not None:
            stmt = stmt.where(FraudAlert.severity == severity)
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
        return [(r[0], str(r[1])) for r in db.execute(stmt).all()]

    @staticmethod
    def get_alert_with_company(
        db: Session,
        *,
        alert_id: uuid.UUID,
        for_update: bool = False,
    ) -> tuple[FraudAlert, str] | None:
        stmt = (
            select(FraudAlert, Company.name)
            .join(Company, Company.id == FraudAlert.company_id)
            .where(FraudAlert.id == alert_id)
        )
        if for_update:
            stmt = stmt.with_for_update(of=FraudAlert)
        row = db.execute(stmt).one_or_none()
        if row is None:
            return None
        return row[0], str(row[1])

    @staticmethod
    def list_scans_for_alert(
        db: Session,
        *,
        alert: FraudAlert,
    ) -> list[ScanEvent]:
        """Fetch scan events associated with an alert's unit in its detection window."""
        if alert.qr_unit_id is None:
            return []
        window_start = alert.detected_at - timedelta(hours=24)
        window_end = alert.resolved_at or datetime.now(UTC)
        stmt = (
            select(ScanEvent)
            .where(
                ScanEvent.qr_unit_id == alert.qr_unit_id,
                ScanEvent.created_at >= window_start,
                ScanEvent.created_at <= window_end,
            )
            .order_by(ScanEvent.created_at.desc(), ScanEvent.id.desc())
        )
        return list(db.scalars(stmt).all())

    @staticmethod
    def get_blocked_hashes_in(db: Session, *, hashes: set[str]) -> set[str]:
        if not hashes:
            return set()
        rows = db.scalars(
            select(DeviceBlocklist.device_id_hash).where(
                DeviceBlocklist.device_id_hash.in_(hashes)
            )
        ).all()
        return set(rows)

    @staticmethod
    def get_user(db: Session, *, user_id: uuid.UUID) -> User | None:
        return db.get(User, user_id)

    @staticmethod
    def list_device_blocklist(
        db: Session,
        *,
        limit: int,
        cursor: DecodedStringCursor | None,
    ) -> list[DeviceBlocklist]:
        stmt = select(DeviceBlocklist)
        if cursor is not None:
            stmt = stmt.where(
                or_(
                    DeviceBlocklist.created_at < cursor.sort_value,
                    and_(
                        DeviceBlocklist.created_at == cursor.sort_value,
                        DeviceBlocklist.device_id_hash > cursor.key_str,
                    ),
                )
            )
        stmt = stmt.order_by(
            DeviceBlocklist.created_at.desc(), DeviceBlocklist.device_id_hash.asc()
        ).limit(limit + 1)
        return list(db.scalars(stmt).all())

    @staticmethod
    def get_blocked_device(
        db: Session,
        *,
        device_id_hash: str,
        for_update: bool = False,
    ) -> DeviceBlocklist | None:
        stmt = select(DeviceBlocklist).where(DeviceBlocklist.device_id_hash == device_id_hash)
        if for_update:
            stmt = stmt.with_for_update()
        return db.execute(stmt).scalar_one_or_none()

    @staticmethod
    def list_fraud_reports(
        db: Session,
        *,
        status: ReportStatus | None,
        limit: int,
        cursor: DecodedCursor | None,
    ) -> list[FraudReport]:
        stmt = select(FraudReport)
        if status is not None:
            stmt = stmt.where(FraudReport.status == status)
        if cursor is not None:
            stmt = stmt.where(
                or_(
                    FraudReport.created_at < cursor.sort_value,
                    and_(
                        FraudReport.created_at == cursor.sort_value,
                        FraudReport.id < cursor.row_id,
                    ),
                )
            )
        stmt = stmt.order_by(FraudReport.created_at.desc(), FraudReport.id.desc()).limit(limit + 1)
        return list(db.scalars(stmt).all())

    @staticmethod
    def lock_fraud_report(db: Session, *, report_id: uuid.UUID) -> FraudReport | None:
        return db.execute(
            select(FraudReport).where(FraudReport.id == report_id).with_for_update()
        ).scalar_one_or_none()
