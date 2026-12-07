"""Integration tests for Phase 5 multi-tier custody, shipments, inventory, alerts & Stock 360°."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select, update
from sqlalchemy.orm import Session

from productensure.core.config import get_settings
from productensure.core.security import hash_password
from productensure.main import create_app
from productensure.models.audit import AuditLog, UnitStatusEvent
from productensure.models.auth import IdempotencyRecord, PasswordToken, RefreshToken, User
from productensure.models.catalog import Batch, Product, QrGenerationJob, QrUnit
from productensure.models.enums import (
    ActorType,
    AlertType,
    CompanyRole,
    CompanyStatus,
    CompanyType,
    PartnerLinkStatus,
    PlatformRole,
    Severity,
    UnitAction,
    UnitStatus,
    UserStatus,
)
from productensure.models.supply_chain import (
    Inventory,
    InventoryEvent,
    Shipment,
    ShipmentItem,
    ShipmentScanRejection,
)
from productensure.models.tenancy import Category, Company, CompanyMember, PartnerBrandLink
from productensure.models.verification import FraudAlert
from productensure.services.qr_crypto import generate_qr_token_and_url


def _cleanup_phase5(
    migrator: Session,
    *,
    company_ids: list[uuid.UUID],
    user_ids: list[uuid.UUID],
    category_ids: list[uuid.UUID],
) -> None:
    batch_ids = list(
        migrator.scalars(select(Batch.id).where(Batch.company_id.in_(company_ids))).all()
    )
    unit_ids = (
        list(migrator.scalars(select(QrUnit.id).where(QrUnit.batch_id.in_(batch_ids))).all())
        if batch_ids
        else []
    )
    shipment_ids = list(
        migrator.scalars(
            select(Shipment.id).where(
                Shipment.brand_company_id.in_(company_ids)
                | Shipment.sender_company_id.in_(company_ids)
                | Shipment.receiver_company_id.in_(company_ids)
            )
        ).all()
    )
    inv_ids = list(
        migrator.scalars(select(Inventory.id).where(Inventory.company_id.in_(company_ids))).all()
    )

    if company_ids or shipment_ids:
        migrator.execute(
            delete(FraudAlert).where(
                FraudAlert.company_id.in_(company_ids)
                | FraudAlert.shipment_id.in_(shipment_ids)
            )
        )
    if inv_ids:
        migrator.execute(delete(InventoryEvent).where(InventoryEvent.inventory_id.in_(inv_ids)))
        migrator.execute(delete(Inventory).where(Inventory.id.in_(inv_ids)))
    if shipment_ids:
        migrator.execute(
            delete(ShipmentScanRejection).where(
                ShipmentScanRejection.shipment_id.in_(shipment_ids)
            )
        )
        migrator.execute(delete(ShipmentItem).where(ShipmentItem.shipment_id.in_(shipment_ids)))
    if unit_ids:
        migrator.execute(
            update(QrUnit).where(QrUnit.id.in_(unit_ids)).values(current_shipment_id=None)
        )
        migrator.execute(
            delete(UnitStatusEvent).where(UnitStatusEvent.qr_unit_id.in_(unit_ids))
        )
    if shipment_ids:
        migrator.execute(delete(Shipment).where(Shipment.id.in_(shipment_ids)))
    if unit_ids:
        migrator.execute(delete(QrUnit).where(QrUnit.id.in_(unit_ids)))
    if batch_ids:
        migrator.execute(delete(QrGenerationJob).where(QrGenerationJob.batch_id.in_(batch_ids)))
        migrator.execute(delete(Batch).where(Batch.id.in_(batch_ids)))
    if company_ids:
        migrator.execute(delete(Product).where(Product.company_id.in_(company_ids)))
        migrator.execute(
            delete(PartnerBrandLink).where(
                PartnerBrandLink.brand_company_id.in_(company_ids)
                | PartnerBrandLink.partner_company_id.in_(company_ids)
            )
        )
        migrator.execute(
            delete(RefreshToken).where(
                RefreshToken.company_id.in_(company_ids) | RefreshToken.user_id.in_(user_ids)
            )
        )
        migrator.execute(
            delete(IdempotencyRecord).where(
                IdempotencyRecord.company_id.in_(company_ids)
                | IdempotencyRecord.user_id.in_(user_ids)
            )
        )
        migrator.execute(
            delete(AuditLog).where(
                AuditLog.company_id.in_(company_ids)
                | AuditLog.actor_user_id.in_(user_ids)
                | AuditLog.entity_id.in_(category_ids)
            )
        )
        migrator.execute(delete(CompanyMember).where(CompanyMember.company_id.in_(company_ids)))
        migrator.execute(delete(Company).where(Company.id.in_(company_ids)))
    if category_ids:
        migrator.execute(delete(Category).where(Category.id.in_(category_ids)))
    if user_ids:
        migrator.execute(delete(PasswordToken).where(PasswordToken.user_id.in_(user_ids)))
        migrator.execute(delete(User).where(User.id.in_(user_ids)))
    migrator.commit()


def _mint_units(
    session: Session,
    *,
    settings: object,
    company_id: uuid.UUID,
    batch_id: uuid.UUID,
    actor_id: uuid.UUID,
    count: int,
    now: datetime,
) -> list[tuple[uuid.UUID, str]]:
    """Mint serialized `QrUnit` + `GENERATE` events cleanly and return `(unit_id, verify_url)`."""
    units: list[QrUnit] = []
    events: list[UnitStatusEvent] = []
    results: list[tuple[uuid.UUID, str]] = []
    for idx in range(count):
        _tok, thash, kv, url = generate_qr_token_and_url(settings)  # type: ignore[arg-type]
        uid = uuid.uuid4()
        ts = now + timedelta(milliseconds=idx)
        units.append(
            QrUnit(
                id=uid,
                company_id=company_id,
                batch_id=batch_id,
                public_token_hash=thash,
                key_version=kv,
                status=UnitStatus.MANUFACTURED,
                current_holder_id=company_id,
                created_at=ts,
                updated_at=ts,
            )
        )
        events.append(
            UnitStatusEvent(
                id=uuid.uuid4(),
                qr_unit_id=uid,
                previous_status=None,
                new_status=UnitStatus.MANUFACTURED,
                action=UnitAction.GENERATE,
                actor_type=ActorType.SYSTEM,
                actor_user_id=actor_id,
                company_id=company_id,
                created_at=ts,
            )
        )
        results.append((uid, url))
    session.add_all(units)
    session.flush()
    session.add_all(events)
    return results


def test_phase5_five_tier_e2e_fefo_discrepancies_alerts_and_concurrency() -> None:
    """Exercise 200-unit 5-tier flow, direct hop, FEFO, discrepancies, alerts & concurrency."""
    get_settings.cache_clear()
    settings = get_settings()
    migrator_engine = create_engine(settings.sync_migrator_database_url, future=True)
    app = create_app()
    client = TestClient(app)

    uid_list: list[uuid.UUID] = []
    cid_list: list[uuid.UUID] = []
    cat_list: list[uuid.UUID] = []
    suffix = uuid.uuid4().hex[:6]
    pw = "StrongPass#2026Phase5"
    now = datetime.now(UTC)

    batch_ids: list[uuid.UUID] = []
    batch_unit_urls: dict[uuid.UUID, list[tuple[uuid.UUID, str]]] = {}

    try:
        with Session(migrator_engine) as m:
            ops_u = User(
                id=uuid.uuid4(),
                email=f"ops5-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.PLATFORM_OPS,
                status=UserStatus.ACTIVE,
            )
            mfr_u = User(
                id=uuid.uuid4(),
                email=f"mfr5-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )
            mfr2_u = User(
                id=uuid.uuid4(),
                email=f"mfr2_5-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )
            dst_u = User(
                id=uuid.uuid4(),
                email=f"dst5-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )
            sup_u = User(
                id=uuid.uuid4(),
                email=f"sup5-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )
            dlr_u = User(
                id=uuid.uuid4(),
                email=f"dlr5-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )
            rtl_u = User(
                id=uuid.uuid4(),
                email=f"rtl5-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )

            mfr1 = Company(
                id=uuid.uuid4(),
                name=f"BrandOne {suffix}",
                type=CompanyType.MANUFACTURER,
                status=CompanyStatus.ACTIVE,
            )
            mfr2 = Company(
                id=uuid.uuid4(),
                name=f"BrandTwo {suffix}",
                type=CompanyType.MANUFACTURER,
                status=CompanyStatus.ACTIVE,
            )
            dst = Company(
                id=uuid.uuid4(),
                name=f"Dist {suffix}",
                type=CompanyType.DISTRIBUTOR,
                status=CompanyStatus.ACTIVE,
            )
            sup = Company(
                id=uuid.uuid4(),
                name=f"Sup {suffix}",
                type=CompanyType.SUPPLIER,
                status=CompanyStatus.ACTIVE,
            )
            dlr = Company(
                id=uuid.uuid4(),
                name=f"Dlr {suffix}",
                type=CompanyType.DEALER,
                status=CompanyStatus.ACTIVE,
            )
            rtl = Company(
                id=uuid.uuid4(),
                name=f"Rtl {suffix}",
                type=CompanyType.RETAILER,
                status=CompanyStatus.ACTIVE,
            )
            susp_co = Company(
                id=uuid.uuid4(),
                name=f"SuspRtl {suffix}",
                type=CompanyType.RETAILER,
                status=CompanyStatus.SUSPENDED,
            )
            cat = Category(
                id=uuid.uuid4(),
                name=f"Phase5 Cat {suffix}",
                slug=f"phase5-cat-{suffix}",
                is_active=True,
                created_at=now,
                updated_at=now,
            )
            m.add_all(
                [
                    ops_u,
                    mfr_u,
                    mfr2_u,
                    dst_u,
                    sup_u,
                    dlr_u,
                    rtl_u,
                    mfr1,
                    mfr2,
                    dst,
                    sup,
                    dlr,
                    rtl,
                    susp_co,
                    cat,
                ]
            )
            m.flush()
            m.add_all(
                [
                    CompanyMember(
                        user_id=mfr_u.id, company_id=mfr1.id, role=CompanyRole.COMPANY_ADMIN
                    ),
                    CompanyMember(
                        user_id=mfr2_u.id, company_id=mfr2.id, role=CompanyRole.COMPANY_ADMIN
                    ),
                    CompanyMember(
                        user_id=dst_u.id, company_id=dst.id, role=CompanyRole.COMPANY_ADMIN
                    ),
                    CompanyMember(
                        user_id=sup_u.id, company_id=sup.id, role=CompanyRole.COMPANY_ADMIN
                    ),
                    CompanyMember(
                        user_id=dlr_u.id, company_id=dlr.id, role=CompanyRole.COMPANY_ADMIN
                    ),
                    CompanyMember(
                        user_id=rtl_u.id, company_id=rtl.id, role=CompanyRole.COMPANY_ADMIN
                    ),
                ]
            )
            for partner in (dst, sup, dlr, rtl):
                m.add(
                    PartnerBrandLink(
                        id=uuid.uuid4(),
                        brand_company_id=mfr1.id,
                        partner_company_id=partner.id,
                        invited_by_company_id=mfr1.id,
                        invited_by_user_id=mfr_u.id,
                        status=PartnerLinkStatus.ACTIVE,
                        approved_at=now,
                        created_at=now,
                    )
                )
            m.add(
                PartnerBrandLink(
                    id=uuid.uuid4(),
                    brand_company_id=mfr2.id,
                    partner_company_id=dst.id,
                    invited_by_company_id=mfr2.id,
                    invited_by_user_id=mfr2_u.id,
                    status=PartnerLinkStatus.ACTIVE,
                    approved_at=now,
                    created_at=now,
                )
            )

            p1 = Product(
                id=uuid.uuid4(),
                company_id=mfr1.id,
                category_id=cat.id,
                sku=f"P5-1-{suffix}",
                name="Phase 5 Brand 1",
                pack_size="1L",
                mrp=Decimal("500.00"),
                created_at=now,
                updated_at=now,
            )
            p2 = Product(
                id=uuid.uuid4(),
                company_id=mfr2.id,
                category_id=cat.id,
                sku=f"P5-2-{suffix}",
                name="Phase 5 Brand 2",
                pack_size="1L",
                mrp=Decimal("600.00"),
                created_at=now,
                updated_at=now,
            )
            m.add_all([p1, p2])
            m.flush()

            # 5 batches x 40 units = 200 units (descending exp_date to test FEFO)
            for idx in range(5):
                b = Batch(
                    id=uuid.uuid4(),
                    company_id=mfr1.id,
                    product_id=p1.id,
                    batch_number=f"B5-{idx}-{suffix}",
                    mfg_date=date(2026, 10, 1),
                    exp_date=date(2028, 12, 10) - timedelta(days=idx * 30),
                    total_units=40,
                    generated_units=40,
                    created_at=now + timedelta(seconds=idx),
                )
                m.add(b)
                m.flush()
                batch_ids.append(b.id)
                batch_unit_urls[b.id] = _mint_units(
                    m,
                    settings=settings,
                    company_id=mfr1.id,
                    batch_id=b.id,
                    actor_id=mfr_u.id,
                    count=40,
                    now=now + timedelta(seconds=idx * 50),
                )

            # Brand 2 batch with 4 units (mixed-brand & cross-brand isolation checks)
            b2 = Batch(
                id=uuid.uuid4(),
                company_id=mfr2.id,
                product_id=p2.id,
                batch_number=f"B2-{suffix}",
                mfg_date=date(2026, 10, 1),
                exp_date=date(2029, 1, 1),
                total_units=4,
                generated_units=4,
                created_at=now,
            )
            m.add(b2)
            m.flush()
            b2_units = _mint_units(
                m,
                settings=settings,
                company_id=mfr2.id,
                batch_id=b2.id,
                actor_id=mfr2_u.id,
                count=4,
                now=now,
            )
            b2_id = b2.id
            m.commit()

            uid_list.extend(
                [ops_u.id, mfr_u.id, mfr2_u.id, dst_u.id, sup_u.id, dlr_u.id, rtl_u.id]
            )
            cid_list.extend([mfr1.id, mfr2.id, dst.id, sup.id, dlr.id, rtl.id, susp_co.id])
            cat_list.append(cat.id)
            dst_id, sup_id, dlr_id, rtl_id, susp_id = dst.id, sup.id, dlr.id, rtl.id, susp_co.id
            ops_email = ops_u.email
            mfr_email, mfr2_email = mfr_u.email, mfr2_u.email
            dst_email, sup_email, dlr_email, rtl_email = (
                dst_u.email,
                sup_u.email,
                dlr_u.email,
                rtl_u.email,
            )

        def _hdr(email: str) -> dict[str, str]:
            r = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
            assert r.status_code == 200
            return {"Authorization": f"Bearer {r.json()['session']['access_token']}"}

        ops_hdr = _hdr(ops_email or "")
        mfr1_hdr = _hdr(mfr_email or "")
        mfr2_hdr = _hdr(mfr2_email or "")
        dst_hdr = _hdr(dst_email or "")
        sup_hdr = _hdr(sup_email or "")
        dlr_hdr = _hdr(dlr_email or "")
        rtl_hdr = _hdr(rtl_email or "")

        # 1. Initial Stock 360 check (200 manufactured)
        s0 = client.get("/api/v1/stock-360", headers=mfr1_hdr)
        assert s0.status_code == 200
        assert s0.json()["total_units"] == 200
        assert s0.json()["manufactured"] == 200
        assert client.get("/api/v1/inventory", headers=mfr1_hdr).status_code == 403

        # 2. Validation & direction error cases on dispatch
        b0_id = batch_ids[0]
        assert (
            client.post(
                "/api/v1/shipments",
                headers={**mfr1_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"receiver_company_id": str(susp_id), "batch_id": str(b0_id), "count": 1},
            ).json()["code"]
            == "RECEIVER_NOT_ACTIVE"
        )
        assert (
            client.post(
                "/api/v1/shipments",
                headers={**rtl_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"receiver_company_id": str(dlr_id), "batch_id": str(b0_id), "count": 1},
            ).json()["code"]
            == "INVALID_TIER_DIRECTION"
        )
        assert (
            client.post(
                "/api/v1/shipments",
                headers={**dst_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"receiver_company_id": str(dst_id), "batch_id": str(b0_id), "count": 1},
            ).json()["code"]
            == "INVALID_TIER_DIRECTION"
        )
        # Mixed brand qr_codes rejection (unit from mfr1 + unit from mfr2)
        mixed_resp = client.post(
            "/api/v1/shipments",
            headers={**mfr1_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "receiver_company_id": str(dst_id),
                "qr_codes": [batch_unit_urls[b0_id][0][1], b2_units[0][1]],
            },
        )
        assert mixed_resp.status_code == 422
        assert mixed_resp.json()["code"] == "MIXED_BRAND_SHIPMENT"

        # 3. 200 units across 5 batches: Dispatch Mfr -> Dst (160 via 4 batches + 40 in batch 4)
        # First dispatch 36 from batch 0 via batch form, leaving 4 for direct Mfr -> Rtl & missing!
        dst_shipments: list[str] = []
        for idx, bid in enumerate(batch_ids):
            cnt = 36 if idx == 0 else 40
            r_disp = client.post(
                "/api/v1/shipments",
                headers={**mfr1_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"receiver_company_id": str(dst_id), "batch_id": str(bid), "count": cnt},
            )
            assert r_disp.status_code == 201
            assert r_disp.json()["expected_qty"] == cnt
            dst_shipments.append(r_disp.json()["id"])

        # While IN_TRANSIT, Stock 360 reports manufactured=4, in_transit=196
        s_transit = client.get("/api/v1/stock-360", headers=mfr1_hdr).json()
        assert s_transit["manufactured"] == 4
        assert s_transit["in_transit"] == 196

        # Test Cancel & Re-dispatch on batch 4 shipment (40 units)
        cancel_sid = dst_shipments.pop()
        r_cancel = client.post(
            f"/api/v1/shipments/{cancel_sid}/cancel",
            headers={**mfr1_hdr, "Idempotency-Key": str(uuid.uuid4())},
        )
        assert r_cancel.status_code == 200
        assert r_cancel.json()["status"] == "CANCELLED"
        assert (
            client.post(
                f"/api/v1/shipments/{cancel_sid}/cancel",
                headers={**mfr1_hdr, "Idempotency-Key": str(uuid.uuid4())},
            ).json()["code"]
            == "SHIPMENT_NOT_DISPATCHED"
        )
        r_redisp = client.post(
            "/api/v1/shipments",
            headers={**mfr1_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "receiver_company_id": str(dst_id),
                "batch_id": str(batch_ids[4]),
                "count": 40,
            },
        )
        assert r_redisp.status_code == 201
        dst_shipments.append(r_redisp.json()["id"])

        # 4. Distributor accepts all 5 shipments (196 units)
        uid_to_url: dict[str, str] = {
            str(uid): url for pairs in batch_unit_urls.values() for uid, url in pairs
        }
        for sid in dst_shipments:
            det = client.get(f"/api/v1/shipments/{sid}", headers=dst_hdr).json()
            codes = [uid_to_url[it["qr_unit_id"]] for it in det["items"]]
            r_acc = client.post(
                f"/api/v1/shipments/{sid}/accept",
                headers={**dst_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"qr_codes": codes, "confirm_missing": False},
            )
            assert r_acc.status_code == 200
            assert r_acc.json()["shipment"]["status"] == "RECEIVED"

        s_at_dst = client.get("/api/v1/stock-360", headers=mfr1_hdr).json()
        assert s_at_dst["at_distributor"] == 196
        assert s_at_dst["manufactured"] == 4

        # Check FEFO summary order at Distributor (earliest exp_date = batch_ids[4] first!)
        inv_sum = client.get("/api/v1/inventory/summary", headers=dst_hdr).json()["items"]
        assert [row["batch_id"] for row in inv_sum] == [str(b) for b in reversed(batch_ids)]
        assert inv_sum[0]["available_qty"] == 40
        assert inv_sum[0]["reserved_qty"] == 0

        # 5. Chain through Dst -> Sup -> Dlr -> Rtl (20 units of batch 4) + verify reserved_qty
        r_d2s = client.post(
            "/api/v1/shipments",
            headers={**dst_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"receiver_company_id": str(sup_id), "batch_id": str(batch_ids[4]), "count": 20},
        )
        assert r_d2s.status_code == 201
        d2s_id = r_d2s.json()["id"]

        inv_sum_mid = client.get("/api/v1/inventory/summary", headers=dst_hdr).json()["items"]
        assert inv_sum_mid[0]["available_qty"] == 20
        assert inv_sum_mid[0]["reserved_qty"] == 20
        assert inv_sum_mid[0]["total_qty"] == 40

        d2s_codes = [uid_to_url[it["qr_unit_id"]] for it in r_d2s.json()["items"]]
        assert (
            client.post(
                f"/api/v1/shipments/{d2s_id}/accept",
                headers={**sup_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"qr_codes": d2s_codes, "confirm_missing": False},
            ).status_code
            == 200
        )

        # Sup -> Dlr via qr_codes form
        r_s2dlr = client.post(
            "/api/v1/shipments",
            headers={**sup_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"receiver_company_id": str(dlr_id), "qr_codes": d2s_codes},
        )
        assert r_s2dlr.status_code == 201
        s2dlr_id = r_s2dlr.json()["id"]
        assert (
            client.post(
                f"/api/v1/shipments/{s2dlr_id}/accept",
                headers={**dlr_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"qr_codes": d2s_codes, "confirm_missing": False},
            ).status_code
            == 200
        )

        # Dlr -> Rtl
        r_dlr2rtl = client.post(
            "/api/v1/shipments",
            headers={**dlr_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"receiver_company_id": str(rtl_id), "qr_codes": d2s_codes},
        )
        assert r_dlr2rtl.status_code == 201
        dlr2rtl_id = r_dlr2rtl.json()["id"]
        assert (
            client.post(
                f"/api/v1/shipments/{dlr2rtl_id}/accept",
                headers={**rtl_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"qr_codes": d2s_codes, "confirm_missing": False},
            ).status_code
            == 200
        )

        # Verify Retailer inventory & Stock 360
        rtl_inv = client.get("/api/v1/inventory", headers=rtl_hdr).json()["items"]
        assert len(rtl_inv) == 20
        s_chain = client.get("/api/v1/stock-360", headers=mfr1_hdr).json()
        assert s_chain["at_retailer"] == 20
        assert s_chain["at_distributor"] == 176

        # 6. Test Direct-Hop Mfr -> Rtl + Discrepancy Acceptance + Rejections + Missing Resolution!
        # Use 3 of the remaining 4 units in batch_ids[0] (40 units: 0..35 went to dst, 36..39 left)
        u_acc_uid, u_acc_url = batch_unit_urls[b0_id][36]
        u_lost_uid, _u_lost_url = batch_unit_urls[b0_id][37]
        u_found_uid, _u_found_url = batch_unit_urls[b0_id][38]
        u_foreign_uid, u_foreign_url = batch_unit_urls[b0_id][39]  # kept MANUFACTURED

        # Create a small Mfr -> Dst shipment (`direct_other`) to supply ALREADY_IN_SHIPMENT scan
        r_in_transit = client.post(
            "/api/v1/shipments",
            headers={**mfr2_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"receiver_company_id": str(dst_id), "qr_codes": [b2_units[0][1]]},
        )
        assert r_in_transit.status_code == 201

        # Concurrent Dispatch test on b2 (3 remaining units in b2: units 1, 2, 3)
        def _race_dispatch_b2() -> int:
            return client.post(
                "/api/v1/shipments",
                headers={**mfr2_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"receiver_company_id": str(dst_id), "batch_id": str(b2_id), "count": 2},
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            race_statuses = list(pool.map(lambda _: _race_dispatch_b2(), range(2)))
        assert sorted(race_statuses) == [201, 409]

        # Direct Mfr1 -> Rtl dispatch with 3 units
        r_direct = client.post(
            "/api/v1/shipments",
            headers={**mfr1_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "receiver_company_id": str(rtl_id),
                "qr_codes": [u_acc_url, _u_lost_url, _u_found_url],
            },
        )
        assert r_direct.status_code == 201
        direct_id = r_direct.json()["id"]

        # Scan u_acc twice (URL + compact) + bad codes + foreign + already held + wrong status
        compact_acc = u_acc_url.split("/v/", 1)[1]
        scan_payload = [
            u_acc_url,
            compact_acc,  # duplicate normalized -> ignored
            "not-a-valid-qr",  # index 2 -> INVALID_CODE
            "not-a-valid-qr",  # duplicate invalid -> ignored
            u_foreign_url,  # index 4 -> FOREIGN_UNIT
            d2s_codes[0],  # index 5 -> ALREADY_HELD at Rtl (no alert!)
            b2_units[0][1],  # index 6 -> ALREADY_IN_SHIPMENT
            uid_to_url[str(batch_unit_urls[b0_id][0][0])],  # index 7 -> held at Dst (WRONG_STATUS)
        ]

        # Without confirm_missing=true -> atomic 422 MISSING_NOT_CONFIRMED (missing_count == 2)
        r_unconf = client.post(
            f"/api/v1/shipments/{direct_id}/accept",
            headers={**rtl_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"qr_codes": scan_payload, "confirm_missing": False},
        )
        assert r_unconf.status_code == 422
        assert r_unconf.json()["code"] == "MISSING_NOT_CONFIRMED"
        assert r_unconf.json()["missing_count"] == 2

        # With confirm_missing=true -> accepts 1, marks 2 missing, logs 5 rejections
        r_disc = client.post(
            f"/api/v1/shipments/{direct_id}/accept",
            headers={**rtl_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"qr_codes": scan_payload, "confirm_missing": True},
        )
        assert r_disc.status_code == 200
        disc_body = r_disc.json()
        assert disc_body["shipment"]["status"] == "RECEIVED_WITH_DISCREPANCY"
        assert disc_body["summary"] == {"accepted": 1, "missing": 2, "rejected": 5}
        assert [(r["index"], r["reason"]) for r in disc_body["rejected"]] == [
            (2, "INVALID_CODE"),
            (4, "FOREIGN_UNIT"),
            (5, "ALREADY_HELD"),
            (6, "ALREADY_IN_SHIPMENT"),
            (7, "WRONG_STATUS"),
        ]

        # Rejections endpoint exposes qr_unit_id to brand Mfr1, hides from Rtl
        mfr_rej = client.get(f"/api/v1/shipments/{direct_id}/rejections", headers=mfr1_hdr).json()
        rtl_rej = client.get(f"/api/v1/shipments/{direct_id}/rejections", headers=rtl_hdr).json()
        assert len(mfr_rej["items"]) == 5
        assert any(r["qr_unit_id"] == str(u_foreign_uid) for r in mfr_rej["items"])
        assert all(r["qr_unit_id"] is None for r in rtl_rej["items"])

        # Verify generated FraudAlerts (`INVALID_CODE` HIGH; others MEDIUM; `ALREADY_HELD` None)
        with Session(migrator_engine) as m:
            alerts = list(
                m.scalars(
                    select(FraudAlert).where(FraudAlert.shipment_id == uuid.UUID(direct_id))
                ).all()
            )
            # INVALID_CODE + FOREIGN_UNIT + ALREADY_IN_SHIPMENT + WRONG_STATUS
            assert len(alerts) == 4
            assert any(
                a.qr_unit_id is None
                and a.alert_type == AlertType.UNEXPECTED_UNIT_IN_DELIVERY
                and a.severity == Severity.HIGH
                for a in alerts
            )
            held_unit_id = uuid.UUID(r_d2s.json()["items"][0]["qr_unit_id"])
            assert all(a.qr_unit_id != held_unit_id for a in alerts)

        # Resolve missing: u_lost as LOST (Brand CA/MG), u_found as FOUND (Admin Ops)
        r_lost = client.post(
            f"/api/v1/shipments/{direct_id}/items/{u_lost_uid}/resolve-lost",
            headers={**mfr1_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"reason": "Confirmed courier loss"},
        )
        assert r_lost.status_code == 200
        assert r_lost.json() == {
            "qr_unit_id": str(u_lost_uid),
            "resolution": "LOST",
            "unit_status": "REVOKED",
        }
        assert (
            client.post(
                f"/api/v1/shipments/{direct_id}/items/{u_lost_uid}/resolve-lost",
                headers={**mfr1_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"reason": "Duplicate"},
            ).json()["code"]
            == "ITEM_NOT_MISSING"
        )

        r_found = client.post(
            f"/api/v1/admin/companies/{rtl_id}/shipments/{direct_id}/items/{u_found_uid}/resolve-found",
            headers={**ops_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"reason": "Found in back room"},
        )
        assert r_found.status_code == 200
        assert r_found.json() == {
            "qr_unit_id": str(u_found_uid),
            "resolution": "FOUND",
            "unit_status": "AT_RETAILER",
        }

        # Final Stock 360 accounting across all 200 units
        s_final = client.get("/api/v1/stock-360", headers=mfr1_hdr).json()
        assert s_final["total_units"] == 200
        assert s_final["revoked"] == 1
        assert s_final["at_retailer"] == 22  # 20 via chain + 1 direct accepted + 1 resolved found
        assert s_final["at_distributor"] == 176
        assert s_final["manufactured"] == 1  # u_foreign
        assert s_final["missing"] == 0

        # 7. Brand link suspension mid-chain isolation: suspend Dst on Brand1; Brand2 keeps working
        assert (
            client.post(
                f"/api/v1/partners/{dst_id}/suspend",
                headers={**mfr1_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"reason": "Hold Brand 1 shipments"},
            ).status_code
            == 200
        )
        r_blocked_disp = client.post(
            "/api/v1/shipments",
            headers={**dst_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"receiver_company_id": str(sup_id), "batch_id": str(batch_ids[1]), "count": 1},
        )
        assert r_blocked_disp.status_code == 403
        assert r_blocked_disp.json()["code"] == "BRAND_LINK_SUSPENDED"

        # Brand 2 -> Dst accept still works seamlessly!
        b2_transit_id = r_in_transit.json()["id"]
        r_b2_acc = client.post(
            f"/api/v1/shipments/{b2_transit_id}/accept",
            headers={**dst_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"qr_codes": [b2_units[0][1]], "confirm_missing": False},
        )
        assert r_b2_acc.status_code == 200
        assert r_b2_acc.json()["shipment"]["status"] == "RECEIVED"
    finally:
        with Session(migrator_engine) as m:
            _cleanup_phase5(
                m,
                company_ids=cid_list,
                user_ids=uid_list,
                category_ids=cat_list,
            )
        migrator_engine.dispose()


def test_phase5_revoked_in_transit_stays_revoked_and_authorized_brands() -> None:
    """Verify revoked IN_TRANSIT units cannot be un-revoked by accept/cancel & /partners/brands."""
    get_settings.cache_clear()
    settings = get_settings()
    migrator_engine = create_engine(settings.sync_migrator_database_url, future=True)
    app = create_app()
    client = TestClient(app)

    uid_list: list[uuid.UUID] = []
    cid_list: list[uuid.UUID] = []
    cat_list: list[uuid.UUID] = []
    suffix = uuid.uuid4().hex[:6]
    pw = "StrongPass#2026RevBug"
    now = datetime.now(UTC)

    try:
        with Session(migrator_engine) as m:
            mfr_u = User(
                id=uuid.uuid4(),
                email=f"mfrr-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )
            dst_u = User(
                id=uuid.uuid4(),
                email=f"dstr-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )
            uid_list = [mfr_u.id, dst_u.id]
            m.add_all([mfr_u, dst_u])

            cat = Category(
                id=uuid.uuid4(),
                name=f"QA Cat {suffix}",
                slug=f"qa-cat-{suffix}",
                is_active=True,
                created_at=now,
                updated_at=now,
            )
            cat_list = [cat.id]
            m.add(cat)
            m.flush()

            mfr = Company(
                id=uuid.uuid4(),
                name=f"RevBrand {suffix}",
                type=CompanyType.MANUFACTURER,
                primary_category_id=cat.id,
                city="Mumbai",
                state="Maharashtra",
                status=CompanyStatus.ACTIVE,
            )
            dst = Company(
                id=uuid.uuid4(),
                name=f"RevDist {suffix}",
                type=CompanyType.DISTRIBUTOR,
                primary_category_id=cat.id,
                city="Pune",
                state="Maharashtra",
                status=CompanyStatus.ACTIVE,
            )
            cid_list = [mfr.id, dst.id]
            m.add_all([mfr, dst])
            m.flush()

            m.add_all(
                [
                    CompanyMember(
                        user_id=mfr_u.id, company_id=mfr.id, role=CompanyRole.COMPANY_ADMIN
                    ),
                    CompanyMember(
                        user_id=dst_u.id, company_id=dst.id, role=CompanyRole.COMPANY_ADMIN
                    ),
                    PartnerBrandLink(
                        id=uuid.uuid4(),
                        brand_company_id=mfr.id,
                        partner_company_id=dst.id,
                        status=PartnerLinkStatus.ACTIVE,
                        approved_by=mfr_u.id,
                        approved_at=now,
                    ),
                ]
            )
            prod = Product(
                id=uuid.uuid4(),
                company_id=mfr.id,
                category_id=cat.id,
                sku=f"REV-SKU-{suffix}",
                name="Rev Test Oil",
                mrp=Decimal("500.00"),
                created_at=now,
                updated_at=now,
            )
            m.add(prod)
            m.flush()
            batch = Batch(
                id=uuid.uuid4(),
                company_id=mfr.id,
                product_id=prod.id,
                batch_number=f"REV-B1-{suffix}",
                mfg_date=date(2026, 11, 1),
                exp_date=date(2028, 11, 1),
                total_units=10,
                generated_units=3,
            )
            m.add(batch)
            m.flush()
            unit_urls = _mint_units(
                m,
                settings=settings,
                company_id=mfr.id,
                batch_id=batch.id,
                actor_id=mfr_u.id,
                count=3,
                now=now,
            )
            m.commit()

        mfr_tok = client.post(
            "/api/v1/auth/login", json={"email": f"mfrr-{suffix}@example.com", "password": pw}
        ).json()["session"]["access_token"]
        dst_tok = client.post(
            "/api/v1/auth/login", json={"email": f"dstr-{suffix}@example.com", "password": pw}
        ).json()["session"]["access_token"]
        mfr_hdr = {"Authorization": f"Bearer {mfr_tok}"}
        dst_hdr = {"Authorization": f"Bearer {dst_tok}"}

        # 1. Distributor with 0 downstream partners still sees active authorized brand
        r_brands = client.get("/api/v1/partners/brands", headers=dst_hdr)
        assert r_brands.status_code == 200
        assert len(r_brands.json()) == 1
        assert r_brands.json()[0]["brand_company_id"] == str(cid_list[0])

        # 2. Revoke unit[0] while IN_TRANSIT, then accept -> unit[0] stays REVOKED & no active inv
        d1 = client.post(
            "/api/v1/shipments",
            headers={**mfr_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "receiver_company_id": str(cid_list[1]),
                "qr_codes": [unit_urls[0][1], unit_urls[1][1]],
            },
        )
        assert d1.status_code == 201
        sh1_id = d1.json()["id"]
        assert (
            client.post(
                f"/api/v1/units/{unit_urls[0][0]}/revoke",
                headers={**mfr_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"reason": "Defective unit in transit"},
            ).status_code
            == 200
        )
        acc1 = client.post(
            f"/api/v1/shipments/{sh1_id}/accept",
            headers={**dst_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"qr_codes": [unit_urls[0][1], unit_urls[1][1]], "confirm_missing": False},
        )
        assert acc1.status_code == 200
        u0_detail = client.get(f"/api/v1/units/{unit_urls[0][0]}", headers=mfr_hdr).json()
        u1_detail = client.get(f"/api/v1/units/{unit_urls[1][0]}", headers=mfr_hdr).json()
        assert u0_detail["status"] == "REVOKED"
        assert u1_detail["status"] == "IN_CUSTODY"
        dst_inv = client.get("/api/v1/inventory?status=ACTIVE", headers=dst_hdr).json()["items"]
        assert [row["qr_unit_id"] for row in dst_inv] == [str(unit_urls[1][0])]

        # 3. Revoke unit[2] while IN_TRANSIT, then cancel -> unit[2] stays REVOKED
        d2 = client.post(
            "/api/v1/shipments",
            headers={**mfr_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"receiver_company_id": str(cid_list[1]), "qr_codes": [unit_urls[2][1]]},
        )
        assert d2.status_code == 201
        sh2_id = d2.json()["id"]
        assert (
            client.post(
                f"/api/v1/units/{unit_urls[2][0]}/revoke",
                headers={**mfr_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"reason": "Damage before cancel"},
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v1/shipments/{sh2_id}/cancel",
                headers={**mfr_hdr, "Idempotency-Key": str(uuid.uuid4())},
            ).status_code
            == 200
        )
        u2_detail = client.get(f"/api/v1/units/{unit_urls[2][0]}", headers=mfr_hdr).json()
        assert u2_detail["status"] == "REVOKED"
        assert u2_detail["current_shipment_id"] is None
    finally:
        with Session(migrator_engine) as m:
            _cleanup_phase5(
                m,
                company_ids=cid_list,
                user_ids=uid_list,
                category_ids=cat_list,
            )
        migrator_engine.dispose()
