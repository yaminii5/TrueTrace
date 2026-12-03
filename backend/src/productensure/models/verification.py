"""§3.5 Verification, fraud detection, and OTP models (4 tables)."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from productensure.core.database import Base
from productensure.models.enums import (
    AlertDisposition,
    AlertStatus,
    AlertType,
    Confidence,
    ExclusionReason,
    LocationSource,
    OtpPurpose,
    ReportStatus,
    ScanResult,
    ScanSource,
    Severity,
    pg_enum,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ScanEvent(Base):
    """Append-only public verification & customer in-app scan ledger (`scan_events`)."""

    __tablename__ = "scan_events"
    __table_args__ = (
        Index("ix_scan_events_unit_counted_created", "qr_unit_id", "counted", "created_at"),
        Index("ix_scan_events_device_id_hash", "device_id_hash"),
        CheckConstraint(
            "(counted = false AND exclusion_reason IS NOT NULL) "
            "OR (counted = true AND exclusion_reason IS NULL)",
            name="ck_scan_events_counted_exclusion",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    qr_unit_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("qr_units.id"), nullable=True
    )
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("companies.id"), nullable=True
    )
    source: Mapped[ScanSource] = mapped_column(pg_enum(ScanSource, "scan_source"), nullable=False)
    scan_nonce: Mapped[str | None] = mapped_column(Text, unique=True, nullable=True)
    counted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    exclusion_reason: Mapped[ExclusionReason | None] = mapped_column(
        pg_enum(ExclusionReason, "exclusion_reason"), nullable=True
    )
    result_shown: Mapped[ScanResult] = mapped_column(
        pg_enum(ScanResult, "scan_result"), nullable=False
    )
    scan_result: Mapped[ScanResult] = mapped_column(
        pg_enum(ScanResult, "scan_result"), nullable=False
    )
    device_id_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip_prefix_hash: Mapped[str] = mapped_column(Text, nullable=False)
    location_source: Mapped[LocationSource | None] = mapped_column(
        pg_enum(LocationSource, "location_source"), nullable=True
    )
    region_code: Mapped[str | None] = mapped_column(
        ForeignKey("region_centroids.region_code"), nullable=True
    )
    region_lat: Mapped[Decimal | None] = mapped_column(Numeric(5, 1), nullable=True)
    region_long: Mapped[Decimal | None] = mapped_column(Numeric(5, 1), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )


class FraudAlert(Base):
    """Investigation alert triggered by anomaly or delivery rules (`fraud_alerts`)."""

    __tablename__ = "fraud_alerts"
    __table_args__ = (
        CheckConstraint(
            "qr_unit_id IS NOT NULL OR shipment_id IS NOT NULL",
            name="ck_fraud_alerts_subject_required",
        ),
        CheckConstraint(
            "(status = 'RESOLVED' AND disposition IS NOT NULL "
            "AND resolution_reason IS NOT NULL AND resolved_at IS NOT NULL) "
            "OR (status <> 'RESOLVED' AND disposition IS NULL "
            "AND resolution_reason IS NULL AND resolved_at IS NULL)",
            name="ck_fraud_alerts_resolved_fields",
        ),
        Index(
            "uq_open_fraud_alert_unit_type",
            "qr_unit_id",
            "alert_type",
            unique=True,
            postgresql_where=text("status <> 'RESOLVED' AND qr_unit_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id"), nullable=False)
    qr_unit_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("qr_units.id"), nullable=True
    )
    shipment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("shipments.id"), nullable=True
    )
    alert_type: Mapped[AlertType] = mapped_column(
        pg_enum(AlertType, "alert_type"), nullable=False
    )
    severity: Mapped[Severity] = mapped_column(pg_enum(Severity, "severity"), nullable=False)
    confidence: Mapped[Confidence] = mapped_column(
        pg_enum(Confidence, "confidence"), nullable=False
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[AlertStatus] = mapped_column(
        pg_enum(AlertStatus, "alert_status"), nullable=False
    )
    disposition: Mapped[AlertDisposition | None] = mapped_column(
        pg_enum(AlertDisposition, "alert_disposition"), nullable=True
    )
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    resolution_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    detected_at: Mapped[datetime] = mapped_column(nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), onupdate=_utcnow, nullable=False
    )


class FraudReport(Base):
    """OTP-verified public customer fraud report (`fraud_reports`)."""

    __tablename__ = "fraud_reports"
    __table_args__ = (
        CheckConstraint(
            "NOT (qr_unit_id IS NOT NULL AND reported_code_hash IS NOT NULL)",
            name="ck_fraud_reports_unit_xor_code",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    qr_unit_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("qr_units.id"), nullable=True
    )
    reported_code_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    reporter_phone_hash: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[ReportStatus] = mapped_column(
        pg_enum(ReportStatus, "report_status"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), onupdate=_utcnow, nullable=False
    )


class OtpChallenge(Base):
    """Mobile OTP challenge state & idempotent report consumption (`otp_challenges`)."""

    __tablename__ = "otp_challenges"
    __table_args__ = (
        Index("ix_otp_challenges_phone_hash", "phone_hash"),
        CheckConstraint("attempts BETWEEN 0 AND 3", name="ck_otp_challenges_attempts"),
        CheckConstraint(
            "(consumed_report_id IS NULL AND consumed_payload_hash IS NULL) "
            "OR (consumed_report_id IS NOT NULL AND consumed_payload_hash IS NOT NULL)",
            name="ck_otp_challenges_consumed_pair",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    phone_hash: Mapped[str] = mapped_column(Text, nullable=False)
    code_hash: Mapped[str] = mapped_column(Text, nullable=False)
    purpose: Mapped[OtpPurpose] = mapped_column(
        pg_enum(OtpPurpose, "otp_purpose"), nullable=False
    )
    attempts: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(nullable=False)
    last_sent_at: Mapped[datetime] = mapped_column(nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(nullable=True)
    consumed_report_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("fraud_reports.id"), nullable=True
    )
    consumed_payload_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip_prefix_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )
