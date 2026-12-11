"""Unit tests for tenant-scoped `get_custody_track` service."""

import uuid
from unittest.mock import MagicMock, patch

from productensure.core.tenancy import TenantContext
from productensure.models.enums import CompanyRole, CompanyType
from productensure.services.custody import get_custody_track


def _ctx(company_type: CompanyType) -> TenantContext:
    return TenantContext(
        user_id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        company_type=company_type,
        company_role=CompanyRole.COMPANY_ADMIN,
    )


def test_get_custody_track_for_distributor_aggregates_held_shipments_and_transit() -> None:
    ctx = _ctx(CompanyType.DISTRIBUTOR)
    db = MagicMock()
    mock_agg = {
        "held_qty": 40,
        "incoming_by_sender": [(CompanyType.MANUFACTURER, 75)],
        "outgoing_by_receiver": [
            (CompanyType.SUPPLIER, 20),
            (CompanyType.DEALER, 15),
        ],
        "in_transit_qty": 6,
        "in_transit_legs": [(CompanyType.DISTRIBUTOR, CompanyType.SUPPLIER, 6)],
        "sold_qty": 0,
    }
    with patch(
        "productensure.services.custody.CustodyRepository.get_holder_custody_track_aggregates",
        return_value=mock_agg,
    ):
        res = get_custody_track(db, ctx)

    assert res.company_id == ctx.company_id
    assert res.company_type == CompanyType.DISTRIBUTOR
    assert res.manufacturer == 75
    assert res.distributor == 40
    assert res.supplier == 20
    assert res.dealer == 15
    assert res.retailer == 0
    assert res.customer == 0
    assert res.in_transit == 6
    assert res.total_units == 75
    assert [(leg.from_tier, leg.to_tier, leg.quantity) for leg in res.in_transit_legs] == [
        ("distributor", "supplier", 6)
    ]


def test_get_custody_track_for_retailer_includes_customer_sales() -> None:
    ctx = _ctx(CompanyType.RETAILER)
    db = MagicMock()
    mock_agg = {
        "held_qty": 12,
        "incoming_by_sender": [(CompanyType.DEALER, 30)],
        "outgoing_by_receiver": [],
        "in_transit_qty": 3,
        "in_transit_legs": [(CompanyType.DEALER, CompanyType.RETAILER, 3)],
        "sold_qty": 18,
    }
    with patch(
        "productensure.services.custody.CustodyRepository.get_holder_custody_track_aggregates",
        return_value=mock_agg,
    ):
        res = get_custody_track(db, ctx)

    assert res.dealer == 30
    assert res.retailer == 12
    assert res.customer == 18
    assert res.in_transit == 3
    assert res.total_units == 30
    assert [(leg.from_tier, leg.to_tier, leg.quantity) for leg in res.in_transit_legs] == [
        ("dealer", "retailer", 3)
    ]


def test_get_custody_track_includes_per_stage_batch_dispatched_and_total() -> None:
    ctx = _ctx(CompanyType.DISTRIBUTOR)
    db = MagicMock()
    b1 = uuid.uuid4()
    b2 = uuid.uuid4()
    mock_agg = {
        "held_qty": 15,
        "incoming_by_sender": [(CompanyType.MANUFACTURER, 40)],
        "outgoing_by_receiver": [(CompanyType.SUPPLIER, 25)],
        "in_transit_qty": 5,
        "in_transit_legs": [(CompanyType.DISTRIBUTOR, CompanyType.SUPPLIER, 5)],
        "sold_qty": 0,
    }
    mock_batch_agg = {
        "held_rows": [(b1, "BATCH-001", 10), (b2, "BATCH-002", 5)],
        "incoming_rows": [
            (CompanyType.MANUFACTURER, b1, "BATCH-001", 30),
            (CompanyType.MANUFACTURER, b2, "BATCH-002", 10),
        ],
        "outgoing_rows": [
            (CompanyType.SUPPLIER, "RECEIVED", b1, "BATCH-001", 20),
            (CompanyType.SUPPLIER, "DISPATCHED", b2, "BATCH-002", 5),
        ],
        "sale_rows": [],
    }
    with (
        patch(
            "productensure.services.custody.CustodyRepository.get_holder_custody_track_aggregates",
            return_value=mock_agg,
        ),
        patch(
            "productensure.services.custody.CustodyRepository.get_holder_stage_batch_aggregates",
            return_value=mock_batch_agg,
        ),
    ):
        res = get_custody_track(db, ctx)

    by_key = {(sb.stage, sb.batch_number): (sb.dispatched_units, sb.total_units) for sb in res.stage_batches}
    assert by_key[("manufacturer", "BATCH-001")] == (30, 30)
    assert by_key[("manufacturer", "BATCH-002")] == (10, 10)
    assert by_key[("distributor", "BATCH-001")] == (20, 30)
    assert by_key[("distributor", "BATCH-002")] == (5, 10)


def test_get_custody_track_defaults_to_latest_shipment_batch_and_supports_all_batches() -> None:
    ctx = _ctx(CompanyType.DISTRIBUTOR)
    db = MagicMock()
    b_latest = uuid.uuid4()
    b_older = uuid.uuid4()
    mock_agg = {
        "held_qty": 10,
        "incoming_by_sender": [(CompanyType.MANUFACTURER, 10)],
        "outgoing_by_receiver": [],
        "in_transit_qty": 0,
        "in_transit_legs": [],
        "sold_qty": 0,
    }
    with (
        patch(
            "productensure.services.custody.CustodyRepository.get_custody_track_batches",
            return_value=([(b_latest, "BATCH-LATEST"), (b_older, "BATCH-OLDER")], b_latest),
        ),
        patch(
            "productensure.services.custody.CustodyRepository.get_holder_custody_track_aggregates",
            return_value=mock_agg,
        ) as mock_holder_agg,
        patch(
            "productensure.services.custody.CustodyRepository.get_holder_stage_batch_aggregates",
            return_value={"held_rows": [], "incoming_rows": [], "outgoing_rows": [], "sale_rows": []},
        ),
    ):
        default_res = get_custody_track(db, ctx)
        all_res = get_custody_track(db, ctx, all_batches=True)

    assert default_res.selected_batch_id == b_latest
    assert [b.batch_number for b in default_res.batches] == ["BATCH-LATEST", "BATCH-OLDER"]
    mock_holder_agg.assert_any_call(db, ctx, batch_id=b_latest)
    assert all_res.selected_batch_id is None
    mock_holder_agg.assert_any_call(db, ctx, batch_id=None)
