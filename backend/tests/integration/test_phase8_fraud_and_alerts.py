"""Integration tests for Phase 8: Fraud Rules Engine, Investigation Queue & Brand Views."""

import re
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from productensure.core.cache import InMemoryCacheBackend, get_cache_backend
from productensure.core.config import get_settings
from productensure.core.security import hash_password
from productensure.main import create_app
from productensure.models.audit import AuditLog, DeviceBlocklist, UnitStatusEvent
from productensure.models.auth import IdempotencyRecord, RefreshToken, User
from productensure.models.catalog import Batch, Product, QrUnit
from productensure.models.enums import (
    AlertStatus,
    AlertType,
    CompanyRole,
    CompanyStatus,
    CompanyType,
    Confidence,
    LocationSource,
    PlatformRole,
    ReportStatus,
    Severity,
    UnitStatus,
    UserStatus,
)
from productensure.models.tenancy import Category, Company, CompanyMember
from productensure.models.verification import FraudAlert, FraudReport, OtpChallenge, ScanEvent
from productensure.services.notifications import ConsoleSMSProvider, get_sms_provider
from productensure.services.otp import OtpPurpose, hash_phone
from productensure.services.public_security import GeoRegionResult
from productensure.services.qr_crypto import generate_qr_token_and_url, parse_and_verify_qr_code


def _extract_nonce(html: str) -> str | None:
    m = re.search(r'data-nonce="([^"]*)"', html)
    if not m:
        return None
    val = m.group(1).strip()
    return val or None


def _cleanup_phase8(
    migrator: Session,
    *,
    company_ids: list[uuid.UUID],
    user_ids: list[uuid.UUID],
    category_ids: list[uuid.UUID],
    unit_ids: list[uuid.UUID],
    report_ids: list[uuid.UUID],
    phone_hashes: list[str],
) -> None:
    alert_ids: list[uuid.UUID] = []
    if company_ids:
        alert_ids = list(
            migrator.scalars(
                select(FraudAlert.id).where(FraudAlert.company_id.in_(company_ids))
            ).all()
        )
    if alert_ids or user_ids:
        migrator.execute(
            delete(DeviceBlocklist).where(
                DeviceBlocklist.alert_id.in_(alert_ids)
                | DeviceBlocklist.created_by.in_(user_ids)
            )
        )
    if user_ids:
        migrator.execute(delete(IdempotencyRecord).where(IdempotencyRecord.user_id.in_(user_ids)))
        migrator.execute(
            delete(RefreshToken).where(
                RefreshToken.company_id.in_(company_ids) | RefreshToken.user_id.in_(user_ids)
            )
        )
    if phone_hashes:
        ch_ids = list(
            migrator.scalars(
                select(OtpChallenge.id).where(OtpChallenge.phone_hash.in_(phone_hashes))
            ).all()
        )
        r_ids = list(
            migrator.scalars(
                select(FraudReport.id).where(FraudReport.reporter_phone_hash.in_(phone_hashes))
            ).all()
        )
        report_ids = list(set(report_ids + r_ids))
        if ch_ids:
            migrator.execute(delete(OtpChallenge).where(OtpChallenge.id.in_(ch_ids)))
    if report_ids:
        migrator.execute(delete(OtpChallenge).where(OtpChallenge.consumed_report_id.in_(report_ids)))
        migrator.execute(delete(FraudReport).where(FraudReport.id.in_(report_ids)))
    if company_ids:
        migrator.execute(delete(FraudAlert).where(FraudAlert.company_id.in_(company_ids)))
    if unit_ids:
        migrator.execute(delete(ScanEvent).where(ScanEvent.qr_unit_id.in_(unit_ids)))
        migrator.execute(delete(UnitStatusEvent).where(UnitStatusEvent.qr_unit_id.in_(unit_ids)))
        migrator.execute(delete(QrUnit).where(QrUnit.id.in_(unit_ids)))
    if company_ids or user_ids:
        migrator.execute(
            delete(AuditLog).where(
                AuditLog.company_id.in_(company_ids) | AuditLog.actor_user_id.in_(user_ids)
            )
        )
    if company_ids:
        migrator.execute(delete(Batch).where(Batch.company_id.in_(company_ids)))
        migrator.execute(delete(Product).where(Product.company_id.in_(company_ids)))
        migrator.execute(delete(CompanyMember).where(CompanyMember.company_id.in_(company_ids)))
        migrator.execute(delete(Company).where(Company.id.in_(company_ids)))
    if category_ids:
        migrator.execute(delete(Category).where(Category.id.in_(category_ids)))
    if user_ids:
        migrator.execute(delete(User).where(User.id.in_(user_ids)))
    migrator.commit()


def test_phase8_fraud_engine_investigation_blocklist_and_brand_views() -> None:
    """Verify fraud rules, admin investigation/blocklist RBAC, reports, and brand read views."""
    get_settings.cache_clear()
    settings = get_settings()
    verify_origin = settings.verify_origin.rstrip("/")
    same_origin = {"Origin": verify_origin, "User-Agent": "Mozilla/5.0"}
    migrator_engine = create_engine(settings.sync_migrator_database_url, future=True)

    cache = InMemoryCacheBackend()
    sms = ConsoleSMSProvider()
    app = create_app()
    app.dependency_overrides[get_cache_backend] = lambda: cache
    app.dependency_overrides[get_sms_provider] = lambda: sms

    suffix = uuid.uuid4().hex[:6]
    now = datetime.now(UTC)
    today = now.date()
    pw = "Phase8Pass#2026!"

    cat_id = uuid.uuid4()
    mfr1_id = uuid.uuid4()
    mfr2_id = uuid.uuid4()
    dst_id = uuid.uuid4()
    rtl_id = uuid.uuid4()

    analyst_id = uuid.uuid4()
    support_id = uuid.uuid4()
    ops_id = uuid.uuid4()
    super_id = uuid.uuid4()
    mfr1_uid = uuid.uuid4()
    mfr2_uid = uuid.uuid4()
    dst_uid = uuid.uuid4()

    prod1_id = uuid.uuid4()
    prod2_id = uuid.uuid4()
    b1_id = uuid.uuid4()
    b2_id = uuid.uuid4()

    unit_ids: list[uuid.UUID] = []
    report_ids: list[uuid.UUID] = []
    phone_hashes: list[str] = []

    def _new_unit() -> tuple[uuid.UUID, str, str]:
        _tok, _thash, _kv, url = generate_qr_token_and_url(settings)
        uid = uuid.uuid4()
        compact = url.split("/v/", 1)[1]
        unit_ids.append(uid)
        parsed = parse_and_verify_qr_code(settings, compact)
        assert parsed is not None
        return uid, parsed.token_hash, compact

    u_multi_id, h_multi, c_multi = _new_unit()
    u_travel_id, h_travel, c_travel = _new_unit()
    u_notravel_id, h_notravel, c_notravel = _new_unit()
    u_near_id, h_near, c_near = _new_unit()
    u_missing_id, h_missing, c_missing = _new_unit()
    u_preretail_id, h_preretail, c_preretail = _new_unit()
    u_mfr2_missing_id, h_mfr2_missing, c_mfr2_missing = _new_unit()

    user_ids = [analyst_id, support_id, ops_id, super_id, mfr1_uid, mfr2_uid, dst_uid]
    company_ids = [mfr1_id, mfr2_id, dst_id, rtl_id]

    try:
        with Session(migrator_engine) as s:
            s.add(
                Category(
                    id=cat_id,
                    name=f"P8 Cat {suffix}",
                    slug=f"p8-cat-{suffix}",
                    created_at=now,
                )
            )
            s.add_all(
                [
                    Company(
                        id=mfr1_id,
                        name=f"P8 Mfr1 {suffix}",
                        type=CompanyType.MANUFACTURER,
                        status=CompanyStatus.ACTIVE,
                        created_at=now,
                        updated_at=now,
                    ),
                    Company(
                        id=mfr2_id,
                        name=f"P8 Mfr2 {suffix}",
                        type=CompanyType.MANUFACTURER,
                        status=CompanyStatus.ACTIVE,
                        created_at=now,
                        updated_at=now,
                    ),
                    Company(
                        id=dst_id,
                        name=f"P8 Dst {suffix}",
                        type=CompanyType.DISTRIBUTOR,
                        status=CompanyStatus.ACTIVE,
                        created_at=now,
                        updated_at=now,
                    ),
                    Company(
                        id=rtl_id,
                        name=f"P8 Rtl {suffix}",
                        type=CompanyType.RETAILER,
                        status=CompanyStatus.ACTIVE,
                        created_at=now,
                        updated_at=now,
                    ),
                ]
            )
            s.flush()
            staff_specs = [
                (analyst_id, f"analyst-{suffix}@p8.local", PlatformRole.FRAUD_ANALYST),
                (support_id, f"support-{suffix}@p8.local", PlatformRole.SUPPORT),
                (ops_id, f"ops-{suffix}@p8.local", PlatformRole.PLATFORM_OPS),
                (super_id, f"super-{suffix}@p8.local", PlatformRole.SUPER_ADMIN),
                (mfr1_uid, f"mfr1-{suffix}@p8.local", PlatformRole.NONE),
                (mfr2_uid, f"mfr2-{suffix}@p8.local", PlatformRole.NONE),
                (dst_uid, f"dst-{suffix}@p8.local", PlatformRole.NONE),
            ]
            for uid, email, prole in staff_specs:
                s.add(
                    User(
                        id=uid,
                        email=email,
                        password_hash=hash_password(pw),
                        platform_role=prole,
                        status=UserStatus.ACTIVE,
                        created_at=now,
                        updated_at=now,
                    )
                )
            s.flush()
            s.add_all(
                [
                    CompanyMember(
                        user_id=mfr1_uid,
                        company_id=mfr1_id,
                        role=CompanyRole.COMPANY_ADMIN,
                    ),
                    CompanyMember(
                        user_id=mfr2_uid,
                        company_id=mfr2_id,
                        role=CompanyRole.COMPANY_ADMIN,
                    ),
                    CompanyMember(
                        user_id=dst_uid,
                        company_id=dst_id,
                        role=CompanyRole.COMPANY_ADMIN,
                    ),
                ]
            )
            s.add_all(
                [
                    Product(
                        id=prod1_id,
                        company_id=mfr1_id,
                        category_id=cat_id,
                        sku=f"P8-SKU1-{suffix}",
                        name="Apex Turbo 5W30",
                        pack_size="1L",
                        mrp=Decimal("950.00"),
                        consumer_helpline="1800-888-0001",
                        created_at=now,
                        updated_at=now,
                    ),
                    Product(
                        id=prod2_id,
                        company_id=mfr2_id,
                        category_id=cat_id,
                        sku=f"P8-SKU2-{suffix}",
                        name="Rival Brand 10W40",
                        pack_size="1L",
                        mrp=Decimal("800.00"),
                        consumer_helpline="1800-888-0002",
                        created_at=now,
                        updated_at=now,
                    ),
                ]
            )
            s.flush()
            s.add_all(
                [
                    Batch(
                        id=b1_id,
                        company_id=mfr1_id,
                        product_id=prod1_id,
                        batch_number=f"B8-1-{suffix}",
                        mfg_date=today - timedelta(days=30),
                        exp_date=today + timedelta(days=365),
                        total_units=20,
                        generated_units=6,
                        created_at=now,
                    ),
                    Batch(
                        id=b2_id,
                        company_id=mfr2_id,
                        product_id=prod2_id,
                        batch_number=f"B8-2-{suffix}",
                        mfg_date=today - timedelta(days=30),
                        exp_date=today + timedelta(days=365),
                        total_units=10,
                        generated_units=1,
                        created_at=now,
                    ),
                ]
            )
            s.flush()

            units_spec = [
                (u_multi_id, mfr1_id, b1_id, h_multi, UnitStatus.SOLD, rtl_id),
                (u_travel_id, mfr1_id, b1_id, h_travel, UnitStatus.AT_RETAILER, rtl_id),
                (u_notravel_id, mfr1_id, b1_id, h_notravel, UnitStatus.AT_RETAILER, rtl_id),
                (u_near_id, mfr1_id, b1_id, h_near, UnitStatus.AT_RETAILER, rtl_id),
                (u_missing_id, mfr1_id, b1_id, h_missing, UnitStatus.MISSING, mfr1_id),
                (u_preretail_id, mfr1_id, b1_id, h_preretail, UnitStatus.IN_CUSTODY, mfr1_id),
                (u_mfr2_missing_id, mfr2_id, b2_id, h_mfr2_missing, UnitStatus.MISSING, mfr2_id),
            ]
            for uid, cid, bid, thash, st, holder in units_spec:
                s.add(
                    QrUnit(
                        id=uid,
                        company_id=cid,
                        batch_id=bid,
                        public_token_hash=thash,
                        key_version=1,
                        status=st,
                        current_holder_id=holder,
                        created_at=now,
                        updated_at=now,
                    )
                )
            s.commit()

        api_client = TestClient(app)

        def _hdr(email: str) -> dict[str, str]:
            r = api_client.post("/api/v1/auth/login", json={"email": email, "password": pw})
            assert r.status_code == 200, r.text
            return {"Authorization": f"Bearer {r.json()['session']['access_token']}"}

        analyst_hdr = _hdr(f"analyst-{suffix}@p8.local")
        support_hdr = _hdr(f"support-{suffix}@p8.local")
        ops_hdr = _hdr(f"ops-{suffix}@p8.local")
        mfr1_hdr = _hdr(f"mfr1-{suffix}@p8.local")
        mfr2_hdr = _hdr(f"mfr2-{suffix}@p8.local")
        dst_hdr = _hdr(f"dst-{suffix}@p8.local")

        # Helpers to drive public scans with distinct device cookies and IPs
        def _new_device_client(compact_seed: str) -> TestClient:
            dc = TestClient(app)
            r_get = dc.get(f"/v/{compact_seed}")
            assert r_get.status_code == 200
            return dc

        def _beacon(dc: TestClient, compact: str, *, ip: str, geo: GeoRegionResult) -> None:
            with (
                patch("productensure.services.verify.extract_client_ip", return_value=ip),
                patch("productensure.services.verify.lookup_coarse_region", return_value=geo),
            ):
                r_page = dc.get(f"/v/{compact}")
                assert r_page.status_code == 200
                assert "INVALID" not in r_page.text, r_page.text[:600]
                nonce = _extract_nonce(r_page.text)
                assert nonce is not None
                r_b = dc.post("/api/v1/scan-events", headers=same_origin, json={"nonce": nonce})
                assert r_b.status_code == 204

        geo_mum = GeoRegionResult(
            "IN-MH-BOM", Decimal("19.0760"), Decimal("72.8777"), LocationSource.IP
        )
        geo_del = GeoRegionResult(
            "IN-DL-DEL", Decimal("28.6139"), Decimal("77.2090"), LocationSource.IP
        )
        geo_pnq = GeoRegionResult(
            "IN-MH-PNQ", Decimal("18.5204"), Decimal("73.8567"), LocationSource.IP
        )

        # 1. MULTI_DEVICE edge case: 3 distinct devices on ONE IP /24 prefix -> NO alert
        dev1 = _new_device_client(c_multi)
        dev2 = _new_device_client(c_multi)
        dev3 = _new_device_client(c_multi)
        dev4 = _new_device_client(c_multi)

        for idx, dc in enumerate((dev1, dev2, dev3), start=1):
            _beacon(dc, c_multi, ip=f"103.50.10.{idx}", geo=geo_mum)

        with Session(migrator_engine) as s:
            assert (
                list(
                    s.scalars(select(FraudAlert).where(FraudAlert.qr_unit_id == u_multi_id)).all()
                )
                == []
            )

        # 2. Same 3 devices plus 1 prefix OR 3rd device re-seeded on 2nd /24 triggers MULTI_DEVICE
        # (Wait 24h duplicate-window uses same unit, so let dev3 scan with fresh IP prefix after
        # shifting its prior scan window in test or use dev4 across a different /24 prefix!)
        _beacon(dev4, c_multi, ip="49.36.88.12", geo=geo_mum)
        with Session(migrator_engine) as s:
            multi_alerts = list(
                s.scalars(select(FraudAlert).where(FraudAlert.qr_unit_id == u_multi_id)).all()
            )
            assert len(multi_alerts) == 1
            a_multi = multi_alerts[0]
            assert a_multi.alert_type == AlertType.MULTI_DEVICE
            assert a_multi.severity == Severity.HIGH
            assert a_multi.confidence == Confidence.HIGH
            assert "4 distinct devices" in a_multi.reason
            first_reason = a_multi.reason

        # Verify VERIFIED_WARNING is live on public /v/{c_multi}
        r_warn_html = dev1.get(f"/v/{c_multi}").text
        assert "vf-banner warn" in r_warn_html
        assert "unusual activity detected" in r_warn_html

        # 5th distinct device appends evidence cleanly to SAME open alert (no duplicate open row)
        dev5 = _new_device_client(c_multi)
        _beacon(dev5, c_multi, ip="117.200.44.9", geo=geo_mum)
        with Session(migrator_engine) as s:
            multi_alerts_2 = list(
                s.scalars(select(FraudAlert).where(FraudAlert.qr_unit_id == u_multi_id)).all()
            )
            assert len(multi_alerts_2) == 1
            assert multi_alerts_2[0].id == a_multi.id
            assert len(multi_alerts_2[0].reason) > len(first_reason)

        # 3. IMPOSSIBLE_TRAVEL: Mumbai -> Delhi in < 2h -> MEDIUM severity, LOW confidence
        dt_t1 = _new_device_client(c_travel)
        dt_t2 = _new_device_client(c_travel)
        _beacon(dt_t1, c_travel, ip="103.21.124.5", geo=geo_mum)
        _beacon(dt_t2, c_travel, ip="106.51.124.5", geo=geo_del)
        with Session(migrator_engine) as s:
            tr_alerts = list(
                s.scalars(select(FraudAlert).where(FraudAlert.qr_unit_id == u_travel_id)).all()
            )
            assert len(tr_alerts) == 1
            assert tr_alerts[0].alert_type == AlertType.IMPOSSIBLE_TRAVEL
            assert tr_alerts[0].severity == Severity.MEDIUM
            assert tr_alerts[0].confidence == Confidence.LOW

        # IMPOSSIBLE_TRAVEL negative: >= 2h apart -> NO alert; < 500 km -> NO alert
        dt_nt1 = _new_device_client(c_notravel)
        dt_nt2 = _new_device_client(c_notravel)
        _beacon(dt_nt1, c_notravel, ip="103.21.124.15", geo=geo_mum)
        with Session(migrator_engine) as s:
            ev = s.scalar(select(ScanEvent).where(ScanEvent.qr_unit_id == u_notravel_id))
            assert ev is not None
            ev.created_at = now - timedelta(hours=3)
            s.commit()
        _beacon(dt_nt2, c_notravel, ip="106.51.124.15", geo=geo_del)
        with Session(migrator_engine) as s:
            assert (
                list(
                    s.scalars(
                        select(FraudAlert).where(FraudAlert.qr_unit_id == u_notravel_id)
                    ).all()
                )
                == []
            )

        dt_n1 = _new_device_client(c_near)
        dt_n2 = _new_device_client(c_near)
        _beacon(dt_n1, c_near, ip="103.21.124.25", geo=geo_mum)
        _beacon(dt_n2, c_near, ip="117.192.10.25", geo=geo_pnq)
        with Session(migrator_engine) as s:
            assert (
                list(s.scalars(select(FraudAlert).where(FraudAlert.qr_unit_id == u_near_id)).all())
                == []
            )

        # 4. SCANNED_MISSING_UNIT (HIGH) & SCANNED_PRE_RETAIL_UNIT (MEDIUM)
        _beacon(dev1, c_missing, ip="103.21.124.30", geo=geo_mum)
        _beacon(dev2, c_preretail, ip="103.21.124.31", geo=geo_mum)
        _beacon(dev2, c_mfr2_missing, ip="103.21.124.32", geo=geo_mum)

        with Session(migrator_engine) as s:
            miss_a = s.scalar(select(FraudAlert).where(FraudAlert.qr_unit_id == u_missing_id))
            pre_a = s.scalar(select(FraudAlert).where(FraudAlert.qr_unit_id == u_preretail_id))
            mfr2_a = s.scalar(select(FraudAlert).where(FraudAlert.qr_unit_id == u_mfr2_missing_id))
            assert miss_a is not None
            assert miss_a.alert_type == AlertType.SCANNED_MISSING_UNIT
            assert miss_a.severity == Severity.HIGH
            assert pre_a is not None
            assert pre_a.alert_type == AlertType.SCANNED_PRE_RETAIL_UNIT
            assert pre_a.severity == Severity.MEDIUM
            assert mfr2_a is not None

        # 5. Admin RBAC & Endpoints (§9.10–9.15)
        # SUPPORT & PLATFORM_OPS can read alerts, but get 403 on /scans, PATCH, & blocklist
        for ro_hdr in (support_hdr, ops_hdr):
            r_list = api_client.get(
                f"/api/v1/admin/alerts?company_id={mfr1_id}", headers=ro_hdr
            )
            assert r_list.status_code == 200
            assert len(r_list.json()["items"]) == 4

            r_det = api_client.get(f"/api/v1/admin/alerts/{a_multi.id}", headers=ro_hdr)
            assert r_det.status_code == 200

            assert (
                api_client.get(
                    f"/api/v1/admin/alerts/{a_multi.id}/scans", headers=ro_hdr
                ).status_code
                == 403
            )
            assert (
                api_client.patch(
                    f"/api/v1/admin/alerts/{a_multi.id}",
                    headers=ro_hdr,
                    json={
                        "status": "INVESTIGATING",
                        "assigned_to": str(analyst_id),
                        "reason": "Support cannot mutate",
                    },
                ).status_code
                == 403
            )
            assert (
                api_client.get("/api/v1/admin/device-blocklist", headers=ro_hdr).status_code
                == 403
            )

        # FRAUD_ANALYST lists scans -> gets device_id_hashes
        r_scans = api_client.get(f"/api/v1/admin/alerts/{a_multi.id}/scans", headers=analyst_hdr)
        assert r_scans.status_code == 200
        scan_rows = r_scans.json()
        assert len(scan_rows) == 5
        dev_hashes = [row["device_id_hash"] for row in scan_rows if row["device_id_hash"]]
        assert len(dev_hashes) == 5
        assert all(row["is_blocked"] is False for row in scan_rows)

        # DETECTED -> INVESTIGATING
        r_inv = api_client.patch(
            f"/api/v1/admin/alerts/{a_multi.id}",
            headers=analyst_hdr,
            json={
                "status": "INVESTIGATING",
                "assigned_to": str(analyst_id),
                "reason": "Escalating suspected bot swarm on oil unit",
            },
        )
        assert r_inv.status_code == 200
        assert r_inv.json()["status"] == "INVESTIGATING"
        assert r_inv.json()["assigned_to"] == str(analyst_id)

        # ATTACK_MANUFACTURED with non-member hash -> 422 DEVICE_NOT_IN_ALERT
        r_bad_hash = api_client.patch(
            f"/api/v1/admin/alerts/{a_multi.id}",
            headers=analyst_hdr,
            json={
                "status": "RESOLVED",
                "disposition": "ATTACK_MANUFACTURED",
                "resolution_reason": "Testing invalid device guard",
                "block_device_hashes": ["nonexistent_device_hash_123456"],
            },
        )
        assert r_bad_hash.status_code == 422
        assert r_bad_hash.json()["code"] == "DEVICE_NOT_IN_ALERT"

        # Valid ATTACK_MANUFACTURED blocking 3 newest attacker devices -> clears VERIFIED_WARNING
        to_block = dev_hashes[:3]
        r_atk = api_client.patch(
            f"/api/v1/admin/alerts/{a_multi.id}",
            headers=analyst_hdr,
            json={
                "status": "RESOLVED",
                "disposition": "ATTACK_MANUFACTURED",
                "resolution_reason": "Verified automated scan farm",
                "block_device_hashes": to_block,
            },
        )
        assert r_atk.status_code == 200
        assert r_atk.json()["status"] == "RESOLVED"
        assert r_atk.json()["disposition"] == "ATTACK_MANUFACTURED"

        # Terminal RESOLVED -> * must return 409 ALERT_TRANSITION_INVALID
        r_term = api_client.patch(
            f"/api/v1/admin/alerts/{a_multi.id}",
            headers=analyst_hdr,
            json={
                "status": "INVESTIGATING",
                "assigned_to": str(analyst_id),
                "reason": "Attempt reopen",
            },
        )
        assert r_term.status_code == 409
        assert r_term.json()["code"] == "ALERT_TRANSITION_INVALID"

        # Warning cleared back to VERIFIED after ATTACK_MANUFACTURED
        r_clean_page = dev1.get(f"/v/{c_multi}").text
        assert "vf-banner ok" in r_clean_page
        assert "Sold by an authorized retailer." in r_clean_page
        assert "unusual activity detected" not in r_clean_page

        # FALSE_POSITIVE on impossible travel clears its warning too
        r_fp = api_client.patch(
            f"/api/v1/admin/alerts/{tr_alerts[0].id}",
            headers=analyst_hdr,
            json={
                "status": "RESOLVED",
                "disposition": "FALSE_POSITIVE",
                "resolution_reason": "ISP gateway exit shift",
            },
        )
        assert r_fp.status_code == 200
        r_tr_ok = dt_t1.get(f"/v/{c_travel}").text
        assert "vf-banner ok" in r_tr_ok
        assert "In stock at an authorized retailer." in r_tr_ok

        # Blocked devices are excluded from future fraud rule evaluation:
        # Resolve mfr2_a as FALSE_POSITIVE, then scan from blocked dev5 -> 0 new alerts
        assert (
            api_client.patch(
                f"/api/v1/admin/alerts/{mfr2_a.id}",
                headers=analyst_hdr,
                json={
                    "status": "RESOLVED",
                    "disposition": "FALSE_POSITIVE",
                    "resolution_reason": "Reset for blocklist trigger test",
                },
            ).status_code
            == 200
        )
        _beacon(dev5, c_mfr2_missing, ip="103.21.124.99", geo=geo_mum)
        with Session(migrator_engine) as s:
            open_mfr2 = list(
                s.scalars(
                    select(FraudAlert).where(
                        FraudAlert.qr_unit_id == u_mfr2_missing_id,
                        FraudAlert.status != AlertStatus.RESOLVED,
                    )
                ).all()
            )
            assert open_mfr2 == []

        # Blocklist listing & idempotent unblock (204 fresh + 204 replay)
        r_bl = api_client.get("/api/v1/admin/device-blocklist", headers=analyst_hdr)
        assert r_bl.status_code == 200
        bl_hashes = {item["device_id_hash"] for item in r_bl.json()["items"]}
        assert set(to_block).issubset(bl_hashes)

        unblock_target = to_block[0]
        unblock_key = str(uuid.uuid4())
        r_unb1 = api_client.post(
            f"/api/v1/admin/device-blocklist/{unblock_target}/unblock",
            headers={**analyst_hdr, "Idempotency-Key": unblock_key},
            json={"reason": "False device match cleanup"},
        )
        assert r_unb1.status_code == 204
        assert r_unb1.content == b""

        r_unb_replay = api_client.post(
            f"/api/v1/admin/device-blocklist/{unblock_target}/unblock",
            headers={**analyst_hdr, "Idempotency-Key": unblock_key},
            json={"reason": "False device match cleanup"},
        )
        assert r_unb_replay.status_code == 204
        assert r_unb_replay.content == b""

        with Session(migrator_engine) as s:
            unblock_logs = list(
                s.scalars(
                    select(AuditLog).where(
                        AuditLog.actor_user_id == analyst_id,
                        AuditLog.action == "DEVICE_UNBLOCKED",
                    )
                ).all()
            )
            assert len(unblock_logs) == 1

        r_unb_conflict = api_client.post(
            f"/api/v1/admin/device-blocklist/{unblock_target}/unblock",
            headers={**analyst_hdr, "Idempotency-Key": unblock_key},
            json={"reason": "Mismatched body should conflict"},
        )
        assert r_unb_conflict.status_code in (409, 422)

        r_bl_after = api_client.get("/api/v1/admin/device-blocklist", headers=analyst_hdr)
        assert unblock_target not in {
            item["device_id_hash"] for item in r_bl_after.json()["items"]
        }

        # 6. Admin Fraud Reports (§9.16–9.17): known QR vs unknown QR redaction
        phone = f"+919900{uuid.uuid4().int % 1000000:06d}"
        phone_hashes.append(hash_phone(settings, phone))
        r_otp = api_client.post(
            "/api/v1/fraud-reports/otp", headers=same_origin, json={"phone": phone}
        )
        assert r_otp.status_code == 202
        otp_code = sms.get_last_otp(phone, OtpPurpose.FRAUD_REPORT)
        assert otp_code is not None
        r_rep = api_client.post(
            "/api/v1/fraud-reports",
            headers=same_origin,
            json={
                "otp_request_id": r_otp.json()["otp_request_id"],
                "otp": otp_code,
                "qr_code": c_missing,
                "description": "Shopkeeper selling opened bottle without seal",
            },
        )
        assert r_rep.status_code == 201
        rep_id = uuid.UUID(r_rep.json()["id"])
        report_ids.append(rep_id)

        cache.clear()
        r_otp_unk = api_client.post(
            "/api/v1/fraud-reports/otp", headers=same_origin, json={"phone": phone}
        )
        assert r_otp_unk.status_code == 202
        otp_unk = sms.get_last_otp(phone, OtpPurpose.FRAUD_REPORT)
        assert otp_unk is not None
        r_rep_unk = api_client.post(
            "/api/v1/fraud-reports",
            headers=same_origin,
            json={
                "otp_request_id": r_otp_unk.json()["otp_request_id"],
                "otp": otp_unk,
                "qr_code": "1.UNKNOWNCODE999999.UNKNOWNSIG99999999",
                "description": "Fake sticker without matching unit in registry",
            },
        )
        assert r_rep_unk.status_code == 201
        rep_unk_id = uuid.UUID(r_rep_unk.json()["id"])
        report_ids.append(rep_unk_id)

        r_reps_sup = api_client.get("/api/v1/admin/fraud-reports?status=OPEN", headers=support_hdr)
        assert r_reps_sup.status_code == 200
        rep_row = next(it for it in r_reps_sup.json()["items"] if it["id"] == str(rep_id))
        rep_unk_row = next(
            it for it in r_reps_sup.json()["items"] if it["id"] == str(rep_unk_id)
        )
        assert rep_row["reported_code_present"] is False
        assert rep_row["qr_unit_id"] == str(u_missing_id)
        assert rep_unk_row["reported_code_present"] is True
        assert rep_unk_row["qr_unit_id"] is None
        for row_chk in (rep_row, rep_unk_row):
            assert "reported_code_hash" not in row_chk
            assert "reporter_phone_hash" not in row_chk

        # SUPPORT cannot resolve report -> 403
        assert (
            api_client.patch(
                f"/api/v1/admin/fraud-reports/{rep_id}",
                headers=support_hdr,
                json={"status": "RESOLVED", "reason": "Support attempt"},
            ).status_code
            == 403
        )
        # FRAUD_ANALYST resolves OPEN report -> RESOLVED, second attempt -> 409
        r_rep_res = api_client.patch(
            f"/api/v1/admin/fraud-reports/{rep_id}",
            headers=analyst_hdr,
            json={"status": "RESOLVED", "reason": "Linked to SCANNED_MISSING_UNIT investigation"},
        )
        assert r_rep_res.status_code == 200
        assert r_rep_res.json()["status"] == ReportStatus.RESOLVED.value
        assert (
            api_client.patch(
                f"/api/v1/admin/fraud-reports/{rep_id}",
                headers=analyst_hdr,
                json={"status": "RESOLVED", "reason": "Duplicate resolve"},
            ).status_code
            == 409
        )

        # Verify ADMIN_READ & write audit logs exist
        with Session(migrator_engine) as s:
            actions = set(
                s.scalars(
                    select(AuditLog.action).where(
                        AuditLog.actor_user_id.in_([analyst_id, support_hdr_id := support_id])
                    )
                ).all()
            )
            assert support_hdr_id == support_id
            assert {"ADMIN_READ", "ALERT_INVESTIGATING", "ALERT_RESOLVED", "DEVICE_BLOCKED",
                    "DEVICE_UNBLOCKED", "FRAUD_REPORT_RESOLVED"}.issubset(actions)

        # 7. Manufacturer Read-Only Fraud Views (§8.1–8.3)
        # Non-manufacturer -> 403 COMPANY_TYPE_FORBIDDEN
        assert api_client.get("/api/v1/alerts", headers=dst_hdr).status_code == 403
        assert api_client.get("/api/v1/scan-events", headers=dst_hdr).status_code == 403

        # Mfr1 sees ONLY Mfr1 alerts without reason, disposition, assigned_to, resolution_reason
        r_m1_alerts = api_client.get("/api/v1/alerts", headers=mfr1_hdr)
        assert r_m1_alerts.status_code == 200
        m1_items = r_m1_alerts.json()["items"]
        assert len(m1_items) == 4
        for item in m1_items:
            assert "reason" not in item
            assert "disposition" not in item
            assert "assigned_to" not in item
            assert "resolution_reason" not in item

        # Single alert + cross-tenant 404 guard
        assert api_client.get(f"/api/v1/alerts/{a_multi.id}", headers=mfr1_hdr).status_code == 200
        assert api_client.get(f"/api/v1/alerts/{mfr2_a.id}", headers=mfr1_hdr).status_code == 404
        assert api_client.get(f"/api/v1/alerts/{a_multi.id}", headers=mfr2_hdr).status_code == 404

        # Sanitized scan events with qr_unit_id + date bounds
        from_iso = (now - timedelta(hours=1)).isoformat()
        to_iso = (now + timedelta(hours=1)).isoformat()
        r_se = api_client.get(
            "/api/v1/scan-events",
            params={"qr_unit_id": str(u_multi_id), "from": from_iso, "to": to_iso},
            headers=mfr1_hdr,
        )
        assert r_se.status_code == 200
        se_items = r_se.json()["items"]
        assert len(se_items) == 5
        for se in se_items:
            assert set(se.keys()) == {"created_at", "scan_result", "counted", "region_code"}

        # Cross-tenant scan-events isolation & invalid date guard
        r_se_other = api_client.get(
            "/api/v1/scan-events",
            params={"qr_unit_id": str(u_multi_id)},
            headers=mfr2_hdr,
        )
        assert r_se_other.status_code == 200
        assert r_se_other.json()["items"] == []
        assert (
            api_client.get(
                "/api/v1/scan-events",
                params={"from": "not-a-timestamp"},
                headers=mfr1_hdr,
            ).status_code
            == 422
        )

    finally:
        with Session(migrator_engine) as s:
            _cleanup_phase8(
                s,
                company_ids=company_ids,
                user_ids=user_ids,
                category_ids=[cat_id],
                unit_ids=unit_ids,
                report_ids=report_ids,
                phone_hashes=phone_hashes,
            )
