"""§3.4 Multi-tier supply chain, custody, and POS models (6 tables)."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from productensure.core.database import Base
from productensure.models.enums import (
    InventoryEventType,
    InventoryStatus,
    MissingResolution,
    RejectionReason,
    ShipmentItemStatus,
    ShipmentStatus,
    pg_enum,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Shipment(Base):
    """Single-brand downstream shipment custody transfer (`shipments`)."""

    __tablename__ = "shipments"
    __table_args__ = (
        CheckConstraint(
            "sender_company_id <> receiver_company_id",
            name="ck_shipments_distinct_sender_receiver",
        ),
        CheckConstraint(
            "brand_company_id <> receiver_company_id",
            name="ck_shipments_brand_not_receiver",
        ),
        CheckConstraint(
            "expected_qty > 0",
            name="ck_shipments_expected_pos",
        ),
        CheckConstraint(
            "accepted_qty >= 0 AND missing_qty >= 0",
            name="ck_shipments_qty_non_negative",
        ),
        CheckConstraint(
            "(status IN ('RECEIVED', 'RECEIVED_WITH_DISCREPANCY') "
            "AND accepted_qty + missing_qty = expected_qty) "
            "OR (status NOT IN ('RECEIVED', 'RECEIVED_WITH_DISCREPANCY') "
            "AND accepted_qty = 0 AND missing_qty = 0)",
            name="ck_shipments_status_qtys",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    brand_company_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("companies.id"), nullable=False
    )
    sender_company_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("companies.id"), nullable=False
    )
    receiver_company_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("companies.id"), nullable=False
    )
    status: Mapped[ShipmentStatus] = mapped_column(
        pg_enum(ShipmentStatus, "shipment_status"), nullable=False
    )
    expected_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    accepted_qty: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    missing_qty: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    dispatched_at: Mapped[datetime] = mapped_column(nullable=False)
    dispatched_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    accepted_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )


class ShipmentItem(Base):
    """Per-unit shipment membership & reconciliation status (`shipment_items`)."""

    __tablename__ = "shipment_items"

    shipment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("shipments.id"), primary_key=True
    )
    qr_unit_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("qr_units.id"), primary_key=True
    )
    status: Mapped[ShipmentItemStatus] = mapped_column(
        pg_enum(ShipmentItemStatus, "shipment_item_status"), nullable=False
    )
    resolution: Mapped[MissingResolution | None] = mapped_column(
        pg_enum(MissingResolution, "missing_resolution"), nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(nullable=True)
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)


class ShipmentScanRejection(Base):
    """Append-only delivery rejection ledger (`shipment_scan_rejections`)."""

    __tablename__ = "shipment_scan_rejections"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    shipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shipments.id"), nullable=False)
    qr_unit_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("qr_units.id"), nullable=True
    )
    scanned_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    reason: Mapped[RejectionReason] = mapped_column(
        pg_enum(RejectionReason, "rejection_reason"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )


class Inventory(Base):
    """Per-holder active/inactive unit custody inventory (`inventory`)."""

    __tablename__ = "inventory"
    __table_args__ = (
        UniqueConstraint("company_id", "qr_unit_id", name="uq_inventory_company_unit"),
        Index(
            "uq_inventory_active_qr_unit",
            "qr_unit_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id"), nullable=False)
    qr_unit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("qr_units.id"), nullable=False)
    status: Mapped[InventoryStatus] = mapped_column(
        pg_enum(InventoryStatus, "inventory_status"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), onupdate=_utcnow, nullable=False
    )


class InventoryEvent(Base):
    """Append-only custody inventory transition log (`inventory_events`)."""

    __tablename__ = "inventory_events"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    inventory_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inventory.id"), nullable=False)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id"), nullable=False)
    event_type: Mapped[InventoryEventType] = mapped_column(
        pg_enum(InventoryEventType, "inventory_event_type"), nullable=False
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )


class Sale(Base):
    """Insert-once retailer POS sale fact (`sales`)."""

    __tablename__ = "sales"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    retailer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id"), nullable=False)
    qr_unit_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("qr_units.id"), unique=True, nullable=False
    )
    sold_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    sold_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )
