"""Public verification, scan ledger, GeoIP centroids & fraud report repository."""

import uuid
from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from productensure.models.audit import RegionCentroid
from productensure.models.catalog import Batch, Product, QrGenerationJob, QrUnit
from productensure.models.enums import AlertDisposition, AlertStatus, OtpPurpose
from productensure.models.tenancy import Category, Company
from productensure.models.verification import FraudAlert, FraudReport, OtpChallenge, ScanEvent


class VerifyRepository:
    """Repository for anonymous verification lookups, append-only scan events, and OTP reports."""

    @staticmethod
    def get_unit_details_by_token_hash(
        db: Session,
        *,
        token_hash: str,
        key_version: int | None = None,
    ) -> tuple[QrUnit, Batch, Product, Category, Company] | None:
        """Fetch unit joined with safe public product, category, batch & brand company."""
        stmt = (
            select(QrUnit, Batch, Product, Category, Company)
            .join(Batch, (Batch.id == QrUnit.batch_id) & (Batch.company_id == QrUnit.company_id))
            .join(
                Product,
                (Product.id == Batch.product_id) & (Product.company_id == Batch.company_id),
            )
            .join(Category, Category.id == Product.category_id)
            .join(Company, Company.id == Product.company_id)
            .where(QrUnit.public_token_hash == token_hash)
        )
        if key_version is not None:
            stmt = stmt.where(QrUnit.key_version == key_version)
        row = db.execute(stmt).one_or_none()
        if row is None:
            return None
        return row[0], row[1], row[2], row[3], row[4]

    @staticmethod
    def get_batch_embedding_profile(
        db: Session,
        *,
        company_id: uuid.UUID,
        batch_id: uuid.UUID,
    ) -> tuple[str, str | None]:
        """Fetch latest embedded (A1/A2) profile for a batch when unit.template_hash is set."""
        row = db.execute(
            select(QrGenerationJob.embedding_profile, QrGenerationJob.printer_profile_id)
            .where(
                QrGenerationJob.company_id == company_id,
                QrGenerationJob.batch_id == batch_id,
                QrGenerationJob.embedding_profile.in_(("A1", "A2")),
            )
            .order_by(QrGenerationJob.created_at.desc())
            .limit(1)
        ).first()
        if row is None:
            return "A0", None
        return str(row[0]), (str(row[1]) if row[1] is not None else None)

    @staticmethod
    def has_active_warning_alert(db: Session, *, unit_id: uuid.UUID) -> bool:
        """Return True when unit has an open alert or unresolved/genuine warning disposition."""
        row = db.scalar(
            select(FraudAlert.id)
            .where(
                FraudAlert.qr_unit_id == unit_id,
                or_(
                    FraudAlert.status != AlertStatus.RESOLVED,
                    FraudAlert.disposition == AlertDisposition.GENUINE_ISSUE,
                ),
            )
            .limit(1)
        )
        return row is not None

    @staticmethod
    def has_recent_counted_scan(
        db: Session,
        *,
        device_id_hash: str,
        unit_id: uuid.UUID,
        cutoff: datetime,
    ) -> bool:
        """Return True if this device already recorded a counted scan for this unit recently."""
        row = db.scalar(
            select(ScanEvent.id)
            .where(
                ScanEvent.device_id_hash == device_id_hash,
                ScanEvent.qr_unit_id == unit_id,
                ScanEvent.counted.is_(True),
                ScanEvent.created_at >= cutoff,
            )
            .limit(1)
        )
        return row is not None

    @staticmethod
    def insert_scan_event_atomic(db: Session, *, event: ScanEvent) -> bool:
        """Insert a ScanEvent row; return False if `UNIQUE(scan_nonce)` triggered a replay."""
        savepoint = db.begin_nested()
        try:
            db.add(event)
            db.flush()
            savepoint.commit()
            return True
        except IntegrityError:
            savepoint.rollback()
            return False

    @staticmethod
    def list_region_centroids(db: Session) -> list[RegionCentroid]:
        """Load seeded coarse region centroids."""
        return list(db.scalars(select(RegionCentroid)).all())

    @staticmethod
    def lock_fraud_otp_challenge(
        db: Session,
        *,
        challenge_id: uuid.UUID,
    ) -> OtpChallenge | None:
        """Fetch and row-lock a `FRAUD_REPORT` OTP challenge."""
        return db.execute(
            select(OtpChallenge)
            .where(
                OtpChallenge.id == challenge_id,
                OtpChallenge.purpose == OtpPurpose.FRAUD_REPORT,
            )
            .with_for_update()
        ).scalar_one_or_none()

    @staticmethod
    def count_daily_reports_by_phone(
        db: Session,
        *,
        phone_hash: str,
        since: datetime,
    ) -> int:
        """Count fraud reports filed by this hashed phone number since cutoff."""
        count = db.scalar(
            select(func.count(FraudReport.id)).where(
                FraudReport.reporter_phone_hash == phone_hash,
                FraudReport.created_at >= since,
            )
        )
        return int(count or 0)

    @staticmethod
    def insert_fraud_report(db: Session, *, report: FraudReport) -> None:
        db.add(report)
        db.flush()

    @staticmethod
    def get_fraud_report_by_id(
        db: Session,
        *,
        report_id: uuid.UUID,
    ) -> FraudReport | None:
        return db.get(FraudReport, report_id)
