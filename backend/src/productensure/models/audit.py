"""§3.6 Immutable audit, blocklist, and reference data models (4 tables)."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import ForeignKey, Index, Numeric, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from productensure.core.database import Base
from productensure.models.enums import ActorType, UnitAction, UnitStatus, pg_enum


def _utcnow() -> datetime:
    return datetime.now(UTC)


class UnitStatusEvent(Base):
    """Append-only lifecycle state transition history (`unit_status_events`)."""

    __tablename__ = "unit_status_events"
    __table_args__ = (Index("ix_unit_status_events_qr_unit_id", "qr_unit_id"),)

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    qr_unit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("qr_units.id"), nullable=False)
    previous_status: Mapped[UnitStatus | None] = mapped_column(
        pg_enum(UnitStatus, "unit_status"), nullable=True
    )
    new_status: Mapped[UnitStatus] = mapped_column(
        pg_enum(UnitStatus, "unit_status"), nullable=False
    )
    action: Mapped[UnitAction] = mapped_column(pg_enum(UnitAction, "unit_action"), nullable=False)
    actor_type: Mapped[ActorType] = mapped_column(
        pg_enum(ActorType, "actor_type"), nullable=False
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    company_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    shipment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("shipments.id"), nullable=True
    )
    sale_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("sales.id"), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )


class AuditLog(Base):
    """Append-only admin, auth, and brand security audit ledger (`audit_logs`)."""

    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_created_at", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    actor_type: Mapped[ActorType] = mapped_column(
        pg_enum(ActorType, "actor_type"), nullable=False
    )
    company_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    entity_type: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    previous_value: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(
        JSONB, nullable=True
    )
    new_value: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSONB, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )


class DeviceBlocklist(Base):
    """Blocked synthetic/attack device hashes (`device_blocklist`)."""

    __tablename__ = "device_blocklist"

    device_id_hash: Mapped[str] = mapped_column(Text, primary_key=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    alert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fraud_alerts.id"), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )


class RegionCentroid(Base):
    """Read-only coarse IP region centroid seed table (`region_centroids`)."""

    __tablename__ = "region_centroids"

    region_code: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    lat: Mapped[Decimal] = mapped_column(Numeric(7, 4), nullable=False)
    long: Mapped[Decimal] = mapped_column(Numeric(7, 4), nullable=False)
