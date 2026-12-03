"""Tenant-isolated repository for manufacturer products, batches, units & history."""

import uuid

from sqlalchemy import ColumnElement, and_, case, exists, or_, select
from sqlalchemy.orm import Session

from productensure.core.pagination import DecodedCursor
from productensure.core.tenancy import TenantContext
from productensure.models.audit import UnitStatusEvent
from productensure.models.catalog import Batch, Product, QrGenerationJob, QrUnit
from productensure.models.enums import CompanyType, InventoryStatus, UnitStatus
from productensure.models.supply_chain import Inventory
from productensure.models.tenancy import Category


class CatalogRepository:
    """Tenant-isolated repository enforcing `TenantContext` on every call (database.md §4)."""

    @staticmethod
    def get_active_category(
        db: Session, ctx: TenantContext, *, category_id: uuid.UUID
    ) -> Category | None:
        del ctx
        return db.execute(
            select(Category).where(Category.id == category_id, Category.is_active.is_(True))
        ).scalar_one_or_none()

    @staticmethod
    def list_products(
        db: Session,
        ctx: TenantContext,
        *,
        q: str | None,
        sku: str | None,
        category_id: uuid.UUID | None,
        limit: int,
        cursor: DecodedCursor | None,
    ) -> list[tuple[Product, str]]:
        stmt = (
            select(Product, Category.name)
            .join(Category, Category.id == Product.category_id)
            .where(Product.company_id == ctx.company_id)
        )
        if q:
            pattern = f"%{q.strip()}%"
            stmt = stmt.where(or_(Product.name.ilike(pattern), Product.sku.ilike(pattern)))
        if sku:
            stmt = stmt.where(Product.sku == sku.strip())
        if category_id is not None:
            stmt = stmt.where(Product.category_id == category_id)
        if cursor is not None:
            stmt = stmt.where(
                or_(
                    Product.created_at < cursor.sort_value,
                    and_(Product.created_at == cursor.sort_value, Product.id < cursor.row_id),
                )
            )
        stmt = stmt.order_by(Product.created_at.desc(), Product.id.desc()).limit(limit + 1)
        return [(row[0], row[1]) for row in db.execute(stmt).all()]

    @staticmethod
    def get_product_with_category(
        db: Session,
        ctx: TenantContext,
        *,
        product_id: uuid.UUID,
        for_update: bool = False,
    ) -> tuple[Product, str] | None:
        stmt = (
            select(Product, Category.name)
            .join(Category, Category.id == Product.category_id)
            .where(Product.company_id == ctx.company_id, Product.id == product_id)
        )
        if for_update:
            stmt = stmt.with_for_update(of=Product)
        row = db.execute(stmt).first()
        return (row[0], row[1]) if row is not None else None

    @staticmethod
    def get_product_by_sku(
        db: Session,
        ctx: TenantContext,
        *,
        sku: str,
        exclude_product_id: uuid.UUID | None = None,
    ) -> Product | None:
        stmt = select(Product).where(
            Product.company_id == ctx.company_id,
            Product.sku == sku.strip(),
        )
        if exclude_product_id is not None:
            stmt = stmt.where(Product.id != exclude_product_id)
        return db.execute(stmt).scalar_one_or_none()

    @staticmethod
    def has_product_batches(
        db: Session, ctx: TenantContext, *, product_id: uuid.UUID
    ) -> bool:
        return bool(
            db.execute(
                select(
                    exists().where(
                        Batch.company_id == ctx.company_id,
                        Batch.product_id == product_id,
                    )
                )
            ).scalar()
        )

    @staticmethod
    def list_batches(
        db: Session,
        ctx: TenantContext,
        *,
        product_id: uuid.UUID | None,
        limit: int,
        cursor: DecodedCursor | None,
    ) -> list[Batch]:
        stmt = select(Batch).where(Batch.company_id == ctx.company_id)
        if product_id is not None:
            stmt = stmt.where(Batch.product_id == product_id)
        if cursor is not None:
            stmt = stmt.where(
                or_(
                    Batch.created_at < cursor.sort_value,
                    and_(Batch.created_at == cursor.sort_value, Batch.id < cursor.row_id),
                )
            )
        stmt = stmt.order_by(Batch.created_at.desc(), Batch.id.desc()).limit(limit + 1)
        return list(db.execute(stmt).scalars().all())

    @staticmethod
    def get_batch(
        db: Session,
        ctx: TenantContext,
        *,
        batch_id: uuid.UUID,
        for_update: bool = False,
    ) -> Batch | None:
        stmt = select(Batch).where(
            Batch.company_id == ctx.company_id,
            Batch.id == batch_id,
        )
        if for_update:
            stmt = stmt.with_for_update()
        return db.execute(stmt).scalar_one_or_none()

    @staticmethod
    def get_batch_by_number(
        db: Session,
        ctx: TenantContext,
        *,
        product_id: uuid.UUID,
        batch_number: str,
    ) -> Batch | None:
        return db.execute(
            select(Batch).where(
                Batch.company_id == ctx.company_id,
                Batch.product_id == product_id,
                Batch.batch_number == batch_number.strip(),
            )
        ).scalar_one_or_none()

    @staticmethod
    def _unit_visibility_clause(ctx: TenantContext) -> ColumnElement[bool]:
        if ctx.company_type == CompanyType.MANUFACTURER:
            return QrUnit.company_id == ctx.company_id
        return QrUnit.current_holder_id == ctx.company_id

    @staticmethod
    def list_units(
        db: Session,
        ctx: TenantContext,
        *,
        batch_id: uuid.UUID | None,
        status: UnitStatus | None,
        limit: int,
        cursor: DecodedCursor | None,
    ) -> list[tuple[QrUnit, Batch]]:
        vis = CatalogRepository._unit_visibility_clause(ctx)
        stmt = select(QrUnit, Batch).join(Batch, Batch.id == QrUnit.batch_id).where(vis)
        if batch_id is not None:
            stmt = stmt.where(QrUnit.batch_id == batch_id)
        if status is not None:
            effective_expr = case(
                (Batch.revoked_at.is_not(None), UnitStatus.REVOKED),
                else_=QrUnit.status,
            )
            stmt = stmt.where(effective_expr == status)
        if cursor is not None:
            stmt = stmt.where(
                or_(
                    QrUnit.created_at < cursor.sort_value,
                    and_(QrUnit.created_at == cursor.sort_value, QrUnit.id < cursor.row_id),
                )
            )
        stmt = stmt.order_by(QrUnit.created_at.desc(), QrUnit.id.desc()).limit(limit + 1)
        return [(row[0], row[1]) for row in db.execute(stmt).all()]

    @staticmethod
    def get_unit_with_batch(
        db: Session,
        ctx: TenantContext,
        *,
        unit_id: uuid.UUID,
        for_update: bool = False,
    ) -> tuple[QrUnit, Batch] | None:
        vis = CatalogRepository._unit_visibility_clause(ctx)
        stmt = (
            select(QrUnit, Batch)
            .join(Batch, Batch.id == QrUnit.batch_id)
            .where(vis, QrUnit.id == unit_id)
        )
        if for_update:
            stmt = stmt.with_for_update(of=QrUnit)
        row = db.execute(stmt).first()
        return (row[0], row[1]) if row is not None else None

    @staticmethod
    def get_unit_by_token_hash(
        db: Session,
        ctx: TenantContext,
        *,
        token_hash: str,
        key_version: int,
    ) -> tuple[QrUnit, Batch] | None:
        vis = CatalogRepository._unit_visibility_clause(ctx)
        row = db.execute(
            select(QrUnit, Batch)
            .join(Batch, Batch.id == QrUnit.batch_id)
            .where(
                vis,
                QrUnit.public_token_hash == token_hash,
                QrUnit.key_version == key_version,
            )
        ).first()
        return (row[0], row[1]) if row is not None else None

    @staticmethod
    def list_unit_history(
        db: Session,
        ctx: TenantContext,
        *,
        unit_id: uuid.UUID,
    ) -> list[UnitStatusEvent]:
        stmt = (
            select(UnitStatusEvent)
            .join(QrUnit, QrUnit.id == UnitStatusEvent.qr_unit_id)
            .where(
                UnitStatusEvent.qr_unit_id == unit_id,
                or_(
                    QrUnit.company_id == ctx.company_id,
                    UnitStatusEvent.company_id == ctx.company_id,
                ),
            )
            .order_by(UnitStatusEvent.created_at.asc(), UnitStatusEvent.id.asc())
        )
        return list(db.execute(stmt).scalars().all())

    @staticmethod
    def get_active_inventory_for_unit(
        db: Session,
        ctx: TenantContext,
        *,
        unit_id: uuid.UUID,
    ) -> Inventory | None:
        """Return currently ACTIVE inventory row for an owned unit when revoking (brand context)."""
        return db.execute(
            select(Inventory)
            .join(QrUnit, QrUnit.id == Inventory.qr_unit_id)
            .where(
                QrUnit.company_id == ctx.company_id,
                Inventory.qr_unit_id == unit_id,
                Inventory.status == InventoryStatus.ACTIVE,
            )
            .with_for_update(of=Inventory)
        ).scalar_one_or_none()

    @staticmethod
    def list_qr_jobs(
        db: Session,
        ctx: TenantContext,
        *,
        batch_id: uuid.UUID,
        limit: int,
        cursor: DecodedCursor | None,
    ) -> list[QrGenerationJob]:
        """List QR generation jobs belonging to a specific owned batch."""
        stmt = select(QrGenerationJob).where(
            QrGenerationJob.company_id == ctx.company_id,
            QrGenerationJob.batch_id == batch_id,
        )
        if cursor is not None:
            stmt = stmt.where(
                or_(
                    QrGenerationJob.created_at < cursor.sort_value,
                    and_(
                        QrGenerationJob.created_at == cursor.sort_value,
                        QrGenerationJob.id < cursor.row_id,
                    ),
                )
            )
        stmt = stmt.order_by(QrGenerationJob.created_at.desc(), QrGenerationJob.id.desc()).limit(
            limit + 1
        )
        return list(db.execute(stmt).scalars().all())

    @staticmethod
    def get_qr_job(
        db: Session,
        ctx: TenantContext,
        *,
        job_id: uuid.UUID,
        for_update: bool = False,
    ) -> QrGenerationJob | None:
        """Fetch an owned QR generation job scoped strictly to the active manufacturer."""
        stmt = select(QrGenerationJob).where(
            QrGenerationJob.company_id == ctx.company_id,
            QrGenerationJob.id == job_id,
        )
        if for_update:
            stmt = stmt.with_for_update()
        return db.execute(stmt).scalar_one_or_none()
