"""Platform-wide admin repository (invoked exclusively by /api/v1/admin/*)."""

import uuid
from datetime import datetime

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from productensure.core.pagination import DecodedCursor
from productensure.models.audit import AuditLog, UnitStatusEvent
from productensure.models.auth import User
from productensure.models.catalog import Batch, QrUnit
from productensure.models.enums import (
    CompanyStatus,
    CompanyType,
    InventoryStatus,
    PlatformRole,
)
from productensure.models.supply_chain import Inventory, Shipment, ShipmentItem
from productensure.models.tenancy import Category, Company, CompanyMember, PartnerBrandLink


class AdminRepository:
    """Cross-tenant repository gated exclusively behind PlatformRole dependencies."""

    @staticmethod
    def list_companies(
        db: Session,
        *,
        company_type: CompanyType | None,
        status: CompanyStatus | None,
        q: str | None,
        limit: int,
        cursor: DecodedCursor | None,
    ) -> list[Company]:
        stmt = select(Company)
        if company_type is not None:
            stmt = stmt.where(Company.type == company_type)
        if status is not None:
            stmt = stmt.where(Company.status == status)
        if q:
            pattern = f"%{q.strip()}%"
            stmt = stmt.where(or_(Company.name.ilike(pattern), Company.gstin.ilike(pattern)))
        if cursor is not None:
            stmt = stmt.where(
                or_(
                    Company.created_at < cursor.sort_value,
                    and_(Company.created_at == cursor.sort_value, Company.id < cursor.row_id),
                )
            )
        stmt = stmt.order_by(Company.created_at.desc(), Company.id.desc()).limit(limit + 1)
        return list(db.execute(stmt).scalars().all())

    @staticmethod
    def get_company(db: Session, company_id: uuid.UUID) -> Company | None:
        return db.get(Company, company_id)

    @staticmethod
    def count_company_members_and_links(
        db: Session, company_id: uuid.UUID
    ) -> tuple[int, int]:
        member_count = int(
            db.execute(
                select(func.count()).select_from(CompanyMember).where(
                    CompanyMember.company_id == company_id
                )
            ).scalar_one()
        )
        link_count = int(
            db.execute(
                select(func.count()).select_from(PartnerBrandLink).where(
                    or_(
                        PartnerBrandLink.brand_company_id == company_id,
                        PartnerBrandLink.partner_company_id == company_id,
                    )
                )
            ).scalar_one()
        )
        return member_count, link_count

    @staticmethod
    def list_staff(
        db: Session,
        *,
        limit: int,
        cursor: DecodedCursor | None,
    ) -> list[User]:
        stmt = select(User).where(User.platform_role != PlatformRole.NONE)
        if cursor is not None:
            stmt = stmt.where(
                or_(
                    User.created_at < cursor.sort_value,
                    and_(User.created_at == cursor.sort_value, User.id < cursor.row_id),
                )
            )
        stmt = stmt.order_by(User.created_at.desc(), User.id.desc()).limit(limit + 1)
        return list(db.execute(stmt).scalars().all())

    @staticmethod
    def list_audit_logs(
        db: Session,
        *,
        company_id: uuid.UUID | None,
        actor_user_id: uuid.UUID | None,
        entity_type: str | None,
        dt_from: datetime | None,
        dt_to: datetime | None,
        limit: int,
        cursor: DecodedCursor | None,
    ) -> list[AuditLog]:
        stmt = select(AuditLog)
        if company_id is not None:
            stmt = stmt.where(AuditLog.company_id == company_id)
        if actor_user_id is not None:
            stmt = stmt.where(AuditLog.actor_user_id == actor_user_id)
        if entity_type is not None:
            stmt = stmt.where(AuditLog.entity_type == entity_type)
        if dt_from is not None:
            stmt = stmt.where(AuditLog.created_at >= dt_from)
        if dt_to is not None:
            stmt = stmt.where(AuditLog.created_at <= dt_to)
        if cursor is not None:
            stmt = stmt.where(
                or_(
                    AuditLog.created_at < cursor.sort_value,
                    and_(AuditLog.created_at == cursor.sort_value, AuditLog.id < cursor.row_id),
                )
            )
        stmt = stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit + 1)
        return list(db.execute(stmt).scalars().all())

    @staticmethod
    def list_categories(
        db: Session,
        *,
        is_active: bool | None,
        q: str | None,
        limit: int,
        cursor: DecodedCursor | None,
    ) -> list[Category]:
        stmt = select(Category)
        if is_active is not None:
            stmt = stmt.where(Category.is_active.is_(is_active))
        if q:
            pattern = f"%{q.strip()}%"
            stmt = stmt.where(or_(Category.name.ilike(pattern), Category.slug.ilike(pattern)))
        if cursor is not None:
            stmt = stmt.where(
                or_(
                    Category.created_at < cursor.sort_value,
                    and_(Category.created_at == cursor.sort_value, Category.id < cursor.row_id),
                )
            )
        stmt = stmt.order_by(Category.created_at.desc(), Category.id.desc()).limit(limit + 1)
        return list(db.execute(stmt).scalars().all())

    @staticmethod
    def get_company_unit_with_batch(
        db: Session,
        *,
        company_id: uuid.UUID,
        unit_id: uuid.UUID,
        for_update: bool = False,
    ) -> tuple[QrUnit, Batch] | None:
        stmt = (
            select(QrUnit, Batch)
            .join(Batch, Batch.id == QrUnit.batch_id)
            .where(
                QrUnit.id == unit_id,
                or_(
                    QrUnit.company_id == company_id,
                    QrUnit.current_holder_id == company_id,
                ),
            )
        )
        if for_update:
            stmt = stmt.with_for_update(of=QrUnit)
        row = db.execute(stmt).first()
        return (row[0], row[1]) if row is not None else None

    @staticmethod
    def list_unit_history(db: Session, *, unit_id: uuid.UUID) -> list[UnitStatusEvent]:
        return list(
            db.execute(
                select(UnitStatusEvent)
                .where(UnitStatusEvent.qr_unit_id == unit_id)
                .order_by(UnitStatusEvent.created_at.asc(), UnitStatusEvent.id.asc())
            )
            .scalars()
            .all()
        )

    @staticmethod
    def get_active_inventory_for_unit(
        db: Session, *, unit_id: uuid.UUID
    ) -> Inventory | None:
        return db.execute(
            select(Inventory)
            .where(
                Inventory.qr_unit_id == unit_id,
                Inventory.status == InventoryStatus.ACTIVE,
            )
            .with_for_update()
        ).scalar_one_or_none()

    @staticmethod
    def get_company_shipment(
        db: Session,
        *,
        company_id: uuid.UUID,
        shipment_id: uuid.UUID,
        for_update: bool = False,
    ) -> Shipment | None:
        stmt = select(Shipment).where(
            Shipment.id == shipment_id,
            or_(
                Shipment.brand_company_id == company_id,
                Shipment.sender_company_id == company_id,
                Shipment.receiver_company_id == company_id,
            ),
        )
        if for_update:
            stmt = stmt.with_for_update()
        return db.execute(stmt).scalar_one_or_none()

    @staticmethod
    def get_shipment_item(
        db: Session,
        *,
        shipment_id: uuid.UUID,
        unit_id: uuid.UUID,
        for_update: bool = False,
    ) -> ShipmentItem | None:
        stmt = select(ShipmentItem).where(
            ShipmentItem.shipment_id == shipment_id,
            ShipmentItem.qr_unit_id == unit_id,
        )
        if for_update:
            stmt = stmt.with_for_update()
        return db.execute(stmt).scalar_one_or_none()

    @staticmethod
    def get_unit_by_id(
        db: Session,
        *,
        unit_id: uuid.UUID,
        for_update: bool = False,
    ) -> QrUnit | None:
        stmt = select(QrUnit).where(QrUnit.id == unit_id)
        if for_update:
            stmt = stmt.with_for_update()
        return db.execute(stmt).scalar_one_or_none()

    @staticmethod
    def get_inventory_for_company_unit(
        db: Session,
        *,
        company_id: uuid.UUID,
        unit_id: uuid.UUID,
    ) -> Inventory | None:
        return db.execute(
            select(Inventory)
            .where(Inventory.company_id == company_id, Inventory.qr_unit_id == unit_id)
            .with_for_update()
        ).scalar_one_or_none()
