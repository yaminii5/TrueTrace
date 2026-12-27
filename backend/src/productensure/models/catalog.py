"""§3.3 Manufacturer catalog and QR core models (4 tables)."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from productensure.core.database import Base
from productensure.models.enums import JobStatus, UnitStatus, pg_enum


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Product(Base):
    """Manufacturer SKU product catalog (`products`)."""

    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("mrp >= 0", name="ck_products_mrp_non_negative"),
        UniqueConstraint("company_id", "sku", name="uq_products_company_sku"),
        UniqueConstraint("company_id", "id", name="uq_product_company_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id"), nullable=False)
    category_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("categories.id"), nullable=False)
    sku: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    pack_size: Mapped[str | None] = mapped_column(Text, nullable=True)
    mrp: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    consumer_helpline: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), onupdate=_utcnow, nullable=False
    )


class Batch(Base):
    """Production batch belonging to one product and company (`batches`)."""

    __tablename__ = "batches"
    __table_args__ = (
        UniqueConstraint("product_id", "batch_number", name="uq_batches_product_batch_number"),
        UniqueConstraint("company_id", "id", name="uq_batch_company_id"),
        CheckConstraint("total_units > 0", name="ck_batches_total_units_pos"),
        CheckConstraint("exp_date > mfg_date", name="ck_batches_exp_after_mfg"),
        CheckConstraint(
            "generated_units BETWEEN 0 AND total_units",
            name="ck_batches_generated_bounds",
        ),
        CheckConstraint(
            "(revoked_at IS NULL AND revoked_by IS NULL AND revoked_reason IS NULL) "
            "OR (revoked_at IS NOT NULL AND revoked_reason IS NOT NULL)",
            name="ck_batches_revocation_fields",
        ),
        ForeignKeyConstraint(
            ["company_id", "product_id"],
            ["products.company_id", "products.id"],
            name="fk_batches_company_product",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id"), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    batch_number: Mapped[str] = mapped_column(Text, nullable=False)
    mfg_date: Mapped[date] = mapped_column(Date, nullable=False)
    exp_date: Mapped[date] = mapped_column(Date, nullable=False)
    total_units: Mapped[int] = mapped_column(Integer, nullable=False)
    generated_units: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(nullable=True)
    revoked_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    revoked_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )


class QrUnit(Base):
    """Individually serialized cryptographic QR unit (`qr_units`)."""

    __tablename__ = "qr_units"
    __table_args__ = (
        ForeignKeyConstraint(
            ["company_id", "batch_id"],
            ["batches.company_id", "batches.id"],
            name="fk_qr_units_company_batch",
        ),
        Index("ix_qr_units_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    company_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    batch_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    public_token_hash: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    key_version: Mapped[int] = mapped_column(Integer, nullable=False)
    template_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[UnitStatus] = mapped_column(
        pg_enum(UnitStatus, "unit_status"), nullable=False
    )
    current_holder_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("companies.id"), nullable=False
    )
    current_shipment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("shipments.id"), nullable=True
    )
    package_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("packages.id"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), onupdate=_utcnow, nullable=False
    )


class QrGenerationJob(Base):
    """Asynchronous batch QR reservation & label PDF job (`qr_generation_jobs`)."""

    __tablename__ = "qr_generation_jobs"
    __table_args__ = (
        CheckConstraint("requested_units > 0", name="ck_qr_jobs_requested_pos"),
        CheckConstraint(
            "progress BETWEEN 0 AND requested_units",
            name="ck_qr_jobs_progress_bounds",
        ),
        CheckConstraint(
            "label_format IN ('A4_4x10', 'THERMAL_50x25', 'THERMAL_38x25', 'CUSTOM')",
            name="ck_qr_jobs_label_format",
        ),
        CheckConstraint(
            "embedding_profile IN ('A0', 'A1', 'A2')",
            name="ck_qr_jobs_embedding_profile",
        ),
        ForeignKeyConstraint(
            ["company_id", "batch_id"],
            ["batches.company_id", "batches.id"],
            name="fk_qr_jobs_company_batch",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    company_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    batch_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    requested_units: Mapped[int] = mapped_column(Integer, nullable=False)
    label_format: Mapped[str] = mapped_column(
        Text, default="A4_4x10", server_default=text("'A4_4x10'"), nullable=False
    )
    embedding_profile: Mapped[str] = mapped_column(
        Text, default="A0", server_default=text("'A0'"), nullable=False
    )
    printer_profile_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    cdp_key_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    label_config: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    packaging_config: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[JobStatus] = mapped_column(pg_enum(JobStatus, "job_status"), nullable=False)
    progress: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    retry_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    output_pdf_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    pdf_expires_at: Mapped[datetime | None] = mapped_column(nullable=True)
    pdf_deleted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(nullable=True)
