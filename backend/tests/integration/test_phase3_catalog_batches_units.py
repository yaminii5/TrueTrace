"""Integration tests for Phase 3 categories, product catalog, batches, and unit inspection."""

import uuid
from datetime import UTC, date, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from productensure.core.config import get_settings
from productensure.core.security import hash_password
from productensure.main import create_app
from productensure.models.audit import AuditLog, UnitStatusEvent
from productensure.models.auth import IdempotencyRecord, PasswordToken, RefreshToken, User
from productensure.models.catalog import Batch, Product, QrUnit
from productensure.models.enums import (
    ActorType,
    CompanyRole,
    CompanyStatus,
    CompanyType,
    InventoryStatus,
    PlatformRole,
    ShipmentStatus,
    UnitAction,
    UnitStatus,
    UserStatus,
)
from productensure.models.supply_chain import (
    Inventory,
    InventoryEvent,
    Shipment,
)
from productensure.models.tenancy import Category, Company, CompanyMember
from productensure.services.qr_crypto import generate_qr_token_and_url, parse_and_verify_qr_code


def _cleanup_phase3(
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
    inv_ids = (
        list(
            migrator.scalars(
                select(Inventory.id).where(Inventory.qr_unit_id.in_(unit_ids))
            ).all()
        )
        if unit_ids
        else []
    )

    if inv_ids:
        migrator.execute(delete(InventoryEvent).where(InventoryEvent.inventory_id.in_(inv_ids)))
        migrator.execute(delete(Inventory).where(Inventory.id.in_(inv_ids)))
    if unit_ids:
        migrator.execute(
            delete(UnitStatusEvent).where(UnitStatusEvent.qr_unit_id.in_(unit_ids))
        )
        migrator.execute(delete(QrUnit).where(QrUnit.id.in_(unit_ids)))
    if shipment_ids:
        migrator.execute(delete(Shipment).where(Shipment.id.in_(shipment_ids)))
    if batch_ids:
        migrator.execute(delete(Batch).where(Batch.id.in_(batch_ids)))
    if company_ids:
        migrator.execute(delete(Product).where(Product.company_id.in_(company_ids)))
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


def test_qr_crypto_generation_and_verification_pipeline() -> None:
    """Verify PRD §2.1 Base62 URL signing, compact code extraction & tamper rejection."""
    get_settings.cache_clear()
    settings = get_settings()
    token, token_hash, kv, url = generate_qr_token_and_url(settings)
    assert kv == 1
    assert "/v/" in url

    parsed_url = parse_and_verify_qr_code(settings, url)
    assert parsed_url is not None
    assert parsed_url.token == token
    assert parsed_url.token_hash == token_hash
    assert parsed_url.key_version == kv

    compact = url.split("/v/", 1)[1]
    parsed_compact = parse_and_verify_qr_code(settings, compact)
    assert parsed_compact is not None
    assert parsed_compact.token_hash == token_hash

    tampered = f"{compact[:-1]}{'0' if compact[-1] != '0' else '1'}"
    assert parse_and_verify_qr_code(settings, tampered) is None
    assert parse_and_verify_qr_code(settings, "not-a-valid-code") is None


def test_phase3_categories_products_batches_and_unit_inspection() -> None:
    """End-to-end test covering Phase 3 Admin categories, SKUs, batches, revocation & units."""
    get_settings.cache_clear()
    settings = get_settings()
    migrator_engine = create_engine(settings.sync_migrator_database_url, future=True)
    client = TestClient(create_app())

    uid_list: list[uuid.UUID] = []
    cid_list: list[uuid.UUID] = []
    cat_list: list[uuid.UUID] = []
    suffix = uuid.uuid4().hex[:6]
    pw = "StrongPass#2026Phase3"
    now = datetime.now(UTC)

    try:
        with Session(migrator_engine) as m:
            ops = User(
                id=uuid.uuid4(),
                email=f"ops3-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.PLATFORM_OPS,
                status=UserStatus.ACTIVE,
            )
            sup = User(
                id=uuid.uuid4(),
                email=f"sup3-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.SUPPORT,
                status=UserStatus.ACTIVE,
            )
            mfr_ca = User(
                id=uuid.uuid4(),
                email=f"mfrca3-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )
            mfr_mgr = User(
                id=uuid.uuid4(),
                email=f"mfrmgr3-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )
            mfr_staff = User(
                id=uuid.uuid4(),
                email=f"mfrstf3-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )
            other_mfr_u = User(
                id=uuid.uuid4(),
                email=f"othermfr3-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )
            dist_u = User(
                id=uuid.uuid4(),
                email=f"dist3-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )

            mfr_a = Company(
                id=uuid.uuid4(),
                name=f"Mfr A {suffix}",
                type=CompanyType.MANUFACTURER,
                status=CompanyStatus.ACTIVE,
            )
            mfr_b = Company(
                id=uuid.uuid4(),
                name=f"Mfr B {suffix}",
                type=CompanyType.MANUFACTURER,
                status=CompanyStatus.ACTIVE,
            )
            dist_c = Company(
                id=uuid.uuid4(),
                name=f"Dist C {suffix}",
                type=CompanyType.DISTRIBUTOR,
                status=CompanyStatus.ACTIVE,
            )
            m.add_all(
                [ops, sup, mfr_ca, mfr_mgr, mfr_staff, other_mfr_u, dist_u, mfr_a, mfr_b, dist_c]
            )
            m.flush()
            m.add_all(
                [
                    CompanyMember(
                        user_id=mfr_ca.id, company_id=mfr_a.id, role=CompanyRole.COMPANY_ADMIN
                    ),
                    CompanyMember(
                        user_id=mfr_mgr.id, company_id=mfr_a.id, role=CompanyRole.MANAGER
                    ),
                    CompanyMember(
                        user_id=mfr_staff.id, company_id=mfr_a.id, role=CompanyRole.STAFF
                    ),
                    CompanyMember(
                        user_id=other_mfr_u.id,
                        company_id=mfr_b.id,
                        role=CompanyRole.COMPANY_ADMIN,
                    ),
                    CompanyMember(
                        user_id=dist_u.id, company_id=dist_c.id, role=CompanyRole.COMPANY_ADMIN
                    ),
                ]
            )
            m.commit()
            uid_list.extend(
                [ops.id, sup.id, mfr_ca.id, mfr_mgr.id, mfr_staff.id, other_mfr_u.id, dist_u.id]
            )
            cid_list.extend([mfr_a.id, mfr_b.id, dist_c.id])

        def _login_hdr(email: str) -> dict[str, str]:
            tok = client.post(
                "/api/v1/auth/login", json={"email": email, "password": pw}
            ).json()["session"]["access_token"]
            return {"Authorization": f"Bearer {tok}"}

        ops_hdr = _login_hdr(f"ops3-{suffix}@example.com")
        sup_hdr = _login_hdr(f"sup3-{suffix}@example.com")
        ca_hdr = _login_hdr(f"mfrca3-{suffix}@example.com")
        mgr_hdr = _login_hdr(f"mfrmgr3-{suffix}@example.com")
        stf_hdr = _login_hdr(f"mfrstf3-{suffix}@example.com")
        other_hdr = _login_hdr(f"othermfr3-{suffix}@example.com")
        dist_hdr = _login_hdr(f"dist3-{suffix}@example.com")

        # 1. Admin Categories RBAC + Lifecycle
        assert (
            client.post(
                "/api/v1/admin/categories",
                headers={**sup_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"name": f"Blocked {suffix}", "slug": f"blk-{suffix}", "reason": "test"},
            ).status_code
            == 403
        )
        assert client.get("/api/v1/admin/categories", headers=sup_hdr).status_code == 200

        cat_res = client.post(
            "/api/v1/admin/categories",
            headers={**ops_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "name": f"Cosmetics {suffix}",
                "slug": f"cosmetics-{suffix}",
                "description": "Personal care SKUs",
                "reason": "Phase 3 category launch",
            },
        )
        assert cat_res.status_code == 201
        cat_id = cat_res.json()["id"]
        cat_list.append(uuid.UUID(cat_id))

        # Disable and re-enable category via PATCH
        deact = client.patch(
            f"/api/v1/admin/categories/{cat_id}",
            headers=ops_hdr,
            json={"is_active": False, "reason": "Temporary pause"},
        )
        assert deact.status_code == 200
        assert deact.json()["is_active"] is False

        # Inactive category rejected when creating product (422)
        bad_cat = client.post(
            "/api/v1/products",
            headers={**mgr_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "category_id": cat_id,
                "sku": f"SKU-{suffix}",
                "name": "Glow Cream",
                "mrp": "499.50",
            },
        )
        assert bad_cat.status_code == 422

        assert (
            client.patch(
                f"/api/v1/admin/categories/{cat_id}",
                headers=ops_hdr,
                json={"is_active": True, "reason": "Ready"},
            ).status_code
            == 200
        )

        # 2. Products CRUD, Decimal MRP serialization, Role checks & Isolation
        assert (
            client.post(
                "/api/v1/products",
                headers={**stf_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={
                    "category_id": cat_id,
                    "sku": f"STF-{suffix}",
                    "name": "Staff Denied",
                    "mrp": "100.00",
                },
            ).status_code
            == 403
        )
        assert client.get("/api/v1/products", headers=dist_hdr).status_code == 403

        p_res = client.post(
            "/api/v1/products",
            headers={**mgr_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "category_id": cat_id,
                "sku": f"GLOW-{suffix}",
                "name": "Radiant Serum",
                "pack_size": "50 ml",
                "mrp": "1499.50",
                "description": "Vitamin C Serum",
                "consumer_helpline": "1800-111-2222",
            },
        )
        assert p_res.status_code == 201
        assert p_res.json()["mrp"] == "1499.50"
        assert p_res.headers["location"].endswith(f"/products/{p_res.json()['id']}")
        pid = p_res.json()["id"]

        # Duplicate SKU -> 409 SKU_EXISTS
        dup_sku = client.post(
            "/api/v1/products",
            headers={**mgr_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "category_id": cat_id,
                "sku": f"GLOW-{suffix}",
                "name": "Duplicate SKU",
                "mrp": "100.00",
            },
        )
        assert dup_sku.status_code == 409
        assert dup_sku.json()["code"] == "SKU_EXISTS"

        # Explicit null patch clears nullable pack_size while preserving description
        patched = client.patch(
            f"/api/v1/products/{pid}",
            headers=mgr_hdr,
            json={"pack_size": None, "mrp": "1599.00"},
        )
        assert patched.status_code == 200
        assert patched.json()["pack_size"] is None
        assert patched.json()["mrp"] == "1599.00"
        assert patched.json()["description"] == "Vitamin C Serum"

        # Cross-tenant isolation -> 404
        assert client.get(f"/api/v1/products/{pid}", headers=other_hdr).status_code == 404
        assert (
            client.post(
                "/api/v1/batches",
                headers={**other_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={
                    "product_id": pid,
                    "batch_number": "CROSS-01",
                    "mfg_date": "2026-11-01",
                    "exp_date": "2027-11-01",
                    "total_units": 50,
                },
            ).status_code
            == 404
        )

        # Create deletable second product then delete (MANAGER forbidden, CA allowed)
        p2_id = client.post(
            "/api/v1/products",
            headers={**mgr_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "category_id": cat_id,
                "sku": f"DEL-{suffix}",
                "name": "Temp SKU",
                "mrp": "99.00",
            },
        ).json()["id"]
        assert client.delete(f"/api/v1/products/{p2_id}", headers=mgr_hdr).status_code == 403
        assert client.delete(f"/api/v1/products/{p2_id}", headers=ca_hdr).status_code == 204

        # 3. Batches Creation, Date validation, HAS_BATCHES & Batch Revocation
        bad_dates = client.post(
            "/api/v1/batches",
            headers={**mgr_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "product_id": pid,
                "batch_number": "BAD-DATE",
                "mfg_date": "2026-11-01",
                "exp_date": "2026-11-01",
                "total_units": 100,
            },
        )
        assert bad_dates.status_code == 422

        b_res = client.post(
            "/api/v1/batches",
            headers={**mgr_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "product_id": pid,
                "batch_number": f"B-{suffix}-01",
                "mfg_date": str(date.today() - timedelta(days=10)),
                "exp_date": str(date.today() + timedelta(days=365)),
                "total_units": 500,
            },
        )
        assert b_res.status_code == 201
        bid_active = uuid.UUID(b_res.json()["id"])

        b2_res = client.post(
            "/api/v1/batches",
            headers={**mgr_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "product_id": pid,
                "batch_number": f"B-{suffix}-02",
                "mfg_date": str(date.today() - timedelta(days=400)),
                "exp_date": str(date.today() - timedelta(days=5)),
                "total_units": 100,
            },
        )
        assert b2_res.status_code == 201
        bid_revoked = uuid.UUID(b2_res.json()["id"])

        # Product delete blocked once batches exist -> 409 HAS_BATCHES
        has_b = client.delete(f"/api/v1/products/{pid}", headers=ca_hdr)
        assert has_b.status_code == 409
        assert has_b.json()["code"] == "HAS_BATCHES"

        # Manager cannot revoke batch (403); CA revokes batch on one row with 0 unit events
        assert (
            client.post(
                f"/api/v1/batches/{bid_revoked}/revoke",
                headers={**mgr_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"reason": "Should fail"},
            ).status_code
            == 403
        )
        rev_b = client.post(
            f"/api/v1/batches/{bid_revoked}/revoke",
            headers={**ca_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"reason": "Quality recall"},
        )
        assert rev_b.status_code == 200
        assert rev_b.json()["revoked_at"] is not None
        assert rev_b.json()["revoked_reason"] == "Quality recall"

        assert (
            client.post(
                f"/api/v1/batches/{bid_revoked}/revoke",
                headers={**ca_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"reason": "Second revoke"},
            ).status_code
            == 409
        )

        # 4. Seed serialized units + history + active inventory to verify Unit Inspection & Revoke
        _, h_mfr, kv1, url_mfr = generate_qr_token_and_url(settings)
        _, h_dist, _, url_dist = generate_qr_token_and_url(settings)
        _, h_revb, _, url_revb = generate_qr_token_and_url(settings)

        u_mfr_id = uuid.uuid4()
        u_dist_id = uuid.uuid4()
        u_revb_id = uuid.uuid4()
        ship_id = uuid.uuid4()

        with Session(migrator_engine) as m:
            m.add(
                Shipment(
                    id=ship_id,
                    brand_company_id=mfr_a.id,
                    sender_company_id=mfr_a.id,
                    receiver_company_id=dist_c.id,
                    status=ShipmentStatus.RECEIVED,
                    expected_qty=1,
                    accepted_qty=1,
                    missing_qty=0,
                    dispatched_at=now - timedelta(hours=3),
                    dispatched_by=mfr_ca.id,
                    accepted_at=now - timedelta(hours=1),
                    accepted_by=dist_u.id,
                )
            )
            m.flush()
            m.add_all(
                [
                    QrUnit(
                        id=u_mfr_id,
                        company_id=mfr_a.id,
                        batch_id=bid_active,
                        public_token_hash=h_mfr,
                        key_version=kv1,
                        status=UnitStatus.MANUFACTURED,
                        current_holder_id=mfr_a.id,
                    ),
                    QrUnit(
                        id=u_dist_id,
                        company_id=mfr_a.id,
                        batch_id=bid_active,
                        public_token_hash=h_dist,
                        key_version=kv1,
                        status=UnitStatus.IN_CUSTODY,
                        current_holder_id=dist_c.id,
                        current_shipment_id=ship_id,
                    ),
                    QrUnit(
                        id=u_revb_id,
                        company_id=mfr_a.id,
                        batch_id=bid_revoked,
                        public_token_hash=h_revb,
                        key_version=kv1,
                        status=UnitStatus.MANUFACTURED,
                        current_holder_id=mfr_a.id,
                    ),
                ]
            )
            m.flush()
            m.add_all(
                [
                    UnitStatusEvent(
                        id=uuid.uuid4(),
                        qr_unit_id=u_dist_id,
                        previous_status=None,
                        new_status=UnitStatus.MANUFACTURED,
                        action=UnitAction.GENERATE,
                        actor_type=ActorType.SYSTEM,
                        company_id=mfr_a.id,
                        created_at=now - timedelta(hours=4),
                    ),
                    UnitStatusEvent(
                        id=uuid.uuid4(),
                        qr_unit_id=u_dist_id,
                        previous_status=UnitStatus.MANUFACTURED,
                        new_status=UnitStatus.IN_TRANSIT,
                        action=UnitAction.DISPATCH,
                        actor_type=ActorType.USER,
                        actor_user_id=mfr_ca.id,
                        company_id=mfr_a.id,
                        shipment_id=ship_id,
                        created_at=now - timedelta(hours=3),
                    ),
                    UnitStatusEvent(
                        id=uuid.uuid4(),
                        qr_unit_id=u_dist_id,
                        previous_status=UnitStatus.IN_TRANSIT,
                        new_status=UnitStatus.IN_CUSTODY,
                        action=UnitAction.ACCEPT,
                        actor_type=ActorType.USER,
                        actor_user_id=dist_u.id,
                        company_id=dist_c.id,
                        shipment_id=ship_id,
                        created_at=now - timedelta(hours=1),
                    ),
                    Inventory(
                        id=uuid.uuid4(),
                        company_id=dist_c.id,
                        qr_unit_id=u_dist_id,
                        status=InventoryStatus.ACTIVE,
                    ),
                ]
            )
            m.commit()

        # Verify batch revocation left 0 unit_status_events on u_revb_id & derived REVOKED/expired!
        rev_lookup = client.post(
            "/api/v1/units/lookup", headers=stf_hdr, json={"qr_code": url_revb}
        )
        assert rev_lookup.status_code == 200
        assert rev_lookup.json()["status"] == "MANUFACTURED"
        assert rev_lookup.json()["effective_status"] == "REVOKED"
        assert rev_lookup.json()["expired"] is True

        # Batch-revoked unit filtered under status=REVOKED, excluded under status=MANUFACTURED
        rev_units = client.get(
            f"/api/v1/units?batch_id={bid_revoked}&status=REVOKED", headers=stf_hdr
        ).json()["items"]
        assert len(rev_units) == 1
        mfr_units = client.get(
            f"/api/v1/units?batch_id={bid_revoked}&status=MANUFACTURED", headers=stf_hdr
        ).json()["items"]
        assert len(mfr_units) == 0

        # Invalid QR signature -> 422 INVALID_CODE; invisible unit for Distributor -> 404
        bad_qr = client.post("/api/v1/units/lookup", headers=dist_hdr, json={"qr_code": "bad-qr"})
        assert bad_qr.status_code == 422
        assert bad_qr.json()["code"] == "INVALID_CODE"
        inv_res = client.post(
            "/api/v1/units/lookup", headers=dist_hdr, json={"qr_code": url_mfr}
        )
        assert inv_res.status_code == 404

        # Distributor sees held unit with hidden shipment_id and Distributor event only
        dist_detail = client.get(f"/api/v1/units/{u_dist_id}", headers=dist_hdr)
        assert dist_detail.status_code == 200
        assert dist_detail.json()["current_shipment_id"] is None
        assert len(dist_detail.json()["history"]) == 1
        assert dist_detail.json()["history"][0]["action"] == "ACCEPT"

        # Manufacturer sees ALL 3 events + current_shipment_id
        mfr_detail = client.get(f"/api/v1/units/{u_dist_id}", headers=stf_hdr)
        assert mfr_detail.status_code == 200
        assert mfr_detail.json()["current_shipment_id"] == str(ship_id)
        assert [ev["action"] for ev in mfr_detail.json()["history"]] == [
            "GENERATE",
            "DISPATCH",
            "ACCEPT",
        ]

        # Manufacturer Manager revokes held unit -> marks inventory INACTIVE & audits
        rev_u = client.post(
            f"/api/v1/units/{u_dist_id}/revoke",
            headers={**mgr_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"reason": "Damaged seal reported"},
        )
        assert rev_u.status_code == 200
        assert rev_u.json()["effective_status"] == "REVOKED"
        with Session(migrator_engine) as m:
            inv_row = m.execute(
                select(Inventory).where(Inventory.qr_unit_id == u_dist_id)
            ).scalar_one()
            assert inv_row.status == InventoryStatus.INACTIVE

        # Admin reads and revokes another unit scoped to company_id (§9.7–9.8)
        assert (
            client.get(
                f"/api/v1/admin/companies/{mfr_b.id}/units/{u_mfr_id}", headers=sup_hdr
            ).status_code
            == 404
        )
        adm_get = client.get(
            f"/api/v1/admin/companies/{mfr_a.id}/units/{u_mfr_id}", headers=sup_hdr
        )
        assert adm_get.status_code == 200
        adm_rev = client.post(
            f"/api/v1/admin/companies/{mfr_a.id}/units/{u_mfr_id}/revoke",
            headers={**ops_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"reason": "Emergency recall"},
        )
        assert adm_rev.status_code == 200
        assert adm_rev.json()["effective_status"] == "REVOKED"

        # Check compact QR form lookup also returns REVOKED unit for Manufacturer
        compact_mfr = url_mfr.split("/v/", 1)[1]
        assert (
            client.post(
                "/api/v1/units/lookup", headers=ca_hdr, json={"qr_code": compact_mfr}
            ).json()["effective_status"]
            == "REVOKED"
        )
    finally:
        with Session(migrator_engine) as m:
            _cleanup_phase3(
                m,
                company_ids=cid_list,
                user_ids=uid_list,
                category_ids=cat_list,
            )
        migrator_engine.dispose()
