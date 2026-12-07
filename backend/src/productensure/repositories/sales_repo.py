"""Tenant-isolated repository for retailer POS sales (`sales`, inventory deactivation)."""

import uuid
from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from productensure.core.errors import AppError
from productensure.core.pagination import DecodedCursor
from productensure.core.tenancy import TenantContext
from productensure.models.auth import User
from productensure.models.catalog import Batch, Product, QrUnit
from productensure.models.supply_chain import Inventory, Sale
from productensure.models.tenancy import Company, PartnerBrandLink


class SalesRepository:
    """Tenant repository enforcing retailer POS ownership and row locking."""

    @staticmethod
    def get_and_lock_unit_for_sale(
        db: Session,
        ctx: TenantContext,
        *,
        key_version: int,
        token_hash: str,
    ) -> tuple[QrUnit, Batch, Product, Company] | None:
        """Fetch and lock a `QrUnit` row paired with its batch, product, and brand company."""
        del ctx
        stmt = (
            select(QrUnit, Batch, Product, Company)
            .join(Batch, and_(Batch.id == QrUnit.batch_id, Batch.company_id == QrUnit.company_id))
            .join(
                Product,
                and_(Product.id == Batch.product_id, Product.company_id == Batch.company_id),
            )
            .join(Company, Company.id == Batch.company_id)
            .where(
                QrUnit.key_version == key_version,
                QrUnit.public_token_hash == token_hash,
            )
            .with_for_update(of=QrUnit)
        )
        row = db.execute(stmt).one_or_none()
        if row is None:
            return None
        return row[0], row[1], row[2], row[3]

    @staticmethod
    def get_brand_link(
        db: Session,
        ctx: TenantContext,
        *,
        brand_company_id: uuid.UUID,
    ) -> PartnerBrandLink | None:
        """Return the active retailer's partner link row for the scanned brand."""
        return db.execute(
            select(PartnerBrandLink).where(
                PartnerBrandLink.brand_company_id == brand_company_id,
                PartnerBrandLink.partner_company_id == ctx.company_id,
            )
        ).scalar_one_or_none()

    @staticmethod
    def lock_inventory_row(
        db: Session,
        ctx: TenantContext,
        *,
        unit_id: uuid.UUID,
    ) -> Inventory | None:
        """Lock the active retailer's inventory record for a scanned unit."""
        stmt = (
            select(Inventory)
            .where(
                Inventory.company_id == ctx.company_id,
                Inventory.qr_unit_id == unit_id,
            )
            .with_for_update()
        )
        return db.execute(stmt).scalar_one_or_none()

    @staticmethod
    def get_seller_email(
        db: Session,
        ctx: TenantContext,
        *,
        user_id: uuid.UUID,
    ) -> str | None:
        """Fetch email label for the cashier user."""
        del ctx
        return db.scalar(select(User.email).where(User.id == user_id))

    @staticmethod
    def insert_sale_atomic(
        db: Session,
        ctx: TenantContext,
        *,
        sale: Sale,
    ) -> None:
        """Insert single-sale row protected by savepoint mapping `UNIQUE(qr_unit_id)` to 409."""
        del ctx
        savepoint = db.begin_nested()
        try:
            db.add(sale)
            db.flush()
            savepoint.commit()
        except IntegrityError as exc:
            savepoint.rollback()
            raise AppError("ALREADY_SOLD") from exc

    @staticmethod
    def list_sales(
        db: Session,
        ctx: TenantContext,
        *,
        from_ts: datetime | None,
        to_ts: datetime | None,
        limit: int,
        cursor: DecodedCursor | None,
    ) -> list[tuple[Sale, Batch, Product, Company, str | None]]:
        """List retailer POS sales ordered strictly by `sold_at DESC, id DESC` (§7.4)."""
        stmt = (
            select(Sale, Batch, Product, Company, User.email)
            .join(QrUnit, QrUnit.id == Sale.qr_unit_id)
            .join(Batch, and_(Batch.id == QrUnit.batch_id, Batch.company_id == QrUnit.company_id))
            .join(
                Product,
                and_(Product.id == Batch.product_id, Product.company_id == Batch.company_id),
            )
            .join(Company, Company.id == Batch.company_id)
            .outerjoin(User, User.id == Sale.sold_by)
            .where(Sale.retailer_id == ctx.company_id)
        )
        if from_ts is not None:
            stmt = stmt.where(Sale.sold_at >= from_ts)
        if to_ts is not None:
            stmt = stmt.where(Sale.sold_at <= to_ts)
        if cursor is not None:
            stmt = stmt.where(
                or_(
                    Sale.sold_at < cursor.sort_value,
                    and_(
                        Sale.sold_at == cursor.sort_value,
                        Sale.id < cursor.row_id,
                    ),
                )
            )
        stmt = stmt.order_by(Sale.sold_at.desc(), Sale.id.desc()).limit(limit + 1)
        return [(r[0], r[1], r[2], r[3], r[4]) for r in db.execute(stmt).all()]
