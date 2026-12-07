"""Retailer POS single-sale lock & sales ledger queries (PRD §4.5, api-spec §7.3–7.4)."""

import uuid
from datetime import UTC, date, datetime, time

from sqlalchemy.orm import Session

from productensure.core.config import Settings
from productensure.core.errors import AppError
from productensure.core.pagination import decode_cursor, encode_cursor
from productensure.core.tenancy import TenantContext
from productensure.models.audit import UnitStatusEvent
from productensure.models.catalog import Batch, Product
from productensure.models.enums import (
    ActorType,
    CompanyType,
    InventoryEventType,
    InventoryStatus,
    UnitAction,
    UnitStatus,
)
from productensure.models.supply_chain import InventoryEvent, Sale
from productensure.models.tenancy import Company
from productensure.repositories.sales_repo import SalesRepository
from productensure.schemas.custody import InventoryBatchInfo, InventoryBrandInfo
from productensure.schemas.sales import SaleProductInfo, SaleResponse
from productensure.services.partners import assert_brand_link_is_active
from productensure.services.qr_crypto import normalize_b2b_qr_input


def _serialize_sale(
    sale: Sale,
    *,
    batch: Batch,
    product: Product,
    brand: Company,
    sold_by_email: str | None,
) -> SaleResponse:
    return SaleResponse(
        id=sale.id,
        qr_unit_id=sale.qr_unit_id,
        sold_by=sale.sold_by,
        sold_by_email=sold_by_email,
        sold_at=sale.sold_at,
        brand=InventoryBrandInfo(id=brand.id, name=brand.name),
        batch=InventoryBatchInfo(
            id=batch.id,
            batch_number=batch.batch_number,
            exp_date=batch.exp_date,
        ),
        product=SaleProductInfo(
            id=product.id,
            name=product.name,
            sku=product.sku,
            pack_size=product.pack_size,
            mrp=f"{product.mrp:.2f}",
        ),
    )


def _normalize_date_bound(
    raw: str | datetime | date | None,
    *,
    field: str,
    end_of_day: bool,
) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=UTC) if raw.tzinfo is None else raw
    if isinstance(raw, date):
        return datetime.combine(raw, time.max if end_of_day else time.min, tzinfo=UTC)
    cleaned = raw.strip()
    if not cleaned:
        return None
    try:
        parsed_date = date.fromisoformat(cleaned)
        return datetime.combine(parsed_date, time.max if end_of_day else time.min, tzinfo=UTC)
    except ValueError:
        pass
    try:
        parsed_dt = datetime.fromisoformat(cleaned)
        return parsed_dt.replace(tzinfo=UTC) if parsed_dt.tzinfo is None else parsed_dt
    except ValueError as exc:
        raise AppError(
            "VALIDATION_FAILED",
            detail=f"Invalid date or timestamp for `{field}`.",
            errors=[{"field": field, "message": "Use YYYY-MM-DD or ISO-8601 timestamp."}],
        ) from exc


def create_sale(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    qr_code: str,
) -> SaleResponse:
    """Atomically validate, row-lock, and record an irreversible retailer POS sale (§7.3)."""
    if ctx.company_type != CompanyType.RETAILER:
        raise AppError("COMPANY_TYPE_FORBIDDEN")

    _, verified = normalize_b2b_qr_input(settings, qr_code)
    if verified is None:
        raise AppError("INVALID_CODE")

    locked = SalesRepository.get_and_lock_unit_for_sale(
        db,
        ctx,
        key_version=verified.key_version,
        token_hash=verified.token_hash,
    )
    if locked is None:
        raise AppError("UNIT_NOT_IN_INVENTORY")

    unit, batch, product, brand = locked
    if unit.current_holder_id != ctx.company_id:
        raise AppError("UNIT_NOT_IN_INVENTORY")

    brand_link = SalesRepository.get_brand_link(
        db,
        ctx,
        brand_company_id=unit.company_id,
    )
    assert_brand_link_is_active(brand_link)

    if unit.status == UnitStatus.SOLD:
        raise AppError("ALREADY_SOLD")
    if unit.status == UnitStatus.REVOKED or batch.revoked_at is not None:
        raise AppError("UNIT_REVOKED")
    if unit.status != UnitStatus.AT_RETAILER:
        raise AppError("UNIT_NOT_IN_INVENTORY")

    now = datetime.now(UTC)
    sale = Sale(
        id=uuid.uuid4(),
        retailer_id=ctx.company_id,
        qr_unit_id=unit.id,
        sold_by=ctx.user_id,
        sold_at=now,
    )
    SalesRepository.insert_sale_atomic(db, ctx, sale=sale)

    unit.status = UnitStatus.SOLD
    unit.current_shipment_id = None
    unit.updated_at = now
    db.add(
        UnitStatusEvent(
            id=uuid.uuid4(),
            qr_unit_id=unit.id,
            previous_status=UnitStatus.AT_RETAILER,
            new_status=UnitStatus.SOLD,
            action=UnitAction.SELL,
            actor_type=ActorType.USER,
            actor_user_id=ctx.user_id,
            company_id=ctx.company_id,
            created_at=now,
        )
    )

    inventory = SalesRepository.lock_inventory_row(db, ctx, unit_id=unit.id)
    if inventory is not None and inventory.status == InventoryStatus.ACTIVE:
        inventory.status = InventoryStatus.INACTIVE
        inventory.updated_at = now
        db.flush()
        db.add(
            InventoryEvent(
                id=uuid.uuid4(),
                inventory_id=inventory.id,
                company_id=ctx.company_id,
                event_type=InventoryEventType.SOLD,
                actor_user_id=ctx.user_id,
                created_at=now,
            )
        )

    db.flush()
    sold_by_email = SalesRepository.get_seller_email(db, ctx, user_id=ctx.user_id)
    return _serialize_sale(
        sale,
        batch=batch,
        product=product,
        brand=brand,
        sold_by_email=sold_by_email,
    )


def list_sales(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    dt_from: str | datetime | date | None,
    dt_to: str | datetime | date | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[SaleResponse], str | None]:
    """List paginated POS sales recorded by the active retailer company (§7.4)."""
    if ctx.company_type != CompanyType.RETAILER:
        raise AppError("COMPANY_TYPE_FORBIDDEN")

    from_ts = _normalize_date_bound(dt_from, field="from", end_of_day=False)
    to_ts = _normalize_date_bound(dt_to, field="to", end_of_day=True)
    if from_ts is not None and to_ts is not None and from_ts > to_ts:
        raise AppError(
            "VALIDATION_FAILED",
            detail="`from` must be earlier than or equal to `to`.",
            errors=[{"field": "from", "message": "Start bound must not exceed end bound."}],
        )

    filters = {
        "cid": str(ctx.company_id),
        "from": from_ts.isoformat() if from_ts else "",
        "to": to_ts.isoformat() if to_ts else "",
    }
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = SalesRepository.list_sales(
        db,
        ctx,
        from_ts=from_ts,
        to_ts=to_ts,
        limit=limit,
        cursor=decoded,
    )
    has_more = len(rows) > limit
    page_rows = rows[:limit]
    items = [
        _serialize_sale(
            sale,
            batch=batch,
            product=product,
            brand=brand,
            sold_by_email=seller_email,
        )
        for sale, batch, product, brand, seller_email in page_rows
    ]
    next_cursor = (
        encode_cursor(
            settings,
            sort_value=page_rows[-1][0].sold_at,
            row_id=page_rows[-1][0].id,
            filters=filters,
        )
        if has_more and page_rows
        else None
    )
    return items, next_cursor
