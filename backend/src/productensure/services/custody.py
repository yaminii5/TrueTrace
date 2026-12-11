"""Multi-tier supply chain custody, dispatch/accept/cancel, missing resolution & Stock 360°."""

import uuid
from datetime import UTC, date, datetime, time
from typing import Literal

from sqlalchemy.orm import Session

from productensure.core.config import Settings
from productensure.core.errors import AppError
from productensure.core.pagination import decode_cursor, encode_cursor
from productensure.core.tenancy import TenantContext
from productensure.models.audit import UnitStatusEvent
from productensure.models.catalog import Batch, QrUnit
from productensure.models.enums import (
    COMPANY_TIER_RANK,
    ActorType,
    AlertStatus,
    AlertType,
    CompanyStatus,
    CompanyType,
    Confidence,
    InventoryEventType,
    InventoryStatus,
    MissingResolution,
    RejectionReason,
    Severity,
    ShipmentItemStatus,
    ShipmentStatus,
    UnitAction,
    UnitStatus,
)
from productensure.models.supply_chain import (
    Inventory,
    InventoryEvent,
    Shipment,
    ShipmentItem,
    ShipmentScanRejection,
)
from productensure.models.tenancy import Company
from productensure.models.verification import FraudAlert
from productensure.repositories.custody_repo import CustodyRepository
from productensure.schemas.custody import (
    AcceptShipmentItemResult,
    AcceptShipmentResponse,
    AcceptSummaryResponse,
    CustodyBatchOption,
    CustodyTrackResponse,
    InTransitLeg,
    InventoryBatchInfo,
    InventoryBrandInfo,
    InventoryItemResponse,
    InventoryProductInfo,
    InventorySummaryResponse,
    RejectedScanResponse,
    ResolveMissingResponse,
    ShipmentDetailResponse,
    ShipmentItemResponse,
    ShipmentParty,
    ShipmentRejectionResponse,
    ShipmentResponse,
    StageBatchProgress,
    Stock360Response,
)
from productensure.services.audit import record_audit_log
from productensure.services.partners import assert_brand_link_is_active
from productensure.services.qr_crypto import VerifiedQrCode, normalize_b2b_qr_input

MAX_SHIPMENT_ITEMS = 5000


def _party(co: Company) -> ShipmentParty:
    return ShipmentParty(id=co.id, name=co.name, type=co.type)


def serialize_shipment(
    shipment: Shipment,
    companies: dict[uuid.UUID, Company],
) -> ShipmentResponse:
    """Serialize ORM `Shipment` paired with resolved party summaries."""
    return ShipmentResponse(
        id=shipment.id,
        brand=_party(companies[shipment.brand_company_id]),
        sender=_party(companies[shipment.sender_company_id]),
        receiver=_party(companies[shipment.receiver_company_id]),
        status=shipment.status,
        expected_qty=shipment.expected_qty,
        accepted_qty=shipment.accepted_qty,
        missing_qty=shipment.missing_qty,
        dispatched_at=shipment.dispatched_at,
        dispatched_by=shipment.dispatched_by,
        accepted_at=shipment.accepted_at,
        accepted_by=shipment.accepted_by,
        cancelled_at=shipment.cancelled_at,
        created_at=shipment.created_at,
    )


def get_stock_360(
    db: Session,
    ctx: TenantContext,
    *,
    product_id: uuid.UUID | None,
    batch_id: uuid.UUID | None,
) -> Stock360Response:
    """Compute live 5-tier brand custody distribution (`GET /api/v1/stock-360`, §3.10)."""
    if product_id is not None:
        prod = CustodyRepository.get_owned_product(db, ctx, product_id=product_id)
        if prod is None:
            raise AppError("NOT_FOUND")
    if batch_id is not None:
        batch = CustodyRepository.get_batch_any(db, ctx, batch_id=batch_id)
        if batch is None or batch.company_id != ctx.company_id:
            raise AppError("NOT_FOUND")
        if product_id is not None and batch.product_id != product_id:
            raise AppError("NOT_FOUND")

    aggregates = CustodyRepository.get_stock_360_aggregates(
        db, ctx, product_id=product_id, batch_id=batch_id
    )

    counts = {
        "manufactured": 0,
        "in_transit": 0,
        "at_distributor": 0,
        "at_supplier": 0,
        "at_dealer": 0,
        "at_retailer": 0,
        "sold": 0,
        "missing": 0,
        "revoked": 0,
    }
    for status, batch_revoked, holder_type, qty in aggregates:
        if batch_revoked or status == UnitStatus.REVOKED:
            counts["revoked"] += qty
        elif status == UnitStatus.MANUFACTURED:
            counts["manufactured"] += qty
        elif status == UnitStatus.IN_TRANSIT:
            counts["in_transit"] += qty
        elif status == UnitStatus.IN_CUSTODY:
            if holder_type == CompanyType.DISTRIBUTOR:
                counts["at_distributor"] += qty
            elif holder_type == CompanyType.SUPPLIER:
                counts["at_supplier"] += qty
            elif holder_type == CompanyType.DEALER:
                counts["at_dealer"] += qty
        elif status == UnitStatus.AT_RETAILER:
            counts["at_retailer"] += qty
        elif status == UnitStatus.SOLD:
            counts["sold"] += qty
        elif status == UnitStatus.MISSING:
            counts["missing"] += qty

    raw_legs = CustodyRepository.get_in_transit_legs(
        db,
        brand_company_id=ctx.company_id,
        product_id=product_id,
        batch_id=batch_id,
    )
    brand_batch_agg = CustodyRepository.get_brand_stage_batch_aggregates(
        db,
        ctx,
        product_id=product_id,
        batch_id=batch_id,
    )
    total = sum(counts.values())
    return Stock360Response(
        brand_company_id=ctx.company_id,
        total_units=total,
        manufactured=counts["manufactured"],
        in_transit=counts["in_transit"],
        at_distributor=counts["at_distributor"],
        at_supplier=counts["at_supplier"],
        at_dealer=counts["at_dealer"],
        at_retailer=counts["at_retailer"],
        sold=counts["sold"],
        missing=counts["missing"],
        revoked=counts["revoked"],
        in_transit_legs=_to_in_transit_legs(raw_legs),
        stage_batches=_build_brand_stage_batches(brand_batch_agg),
    )


_TIER_FIELD_MAP: dict[CompanyType, str] = {
    CompanyType.MANUFACTURER: "manufacturer",
    CompanyType.DISTRIBUTOR: "distributor",
    CompanyType.SUPPLIER: "supplier",
    CompanyType.DEALER: "dealer",
    CompanyType.RETAILER: "retailer",
}


def _to_in_transit_legs(
    rows: list[tuple[CompanyType, CompanyType, int]],
) -> list[InTransitLeg]:
    """Convert `(sender_type, receiver_type, qty)` rows into `InTransitLeg` models."""
    legs: list[InTransitLeg] = []
    for sender_type, receiver_type, qty in rows:
        from_tier = _TIER_FIELD_MAP.get(sender_type)
        to_tier = _TIER_FIELD_MAP.get(receiver_type)
        if from_tier is not None and to_tier is not None and qty > 0:
            legs.append(InTransitLeg(from_tier=from_tier, to_tier=to_tier, quantity=qty))
    return legs


_STAGE_ORDER: tuple[str, ...] = (
    "manufacturer",
    "distributor",
    "supplier",
    "dealer",
    "retailer",
    "customer",
)


def _build_brand_stage_batches(agg: dict[str, object]) -> list[StageBatchProgress]:
    """Build per-stage, per-batch dispatched/total progress for a brand."""
    batches: list[tuple[uuid.UUID, str, int]] = agg.get("batches", [])  # type: ignore[assignment]
    ship_rows: list[tuple[CompanyType, CompanyType, ShipmentStatus, uuid.UUID, str, int]] = agg.get(
        "shipment_rows", []
    )  # type: ignore[assignment]
    sale_rows: list[tuple[uuid.UUID, str, int]] = agg.get("sale_rows", [])  # type: ignore[assignment]

    batch_numbers: dict[uuid.UUID, str] = {bid: bnum for bid, bnum, _ in batches}
    batch_totals: dict[uuid.UUID, int] = {bid: total for bid, _, total in batches}
    sold_by_batch: dict[uuid.UUID, int] = {}
    for bid, bnum, qty in sale_rows:
        batch_numbers.setdefault(bid, bnum)
        sold_by_batch[bid] = sold_by_batch.get(bid, 0) + qty

    accepted_statuses = (ShipmentStatus.RECEIVED, ShipmentStatus.RECEIVED_WITH_DISCREPANCY)
    received_by_stage_batch: dict[tuple[str, uuid.UUID], int] = {}
    dispatched_by_stage_batch: dict[tuple[str, uuid.UUID], int] = {}

    for sender_type, receiver_type, status, bid, bnum, qty in ship_rows:
        batch_numbers.setdefault(bid, bnum)
        sender_stage = _TIER_FIELD_MAP.get(sender_type)
        receiver_stage = _TIER_FIELD_MAP.get(receiver_type)
        if sender_stage is not None:
            dispatched_by_stage_batch[(sender_stage, bid)] = (
                dispatched_by_stage_batch.get((sender_stage, bid), 0) + qty
            )
        if receiver_stage is not None and status in accepted_statuses:
            received_by_stage_batch[(receiver_stage, bid)] = (
                received_by_stage_batch.get((receiver_stage, bid), 0) + qty
            )

    result: list[StageBatchProgress] = []
    ordered_batch_ids = [bid for bid, _, _ in batches] + [
        bid for bid in batch_numbers if bid not in batch_totals
    ]
    for stage in _STAGE_ORDER:
        for bid in ordered_batch_ids:
            bnum = batch_numbers[bid]
            if stage == "manufacturer":
                total_u = batch_totals.get(bid, 0)
                disp_u = dispatched_by_stage_batch.get(("manufacturer", bid), 0)
            elif stage == "customer":
                sold_u = sold_by_batch.get(bid, 0)
                total_u = sold_u
                disp_u = sold_u
            elif stage == "retailer":
                total_u = received_by_stage_batch.get(("retailer", bid), 0)
                disp_u = sold_by_batch.get(bid, 0)
            else:
                total_u = received_by_stage_batch.get((stage, bid), 0)
                disp_u = dispatched_by_stage_batch.get((stage, bid), 0)

            if total_u > 0 or disp_u > 0:
                result.append(
                    StageBatchProgress(
                        stage=stage,
                        batch_id=bid,
                        batch_number=bnum,
                        dispatched_units=disp_u,
                        total_units=total_u,
                    )
                )
    return result


def _build_holder_stage_batches(
    ctx: TenantContext,
    agg: dict[str, object],
) -> list[StageBatchProgress]:
    """Build tenant-scoped per-stage, per-batch dispatched/total progress."""
    held_rows: list[tuple[uuid.UUID, str, int]] = agg.get("held_rows", [])  # type: ignore[assignment]
    incoming_rows: list[tuple[CompanyType, uuid.UUID, str, int]] = agg.get(
        "incoming_rows", []
    )  # type: ignore[assignment]
    outgoing_rows: list[tuple[CompanyType, ShipmentStatus, uuid.UUID, str, int]] = agg.get(
        "outgoing_rows", []
    )  # type: ignore[assignment]
    sale_rows: list[tuple[uuid.UUID, str, int]] = agg.get("sale_rows", [])  # type: ignore[assignment]

    own_stage = _TIER_FIELD_MAP.get(ctx.company_type)
    accepted_statuses = (ShipmentStatus.RECEIVED, ShipmentStatus.RECEIVED_WITH_DISCREPANCY)

    batch_numbers: dict[uuid.UUID, str] = {}
    totals: dict[tuple[str, uuid.UUID], int] = {}
    dispatched: dict[tuple[str, uuid.UUID], int] = {}
    held_by_batch: dict[uuid.UUID, int] = {}
    outgoing_total_by_batch: dict[uuid.UUID, int] = {}

    for bid, bnum, qty in held_rows:
        batch_numbers[bid] = bnum
        held_by_batch[bid] = held_by_batch.get(bid, 0) + qty

    for sender_type, bid, bnum, qty in incoming_rows:
        batch_numbers.setdefault(bid, bnum)
        sender_stage = _TIER_FIELD_MAP.get(sender_type)
        if sender_stage is not None:
            totals[(sender_stage, bid)] = totals.get((sender_stage, bid), 0) + qty
            dispatched[(sender_stage, bid)] = dispatched.get((sender_stage, bid), 0) + qty
        if own_stage is not None:
            totals[(own_stage, bid)] = totals.get((own_stage, bid), 0) + qty

    for receiver_type, status, bid, bnum, qty in outgoing_rows:
        batch_numbers.setdefault(bid, bnum)
        outgoing_total_by_batch[bid] = outgoing_total_by_batch.get(bid, 0) + qty
        if own_stage is not None:
            dispatched[(own_stage, bid)] = dispatched.get((own_stage, bid), 0) + qty
        if status in accepted_statuses:
            receiver_stage = _TIER_FIELD_MAP.get(receiver_type)
            if receiver_stage is not None:
                totals[(receiver_stage, bid)] = totals.get((receiver_stage, bid), 0) + qty

    if ctx.company_type == CompanyType.RETAILER:
        for bid, bnum, qty in sale_rows:
            batch_numbers.setdefault(bid, bnum)
            outgoing_total_by_batch[bid] = outgoing_total_by_batch.get(bid, 0) + qty
            if own_stage is not None:
                dispatched[(own_stage, bid)] = dispatched.get((own_stage, bid), 0) + qty
            totals[("customer", bid)] = totals.get(("customer", bid), 0) + qty
            dispatched[("customer", bid)] = dispatched.get(("customer", bid), 0) + qty

    if own_stage is not None:
        for bid in batch_numbers:
            min_total = held_by_batch.get(bid, 0) + outgoing_total_by_batch.get(bid, 0)
            if min_total > totals.get((own_stage, bid), 0):
                totals[(own_stage, bid)] = min_total

    result: list[StageBatchProgress] = []
    for stage in _STAGE_ORDER:
        for bid, bnum in batch_numbers.items():
            total_u = totals.get((stage, bid), 0)
            disp_u = dispatched.get((stage, bid), 0)
            if total_u > 0 or disp_u > 0:
                result.append(
                    StageBatchProgress(
                        stage=stage,
                        batch_id=bid,
                        batch_number=bnum,
                        dispatched_units=disp_u,
                        total_units=total_u,
                    )
                )
    return result


def get_custody_track(
    db: Session,
    ctx: TenantContext,
    *,
    batch_id: uuid.UUID | None = None,
    all_batches: bool = False,
) -> CustodyTrackResponse:
    """Compute live tenant-scoped canonical custody track counts for any supply chain tier."""
    batch_rows, latest_batch_id = CustodyRepository.get_custody_track_batches(db, ctx)
    batches = [CustodyBatchOption(batch_id=bid, batch_number=bnum) for bid, bnum in batch_rows]
    effective_batch_id = (
        None if all_batches else (batch_id if batch_id is not None else latest_batch_id)
    )

    if ctx.company_type == CompanyType.MANUFACTURER:
        s360 = get_stock_360(db, ctx, product_id=None, batch_id=effective_batch_id)
        return CustodyTrackResponse(
            company_id=ctx.company_id,
            company_type=ctx.company_type,
            manufacturer=s360.manufactured,
            distributor=s360.at_distributor,
            supplier=s360.at_supplier,
            dealer=s360.at_dealer,
            retailer=s360.at_retailer,
            customer=s360.sold,
            in_transit=s360.in_transit,
            total_units=s360.total_units,
            selected_batch_id=effective_batch_id,
            batches=batches,
            in_transit_legs=s360.in_transit_legs,
            stage_batches=s360.stage_batches,
        )

    agg = CustodyRepository.get_holder_custody_track_aggregates(
        db, ctx, batch_id=effective_batch_id
    )
    tier_counts: dict[str, int] = {
        "manufacturer": 0,
        "distributor": 0,
        "supplier": 0,
        "dealer": 0,
        "retailer": 0,
    }
    incoming_rows: list[tuple[CompanyType, int]] = agg["incoming_by_sender"]  # type: ignore[assignment]
    outgoing_rows: list[tuple[CompanyType, int]] = agg["outgoing_by_receiver"]  # type: ignore[assignment]
    held_qty = int(agg["held_qty"])  # type: ignore[arg-type]
    in_transit_qty = int(agg["in_transit_qty"])  # type: ignore[arg-type]
    sold_qty = int(agg["sold_qty"])  # type: ignore[arg-type]

    for sender_type, qty in incoming_rows:
        field = _TIER_FIELD_MAP.get(sender_type)
        if field is not None:
            tier_counts[field] += qty

    for receiver_type, qty in outgoing_rows:
        field = _TIER_FIELD_MAP.get(receiver_type)
        if field is not None:
            tier_counts[field] += qty

    own_field = _TIER_FIELD_MAP.get(ctx.company_type)
    if own_field is not None:
        tier_counts[own_field] = held_qty

    customer_qty = sold_qty if ctx.company_type == CompanyType.RETAILER else 0
    outgoing_total = sum(qty for _, qty in outgoing_rows)
    total_units = held_qty + outgoing_total + customer_qty
    raw_legs: list[tuple[CompanyType, CompanyType, int]] = agg.get("in_transit_legs", [])  # type: ignore[assignment]
    holder_batch_agg = CustodyRepository.get_holder_stage_batch_aggregates(
        db, ctx, batch_id=effective_batch_id
    )

    return CustodyTrackResponse(
        company_id=ctx.company_id,
        company_type=ctx.company_type,
        manufacturer=tier_counts["manufacturer"],
        distributor=tier_counts["distributor"],
        supplier=tier_counts["supplier"],
        dealer=tier_counts["dealer"],
        retailer=tier_counts["retailer"],
        customer=customer_qty,
        in_transit=in_transit_qty,
        total_units=total_units,
        selected_batch_id=effective_batch_id,
        batches=batches,
        in_transit_legs=_to_in_transit_legs(raw_legs),
        stage_batches=_build_holder_stage_batches(ctx, holder_batch_agg),
    )


def list_shipments(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    status: ShipmentStatus | None,
    direction: Literal["incoming", "outgoing"] | None,
    brand_id: uuid.UUID | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[ShipmentResponse], str | None]:
    """List tenant-visible shipments ordered `created_at DESC, id DESC` (§6.1)."""
    filters = {
        "cid": str(ctx.company_id),
        "st": status.value if status else "",
        "dir": direction or "",
        "bid": str(brand_id) if brand_id else "",
    }
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = CustodyRepository.list_shipments(
        db,
        ctx,
        status=status,
        direction=direction,
        brand_id=brand_id,
        limit=limit,
        cursor=decoded,
    )
    has_more = len(rows) > limit
    items = rows[:limit]
    company_ids: set[uuid.UUID] = set()
    for s in items:
        company_ids.update((s.brand_company_id, s.sender_company_id, s.receiver_company_id))
    companies = CustodyRepository.get_companies_by_ids(db, ctx, company_ids=company_ids)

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
    return [serialize_shipment(s, companies) for s in items], next_cursor


def get_shipment_detail(
    db: Session,
    ctx: TenantContext,
    *,
    shipment_id: uuid.UUID,
) -> ShipmentDetailResponse:
    """Fetch shipment header & `qr_unit_id`-ordered items visible to party (§6.3)."""
    shipment = CustodyRepository.get_shipment_for_party(db, ctx, shipment_id=shipment_id)
    if shipment is None:
        raise AppError("NOT_FOUND")
    companies = CustodyRepository.get_companies_by_ids(
        db,
        ctx,
        company_ids={
            shipment.brand_company_id,
            shipment.sender_company_id,
            shipment.receiver_company_id,
        },
    )
    items = CustodyRepository.list_shipment_items(db, ctx, shipment_id=shipment.id)
    base = serialize_shipment(shipment, companies)
    return ShipmentDetailResponse(
        **base.model_dump(),
        items=[
            ShipmentItemResponse(
                qr_unit_id=it.qr_unit_id,
                status=it.status,
                resolution=it.resolution,
                resolved_at=it.resolved_at,
                resolved_by=it.resolved_by,
            )
            for it in items
        ],
    )


def _check_sender_and_receiver_brand_links(
    db: Session,
    ctx: TenantContext,
    *,
    brand_company_id: uuid.UUID,
    receiver_company_id: uuid.UUID,
) -> None:
    if ctx.company_type != CompanyType.MANUFACTURER:
        sender_link = CustodyRepository.get_brand_link(
            db, ctx, brand_company_id=brand_company_id, partner_company_id=ctx.company_id
        )
        assert_brand_link_is_active(sender_link)
    receiver_link = CustodyRepository.get_brand_link(
        db, ctx, brand_company_id=brand_company_id, partner_company_id=receiver_company_id
    )
    assert_brand_link_is_active(receiver_link)


def create_shipment(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    receiver_company_id: uuid.UUID,
    qr_codes: list[str] | None,
    batch_id: uuid.UUID | None,
    count: int | None,
) -> ShipmentDetailResponse:
    """Dispatch units strictly downstream via `qr_codes[]` or `batch_id + count` (§6.2)."""
    if ctx.company_type == CompanyType.RETAILER:
        raise AppError("INVALID_TIER_DIRECTION", detail="Retailers cannot dispatch shipments.")

    using_qr = qr_codes is not None
    using_batch = batch_id is not None or count is not None
    if using_qr == using_batch:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Provide exactly one of qr_codes or batch_id + count.",
            errors=[{"field": "body", "message": "Specify either qr_codes or batch_id + count."}],
        )

    parsed_qr_entries: list[tuple[str, VerifiedQrCode | None]] = []
    if using_qr:
        assert qr_codes is not None
        if not qr_codes or len(qr_codes) > MAX_SHIPMENT_ITEMS:
            raise AppError(
                "VALIDATION_FAILED",
                errors=[
                    {
                        "field": "qr_codes",
                        "message": f"Provide between 1 and {MAX_SHIPMENT_ITEMS} QR codes.",
                    }
                ],
            )
        seen_norms: set[str] = set()
        for idx, raw in enumerate(qr_codes):
            if not raw.strip() or len(raw.strip()) > 200:
                raise AppError(
                    "VALIDATION_FAILED",
                    errors=[
                        {
                            "field": f"qr_codes.{idx}",
                            "message": "QR code must be 1 to 200 non-blank characters.",
                        }
                    ],
                )
            norm, verified = normalize_b2b_qr_input(settings, raw)
            if norm in seen_norms:
                raise AppError(
                    "VALIDATION_FAILED",
                    detail="Duplicate QR codes are not allowed in dispatch.",
                    errors=[{"field": f"qr_codes.{idx}", "message": "Duplicate QR code."}],
                )
            seen_norms.add(norm)
            parsed_qr_entries.append((norm, verified))
    else:
        if batch_id is None or count is None or count < 1 or count > MAX_SHIPMENT_ITEMS:
            raise AppError(
                "VALIDATION_FAILED",
                errors=[
                    {
                        "field": "count",
                        "message": f"count must be between 1 and {MAX_SHIPMENT_ITEMS}.",
                    }
                ],
            )

    receiver = CustodyRepository.get_company(db, ctx, company_id=receiver_company_id)
    if receiver is None or receiver.status != CompanyStatus.ACTIVE:
        raise AppError("RECEIVER_NOT_ACTIVE")
    if COMPANY_TIER_RANK[ctx.company_type] >= COMPANY_TIER_RANK[receiver.type]:
        raise AppError("INVALID_TIER_DIRECTION")

    expected_status = (
        UnitStatus.MANUFACTURED
        if ctx.company_type == CompanyType.MANUFACTURER
        else UnitStatus.IN_CUSTODY
    )
    units_to_dispatch: list[QrUnit] = []
    brand_company_id: uuid.UUID

    if using_qr:
        token_pairs = [(v.key_version, v.token_hash) for _, v in parsed_qr_entries if v is not None]
        locked_rows = CustodyRepository.find_and_lock_units_by_tokens(
            db, ctx, pairs=token_pairs, for_update=True
        )
        matched_brands = {u.company_id for u, _ in locked_rows}
        if len(matched_brands) > 1:
            raise AppError("MIXED_BRAND_SHIPMENT")

        by_key: dict[tuple[int, str], tuple[QrUnit, Batch]] = {
            (u.key_version, u.public_token_hash): (u, b) for u, b in locked_rows
        }

        # Check brand links upfront when all matched units belong to sender & one brand
        if len(matched_brands) == 1 and any(
            u.current_holder_id == ctx.company_id for u, _ in locked_rows
        ):
            single_brand = next(iter(matched_brands))
            _check_sender_and_receiver_brand_links(
                db, ctx, brand_company_id=single_brand, receiver_company_id=receiver.id
            )

        unavailable: list[int] = []
        selected: list[QrUnit] = []
        for idx, (_, verified) in enumerate(parsed_qr_entries):
            if verified is None:
                unavailable.append(idx)
                continue
            row = by_key.get((verified.key_version, verified.token_hash))
            if row is None:
                unavailable.append(idx)
                continue
            unit, batch = row
            if (
                batch.revoked_at is not None
                or unit.current_holder_id != ctx.company_id
                or unit.current_shipment_id is not None
                or unit.status != expected_status
            ):
                unavailable.append(idx)
                continue
            selected.append(unit)

        if unavailable:
            raise AppError("UNITS_NOT_AVAILABLE", extra={"unavailable": unavailable})

        brand_company_id = selected[0].company_id
        _check_sender_and_receiver_brand_links(
            db, ctx, brand_company_id=brand_company_id, receiver_company_id=receiver.id
        )
        units_to_dispatch = sorted(selected, key=lambda u: u.id)
    else:
        assert batch_id is not None and count is not None
        batch_row = CustodyRepository.get_batch_any(db, ctx, batch_id=batch_id, for_update=True)
        if batch_row is None:
            raise AppError("NOT_FOUND")
        if (
            ctx.company_type == CompanyType.MANUFACTURER
            and batch_row.company_id != ctx.company_id
        ):
            raise AppError("NOT_FOUND")

        brand_company_id = batch_row.company_id
        _check_sender_and_receiver_brand_links(
            db, ctx, brand_company_id=brand_company_id, receiver_company_id=receiver.id
        )
        if batch_row.revoked_at is not None:
            raise AppError("INSUFFICIENT_UNITS", extra={"available": 0})

        candidate_ids = CustodyRepository.pick_oldest_held_unit_ids(
            db, ctx, batch_id=batch_row.id, expected_status=expected_status, limit=count
        )
        if len(candidate_ids) < count:
            available = CustodyRepository.count_held_available_in_batch(
                db, ctx, batch_id=batch_row.id, expected_status=expected_status
            )
            raise AppError("INSUFFICIENT_UNITS", extra={"available": available})

        locked = CustodyRepository.lock_units_with_batches_by_ids(
            db, ctx, unit_ids=candidate_ids
        )
        eligible = [
            u
            for u, b in locked
            if b.revoked_at is None
            and u.current_holder_id == ctx.company_id
            and u.current_shipment_id is None
            and u.status == expected_status
        ]
        if len(eligible) < count:
            available = CustodyRepository.count_held_available_in_batch(
                db, ctx, batch_id=batch_row.id, expected_status=expected_status
            )
            raise AppError("INSUFFICIENT_UNITS", extra={"available": available})
        units_to_dispatch = eligible[:count]

    now = datetime.now(UTC)
    shipment = Shipment(
        id=uuid.uuid4(),
        brand_company_id=brand_company_id,
        sender_company_id=ctx.company_id,
        receiver_company_id=receiver.id,
        status=ShipmentStatus.DISPATCHED,
        expected_qty=len(units_to_dispatch),
        accepted_qty=0,
        missing_qty=0,
        dispatched_at=now,
        dispatched_by=ctx.user_id,
        created_at=now,
    )
    db.add(shipment)
    db.flush()

    unit_ids = [u.id for u in units_to_dispatch]
    shipment_items: list[ShipmentItem] = []
    status_events: list[UnitStatusEvent] = []
    for unit in units_to_dispatch:
        prev = unit.status
        unit.status = UnitStatus.IN_TRANSIT
        unit.current_shipment_id = shipment.id
        unit.updated_at = now
        shipment_items.append(
            ShipmentItem(
                shipment_id=shipment.id,
                qr_unit_id=unit.id,
                status=ShipmentItemStatus.PENDING,
            )
        )
        status_events.append(
            UnitStatusEvent(
                id=uuid.uuid4(),
                qr_unit_id=unit.id,
                previous_status=prev,
                new_status=UnitStatus.IN_TRANSIT,
                action=UnitAction.DISPATCH,
                actor_type=ActorType.USER,
                actor_user_id=ctx.user_id,
                company_id=ctx.company_id,
                shipment_id=shipment.id,
                created_at=now,
            )
        )

    db.add_all(shipment_items)
    db.add_all(status_events)

    if ctx.company_type != CompanyType.MANUFACTURER:
        invs = CustodyRepository.lock_inventories_for_units(
            db, ctx, company_id=ctx.company_id, unit_ids=unit_ids
        )
        inv_events: list[InventoryEvent] = []
        for inv in invs:
            if inv.status == InventoryStatus.ACTIVE:
                inv.status = InventoryStatus.INACTIVE
                inv.updated_at = now
                inv_events.append(
                    InventoryEvent(
                        id=uuid.uuid4(),
                        inventory_id=inv.id,
                        company_id=ctx.company_id,
                        event_type=InventoryEventType.DISPATCHED,
                        actor_user_id=ctx.user_id,
                        created_at=now,
                    )
                )
        db.flush()
        db.add_all(inv_events)

    db.flush()
    companies = CustodyRepository.get_companies_by_ids(
        db, ctx, company_ids={brand_company_id, ctx.company_id, receiver.id}
    )
    base = serialize_shipment(shipment, companies)
    return ShipmentDetailResponse(
        **base.model_dump(),
        items=[
            ShipmentItemResponse(qr_unit_id=it.qr_unit_id, status=it.status)
            for it in shipment_items
        ],
    )


def cancel_shipment(
    db: Session,
    ctx: TenantContext,
    *,
    shipment_id: uuid.UUID,
) -> ShipmentResponse:
    """Cancel an in-flight `DISPATCHED` shipment by its sender (§6.4)."""
    shipment = CustodyRepository.get_shipment_for_party(
        db, ctx, shipment_id=shipment_id, role_filter="sender", for_update=True
    )
    if shipment is None:
        raise AppError("NOT_FOUND")
    if shipment.status != ShipmentStatus.DISPATCHED:
        raise AppError("SHIPMENT_NOT_DISPATCHED")

    items = CustodyRepository.list_shipment_items(db, ctx, shipment_id=shipment.id, for_update=True)
    unit_ids = [it.qr_unit_id for it in items]
    locked_units = CustodyRepository.lock_units_with_batches_by_ids(db, ctx, unit_ids=unit_ids)

    restored_status = (
        UnitStatus.MANUFACTURED
        if shipment.sender_company_id == shipment.brand_company_id
        else UnitStatus.IN_CUSTODY
    )
    now = datetime.now(UTC)
    revoked_unit_ids: set[uuid.UUID] = set()
    events: list[UnitStatusEvent] = []
    for unit, _ in locked_units:
        unit.current_shipment_id = None
        unit.updated_at = now
        if unit.status == UnitStatus.REVOKED:
            # Preserve individual revocation rather than un-revoking cancelled items.
            revoked_unit_ids.add(unit.id)
            continue
        unit.status = restored_status
        events.append(
            UnitStatusEvent(
                id=uuid.uuid4(),
                qr_unit_id=unit.id,
                previous_status=UnitStatus.IN_TRANSIT,
                new_status=restored_status,
                action=UnitAction.CANCEL_DISPATCH,
                actor_type=ActorType.USER,
                actor_user_id=ctx.user_id,
                company_id=ctx.company_id,
                shipment_id=shipment.id,
                created_at=now,
            )
        )
    if events:
        db.add_all(events)

    if shipment.sender_company_id != shipment.brand_company_id:
        invs = CustodyRepository.lock_inventories_for_units(
            db, ctx, company_id=ctx.company_id, unit_ids=unit_ids
        )
        inv_events: list[InventoryEvent] = []
        for inv in invs:
            if inv.qr_unit_id in revoked_unit_ids:
                continue
            inv.status = InventoryStatus.ACTIVE
            inv.updated_at = now
            inv_events.append(
                InventoryEvent(
                    id=uuid.uuid4(),
                    inventory_id=inv.id,
                    company_id=ctx.company_id,
                    event_type=InventoryEventType.RESTOCKED,
                    actor_user_id=ctx.user_id,
                    created_at=now,
                )
            )
        db.flush()
        if inv_events:
            db.add_all(inv_events)

    shipment.status = ShipmentStatus.CANCELLED
    shipment.cancelled_at = now
    db.flush()

    companies = CustodyRepository.get_companies_by_ids(
        db,
        ctx,
        company_ids={
            shipment.brand_company_id,
            shipment.sender_company_id,
            shipment.receiver_company_id,
        },
    )
    return serialize_shipment(shipment, companies)


def accept_shipment(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    shipment_id: uuid.UUID,
    qr_codes: list[str],
    confirm_missing: bool,
) -> AcceptShipmentResponse:
    """Atomically accept scanned delivery units, mark missing & log rejections (§6.5)."""
    if len(qr_codes) > MAX_SHIPMENT_ITEMS:
        raise AppError(
            "VALIDATION_FAILED",
            errors=[
                {
                    "field": "qr_codes",
                    "message": f"At most {MAX_SHIPMENT_ITEMS} QR codes can be accepted at once.",
                }
            ],
        )

    shipment = CustodyRepository.get_shipment_for_party(
        db, ctx, shipment_id=shipment_id, role_filter="receiver", for_update=True
    )
    if shipment is None:
        raise AppError("NOT_FOUND")
    if shipment.status != ShipmentStatus.DISPATCHED:
        raise AppError("SHIPMENT_NOT_DISPATCHED")

    receiver_link = CustodyRepository.get_brand_link(
        db,
        ctx,
        brand_company_id=shipment.brand_company_id,
        partner_company_id=ctx.company_id,
    )
    assert_brand_link_is_active(receiver_link)

    dedup_scans: list[tuple[int, str, VerifiedQrCode | None]] = []
    seen_norms: set[str] = set()
    for idx, raw in enumerate(qr_codes):
        cleaned = raw.strip()
        if not cleaned or len(cleaned) > 200:
            raise AppError(
                "VALIDATION_FAILED",
                errors=[
                    {
                        "field": f"qr_codes.{idx}",
                        "message": "QR code must be 1 to 200 non-blank characters.",
                    }
                ],
            )
        norm, verified = normalize_b2b_qr_input(settings, raw)
        if norm in seen_norms:
            continue
        seen_norms.add(norm)
        dedup_scans.append((idx, norm, verified))

    items = CustodyRepository.list_shipment_items(db, ctx, shipment_id=shipment.id, for_update=True)
    shipment_item_by_uid = {it.qr_unit_id: it for it in items}
    shipment_unit_ids = [it.qr_unit_id for it in items]
    locked_shipment_units = CustodyRepository.lock_units_with_batches_by_ids(
        db, ctx, unit_ids=shipment_unit_ids
    )
    shipment_unit_by_id = {u.id: u for u, _ in locked_shipment_units}

    token_pairs = [(v.key_version, v.token_hash) for _, _, v in dedup_scans if v is not None]
    resolved_rows = CustodyRepository.find_and_lock_units_by_tokens(
        db, ctx, pairs=token_pairs, for_update=False
    )
    resolved_by_key = {(u.key_version, u.public_token_hash): u for u, _ in resolved_rows}

    accepted_ids: set[uuid.UUID] = set()
    rejections: list[tuple[int, RejectionReason, uuid.UUID | None]] = []

    for first_idx, _, verified in dedup_scans:
        if verified is None:
            rejections.append((first_idx, RejectionReason.INVALID_CODE, None))
            continue
        unit = resolved_by_key.get((verified.key_version, verified.token_hash))
        if unit is None:
            rejections.append((first_idx, RejectionReason.INVALID_CODE, None))
            continue
        if unit.id in shipment_item_by_uid:
            accepted_ids.add(unit.id)
            continue

        if unit.status == UnitStatus.IN_TRANSIT:
            rejections.append((first_idx, RejectionReason.ALREADY_IN_SHIPMENT, unit.id))
        elif (
            unit.status in (UnitStatus.IN_CUSTODY, UnitStatus.AT_RETAILER)
            and unit.current_holder_id == ctx.company_id
        ):
            rejections.append((first_idx, RejectionReason.ALREADY_HELD, unit.id))
        elif unit.status == UnitStatus.MANUFACTURED:
            rejections.append((first_idx, RejectionReason.FOREIGN_UNIT, unit.id))
        else:
            rejections.append((first_idx, RejectionReason.WRONG_STATUS, unit.id))

    missing_ids = [uid for uid in shipment_unit_ids if uid not in accepted_ids]
    if missing_ids and not confirm_missing:
        raise AppError("MISSING_NOT_CONFIRMED", extra={"missing_count": len(missing_ids)})

    now = datetime.now(UTC)
    target_status = (
        UnitStatus.AT_RETAILER
        if ctx.company_type == CompanyType.RETAILER
        else UnitStatus.IN_CUSTODY
    )
    accepted_sorted = sorted(accepted_ids)
    existing_invs = {
        inv.qr_unit_id: inv
        for inv in CustodyRepository.lock_inventories_for_units(
            db, ctx, company_id=ctx.company_id, unit_ids=accepted_sorted
        )
    }

    unit_events: list[UnitStatusEvent] = []
    inv_rows_for_event: list[Inventory] = []

    for uid in accepted_sorted:
        item = shipment_item_by_uid[uid]
        unit = shipment_unit_by_id[uid]
        item.status = ShipmentItemStatus.ACCEPTED
        unit.current_holder_id = ctx.company_id
        unit.current_shipment_id = None
        unit.updated_at = now
        if unit.status == UnitStatus.REVOKED:
            # Preserve individual revocation and keep revoked stock out of active inventory.
            continue
        unit.status = target_status
        unit_events.append(
            UnitStatusEvent(
                id=uuid.uuid4(),
                qr_unit_id=uid,
                previous_status=UnitStatus.IN_TRANSIT,
                new_status=target_status,
                action=UnitAction.ACCEPT,
                actor_type=ActorType.USER,
                actor_user_id=ctx.user_id,
                company_id=ctx.company_id,
                shipment_id=shipment.id,
                created_at=now,
            )
        )
        inv = existing_invs.get(uid)
        if inv is None:
            inv = Inventory(
                id=uuid.uuid4(),
                company_id=ctx.company_id,
                qr_unit_id=uid,
                status=InventoryStatus.ACTIVE,
                created_at=now,
                updated_at=now,
            )
            db.add(inv)
        else:
            inv.status = InventoryStatus.ACTIVE
            inv.updated_at = now
        inv_rows_for_event.append(inv)

    db.flush()
    if inv_rows_for_event:
        db.add_all(
            [
                InventoryEvent(
                    id=uuid.uuid4(),
                    inventory_id=inv.id,
                    company_id=ctx.company_id,
                    event_type=InventoryEventType.RECEIVED,
                    actor_user_id=ctx.user_id,
                    created_at=now,
                )
                for inv in inv_rows_for_event
            ]
        )

    for uid in missing_ids:
        item = shipment_item_by_uid[uid]
        unit = shipment_unit_by_id[uid]
        item.status = ShipmentItemStatus.MISSING
        unit.current_shipment_id = None
        unit.updated_at = now
        if unit.status == UnitStatus.REVOKED:
            # Keep individually revoked units in terminal REVOKED status instead of MISSING.
            continue
        unit.status = UnitStatus.MISSING
        unit_events.append(
            UnitStatusEvent(
                id=uuid.uuid4(),
                qr_unit_id=uid,
                previous_status=UnitStatus.IN_TRANSIT,
                new_status=UnitStatus.MISSING,
                action=UnitAction.MARK_MISSING,
                actor_type=ActorType.USER,
                actor_user_id=ctx.user_id,
                company_id=ctx.company_id,
                shipment_id=shipment.id,
                created_at=now,
            )
        )

    if unit_events:
        db.add_all(unit_events)

    rejection_rows: list[ShipmentScanRejection] = []
    open_alert_cache: dict[uuid.UUID, FraudAlert] = {}
    for _, reason, rej_uid in rejections:
        rejection_rows.append(
            ShipmentScanRejection(
                id=uuid.uuid4(),
                shipment_id=shipment.id,
                qr_unit_id=rej_uid,
                scanned_by=ctx.user_id,
                reason=reason,
                created_at=now,
            )
        )
        if reason == RejectionReason.ALREADY_HELD:
            continue
        if reason == RejectionReason.INVALID_CODE or rej_uid is None:
            db.add(
                FraudAlert(
                    id=uuid.uuid4(),
                    company_id=shipment.brand_company_id,
                    qr_unit_id=None,
                    shipment_id=shipment.id,
                    alert_type=AlertType.UNEXPECTED_UNIT_IN_DELIVERY,
                    severity=Severity.HIGH,
                    confidence=Confidence.HIGH,
                    reason=(
                        f"INVALID_CODE scanned during delivery acceptance of shipment {shipment.id}"
                    ),
                    status=AlertStatus.DETECTED,
                    detected_at=now,
                    updated_at=now,
                )
            )
            continue

        existing_alert = open_alert_cache.get(rej_uid)
        if existing_alert is None:
            existing_alert = CustodyRepository.get_open_unexpected_alert(
                db, ctx, unit_id=rej_uid
            )
        if existing_alert is not None:
            existing_alert.reason = (
                f"{existing_alert.reason}; {reason.value} in shipment {shipment.id}"
            )
            existing_alert.shipment_id = shipment.id
            existing_alert.updated_at = now
            open_alert_cache[rej_uid] = existing_alert
        else:
            new_alert = FraudAlert(
                id=uuid.uuid4(),
                company_id=shipment.brand_company_id,
                qr_unit_id=rej_uid,
                shipment_id=shipment.id,
                alert_type=AlertType.UNEXPECTED_UNIT_IN_DELIVERY,
                severity=Severity.MEDIUM,
                confidence=Confidence.HIGH,
                reason=(
                    f"{reason.value} scanned during delivery acceptance of shipment {shipment.id}"
                ),
                status=AlertStatus.DETECTED,
                detected_at=now,
                updated_at=now,
            )
            db.add(new_alert)
            open_alert_cache[rej_uid] = new_alert

    if rejection_rows:
        db.add_all(rejection_rows)

    shipment.accepted_qty = len(accepted_sorted)
    shipment.missing_qty = len(missing_ids)
    shipment.status = (
        ShipmentStatus.RECEIVED
        if shipment.missing_qty == 0
        else ShipmentStatus.RECEIVED_WITH_DISCREPANCY
    )
    shipment.accepted_at = now
    shipment.accepted_by = ctx.user_id
    db.flush()

    companies = CustodyRepository.get_companies_by_ids(
        db,
        ctx,
        company_ids={
            shipment.brand_company_id,
            shipment.sender_company_id,
            shipment.receiver_company_id,
        },
    )
    return AcceptShipmentResponse(
        shipment=serialize_shipment(shipment, companies),
        summary=AcceptSummaryResponse(
            accepted=shipment.accepted_qty,
            missing=shipment.missing_qty,
            rejected=len(rejections),
        ),
        items=[
            AcceptShipmentItemResult(qr_unit_id=it.qr_unit_id, status=it.status) for it in items
        ],
        rejected=[RejectedScanResponse(index=idx, reason=reason) for idx, reason, _ in rejections],
    )


def resolve_missing_lost(
    db: Session,
    ctx: TenantContext,
    *,
    shipment_id: uuid.UUID,
    unit_id: uuid.UUID,
    reason: str,
) -> ResolveMissingResponse:
    """BrandManufacturer resolution of a `MISSING` shipment item as lost & revoked (§6.6)."""
    clean_reason = reason.strip()
    if not clean_reason:
        raise AppError(
            "VALIDATION_FAILED",
            errors=[{"field": "reason", "message": "Audit reason is required."}],
        )

    shipment = CustodyRepository.get_shipment_for_party(
        db, ctx, shipment_id=shipment_id, role_filter="brand", for_update=True
    )
    if shipment is None:
        raise AppError("NOT_FOUND")

    item = CustodyRepository.get_shipment_item(
        db, ctx, shipment_id=shipment.id, unit_id=unit_id, for_update=True
    )
    if item is None:
        raise AppError("NOT_FOUND")
    if item.status != ShipmentItemStatus.MISSING or item.resolution is not None:
        raise AppError("ITEM_NOT_MISSING")

    locked = CustodyRepository.lock_units_with_batches_by_ids(db, ctx, unit_ids=[unit_id])
    if not locked:
        raise AppError("NOT_FOUND")
    unit, _ = locked[0]
    if unit.status != UnitStatus.MISSING:
        raise AppError("ITEM_NOT_MISSING")

    now = datetime.now(UTC)
    item.resolution = MissingResolution.LOST
    item.resolved_at = now
    item.resolved_by = ctx.user_id

    unit.status = UnitStatus.REVOKED
    unit.updated_at = now

    db.add(
        UnitStatusEvent(
            id=uuid.uuid4(),
            qr_unit_id=unit.id,
            previous_status=UnitStatus.MISSING,
            new_status=UnitStatus.REVOKED,
            action=UnitAction.RESOLVE_LOST,
            actor_type=ActorType.USER,
            actor_user_id=ctx.user_id,
            company_id=ctx.company_id,
            shipment_id=shipment.id,
            reason=clean_reason,
            created_at=now,
        )
    )
    record_audit_log(
        db,
        actor_user_id=ctx.user_id,
        actor_type=ActorType.USER,
        company_id=ctx.company_id,
        action="SHIPMENT_ITEM_RESOLVE_LOST",
        entity_type="shipment",
        entity_id=shipment.id,
        new_value={"qr_unit_id": str(unit.id), "resolution": "LOST"},
        reason=clean_reason,
    )
    db.flush()
    return ResolveMissingResponse(
        qr_unit_id=unit.id,
        resolution=MissingResolution.LOST,
        unit_status=UnitStatus.REVOKED,
    )


def list_shipment_rejections(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    shipment_id: uuid.UUID,
    limit: int,
    cursor: str | None,
) -> tuple[list[ShipmentRejectionResponse], str | None]:
    """List delivery scan rejections; expose `qr_unit_id` strictly to owning brand (§6.7)."""
    shipment = CustodyRepository.get_shipment_for_party(db, ctx, shipment_id=shipment_id)
    if shipment is None:
        raise AppError("NOT_FOUND")

    filters = {"cid": str(ctx.company_id), "sid": str(shipment_id)}
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = CustodyRepository.list_shipment_rejections(
        db, ctx, shipment_id=shipment.id, limit=limit, cursor=decoded
    )
    has_more = len(rows) > limit
    items = rows[:limit]
    is_brand = shipment.brand_company_id == ctx.company_id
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
    return [
        ShipmentRejectionResponse(
            id=r.id,
            reason=r.reason,
            scanned_by=r.scanned_by,
            qr_unit_id=r.qr_unit_id if is_brand else None,
            created_at=r.created_at,
        )
        for r in items
    ], next_cursor


def list_inventory(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    status: InventoryStatus | None,
    brand_id: uuid.UUID | None,
    batch_id: uuid.UUID | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[InventoryItemResponse], str | None]:
    """List holder inventory units (`api-spec §7.1`)."""
    filters = {
        "cid": str(ctx.company_id),
        "st": status.value if status else "",
        "br": str(brand_id) if brand_id else "",
        "ba": str(batch_id) if batch_id else "",
    }
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = CustodyRepository.list_inventory(
        db,
        ctx,
        status=status,
        brand_id=brand_id,
        batch_id=batch_id,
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
    return [
        InventoryItemResponse(
            id=inv.id,
            qr_unit_id=inv.qr_unit_id,
            brand=InventoryBrandInfo(id=brand.id, name=brand.name),
            batch=InventoryBatchInfo(
                id=batch.id, batch_number=batch.batch_number, exp_date=batch.exp_date
            ),
            product=InventoryProductInfo(
                id=prod.id,
                name=prod.name,
                sku=prod.sku,
                pack_size=prod.pack_size,
            ),
            status=inv.status,
            created_at=inv.created_at,
        )
        for inv, _unit, batch, prod, brand in items
    ], next_cursor


def list_inventory_summary(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    brand_id: uuid.UUID | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[InventorySummaryResponse], str | None]:
    """List FEFO grouped batch stock summary (`exp_date ASC, batch_id ASC`, §7.2)."""
    filters = {"cid": str(ctx.company_id), "br": str(brand_id) if brand_id else ""}
    cursor_exp: date | None = None
    cursor_batch: uuid.UUID | None = None
    if cursor is not None:
        decoded = decode_cursor(settings, cursor=cursor, filters=filters)
        cursor_exp = decoded.sort_value.date()
        cursor_batch = decoded.row_id

    rows = CustodyRepository.list_inventory_summary(
        db,
        ctx,
        brand_id=brand_id,
        limit=limit,
        cursor_exp_date=cursor_exp,
        cursor_batch_id=cursor_batch,
    )
    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = (
        encode_cursor(
            settings,
            sort_value=datetime.combine(items[-1][8], time.min, tzinfo=UTC),
            row_id=items[-1][2],
            filters=filters,
        )
        if has_more and items
        else None
    )
    return [
        InventorySummaryResponse(
            brand_id=b_comp_id,
            brand_name=b_comp_name,
            batch_id=bat_id,
            batch_number=bat_num,
            product_id=prod_id,
            product_sku=prod_sku,
            product_name=prod_name,
            pack_size=pack_size,
            exp_date=exp_date,
            available_qty=avail,
            reserved_qty=reserved,
            total_qty=avail + reserved,
        )
        for (
            b_comp_id,
            b_comp_name,
            bat_id,
            bat_num,
            prod_id,
            prod_sku,
            prod_name,
            pack_size,
            exp_date,
            avail,
            reserved,
        ) in items
    ], next_cursor
