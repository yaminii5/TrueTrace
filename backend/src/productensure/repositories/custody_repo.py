"""Tenant-isolated repository for shipments, custody transfers, inventory & Stock 360°."""

import uuid
from datetime import date
from typing import Literal

from sqlalchemy import and_, case, func, or_, select, tuple_
from sqlalchemy.orm import Session

from productensure.core.pagination import DecodedCursor
from productensure.core.tenancy import TenantContext
from productensure.models.catalog import Batch, Product, QrUnit
from productensure.models.enums import (
    AlertStatus,
    AlertType,
    CompanyType,
    InventoryStatus,
    ShipmentStatus,
    UnitStatus,
)
from productensure.models.supply_chain import (
    Inventory,
    Shipment,
    ShipmentItem,
    ShipmentScanRejection,
)
from productensure.models.tenancy import Company, PartnerBrandLink
from productensure.models.verification import FraudAlert


class CustodyRepository:
    """Tenant repository enforcing strict custody & party predicates (database.md §4)."""

    @staticmethod
    def get_company(
        db: Session,
        ctx: TenantContext,
        *,
        company_id: uuid.UUID,
    ) -> Company | None:
        del ctx
        return db.execute(select(Company).where(Company.id == company_id)).scalar_one_or_none()

    @staticmethod
    def get_companies_by_ids(
        db: Session,
        ctx: TenantContext,
        *,
        company_ids: set[uuid.UUID],
    ) -> dict[uuid.UUID, Company]:
        del ctx
        if not company_ids:
            return {}
        rows = db.scalars(select(Company).where(Company.id.in_(company_ids))).all()
        return {row.id: row for row in rows}

    @staticmethod
    def get_brand_link(
        db: Session,
        ctx: TenantContext,
        *,
        brand_company_id: uuid.UUID,
        partner_company_id: uuid.UUID,
    ) -> PartnerBrandLink | None:
        del ctx
        return db.execute(
            select(PartnerBrandLink).where(
                PartnerBrandLink.brand_company_id == brand_company_id,
                PartnerBrandLink.partner_company_id == partner_company_id,
            )
        ).scalar_one_or_none()

    @staticmethod
    def get_owned_product(
        db: Session,
        ctx: TenantContext,
        *,
        product_id: uuid.UUID,
    ) -> Product | None:
        return db.execute(
            select(Product).where(
                Product.company_id == ctx.company_id,
                Product.id == product_id,
            )
        ).scalar_one_or_none()

    @staticmethod
    def get_batch_any(
        db: Session,
        ctx: TenantContext,
        *,
        batch_id: uuid.UUID,
        for_update: bool = False,
    ) -> Batch | None:
        del ctx
        stmt = select(Batch).where(Batch.id == batch_id)
        if for_update:
            stmt = stmt.with_for_update()
        return db.execute(stmt).scalar_one_or_none()

    @staticmethod
    def get_stock_360_aggregates(
        db: Session,
        ctx: TenantContext,
        *,
        product_id: uuid.UUID | None,
        batch_id: uuid.UUID | None,
    ) -> list[tuple[UnitStatus, bool, CompanyType, int]]:
        """Aggregate effective status & holder tier distribution for manufacturer's brand."""
        revoked_flag = Batch.revoked_at.is_not(None)
        stmt = (
            select(
                QrUnit.status,
                revoked_flag,
                Company.type,
                func.count(QrUnit.id),
            )
            .join(Batch, and_(Batch.id == QrUnit.batch_id, Batch.company_id == QrUnit.company_id))
            .join(Company, Company.id == QrUnit.current_holder_id)
            .where(QrUnit.company_id == ctx.company_id)
        )
        if product_id is not None:
            stmt = stmt.where(Batch.product_id == product_id)
        if batch_id is not None:
            stmt = stmt.where(QrUnit.batch_id == batch_id)
        stmt = stmt.group_by(QrUnit.status, revoked_flag, Company.type)
        return [
            (row[0], bool(row[1]), row[2], int(row[3]))
            for row in db.execute(stmt).all()
        ]

    @staticmethod
    def find_and_lock_units_by_tokens(
        db: Session,
        ctx: TenantContext,
        *,
        pairs: list[tuple[int, str]],
        for_update: bool = True,
    ) -> list[tuple[QrUnit, Batch]]:
        """Fetch and lock units matching `(key_version, token_hash)` in `QrUnit.id ASC` order."""
        del ctx
        if not pairs:
            return []
        stmt = (
            select(QrUnit, Batch)
            .join(Batch, and_(Batch.id == QrUnit.batch_id, Batch.company_id == QrUnit.company_id))
            .where(tuple_(QrUnit.key_version, QrUnit.public_token_hash).in_(pairs))
            .order_by(QrUnit.id.asc())
        )
        if for_update:
            stmt = stmt.with_for_update(of=QrUnit)
        return [(row[0], row[1]) for row in db.execute(stmt).all()]

    @staticmethod
    def pick_oldest_held_unit_ids(
        db: Session,
        ctx: TenantContext,
        *,
        batch_id: uuid.UUID,
        expected_status: UnitStatus,
        limit: int,
    ) -> list[uuid.UUID]:
        stmt = (
            select(QrUnit.id)
            .where(
                QrUnit.batch_id == batch_id,
                QrUnit.current_holder_id == ctx.company_id,
                QrUnit.current_shipment_id.is_(None),
                QrUnit.status == expected_status,
            )
            .order_by(QrUnit.created_at.asc(), QrUnit.id.asc())
            .limit(limit)
        )
        return list(db.scalars(stmt).all())

    @staticmethod
    def count_held_available_in_batch(
        db: Session,
        ctx: TenantContext,
        *,
        batch_id: uuid.UUID,
        expected_status: UnitStatus,
    ) -> int:
        val = db.scalar(
            select(func.count(QrUnit.id)).where(
                QrUnit.batch_id == batch_id,
                QrUnit.current_holder_id == ctx.company_id,
                QrUnit.current_shipment_id.is_(None),
                QrUnit.status == expected_status,
            )
        )
        return int(val or 0)

    @staticmethod
    def lock_units_with_batches_by_ids(
        db: Session,
        ctx: TenantContext,
        *,
        unit_ids: list[uuid.UUID],
    ) -> list[tuple[QrUnit, Batch]]:
        del ctx
        if not unit_ids:
            return []
        stmt = (
            select(QrUnit, Batch)
            .join(Batch, and_(Batch.id == QrUnit.batch_id, Batch.company_id == QrUnit.company_id))
            .where(QrUnit.id.in_(unit_ids))
            .order_by(QrUnit.id.asc())
            .with_for_update(of=QrUnit)
        )
        return [(row[0], row[1]) for row in db.execute(stmt).all()]

    @staticmethod
    def lock_inventories_for_units(
        db: Session,
        ctx: TenantContext,
        *,
        company_id: uuid.UUID,
        unit_ids: list[uuid.UUID],
    ) -> list[Inventory]:
        del ctx
        if not unit_ids:
            return []
        stmt = (
            select(Inventory)
            .where(
                Inventory.company_id == company_id,
                Inventory.qr_unit_id.in_(unit_ids),
            )
            .order_by(Inventory.qr_unit_id.asc())
            .with_for_update()
        )
        return list(db.scalars(stmt).all())

    @staticmethod
    def list_shipments(
        db: Session,
        ctx: TenantContext,
        *,
        status: ShipmentStatus | None,
        direction: Literal["incoming", "outgoing"] | None,
        brand_id: uuid.UUID | None,
        limit: int,
        cursor: DecodedCursor | None,
    ) -> list[Shipment]:
        if ctx.company_type == CompanyType.MANUFACTURER:
            vis = Shipment.brand_company_id == ctx.company_id
            if direction == "outgoing":
                vis = and_(vis, Shipment.sender_company_id == ctx.company_id)
            elif direction == "incoming":
                vis = and_(vis, Shipment.receiver_company_id == ctx.company_id)
        elif ctx.company_type == CompanyType.RETAILER:
            if direction == "outgoing":
                return []
            vis = Shipment.receiver_company_id == ctx.company_id
        else:
            if direction == "incoming":
                vis = Shipment.receiver_company_id == ctx.company_id
            elif direction == "outgoing":
                vis = Shipment.sender_company_id == ctx.company_id
            else:
                vis = or_(
                    Shipment.sender_company_id == ctx.company_id,
                    Shipment.receiver_company_id == ctx.company_id,
                )

        stmt = select(Shipment).where(vis)
        if status is not None:
            stmt = stmt.where(Shipment.status == status)
        if brand_id is not None:
            stmt = stmt.where(Shipment.brand_company_id == brand_id)
        if cursor is not None:
            stmt = stmt.where(
                or_(
                    Shipment.created_at < cursor.sort_value,
                    and_(
                        Shipment.created_at == cursor.sort_value,
                        Shipment.id < cursor.row_id,
                    ),
                )
            )
        stmt = stmt.order_by(Shipment.created_at.desc(), Shipment.id.desc()).limit(limit + 1)
        return list(db.scalars(stmt).all())

    @staticmethod
    def get_shipment_for_party(
        db: Session,
        ctx: TenantContext,
        *,
        shipment_id: uuid.UUID,
        role_filter: Literal["any", "sender", "receiver", "brand"] = "any",
        for_update: bool = False,
    ) -> Shipment | None:
        if role_filter == "sender":
            clause = Shipment.sender_company_id == ctx.company_id
        elif role_filter == "receiver":
            clause = Shipment.receiver_company_id == ctx.company_id
        elif role_filter == "brand":
            clause = Shipment.brand_company_id == ctx.company_id
        else:
            clause = or_(
                Shipment.brand_company_id == ctx.company_id,
                Shipment.sender_company_id == ctx.company_id,
                Shipment.receiver_company_id == ctx.company_id,
            )
        stmt = select(Shipment).where(Shipment.id == shipment_id, clause)
        if for_update:
            stmt = stmt.with_for_update()
        return db.execute(stmt).scalar_one_or_none()

    @staticmethod
    def list_shipment_items(
        db: Session,
        ctx: TenantContext,
        *,
        shipment_id: uuid.UUID,
        for_update: bool = False,
    ) -> list[ShipmentItem]:
        del ctx
        stmt = (
            select(ShipmentItem)
            .where(ShipmentItem.shipment_id == shipment_id)
            .order_by(ShipmentItem.qr_unit_id.asc())
        )
        if for_update:
            stmt = stmt.with_for_update()
        return list(db.scalars(stmt).all())

    @staticmethod
    def get_shipment_item(
        db: Session,
        ctx: TenantContext,
        *,
        shipment_id: uuid.UUID,
        unit_id: uuid.UUID,
        for_update: bool = False,
    ) -> ShipmentItem | None:
        del ctx
        stmt = select(ShipmentItem).where(
            ShipmentItem.shipment_id == shipment_id,
            ShipmentItem.qr_unit_id == unit_id,
        )
        if for_update:
            stmt = stmt.with_for_update()
        return db.execute(stmt).scalar_one_or_none()

    @staticmethod
    def get_open_unexpected_alert(
        db: Session,
        ctx: TenantContext,
        *,
        unit_id: uuid.UUID,
    ) -> FraudAlert | None:
        del ctx
        return db.execute(
            select(FraudAlert)
            .where(
                FraudAlert.qr_unit_id == unit_id,
                FraudAlert.alert_type == AlertType.UNEXPECTED_UNIT_IN_DELIVERY,
                FraudAlert.status != AlertStatus.RESOLVED,
            )
            .with_for_update()
        ).scalar_one_or_none()

    @staticmethod
    def list_shipment_rejections(
        db: Session,
        ctx: TenantContext,
        *,
        shipment_id: uuid.UUID,
        limit: int,
        cursor: DecodedCursor | None,
    ) -> list[ShipmentScanRejection]:
        del ctx
        stmt = select(ShipmentScanRejection).where(
            ShipmentScanRejection.shipment_id == shipment_id
        )
        if cursor is not None:
            stmt = stmt.where(
                or_(
                    ShipmentScanRejection.created_at < cursor.sort_value,
                    and_(
                        ShipmentScanRejection.created_at == cursor.sort_value,
                        ShipmentScanRejection.id < cursor.row_id,
                    ),
                )
            )
        stmt = stmt.order_by(
            ShipmentScanRejection.created_at.desc(), ShipmentScanRejection.id.desc()
        ).limit(limit + 1)
        return list(db.scalars(stmt).all())

    @staticmethod
    def list_inventory(
        db: Session,
        ctx: TenantContext,
        *,
        status: InventoryStatus | None,
        brand_id: uuid.UUID | None,
        batch_id: uuid.UUID | None,
        limit: int,
        cursor: DecodedCursor | None,
    ) -> list[tuple[Inventory, QrUnit, Batch, Product, Company]]:
        stmt = (
            select(Inventory, QrUnit, Batch, Product, Company)
            .join(QrUnit, QrUnit.id == Inventory.qr_unit_id)
            .join(Batch, and_(Batch.id == QrUnit.batch_id, Batch.company_id == QrUnit.company_id))
            .join(
                Product,
                and_(Product.id == Batch.product_id, Product.company_id == Batch.company_id),
            )
            .join(Company, Company.id == Batch.company_id)
            .where(Inventory.company_id == ctx.company_id)
        )
        if status is not None:
            stmt = stmt.where(Inventory.status == status)
        if brand_id is not None:
            stmt = stmt.where(Batch.company_id == brand_id)
        if batch_id is not None:
            stmt = stmt.where(Batch.id == batch_id)
        if cursor is not None:
            stmt = stmt.where(
                or_(
                    Inventory.created_at < cursor.sort_value,
                    and_(
                        Inventory.created_at == cursor.sort_value,
                        Inventory.id < cursor.row_id,
                    ),
                )
            )
        stmt = stmt.order_by(Inventory.created_at.desc(), Inventory.id.desc()).limit(limit + 1)
        return [(r[0], r[1], r[2], r[3], r[4]) for r in db.execute(stmt).all()]

    @staticmethod
    def list_inventory_summary(
        db: Session,
        ctx: TenantContext,
        *,
        brand_id: uuid.UUID | None,
        limit: int,
        cursor_exp_date: date | None,
        cursor_batch_id: uuid.UUID | None,
    ) -> list[
        tuple[
            uuid.UUID,
            str,
            uuid.UUID,
            str,
            uuid.UUID,
            str,
            str,
            str | None,
            date,
            int,
            int,
        ]
    ]:
        """Group active held & outbound-in-transit units by `(brand, batch)` in FEFO order."""
        available_expr = func.sum(
            case(
                (
                    and_(
                        QrUnit.status.in_([UnitStatus.IN_CUSTODY, UnitStatus.AT_RETAILER]),
                        Batch.revoked_at.is_(None),
                    ),
                    1,
                ),
                else_=0,
            )
        )
        reserved_expr = func.sum(
            case(
                (QrUnit.status == UnitStatus.IN_TRANSIT, 1),
                else_=0,
            )
        )
        stmt = (
            select(
                Batch.company_id,
                Company.name,
                Batch.id,
                Batch.batch_number,
                Product.id,
                Product.sku,
                Product.name,
                Product.pack_size,
                Batch.exp_date,
                available_expr,
                reserved_expr,
            )
            .join(Batch, and_(Batch.id == QrUnit.batch_id, Batch.company_id == QrUnit.company_id))
            .join(
                Product,
                and_(Product.id == Batch.product_id, Product.company_id == Batch.company_id),
            )
            .join(Company, Company.id == Batch.company_id)
            .where(
                QrUnit.current_holder_id == ctx.company_id,
                QrUnit.status.in_(
                    [UnitStatus.IN_CUSTODY, UnitStatus.AT_RETAILER, UnitStatus.IN_TRANSIT]
                ),
            )
        )
        if brand_id is not None:
            stmt = stmt.where(Batch.company_id == brand_id)
        if cursor_exp_date is not None and cursor_batch_id is not None:
            stmt = stmt.where(
                or_(
                    Batch.exp_date > cursor_exp_date,
                    and_(
                        Batch.exp_date == cursor_exp_date,
                        Batch.id > cursor_batch_id,
                    ),
                )
            )
        stmt = (
            stmt.group_by(
                Batch.company_id,
                Company.name,
                Batch.id,
                Batch.batch_number,
                Product.id,
                Product.sku,
                Product.name,
                Product.pack_size,
                Batch.exp_date,
            )
            .order_by(Batch.exp_date.asc(), Batch.id.asc())
            .limit(limit + 1)
        )
        return [
            (
                r[0],
                r[1],
                r[2],
                r[3],
                r[4],
                r[5],
                r[6],
                r[7],
                r[8],
                int(r[9] or 0),
                int(r[10] or 0),
            )
            for r in db.execute(stmt).all()
        ]
