"""Integration tests for Phase 6 Retailer POS scan-to-sell lock & sales history (§7.3–7.4)."""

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
    CompanyRole,
    CompanyStatus,
    CompanyType,
    InventoryEventType,
    InventoryStatus,
    PartnerLinkStatus,
    PlatformRole,
    UnitAction,
    UnitStatus,
    UserStatus,
)
from productensure.models.supply_chain import (
    Inventory,
    InventoryEvent,
    Sale,
    Shipment,
    ShipmentItem,
    ShipmentScanRejection,
)
from productensure.models.tenancy import Category, Company, CompanyMember, PartnerBrandLink
from productensure.models.verification import FraudAlert
from productensure.services.qr_crypto import generate_qr_token_and_url


def _cleanup_phase6(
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

    if company_ids:
        migrator.execute(delete(Sale).where(Sale.retailer_id.in_(company_ids)))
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


def test_phase6_pos_sales_concurrency_isolation_and_history() -> None:
    """Verify POS lock, concurrency race, multi-brand isolation, revocation & history ledger."""
    get_settings.cache_clear()
    settings = get_settings()
    migrator_engine = create_engine(settings.sync_migrator_database_url, future=True)
    app = create_app()
    client = TestClient(app)

    uid_list: list[uuid.UUID] = []
    cid_list: list[uuid.UUID] = []
    cat_list: list[uuid.UUID] = []
    suffix = uuid.uuid4().hex[:6]
    pw_plain = "Phase6PosPass#2026!"
    pw_hash = hash_password(pw_plain)
    now = datetime.now(UTC)

    cat_id = uuid.uuid4()
    mfr1_id = uuid.uuid4()
    mfr2_id = uuid.uuid4()
    rtl1_id = uuid.uuid4()
    rtl2_id = uuid.uuid4()

    mfr1_uid = uuid.uuid4()
    mfr2_uid = uuid.uuid4()
    rtl1_admin_uid = uuid.uuid4()
    rtl1_staff_uid = uuid.uuid4()
    rtl2_uid = uuid.uuid4()
    ops_uid = uuid.uuid4()

    cid_list.extend([mfr1_id, mfr2_id, rtl1_id, rtl2_id])
    uid_list.extend([mfr1_uid, mfr2_uid, rtl1_admin_uid, rtl1_staff_uid, rtl2_uid, ops_uid])
    cat_list.append(cat_id)

    try:
        with Session(migrator_engine) as s:
            s.add(
                Category(
                    id=cat_id,
                    name=f"Phase6 Oils {suffix}",
                    slug=f"phase6-oils-{suffix}",
                    is_active=True,
                    created_at=now,
                    updated_at=now,
                )
            )
            s.add_all(
                [
                    Company(
                        id=mfr1_id,
                        name=f"P6 Brand One {suffix}",
                        type=CompanyType.MANUFACTURER,
                        primary_category_id=cat_id,
                        status=CompanyStatus.ACTIVE,
                        created_at=now,
                        updated_at=now,
                    ),
                    Company(
                        id=mfr2_id,
                        name=f"P6 Brand Two {suffix}",
                        type=CompanyType.MANUFACTURER,
                        primary_category_id=cat_id,
                        status=CompanyStatus.ACTIVE,
                        created_at=now,
                        updated_at=now,
                    ),
                    Company(
                        id=rtl1_id,
                        name=f"P6 Retailer One {suffix}",
                        type=CompanyType.RETAILER,
                        status=CompanyStatus.ACTIVE,
                        created_at=now,
                        updated_at=now,
                    ),
                    Company(
                        id=rtl2_id,
                        name=f"P6 Retailer Two {suffix}",
                        type=CompanyType.RETAILER,
                        status=CompanyStatus.ACTIVE,
                        created_at=now,
                        updated_at=now,
                    ),
                ]
            )
            s.add(
                User(
                    id=ops_uid,
                    email=f"ops-{suffix}@p6.local",
                    password_hash=pw_hash,
                    platform_role=PlatformRole.PLATFORM_OPS,
                    status=UserStatus.ACTIVE,
                    created_at=now,
                    updated_at=now,
                )
            )
            users_spec = [
                (mfr1_uid, mfr1_id, CompanyRole.COMPANY_ADMIN, f"mfr1-{suffix}@p6.local"),
                (mfr2_uid, mfr2_id, CompanyRole.COMPANY_ADMIN, f"mfr2-{suffix}@p6.local"),
                (rtl1_admin_uid, rtl1_id, CompanyRole.COMPANY_ADMIN, f"rtl1adm-{suffix}@p6.local"),
                (rtl1_staff_uid, rtl1_id, CompanyRole.STAFF, f"rtl1stf-{suffix}@p6.local"),
                (rtl2_uid, rtl2_id, CompanyRole.COMPANY_ADMIN, f"rtl2-{suffix}@p6.local"),
            ]
            for user_id, _cid, _role, email in users_spec:
                s.add(
                    User(
                        id=user_id,
                        email=email,
                        password_hash=pw_hash,
                        status=UserStatus.ACTIVE,
                        created_at=now,
                        updated_at=now,
                    )
                )
            s.flush()
            for user_id, comp_id, role, _email in users_spec:
                s.add(
                    CompanyMember(
                        company_id=comp_id,
                        user_id=user_id,
                        role=role,
                    )
                )

            # Partner links: Rtl1 <-> Mfr1 ACTIVE, Rtl1 <-> Mfr2 ACTIVE, Rtl2 <-> Mfr1 ACTIVE
            for brand_id, partner_id, inviter_uid in [
                (mfr1_id, rtl1_id, mfr1_uid),
                (mfr2_id, rtl1_id, mfr2_uid),
                (mfr1_id, rtl2_id, mfr1_uid),
            ]:
                s.add(
                    PartnerBrandLink(
                        id=uuid.uuid4(),
                        brand_company_id=brand_id,
                        partner_company_id=partner_id,
                        invited_by_company_id=brand_id,
                        invited_by_user_id=inviter_uid,
                        status=PartnerLinkStatus.ACTIVE,
                        approved_by=inviter_uid,
                        approved_at=now,
                        created_at=now,
                        updated_at=now,
                    )
                )

            # Products & Batches
            prod1_id = uuid.uuid4()
            prod2_id = uuid.uuid4()
            s.add_all(
                [
                    Product(
                        id=prod1_id,
                        company_id=mfr1_id,
                        category_id=cat_id,
                        sku=f"P6-SKU1-{suffix}",
                        name="Apex Synth 5W-30",
                        pack_size="1L",
                        mrp=Decimal("599.00"),
                        created_at=now,
                        updated_at=now,
                    ),
                    Product(
                        id=prod2_id,
                        company_id=mfr2_id,
                        category_id=cat_id,
                        sku=f"P6-SKU2-{suffix}",
                        name="Veloce Brake Fluid",
                        pack_size="500ml",
                        mrp=Decimal("325.50"),
                        created_at=now,
                        updated_at=now,
                    ),
                ]
            )
            s.flush()
            b1_id = uuid.uuid4()
            b1_rev_id = uuid.uuid4()
            b2_id = uuid.uuid4()
            s.add_all(
                [
                    Batch(
                        id=b1_id,
                        company_id=mfr1_id,
                        product_id=prod1_id,
                        batch_number=f"B6-ACTIVE-{suffix}",
                        mfg_date=date(2026, 1, 1),
                        exp_date=date(2028, 1, 1),
                        total_units=20,
                        generated_units=8,
                        created_at=now,
                    ),
                    Batch(
                        id=b1_rev_id,
                        company_id=mfr1_id,
                        product_id=prod1_id,
                        batch_number=f"B6-REVOKABLE-{suffix}",
                        mfg_date=date(2026, 2, 1),
                        exp_date=date(2028, 2, 1),
                        total_units=10,
                        generated_units=2,
                        created_at=now,
                    ),
                    Batch(
                        id=b2_id,
                        company_id=mfr2_id,
                        product_id=prod2_id,
                        batch_number=f"B6-MFR2-{suffix}",
                        mfg_date=date(2026, 3, 1),
                        exp_date=date(2028, 3, 1),
                        total_units=10,
                        generated_units=2,
                        created_at=now,
                    ),
                ]
            )
            s.flush()

            b1_units = _mint_units(
                s,
                settings=settings,
                company_id=mfr1_id,
                batch_id=b1_id,
                actor_id=mfr1_uid,
                count=8,
                now=now,
            )
            b1_rev_units = _mint_units(
                s,
                settings=settings,
                company_id=mfr1_id,
                batch_id=b1_rev_id,
                actor_id=mfr1_uid,
                count=2,
                now=now,
            )
            b2_units = _mint_units(
                s,
                settings=settings,
                company_id=mfr2_id,
                batch_id=b2_id,
                actor_id=mfr2_uid,
                count=2,
                now=now,
            )
            s.commit()

        # Login helpers
        def _login(email: str) -> dict[str, str]:
            r = client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": pw_plain},
            )
            assert r.status_code == 200, r.text
            token = r.json()["session"]["access_token"]
            client.cookies.clear()
            return {"Authorization": f"Bearer {token}"}

        ops_hdr = _login(f"ops-{suffix}@p6.local")
        mfr1_hdr = _login(f"mfr1-{suffix}@p6.local")
        mfr2_hdr = _login(f"mfr2-{suffix}@p6.local")
        rtl1_adm_hdr = _login(f"rtl1adm-{suffix}@p6.local")
        rtl1_stf_hdr = _login(f"rtl1stf-{suffix}@p6.local")
        rtl2_hdr = _login(f"rtl2-{suffix}@p6.local")

        # Assign b1_units:
        # [0]: normal sale at Rtl1 (STAFF)
        # [1]: concurrent POS race at Rtl1
        # [2]: suspended brand test -> later sold after reactivation
        # [3]: unit revoked at Rtl1
        # [4]: left IN_TRANSIT to Rtl1
        # [5]: shipped to & held by Rtl2
        # [6]: stays MANUFACTURED at Mfr1
        # [7]: extra spare

        def _dispatch_and_accept(
            brand_hdr: dict[str, str],
            recv_id: uuid.UUID,
            recv_hdr: dict[str, str],
            urls: list[str],
        ) -> uuid.UUID:
            rs = client.post(
                "/api/v1/shipments",
                headers={**brand_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"receiver_company_id": str(recv_id), "qr_codes": urls},
            )
            assert rs.status_code == 201, rs.text
            sid = uuid.UUID(rs.json()["id"])
            ra = client.post(
                f"/api/v1/shipments/{sid}/accept",
                headers={**recv_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"qr_codes": urls, "confirm_missing": False},
            )
            assert ra.status_code == 200, ra.text
            return sid

        _dispatch_and_accept(
            mfr1_hdr,
            rtl1_id,
            rtl1_adm_hdr,
            [b1_units[0][1], b1_units[1][1], b1_units[2][1], b1_units[3][1]],
        )
        _dispatch_and_accept(
            mfr1_hdr,
            rtl1_id,
            rtl1_adm_hdr,
            [b1_rev_units[0][1]],
        )
        _dispatch_and_accept(
            mfr2_hdr,
            rtl1_id,
            rtl1_adm_hdr,
            [b2_units[0][1], b2_units[1][1]],
        )
        _dispatch_and_accept(
            mfr1_hdr,
            rtl2_id,
            rtl2_hdr,
            [b1_units[5][1]],
        )
        # Unit [4] dispatched IN_TRANSIT to Rtl1 without accept
        r_in_transit = client.post(
            "/api/v1/shipments",
            headers={**mfr1_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"receiver_company_id": str(rtl1_id), "qr_codes": [b1_units[4][1]]},
        )
        assert r_in_transit.status_code == 201

        # 1. Non-retailer role checks
        r_mfr_sell = client.post(
            "/api/v1/sales",
            headers={**mfr1_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"qr_code": b1_units[6][1]},
        )
        assert r_mfr_sell.status_code == 403
        assert r_mfr_sell.json()["code"] == "COMPANY_TYPE_FORBIDDEN"

        r_mfr_hist = client.get("/api/v1/sales", headers=mfr1_hdr)
        assert r_mfr_hist.status_code == 403
        assert r_mfr_hist.json()["code"] == "COMPANY_TYPE_FORBIDDEN"

        # 2. Invalid code & wrong origin
        for bad_code in ["garbage-code", "https://evil.example/v/1.abc.def"]:
            r_bad = client.post(
                "/api/v1/sales",
                headers={**rtl1_stf_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"qr_code": bad_code},
            )
            assert r_bad.status_code == 422
            assert r_bad.json()["code"] == "INVALID_CODE"

        # 3. Unowned / IN_TRANSIT / held by Rtl2 -> 409 UNIT_NOT_IN_INVENTORY
        for not_owned_url in [b1_units[6][1], b1_units[4][1], b1_units[5][1]]:
            r_not_inv = client.post(
                "/api/v1/sales",
                headers={**rtl1_stf_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"qr_code": not_owned_url},
            )
            assert r_not_inv.status_code == 409
            assert r_not_inv.json()["code"] == "UNIT_NOT_IN_INVENTORY"

        # 4. Multi-brand isolation & brand-link suspension
        r_susp_link = client.post(
            f"/api/v1/partners/{rtl1_id}/suspend",
            headers={**mfr1_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"reason": "Temporary credit review"},
        )
        assert r_susp_link.status_code == 200

        r_mfr1_blocked = client.post(
            "/api/v1/sales",
            headers={**rtl1_stf_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"qr_code": b1_units[2][1]},
        )
        assert r_mfr1_blocked.status_code == 403
        assert r_mfr1_blocked.json()["code"] == "BRAND_LINK_SUSPENDED"

        # Mfr2 stays sellable by the exact same retailer!
        r_mfr2_ok = client.post(
            "/api/v1/sales",
            headers={**rtl1_stf_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"qr_code": b2_units[0][1]},
        )
        assert r_mfr2_ok.status_code == 201, r_mfr2_ok.text
        assert r_mfr2_ok.headers["Location"] == f"/api/v1/sales/{r_mfr2_ok.json()['id']}"
        assert r_mfr2_ok.json()["qr_unit_id"] == str(b2_units[0][0])

        # Rejected brand link -> 403 BRAND_LINK_REJECTED on remaining Mfr2 stock
        with Session(migrator_engine) as s:
            s.execute(
                update(PartnerBrandLink)
                .where(
                    PartnerBrandLink.brand_company_id == mfr2_id,
                    PartnerBrandLink.partner_company_id == rtl1_id,
                )
                .values(
                    status=PartnerLinkStatus.REJECTED,
                    rejected_at=datetime.now(UTC),
                    rejection_reason="Agreement terminated",
                )
            )
            s.commit()

        r_mfr2_rej = client.post(
            "/api/v1/sales",
            headers={**rtl1_stf_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"qr_code": b2_units[1][1]},
        )
        assert r_mfr2_rej.status_code == 403
        assert r_mfr2_rej.json()["code"] == "BRAND_LINK_REJECTED"

        # Reactivate Mfr1 link so Mfr1 POS sales resume
        r_react_link = client.post(
            f"/api/v1/partners/{rtl1_id}/reactivate",
            headers={**mfr1_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"reason": "Credit cleared"},
        )
        assert r_react_link.status_code == 200

        # 5. Revoked unit & revoked batch -> 409 UNIT_REVOKED
        r_rev_u = client.post(
            f"/api/v1/units/{b1_units[3][0]}/revoke",
            headers={**mfr1_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"reason": "Damaged neck seal reported"},
        )
        assert r_rev_u.status_code == 200

        r_sell_rev_u = client.post(
            "/api/v1/sales",
            headers={**rtl1_stf_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"qr_code": b1_units[3][1]},
        )
        assert r_sell_rev_u.status_code == 409
        assert r_sell_rev_u.json()["code"] == "UNIT_REVOKED"

        r_rev_b = client.post(
            f"/api/v1/batches/{b1_rev_id}/revoke",
            headers={**mfr1_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"reason": "QC viscosity recall"},
        )
        assert r_rev_b.status_code == 200

        r_sell_rev_b = client.post(
            "/api/v1/sales",
            headers={**rtl1_stf_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"qr_code": b1_rev_units[0][1]},
        )
        assert r_sell_rev_b.status_code == 409
        assert r_sell_rev_b.json()["code"] == "UNIT_REVOKED"

        # 6. Happy-path sale + idempotency replay + duplicate rejection + side effects
        compact_u0 = b1_units[0][1].split("/v/", 1)[1]
        idem_key_u0 = str(uuid.uuid4())
        r_sale0 = client.post(
            "/api/v1/sales",
            headers={**rtl1_stf_hdr, "Idempotency-Key": idem_key_u0},
            json={"qr_code": compact_u0},
        )
        assert r_sale0.status_code == 201, r_sale0.text
        s0_body = r_sale0.json()
        assert s0_body["qr_unit_id"] == str(b1_units[0][0])
        assert s0_body["sold_by"] == str(rtl1_staff_uid)
        assert s0_body["product"]["sku"] == f"P6-SKU1-{suffix}"
        assert s0_body["product"]["mrp"] == "599.00"
        assert r_sale0.headers["Location"] == f"/api/v1/sales/{s0_body['id']}"

        # Replay identical key returns cached 201 rather than 409 ALREADY_SOLD
        r_replay = client.post(
            "/api/v1/sales",
            headers={**rtl1_stf_hdr, "Idempotency-Key": idem_key_u0},
            json={"qr_code": compact_u0},
        )
        assert r_replay.status_code == 201
        assert r_replay.json()["id"] == s0_body["id"]

        # New key on already-sold unit -> 409 ALREADY_SOLD
        r_dup = client.post(
            "/api/v1/sales",
            headers={**rtl1_stf_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"qr_code": b1_units[0][1]},
        )
        assert r_dup.status_code == 409
        assert r_dup.json()["code"] == "ALREADY_SOLD"

        # Inspect DB side effects on unit 0
        with Session(migrator_engine) as s:
            u0 = s.get(QrUnit, b1_units[0][0])
            assert u0 is not None and u0.status == UnitStatus.SOLD
            sell_evts = list(
                s.scalars(
                    select(UnitStatusEvent).where(
                        UnitStatusEvent.qr_unit_id == b1_units[0][0],
                        UnitStatusEvent.action == UnitAction.SELL,
                    )
                ).all()
            )
            assert len(sell_evts) == 1
            assert sell_evts[0].previous_status == UnitStatus.AT_RETAILER
            assert sell_evts[0].new_status == UnitStatus.SOLD

            inv0 = s.scalar(
                select(Inventory).where(
                    Inventory.company_id == rtl1_id,
                    Inventory.qr_unit_id == b1_units[0][0],
                )
            )
            assert inv0 is not None and inv0.status == InventoryStatus.INACTIVE
            inv_sold_evts = list(
                s.scalars(
                    select(InventoryEvent).where(
                        InventoryEvent.inventory_id == inv0.id,
                        InventoryEvent.event_type == InventoryEventType.SOLD,
                    )
                ).all()
            )
            assert len(inv_sold_evts) == 1

        # Verify Stock 360° reflects `sold == 1` on Mfr1
        r_360 = client.get("/api/v1/stock-360", headers=mfr1_hdr)
        assert r_360.status_code == 200
        assert r_360.json()["sold"] == 1

        # 7. Concurrent two-thread POS sale race on unit 1 (1 x 201 + 1 x 409 ALREADY_SOLD)
        compact_u1 = b1_units[1][1].split("/v/", 1)[1]

        def _race_sell(qr_val: str) -> tuple[int, str | None]:
            with TestClient(app) as thread_client:
                resp = thread_client.post(
                    "/api/v1/sales",
                    headers={**rtl1_stf_hdr, "Idempotency-Key": str(uuid.uuid4())},
                    json={"qr_code": qr_val},
                )
                code = resp.json().get("code") if resp.status_code >= 400 else None
                return resp.status_code, code

        with ThreadPoolExecutor(max_workers=2) as pool:
            race_results = list(pool.map(_race_sell, [b1_units[1][1], compact_u1]))

        statuses = sorted(st for st, _ in race_results)
        assert statuses == [201, 409], race_results
        err_codes = [c for st, c in race_results if st == 409]
        assert err_codes == ["ALREADY_SOLD"]

        with Session(migrator_engine) as s:
            sale_rows = list(
                s.scalars(select(Sale).where(Sale.qr_unit_id == b1_units[1][0])).all()
            )
            assert len(sale_rows) == 1

        # 8. Suspended retailer kill-switch blocks POS sell
        r_admin_susp = client.post(
            f"/api/v1/admin/companies/{rtl1_id}/suspend",
            headers={**ops_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"reason": "POS compliance review"},
        )
        assert r_admin_susp.status_code == 200, r_admin_susp.text

        r_susp_rtl = client.post(
            "/api/v1/sales",
            headers={**rtl1_stf_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"qr_code": b1_units[2][1]},
        )
        assert r_susp_rtl.status_code == 403
        assert r_susp_rtl.json()["code"] == "COMPANY_SUSPENDED"

        r_admin_react = client.post(
            f"/api/v1/admin/companies/{rtl1_id}/reactivate",
            headers={**ops_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"reason": "POS review passed"},
        )
        assert r_admin_react.status_code == 200, r_admin_react.text

        # Complete 1 more sale so Rtl1 has 4 sales total for pagination & filtering
        r_sale2 = client.post(
            "/api/v1/sales",
            headers={**rtl1_adm_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"qr_code": b1_units[2][1]},
        )
        assert r_sale2.status_code == 201

        # 9. Sales history ordering (`sold_at DESC, id DESC`), date filter, and cursor pagination
        r_p1 = client.get("/api/v1/sales?limit=2", headers=rtl1_stf_hdr)
        assert r_p1.status_code == 200, r_p1.text
        p1 = r_p1.json()
        assert len(p1["items"]) == 2
        assert p1["next_cursor"] is not None

        r_p2 = client.get(
            f"/api/v1/sales?limit=2&cursor={p1['next_cursor']}",
            headers=rtl1_stf_hdr,
        )
        assert r_p2.status_code == 200
        p2 = r_p2.json()
        assert len(p2["items"]) == 2
        all_items = p1["items"] + p2["items"]
        all_ids = [item["id"] for item in all_items]
        assert len(set(all_ids)) == 4
        # Strictly non-increasing sold_at
        sold_times = [datetime.fromisoformat(item["sold_at"]) for item in all_items]
        assert sold_times == sorted(sold_times, reverse=True)

        # Date-only filter & reversed range 422 check
        today_str = datetime.now(UTC).date().isoformat()
        r_date = client.get(f"/api/v1/sales?from={today_str}&to={today_str}", headers=rtl1_adm_hdr)
        assert r_date.status_code == 200
        assert len(r_date.json()["items"]) == 4

        future_str = (datetime.now(UTC).date() + timedelta(days=2)).isoformat()
        r_empty = client.get(f"/api/v1/sales?from={future_str}", headers=rtl1_adm_hdr)
        assert r_empty.status_code == 200
        assert r_empty.json()["items"] == []

        r_bad_range = client.get(
            f"/api/v1/sales?from={future_str}&to={today_str}",
            headers=rtl1_adm_hdr,
        )
        assert r_bad_range.status_code == 422
        assert r_bad_range.json()["code"] == "VALIDATION_FAILED"

        # Rtl2 has 0 sales
        r_rtl2_sales = client.get("/api/v1/sales", headers=rtl2_hdr)
        assert r_rtl2_sales.status_code == 200
        assert r_rtl2_sales.json()["items"] == []

    finally:
        with Session(migrator_engine) as s:
            _cleanup_phase6(
                s,
                company_ids=cid_list,
                user_ids=uid_list,
                category_ids=cat_list,
            )
