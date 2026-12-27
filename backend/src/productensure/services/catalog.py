"""Tenant-scoped product catalog, production batches, and unit inspection services."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from productensure.core.config import Settings
from productensure.core.errors import AppError
from productensure.core.pagination import decode_cursor, encode_cursor
from productensure.core.tenancy import TenantContext
from productensure.models.audit import UnitStatusEvent
from productensure.models.auth import User
from productensure.models.catalog import Batch, Product, QrUnit
from productensure.models.enums import (
    ActorType,
    CompanyType,
    InventoryEventType,
    InventoryStatus,
    UnitAction,
    UnitStatus,
)
from productensure.models.supply_chain import Inventory, InventoryEvent
from productensure.models.tenancy import Company
from productensure.repositories.catalog_repo import CatalogRepository
from productensure.schemas.catalog import (
    BatchResponse,
    ProductResponse,
    UnitDetailResponse,
    UnitResponse,
    UnitStatusEventResponse,
)
from productensure.services.audit import record_audit_log
from productensure.services.qr_crypto import parse_and_verify_qr_code


def _strip_or_none(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    return cleaned or None


def serialize_product(product: Product, category_name: str) -> ProductResponse:
    """Serialize ORM Product + Category name with decimal-string MRP."""
    return ProductResponse(
        id=product.id,
        category_id=product.category_id,
        category_name=category_name,
        sku=product.sku,
        name=product.name,
        pack_size=product.pack_size,
        mrp=f"{product.mrp:.2f}",
        description=product.description,
        consumer_helpline=product.consumer_helpline,
        created_at=product.created_at,
        updated_at=product.updated_at,
    )


def serialize_unit(
    unit: QrUnit,
    batch: Batch,
    *,
    hide_shipment_id: bool,
    today: date | None = None,
) -> UnitResponse:
    """Serialize `QrUnit` + `Batch` with runtime `effective_status` and `expired` (api-spec §4)."""
    ref_day = today or datetime.now(UTC).date()
    effective = UnitStatus.REVOKED if batch.revoked_at is not None else unit.status
    return UnitResponse(
        id=unit.id,
        batch_id=unit.batch_id,
        product_id=batch.product_id,
        status=unit.status,
        effective_status=effective,
        expired=batch.exp_date < ref_day,
        current_holder_id=unit.current_holder_id,
        current_shipment_id=None if hide_shipment_id else unit.current_shipment_id,
        key_version=unit.key_version,
        created_at=unit.created_at,
    )


def serialize_unit_detail(
    unit: QrUnit,
    batch: Batch,
    history: list[UnitStatusEvent],
    *,
    hide_shipment_id: bool,
    db: Session | None = None,
) -> UnitDetailResponse:
    """Serialize unit detail with resolved company and actor names when `db` is provided."""
    base = serialize_unit(unit, batch, hide_shipment_id=hide_shipment_id)
    company_map: dict[uuid.UUID, tuple[str, CompanyType]] = {}
    user_email_map: dict[uuid.UUID, str] = {}
    if db is not None:
        company_ids = {unit.current_holder_id, *(ev.company_id for ev in history)}
        if company_ids:
            for cid, cname, ctype in db.execute(
                select(Company.id, Company.name, Company.type).where(Company.id.in_(company_ids))
            ).all():
                company_map[cid] = (cname, ctype)
        user_ids = {ev.actor_user_id for ev in history if ev.actor_user_id is not None}
        if user_ids:
            for uid, uemail in db.execute(
                select(User.id, User.email).where(User.id.in_(user_ids))
            ).all():
                user_email_map[uid] = uemail

    holder_info = company_map.get(unit.current_holder_id)
    event_items: list[UnitStatusEventResponse] = []
    for ev in history:
        item = UnitStatusEventResponse.model_validate(ev)
        c_info = company_map.get(ev.company_id)
        if c_info is not None:
            item.company_name, item.company_type = c_info
        if ev.actor_user_id is not None:
            item.actor_email = user_email_map.get(ev.actor_user_id)
        event_items.append(item)

    return UnitDetailResponse(
        **base.model_dump(),
        current_holder_name=holder_info[0] if holder_info is not None else None,
        history=event_items,
    )


def apply_unit_revocation(
    db: Session,
    *,
    unit: QrUnit,
    batch: Batch,
    active_inventory: Inventory | None,
    actor_type: ActorType,
    actor_user_id: uuid.UUID,
    acting_company_id: uuid.UUID,
    reason: str,
) -> None:
    """Shared atomic unit revocation used by Manufacturer and Admin emergency routes."""
    clean_reason = reason.strip()
    if not clean_reason:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Revocation requires a non-empty reason.",
            errors=[{"field": "reason", "message": "Reason is required."}],
        )
    if unit.status == UnitStatus.REVOKED or batch.revoked_at is not None:
        raise AppError("ALREADY_REVOKED")

    now = datetime.now(UTC)
    prev_status = unit.status
    unit.status = UnitStatus.REVOKED
    unit.updated_at = now

    if active_inventory is not None:
        active_inventory.status = InventoryStatus.INACTIVE
        active_inventory.updated_at = now
        db.add(
            InventoryEvent(
                id=uuid.uuid4(),
                inventory_id=active_inventory.id,
                company_id=active_inventory.company_id,
                event_type=InventoryEventType.DAMAGED,
                actor_user_id=actor_user_id,
                created_at=now,
            )
        )

    db.add(
        UnitStatusEvent(
            id=uuid.uuid4(),
            qr_unit_id=unit.id,
            previous_status=prev_status,
            new_status=UnitStatus.REVOKED,
            action=UnitAction.REVOKE,
            actor_type=actor_type,
            actor_user_id=actor_user_id,
            company_id=acting_company_id,
            reason=clean_reason,
            created_at=now,
        )
    )
    record_audit_log(
        db,
        actor_user_id=actor_user_id,
        actor_type=actor_type,
        company_id=acting_company_id,
        action="UNIT_REVOKE",
        entity_type="qr_unit",
        entity_id=unit.id,
        previous_value={"status": prev_status.value},
        new_value={"status": UnitStatus.REVOKED.value},
        reason=clean_reason,
    )
    db.flush()


def list_products(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    q: str | None,
    sku: str | None,
    category_id: uuid.UUID | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[ProductResponse], str | None]:
    filters = {
        "cid": str(ctx.company_id),
        "q": q or "",
        "sku": sku or "",
        "cat": str(category_id) if category_id else "",
    }
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = CatalogRepository.list_products(
        db,
        ctx,
        q=q,
        sku=sku,
        category_id=category_id,
        limit=limit,
        cursor=decoded,
    )
    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = (
        encode_cursor(
            settings,
            sort_value=items[-1][0].created_at,
            row_id=items[-1][0].id,
            filters=filters,
        )
        if has_more and items
        else None
    )
    return [serialize_product(p, cname) for p, cname in items], next_cursor


def create_product(
    db: Session,
    ctx: TenantContext,
    *,
    category_id: uuid.UUID,
    sku: str,
    name: str,
    pack_size: str | None,
    mrp: Decimal,
    description: str | None,
    consumer_helpline: str | None,
) -> ProductResponse:
    clean_sku = sku.strip()
    if not clean_sku:
        raise AppError(
            "VALIDATION_FAILED",
            errors=[{"field": "sku", "message": "SKU cannot be blank."}],
        )
    cat = CatalogRepository.get_active_category(db, ctx, category_id=category_id)
    if cat is None:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Selected category is missing or inactive.",
            errors=[{"field": "category_id", "message": "Category is not active."}],
        )
    if CatalogRepository.get_product_by_sku(db, ctx, sku=clean_sku) is not None:
        raise AppError("SKU_EXISTS")

    now = datetime.now(UTC)
    product = Product(
        id=uuid.uuid4(),
        company_id=ctx.company_id,
        category_id=cat.id,
        sku=clean_sku,
        name=name.strip(),
        pack_size=_strip_or_none(pack_size),
        mrp=mrp.quantize(Decimal("0.01")),
        description=_strip_or_none(description),
        consumer_helpline=_strip_or_none(consumer_helpline),
        created_at=now,
        updated_at=now,
    )
    db.add(product)
    db.flush()
    return serialize_product(product, cat.name)


def get_product(
    db: Session, ctx: TenantContext, *, product_id: uuid.UUID
) -> ProductResponse:
    row = CatalogRepository.get_product_with_category(db, ctx, product_id=product_id)
    if row is None:
        raise AppError("NOT_FOUND")
    return serialize_product(row[0], row[1])


def update_product(
    db: Session,
    ctx: TenantContext,
    *,
    product_id: uuid.UUID,
    fields_set: set[str],
    category_id: uuid.UUID | None,
    sku: str | None,
    name: str | None,
    pack_size: str | None,
    mrp: Decimal | None,
    description: str | None,
    consumer_helpline: str | None,
) -> ProductResponse:
    row = CatalogRepository.get_product_with_category(
        db, ctx, product_id=product_id, for_update=True
    )
    if row is None:
        raise AppError("NOT_FOUND")
    product, cat_name = row

    if "category_id" in fields_set:
        if category_id is None:
            raise AppError(
                "VALIDATION_FAILED",
                errors=[{"field": "category_id", "message": "Category is required."}],
            )
        cat = CatalogRepository.get_active_category(db, ctx, category_id=category_id)
        if cat is None:
            raise AppError(
                "VALIDATION_FAILED",
                detail="Selected category is missing or inactive.",
                errors=[{"field": "category_id", "message": "Category is not active."}],
            )
        product.category_id = cat.id
        cat_name = cat.name

    if "sku" in fields_set:
        if sku is None or not sku.strip():
            raise AppError(
                "VALIDATION_FAILED",
                errors=[{"field": "sku", "message": "SKU cannot be blank."}],
            )
        clean_sku = sku.strip()
        if (
            CatalogRepository.get_product_by_sku(
                db, ctx, sku=clean_sku, exclude_product_id=product.id
            )
            is not None
        ):
            raise AppError("SKU_EXISTS")
        product.sku = clean_sku

    if "name" in fields_set:
        if name is None or len(name.strip()) < 2:
            raise AppError(
                "VALIDATION_FAILED",
                errors=[{"field": "name", "message": "Product name is required."}],
            )
        product.name = name.strip()

    if "pack_size" in fields_set:
        product.pack_size = _strip_or_none(pack_size)
    if "mrp" in fields_set:
        if mrp is None:
            raise AppError(
                "VALIDATION_FAILED",
                errors=[{"field": "mrp", "message": "MRP is required."}],
            )
        product.mrp = mrp.quantize(Decimal("0.01"))
    if "description" in fields_set:
        product.description = _strip_or_none(description)
    if "consumer_helpline" in fields_set:
        product.consumer_helpline = _strip_or_none(consumer_helpline)

    product.updated_at = datetime.now(UTC)
    db.commit()
    return serialize_product(product, cat_name)


def delete_product(db: Session, ctx: TenantContext, *, product_id: uuid.UUID) -> None:
    row = CatalogRepository.get_product_with_category(
        db, ctx, product_id=product_id, for_update=True
    )
    if row is None:
        raise AppError("NOT_FOUND")
    if CatalogRepository.has_product_batches(db, ctx, product_id=product_id):
        raise AppError("HAS_BATCHES")
    db.delete(row[0])
    db.commit()


def list_batches(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    product_id: uuid.UUID | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[BatchResponse], str | None]:
    filters = {"cid": str(ctx.company_id), "pid": str(product_id) if product_id else ""}
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = CatalogRepository.list_batches(
        db, ctx, product_id=product_id, limit=limit, cursor=decoded
    )
    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = (
        encode_cursor(
            settings,
            sort_value=items[-1].created_at,
            row_id=items[-1].id,
            filters=filters,
        )
        if has_more and items
        else None
    )
    return [BatchResponse.model_validate(b) for b in items], next_cursor


def create_batch(
    db: Session,
    ctx: TenantContext,
    *,
    product_id: uuid.UUID,
    batch_number: str,
    mfg_date: date,
    exp_date: date,
    total_units: int,
) -> BatchResponse:
    product_row = CatalogRepository.get_product_with_category(db, ctx, product_id=product_id)
    if product_row is None:
        raise AppError("NOT_FOUND", detail="Product not found for this organization.")

    clean_batch_no = batch_number.strip()
    if not clean_batch_no:
        raise AppError(
            "VALIDATION_FAILED",
            errors=[{"field": "batch_number", "message": "Batch number cannot be blank."}],
        )
    today = datetime.now(UTC).date()
    if mfg_date > today:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Manufacturing date cannot be in the future.",
            errors=[
                {"field": "mfg_date", "message": "Manufacturing date must be on or before today."}
            ],
        )
    if exp_date < mfg_date:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Expiry date must be on or after manufacturing date.",
            errors=[{"field": "exp_date", "message": "Expiry date must be on or after mfg_date."}],
        )
    if (
        CatalogRepository.get_batch_by_number(
            db, ctx, product_id=product_id, batch_number=clean_batch_no
        )
        is not None
    ):
        raise AppError("BATCH_EXISTS")

    now = datetime.now(UTC)
    batch = Batch(
        id=uuid.uuid4(),
        company_id=ctx.company_id,
        product_id=product_id,
        batch_number=clean_batch_no,
        mfg_date=mfg_date,
        exp_date=exp_date,
        total_units=total_units,
        generated_units=0,
        created_at=now,
    )
    db.add(batch)
    db.flush()
    return BatchResponse.model_validate(batch)


def get_batch(db: Session, ctx: TenantContext, *, batch_id: uuid.UUID) -> BatchResponse:
    batch = CatalogRepository.get_batch(db, ctx, batch_id=batch_id)
    if batch is None:
        raise AppError("NOT_FOUND")
    return BatchResponse.model_validate(batch)


def revoke_batch(
    db: Session,
    ctx: TenantContext,
    *,
    batch_id: uuid.UUID,
    reason: str,
) -> BatchResponse:
    """Revoke entire batch on one row + audit log; zero `unit_status_events` rows (PRD §3.1)."""
    clean_reason = reason.strip()
    if not clean_reason:
        raise AppError(
            "VALIDATION_FAILED",
            errors=[{"field": "reason", "message": "Reason is required."}],
        )
    batch = CatalogRepository.get_batch(db, ctx, batch_id=batch_id, for_update=True)
    if batch is None:
        raise AppError("NOT_FOUND")
    if batch.revoked_at is not None:
        raise AppError("ALREADY_REVOKED")

    now = datetime.now(UTC)
    batch.revoked_at = now
    batch.revoked_by = ctx.user_id
    batch.revoked_reason = clean_reason

    record_audit_log(
        db,
        actor_user_id=ctx.user_id,
        actor_type=ActorType.USER,
        company_id=ctx.company_id,
        action="BATCH_REVOKE",
        entity_type="batch",
        entity_id=batch.id,
        previous_value={"revoked_at": None},
        new_value={"revoked_at": now.isoformat(), "revoked_reason": clean_reason},
        reason=clean_reason,
    )
    db.flush()
    return BatchResponse.model_validate(batch)


def list_units(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    batch_id: uuid.UUID | None,
    status: UnitStatus | None,
    unpacked_only: bool = False,
    limit: int,
    cursor: str | None,
) -> tuple[list[UnitResponse], str | None]:
    filters = {
        "cid": str(ctx.company_id),
        "type": ctx.company_type.value,
        "bid": str(batch_id) if batch_id else "",
        "st": status.value if status else "",
        "unp": "1" if unpacked_only else "",
    }
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = CatalogRepository.list_units(
        db,
        ctx,
        batch_id=batch_id,
        status=status,
        unpacked_only=unpacked_only,
        limit=limit,
        cursor=decoded,
    )
    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = (
        encode_cursor(
            settings,
            sort_value=items[-1][0].created_at,
            row_id=items[-1][0].id,
            filters=filters,
        )
        if has_more and items
        else None
    )
    hide_shipment = ctx.company_type != CompanyType.MANUFACTURER
    return [serialize_unit(u, b, hide_shipment_id=hide_shipment) for u, b in items], next_cursor


def get_unit_detail(
    db: Session,
    ctx: TenantContext,
    *,
    unit_id: uuid.UUID,
) -> UnitDetailResponse:
    row = CatalogRepository.get_unit_with_batch(db, ctx, unit_id=unit_id)
    if row is None:
        raise AppError("NOT_FOUND")
    unit, batch = row
    history = CatalogRepository.list_unit_history(db, ctx, unit_id=unit.id)
    return serialize_unit_detail(
        unit,
        batch,
        history,
        hide_shipment_id=(ctx.company_type != CompanyType.MANUFACTURER),
        db=db,
    )


def lookup_unit_by_qr(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    qr_code: str,
) -> UnitResponse:
    parsed = parse_and_verify_qr_code(settings, qr_code)
    if parsed is None:
        raise AppError("INVALID_CODE")

    row = CatalogRepository.get_unit_by_token_hash(
        db, ctx, token_hash=parsed.token_hash, key_version=parsed.key_version
    )
    if row is None:
        raise AppError("NOT_FOUND")
    unit, batch = row
    return serialize_unit(
        unit,
        batch,
        hide_shipment_id=(ctx.company_type != CompanyType.MANUFACTURER),
    )


def revoke_unit(
    db: Session,
    ctx: TenantContext,
    *,
    unit_id: uuid.UUID,
    reason: str,
) -> UnitResponse:
    row = CatalogRepository.get_unit_with_batch(db, ctx, unit_id=unit_id, for_update=True)
    if row is None:
        raise AppError("NOT_FOUND")
    unit, batch = row
    active_inv = CatalogRepository.get_active_inventory_for_unit(db, ctx, unit_id=unit.id)
    apply_unit_revocation(
        db,
        unit=unit,
        batch=batch,
        active_inventory=active_inv,
        actor_type=ActorType.USER,
        actor_user_id=ctx.user_id,
        acting_company_id=ctx.company_id,
        reason=reason,
    )
    return serialize_unit(unit, batch, hide_shipment_id=False)
