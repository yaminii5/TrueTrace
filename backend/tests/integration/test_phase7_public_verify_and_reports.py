"""Integration tests for Phase 7 Public Verify Origin (/v/* SSR, beacon, PWA, GeoIP & OTP)."""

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
from productensure.models.audit import AuditLog, UnitStatusEvent
from productensure.models.auth import User
from productensure.models.catalog import Batch, Product, QrUnit
from productensure.models.enums import (
    AlertDisposition,
    AlertStatus,
    AlertType,
    CompanyRole,
    CompanyStatus,
    CompanyType,
    Confidence,
    ExclusionReason,
    LocationSource,
    PlatformRole,
    ReportStatus,
    ScanResult,
    ScanSource,
    Severity,
    UnitStatus,
    UserStatus,
)
from productensure.models.supply_chain import Inventory, InventoryEvent, Sale
from productensure.models.tenancy import Category, Company, CompanyMember
from productensure.models.verification import FraudAlert, FraudReport, OtpChallenge, ScanEvent
from productensure.services.notifications import ConsoleSMSProvider, get_sms_provider
from productensure.services.otp import OtpPurpose
from productensure.services.public_security import (
    PE_DEVICE_COOKIE,
    issue_scan_nonce,
    lookup_coarse_region,
    verify_scan_nonce,
)
from productensure.services.qr_crypto import generate_qr_token_and_url


def _cleanup_phase7(
    migrator: Session,
    *,
    company_ids: list[uuid.UUID],
    user_ids: list[uuid.UUID],
    category_ids: list[uuid.UUID],
    unit_ids: list[uuid.UUID],
    report_ids: list[uuid.UUID],
    phone_hashes: list[str],
) -> None:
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
            migrator.execute(
                delete(OtpChallenge).where(OtpChallenge.id.in_(ch_ids))
            )
    if report_ids:
        migrator.execute(delete(FraudReport).where(FraudReport.id.in_(report_ids)))
    if unit_ids:
        migrator.execute(delete(ScanEvent).where(ScanEvent.qr_unit_id.in_(unit_ids)))
        migrator.execute(delete(FraudAlert).where(FraudAlert.qr_unit_id.in_(unit_ids)))
        migrator.execute(delete(Sale).where(Sale.qr_unit_id.in_(unit_ids)))
        migrator.execute(
            delete(InventoryEvent).where(
                InventoryEvent.inventory_id.in_(
                    select(Inventory.id).where(Inventory.qr_unit_id.in_(unit_ids))
                )
            )
        )
        migrator.execute(delete(Inventory).where(Inventory.qr_unit_id.in_(unit_ids)))
        migrator.execute(delete(UnitStatusEvent).where(UnitStatusEvent.qr_unit_id.in_(unit_ids)))
        migrator.execute(delete(QrUnit).where(QrUnit.id.in_(unit_ids)))
    migrator.execute(
        delete(ScanEvent).where(ScanEvent.qr_unit_id.is_(None), ScanEvent.company_id.is_(None))
    )
    if company_ids:
        migrator.execute(delete(Batch).where(Batch.company_id.in_(company_ids)))
        migrator.execute(delete(Product).where(Product.company_id.in_(company_ids)))
        migrator.execute(delete(AuditLog).where(AuditLog.company_id.in_(company_ids)))
        migrator.execute(delete(CompanyMember).where(CompanyMember.company_id.in_(company_ids)))
        migrator.execute(delete(Company).where(Company.id.in_(company_ids)))
    if category_ids:
        migrator.execute(delete(Category).where(Category.id.in_(category_ids)))
    if user_ids:
        migrator.execute(delete(User).where(User.id.in_(user_ids)))
    migrator.commit()


def _extract_nonce(html: str) -> str | None:
    m = re.search(r'data-nonce="([^"]*)"', html)
    if not m:
        return None
    val = m.group(1).strip()
    return val or None


def test_phase7_verify_ssr_beacon_classification_ratelimits_geoip_and_otp_reports() -> None:
    """Comprehensive verification of Verify Origin SSR, beacon, PWA APIs, classification & OTP."""
    get_settings.cache_clear()
    settings = get_settings()
    verify_origin = settings.verify_origin.rstrip("/")
    migrator_engine = create_engine(settings.sync_migrator_database_url, future=True)

    cache = InMemoryCacheBackend()
    sms = ConsoleSMSProvider()
    app = create_app()
    app.dependency_overrides[get_cache_backend] = lambda: cache
    app.dependency_overrides[get_sms_provider] = lambda: sms

    suffix = uuid.uuid4().hex[:6]
    now = datetime.now(UTC)
    today = now.date()

    cat_id = uuid.uuid4()
    mfr_id = uuid.uuid4()
    rtl_id = uuid.uuid4()
    mfr_uid = uuid.uuid4()

    prod_id = uuid.uuid4()
    b_active_id = uuid.uuid4()
    b_expired_id = uuid.uuid4()
    b_revoked_id = uuid.uuid4()

    unit_ids: list[uuid.UUID] = []
    report_ids: list[uuid.UUID] = []
    phone_hashes: list[str] = []

    def _make_unit(
        batch_id: uuid.UUID,
        status: UnitStatus,
        holder_id: uuid.UUID,
    ) -> tuple[uuid.UUID, str, str]:
        _tok, thash, kv, url = generate_qr_token_and_url(settings)
        uid = uuid.uuid4()
        compact = url.split("/v/", 1)[1]
        unit_ids.append(uid)
        return uid, thash, compact

    u_retailer_id, _, c_retailer = _make_unit(b_active_id, UnitStatus.AT_RETAILER, rtl_id)
    u_sold_id, _, c_sold = _make_unit(b_active_id, UnitStatus.SOLD, rtl_id)
    u_preretail_id, _, c_preretail = _make_unit(b_active_id, UnitStatus.IN_CUSTODY, mfr_id)
    u_missing_id, _, c_missing = _make_unit(b_active_id, UnitStatus.MISSING, mfr_id)
    u_alert_id, _, c_alert = _make_unit(b_active_id, UnitStatus.SOLD, rtl_id)
    u_false_pos_id, _, c_false_pos = _make_unit(b_active_id, UnitStatus.AT_RETAILER, rtl_id)
    u_rev_unit_id, _, c_rev_unit = _make_unit(b_active_id, UnitStatus.REVOKED, mfr_id)
    u_rev_live_id, _, c_rev_live = _make_unit(b_active_id, UnitStatus.AT_RETAILER, rtl_id)
    u_expired_id, _, c_expired = _make_unit(b_expired_id, UnitStatus.AT_RETAILER, rtl_id)
    u_preretail_exp_id, _, c_preretail_exp = _make_unit(
        b_expired_id, UnitStatus.MANUFACTURED, mfr_id
    )
    u_batch_rev_id, _, c_batch_rev = _make_unit(b_revoked_id, UnitStatus.AT_RETAILER, rtl_id)

    try:
        with Session(migrator_engine) as s:
            s.add(
                Category(
                    id=cat_id,
                    name=f"P7 Oils {suffix}",
                    slug=f"p7-oils-{suffix}",
                    is_active=True,
                    created_at=now,
                    updated_at=now,
                )
            )
            s.add_all(
                [
                    Company(
                        id=mfr_id,
                        name=f"P7 Secret-Leaked-Only-Brand {suffix}",
                        type=CompanyType.MANUFACTURER,
                        primary_category_id=cat_id,
                        status=CompanyStatus.ACTIVE,
                        created_at=now,
                        updated_at=now,
                    ),
                    Company(
                        id=rtl_id,
                        name=f"Secret Retailer Shop Name {suffix}",
                        type=CompanyType.RETAILER,
                        city="SecretCity",
                        state="SecretState",
                        status=CompanyStatus.ACTIVE,
                        created_at=now,
                        updated_at=now,
                    ),
                ]
            )
            s.add(
                User(
                    id=mfr_uid,
                    email=f"mfr7-{suffix}@p7.local",
                    password_hash=hash_password("Phase7Pass#2026!"),
                    platform_role=PlatformRole.NONE,
                    status=UserStatus.ACTIVE,
                    created_at=now,
                    updated_at=now,
                )
            )
            s.flush()
            s.add(
                CompanyMember(
                    user_id=mfr_uid,
                    company_id=mfr_id,
                    role=CompanyRole.COMPANY_ADMIN,
                )
            )
            s.add(
                Product(
                    id=prod_id,
                    company_id=mfr_id,
                    category_id=cat_id,
                    sku=f"P7-SKU-{suffix}",
                    name="Apex Pro Synthetic",
                    pack_size="1L",
                    mrp=Decimal("849.00"),
                    consumer_helpline="1800-111-2222",
                    created_at=now,
                    updated_at=now,
                )
            )
            s.flush()
            s.add_all(
                [
                    Batch(
                        id=b_active_id,
                        company_id=mfr_id,
                        product_id=prod_id,
                        batch_number=f"B7-OK-{suffix}",
                        mfg_date=today - timedelta(days=30),
                        exp_date=today + timedelta(days=365),
                        total_units=20,
                        generated_units=8,
                        created_at=now,
                    ),
                    Batch(
                        id=b_expired_id,
                        company_id=mfr_id,
                        product_id=prod_id,
                        batch_number=f"B7-EXP-{suffix}",
                        mfg_date=today - timedelta(days=400),
                        exp_date=today - timedelta(days=10),
                        total_units=10,
                        generated_units=2,
                        created_at=now,
                    ),
                    Batch(
                        id=b_revoked_id,
                        company_id=mfr_id,
                        product_id=prod_id,
                        batch_number=f"B7-REV-{suffix}",
                        mfg_date=today - timedelta(days=10),
                        exp_date=today + timedelta(days=365),
                        total_units=10,
                        generated_units=1,
                        revoked_at=now,
                        revoked_by=mfr_uid,
                        revoked_reason="QC recall",
                        created_at=now,
                    ),
                ]
            )
            s.flush()

            unit_specs = [
                (u_retailer_id, b_active_id, c_retailer, UnitStatus.AT_RETAILER, rtl_id),
                (u_sold_id, b_active_id, c_sold, UnitStatus.SOLD, rtl_id),
                (u_preretail_id, b_active_id, c_preretail, UnitStatus.IN_CUSTODY, mfr_id),
                (u_missing_id, b_active_id, c_missing, UnitStatus.MISSING, mfr_id),
                (u_alert_id, b_active_id, c_alert, UnitStatus.SOLD, rtl_id),
                (u_false_pos_id, b_active_id, c_false_pos, UnitStatus.AT_RETAILER, rtl_id),
                (u_rev_unit_id, b_active_id, c_rev_unit, UnitStatus.REVOKED, mfr_id),
                (u_rev_live_id, b_active_id, c_rev_live, UnitStatus.AT_RETAILER, rtl_id),
                (u_expired_id, b_expired_id, c_expired, UnitStatus.AT_RETAILER, rtl_id),
                (
                    u_preretail_exp_id,
                    b_expired_id,
                    c_preretail_exp,
                    UnitStatus.MANUFACTURED,
                    mfr_id,
                ),
                (u_batch_rev_id, b_revoked_id, c_batch_rev, UnitStatus.AT_RETAILER, rtl_id),
            ]
            from productensure.services.qr_crypto import parse_and_verify_qr_code

            for uid, bid, compact, st, holder in unit_specs:
                parsed = parse_and_verify_qr_code(settings, compact)
                assert parsed is not None
                s.add(
                    QrUnit(
                        id=uid,
                        company_id=mfr_id,
                        batch_id=bid,
                        public_token_hash=parsed.token_hash,
                        key_version=parsed.key_version,
                        status=st,
                        current_holder_id=holder,
                        created_at=now,
                        updated_at=now,
                    )
                )
            s.flush()

            s.add_all(
                [
                    FraudAlert(
                        id=uuid.uuid4(),
                        company_id=mfr_id,
                        qr_unit_id=u_alert_id,
                        alert_type=AlertType.MULTI_DEVICE,
                        severity=Severity.HIGH,
                        confidence=Confidence.HIGH,
                        reason="Multiple distinct devices",
                        status=AlertStatus.DETECTED,
                        detected_at=now,
                        updated_at=now,
                    ),
                    FraudAlert(
                        id=uuid.uuid4(),
                        company_id=mfr_id,
                        qr_unit_id=u_false_pos_id,
                        alert_type=AlertType.IMPOSSIBLE_TRAVEL,
                        severity=Severity.MEDIUM,
                        confidence=Confidence.LOW,
                        reason="VPN false positive",
                        status=AlertStatus.RESOLVED,
                        disposition=AlertDisposition.FALSE_POSITIVE,
                        resolution_reason="Confirmed VPN exit",
                        detected_at=now,
                        resolved_at=now,
                        updated_at=now,
                    ),
                ]
            )
            s.commit()

        client = TestClient(app)

        # 1. HEAD & GET /v/* headers, zero DB writes, generic og:*, no banned words / leaks
        r_head = client.head(f"/v/{c_retailer}")
        assert r_head.status_code == 200
        assert r_head.text == ""
        assert PE_DEVICE_COOKIE not in r_head.cookies
        assert "default-src 'self'" in r_head.headers["Content-Security-Policy"]
        assert "no-store" in r_head.headers["Cache-Control"]
        assert "noindex" in r_head.headers["X-Robots-Tag"]

        r_rtl = client.get(f"/v/{c_retailer}")
        assert r_rtl.status_code == 200
        assert "In stock at an authorized retailer." in r_rtl.text
        assert "IN STOCK" in r_rtl.text
        assert "Apex Pro Synthetic" in r_rtl.text
        assert "849.00" in r_rtl.text
        assert "fake" not in r_rtl.text.lower()
        assert "counterfeit" not in r_rtl.text.lower()
        assert "Secret Retailer Shop Name" not in r_rtl.text
        assert "SecretCity" not in r_rtl.text
        assert PE_DEVICE_COOKIE in r_rtl.cookies
        nonce_rtl = _extract_nonce(r_rtl.text)
        assert nonce_rtl is not None and nonce_rtl.startswith("pe2|")

        # Check all SSR banner outcomes + 200 on >128 char / invalid path
        assert "Sold by an authorized retailer." in client.get(f"/v/{c_sold}").text
        assert (
            "not been delivered to an authorized retailer yet."
            in client.get(f"/v/{c_preretail}").text
        )
        assert "unusual activity detected" in client.get(f"/v/{c_missing}").text
        assert "unusual activity detected" in client.get(f"/v/{c_alert}").text
        assert "In stock at an authorized retailer." in client.get(f"/v/{c_false_pos}").text
        assert "recalled or invalidated" in client.get(f"/v/{c_rev_unit}").text
        assert "recalled or invalidated" in client.get(f"/v/{c_batch_rev}").text

        r_exp_html = client.get(f"/v/{c_expired}").text
        assert "Expired on" in r_exp_html
        assert "IN STOCK" in r_exp_html

        r_pre_exp_html = client.get(f"/v/{c_preretail_exp}").text
        assert "not been delivered to an authorized retailer yet." in r_pre_exp_html
        assert "Expired on" in r_pre_exp_html

        for bad_path in ["invalid-token", "a" * 160, "missing/segment/extra"]:
            r_inv = client.get(f"/v/{bad_path}")
            assert r_inv.status_code == 200
            assert "does not exist in our records." in r_inv.text
            assert "Product Label Details" not in r_inv.text

        # Confirm zero scan_events written by GET / HEAD
        with Session(migrator_engine) as s:
            existing_evts = list(
                s.scalars(select(ScanEvent).where(ScanEvent.qr_unit_id.in_(unit_ids))).all()
            )
            assert existing_evts == []

        # 2. Static PWA, manifest, SW, privacy & report pages (strict CSP: no inline style/script)
        for asset_path in [
            "/app/",
            "/app/manifest.webmanifest",
            "/app/sw.js",
            "/report",
            "/privacy",
            "/static/verify/verify.css",
            "/static/verify/verify-beacon.js",
            "/static/verify/report.js",
            "/static/verify/pwa-scanner.js",
            "/static/verify/icon.svg",
            "/static/verify/fonts/dm-sans-latin-400-normal.woff2",
            "/static/verify/fonts/dm-sans-latin-700-normal.woff2",
            "/static/verify/fonts/dm-mono-latin-400-normal.woff2",
        ]:
            ra = client.get(asset_path)
            assert ra.status_code == 200, asset_path

        for html_path in [f"/v/{c_retailer}", "/app/", "/report", "/privacy"]:
            rh = client.get(html_path)
            assert 'style="' not in rh.text, html_path
            assert "<script>" not in rh.text, html_path

        r_priv = client.get("/privacy")
        assert "MaxMind" in r_priv.text and "CC BY-SA 4.0" in r_priv.text
        assert "pe_device" in r_priv.text

        # 3. Origin guard rejections (403 ORIGIN_REJECTED, zero writes)
        for bad_hdrs in [
            {},
            {"Origin": "https://evil.example"},
            {"Origin": verify_origin, "Sec-Fetch-Site": "cross-site"},
            {"Sec-Fetch-Site": "cross-site"},
        ]:
            r_o1 = client.post("/api/v1/scan-events", headers=bad_hdrs, json={"nonce": nonce_rtl})
            assert r_o1.status_code == 403 and r_o1.json()["code"] == "ORIGIN_REJECTED"
            r_o2 = client.post("/api/v1/verify", headers=bad_hdrs, json={"qr_code": c_retailer})
            assert r_o2.status_code == 403 and r_o2.json()["code"] == "ORIGIN_REJECTED"

        same_origin_hdr = {"Origin": verify_origin, "Sec-Fetch-Site": "same-origin"}

        # 4. Nonce tampering / expiry -> 400 INVALID_NONCE
        assert (
            client.post(
                "/api/v1/scan-events",
                headers=same_origin_hdr,
                json={"nonce": nonce_rtl[:-4] + "0000"},
            ).status_code
            == 400
        )
        old_nonce = issue_scan_nonce(
            settings,
            subject="INVALID",
            result_shown=ScanResult.INVALID,
            now=datetime.now(UTC) - timedelta(minutes=11),
        )
        r_old_n = client.post(
            "/api/v1/scan-events",
            headers=same_origin_hdr,
            json={"nonce": old_nonce},
        )
        assert r_old_n.status_code == 400 and r_old_n.json()["code"] == "INVALID_NONCE"
        # Sanity check direct helper validates live nonce
        assert verify_scan_nonce(settings, nonce_rtl).result_shown == ScanResult.VERIFIED

        # 5. Beacon ingestion (counted=True), replay dedup & >50 replay alarm
        r_b1 = client.post(
            "/api/v1/scan-events",
            headers=same_origin_hdr,
            json={"nonce": nonce_rtl},
        )
        assert r_b1.status_code == 204
        # Replay 51 times -> all return 204, 0 extra rows, triggers replay alarm metric
        for _ in range(51):
            r_b1_rep = client.post(
                "/api/v1/scan-events",
                headers=same_origin_hdr,
                json={"nonce": nonce_rtl},
            )
            assert r_b1_rep.status_code == 204
        with Session(migrator_engine) as s:
            evts = list(
                s.scalars(select(ScanEvent).where(ScanEvent.qr_unit_id == u_retailer_id)).all()
            )
            assert len(evts) == 1
            assert evts[0].counted is True
            assert evts[0].source == ScanSource.WEB_BEACON
            assert evts[0].exclusion_reason is None
            assert evts[0].device_id_hash is not None

        # Revoke u_rev_live_id after GET -> beacon logs result_shown=VERIFIED, scan_result=REVOKED
        r_get_live = client.get(f"/v/{c_rev_live}")
        nonce_live = _extract_nonce(r_get_live.text)
        assert nonce_live is not None
        with Session(migrator_engine) as s:
            u_live = s.get(QrUnit, u_rev_live_id)
            assert u_live is not None
            u_live.status = UnitStatus.REVOKED
            s.commit()

        assert (
            client.post(
                "/api/v1/scan-events",
                headers=same_origin_hdr,
                json={"nonce": nonce_live},
            ).status_code
            == 204
        )
        with Session(migrator_engine) as s:
            ev_live = s.scalar(
                select(ScanEvent).where(ScanEvent.qr_unit_id == u_rev_live_id)
            )
            assert ev_live is not None
            assert ev_live.result_shown == ScanResult.VERIFIED
            assert ev_live.scan_result == ScanResult.REVOKED

        # 6. Classification exclusions: BOT_USER_AGENT, DUPLICATE_WINDOW, NO_DEVICE, DATACENTER_IP
        r_dup = client.post(
            "/api/v1/verify",
            headers=same_origin_hdr,
            json={"qr_code": f"{verify_origin}/v/{c_retailer}"},
        )
        assert r_dup.status_code == 200
        dup_body = r_dup.json()
        assert dup_body["scan_result"] == "VERIFIED"
        assert dup_body["label"] == "IN_STOCK"
        assert "counted" not in dup_body
        assert "qr_unit_id" not in dup_body

        r_bot = client.post(
            "/api/v1/verify",
            headers={**same_origin_hdr, "User-Agent": "WhatsApp/2.23.20"},
            json={"qr_code": c_sold},
        )
        assert r_bot.status_code == 200

        # No cookie client -> NO_DEVICE
        anon_client = TestClient(app)
        assert (
            anon_client.post(
                "/api/v1/verify",
                headers=same_origin_hdr,
                json={"qr_code": c_sold},
            ).status_code
            == 200
        )

        # Datacenter IP classification via mocked remote host 198.51.100.42
        with patch("productensure.services.verify.extract_client_ip", return_value="198.51.100.42"):
            assert (
                client.post(
                    "/api/v1/verify",
                    headers={**same_origin_hdr, "User-Agent": "Mozilla/5.0"},
                    json={"qr_code": c_sold},
                ).status_code
                == 200
            )

        with Session(migrator_engine) as s:
            dup_evt = s.scalar(
                select(ScanEvent).where(
                    ScanEvent.qr_unit_id == u_retailer_id,
                    ScanEvent.source == ScanSource.IN_APP,
                )
            )
            assert dup_evt is not None
            assert dup_evt.counted is False
            assert dup_evt.exclusion_reason == ExclusionReason.DUPLICATE_WINDOW

            sold_evts = list(
                s.scalars(select(ScanEvent).where(ScanEvent.qr_unit_id == u_sold_id)).all()
            )
            reasons = {e.exclusion_reason for e in sold_evts}
            assert ExclusionReason.BOT_USER_AGENT in reasons
            assert ExclusionReason.NO_DEVICE in reasons
            assert ExclusionReason.DATACENTER_IP in reasons

        # 7. Rate limit -> GET returns 200 without nonce/cookie; IN_APP returns 200 OVER_RATE_LIMIT
        fresh_client = TestClient(app)
        cache.clear()
        with patch.object(settings, "verify_get_ip_per_min", 1):
            r_under = fresh_client.get(f"/v/{c_sold}")
            assert r_under.status_code == 200 and _extract_nonce(r_under.text) is not None
            r_over = fresh_client.get(f"/v/{c_sold}")
            assert r_over.status_code == 200
            assert "Sold by an authorized retailer." in r_over.text
            assert _extract_nonce(r_over.text) is None
            assert PE_DEVICE_COOKIE not in r_over.cookies

        with patch.object(settings, "verify_inapp_ip_per_min", 1):
            cache.clear()
            assert (
                client.post(
                    "/api/v1/verify",
                    headers=same_origin_hdr,
                    json={"qr_code": c_preretail},
                ).status_code
                == 200
            )
            r_over_app = client.post(
                "/api/v1/verify",
                headers=same_origin_hdr,
                json={"qr_code": c_preretail},
            )
            assert r_over_app.status_code == 200
            assert r_over_app.json()["scan_result"] == "VERIFIED_WARNING"

        with Session(migrator_engine) as s:
            over_evt = s.scalar(
                select(ScanEvent).where(
                    ScanEvent.qr_unit_id == u_preretail_id,
                    ScanEvent.exclusion_reason == ExclusionReason.OVER_RATE_LIMIT,
                )
            )
            assert over_evt is not None and over_evt.counted is False

        # New-cookie cap & invalid alarm counter
        cache.clear()
        with patch.object(settings, "verify_new_cookie_prefix_per_min", 1):
            c_ck1 = TestClient(app)
            assert PE_DEVICE_COOKIE in c_ck1.get(f"/v/{c_sold}").cookies
            c_ck2 = TestClient(app)
            r_no_ck = c_ck2.get(f"/v/{c_sold}")
            assert r_no_ck.status_code == 200 and PE_DEVICE_COOKIE not in r_no_ck.cookies
            n_no_ck = _extract_nonce(r_no_ck.text)
            assert n_no_ck is not None

        with patch.object(settings, "verify_invalid_alarm_ip_per_min", 1):
            cache.clear()
            assert client.get("/v/invalid-alarm-1").status_code == 200
            assert client.get("/v/invalid-alarm-2").status_code == 200
        assert "productensure_verify_invalid_alarm_total 1.0" in client.get("/metrics").text

        # 8. GeoIP fallback (graceful None when mmdb absent) & mocked Mumbai lookup
        with Session(migrator_engine) as s:
            geo_none = lookup_coarse_region(s, settings=settings, client_ip="49.36.120.10")
            assert geo_none.region_code is None and geo_none.location_source is None

            class _FakeLoc:
                latitude = 19.0760
                longitude = 72.8777

            class _FakeCity:
                location = _FakeLoc()

            class _FakeReader:
                def city(self, _ip: str) -> _FakeCity:
                    return _FakeCity()

            with patch(
                "productensure.services.public_security._open_geoip_reader",
                return_value=_FakeReader(),
            ):
                geo_mumbai = lookup_coarse_region(s, settings=settings, client_ip="49.36.120.10")
                assert geo_mumbai.location_source == LocationSource.IP
                assert geo_mumbai.region_code == "IN-MH-BOM"
                assert geo_mumbai.region_lat == Decimal("19.1")
                assert geo_mumbai.region_long == Decimal("72.9")

        # 9. OTP Fraud Reports: origin check, cooldown, attempts, retry & unknown code
        cache.clear()
        phone = "+919876501234"
        from productensure.services.otp import hash_phone

        phone_hashes.append(hash_phone(settings, phone))

        assert (
            client.post(
                "/api/v1/fraud-reports/otp",
                headers={"Origin": "https://evil.example"},
                json={"phone": phone},
            ).status_code
            == 403
        )
        r_otp1 = client.post(
            "/api/v1/fraud-reports/otp",
            headers=same_origin_hdr,
            json={"phone": phone},
        )
        assert r_otp1.status_code == 202, r_otp1.text
        otp_req_id = r_otp1.json()["otp_request_id"]
        assert "phone" not in r_otp1.text
        sent_code = sms.get_last_otp(phone, OtpPurpose.FRAUD_REPORT)
        assert sent_code is not None

        # Cooldown 429
        r_cool = client.post(
            "/api/v1/fraud-reports/otp",
            headers=same_origin_hdr,
            json={"phone": phone},
        )
        assert r_cool.status_code == 429 and r_cool.json()["code"] == "OTP_COOLDOWN"

        # Unknown QR code creates OPEN report with reported_code_hash (No 404!) + idempotent retry
        report_payload = {
            "otp_request_id": otp_req_id,
            "otp": sent_code,
            "qr_code": "1.UNKNOWNCODE123456.UNKNOWNSIG12345678",
            "description": "Bottle seal looked tampered at local shop.",
        }
        r_rep1 = client.post("/api/v1/fraud-reports", headers=same_origin_hdr, json=report_payload)
        assert r_rep1.status_code == 201, r_rep1.text
        rep1_id = uuid.UUID(r_rep1.json()["id"])
        report_ids.append(rep1_id)
        assert r_rep1.json()["status"] == ReportStatus.OPEN.value

        # Same payload retry returns SAME 201 report
        r_rep1_retry = client.post(
            "/api/v1/fraud-reports",
            headers=same_origin_hdr,
            json=report_payload,
        )
        assert r_rep1_retry.status_code == 201
        assert r_rep1_retry.json()["id"] == str(rep1_id)

        # Different payload with consumed challenge -> 409 OTP_ALREADY_USED
        r_rep_diff = client.post(
            "/api/v1/fraud-reports",
            headers=same_origin_hdr,
            json={**report_payload, "description": "Changed description!"},
        )
        assert r_rep_diff.status_code == 409 and r_rep_diff.json()["code"] == "OTP_ALREADY_USED"

        with Session(migrator_engine) as s:
            rep_row = s.get(FraudReport, rep1_id)
            assert rep_row is not None
            assert rep_row.qr_unit_id is None
            assert rep_row.reported_code_hash is not None
            assert phone not in rep_row.reporter_phone_hash

        # Wrong OTP attempts lockout (3 strikes -> 429 OTP_ATTEMPTS_EXCEEDED)
        cache.clear()
        r_otp2 = client.post(
            "/api/v1/fraud-reports/otp",
            headers=same_origin_hdr,
            json={"phone": phone},
        )
        assert r_otp2.status_code == 202
        otp2_id = r_otp2.json()["otp_request_id"]
        for expected_status in (401, 401, 429):
            r_bad_otp = client.post(
                "/api/v1/fraud-reports",
                headers=same_origin_hdr,
                json={
                    "otp_request_id": otp2_id,
                    "otp": "000000",
                    "description": "Wrong otp check",
                },
            )
            assert r_bad_otp.status_code == expected_status

        # Resolved QR code report + daily phone limit 5 enforcement
        for idx in range(4):
            cache.clear()
            r_o = client.post(
                "/api/v1/fraud-reports/otp",
                headers=same_origin_hdr,
                json={"phone": phone},
            )
            assert r_o.status_code == 202
            code_o = sms.get_last_otp(phone, OtpPurpose.FRAUD_REPORT)
            assert code_o is not None
            r_f = client.post(
                "/api/v1/fraud-reports",
                headers=same_origin_hdr,
                json={
                    "otp_request_id": r_o.json()["otp_request_id"],
                    "otp": code_o,
                    "qr_code": c_retailer,
                    "description": f"Known unit report #{idx + 2}",
                },
            )
            assert r_f.status_code == 201
            report_ids.append(uuid.UUID(r_f.json()["id"]))

        # 6th report within 24h -> 429 REPORT_LIMIT_REACHED
        cache.clear()
        r_o6 = client.post(
            "/api/v1/fraud-reports/otp",
            headers=same_origin_hdr,
            json={"phone": phone},
        )
        assert r_o6.status_code == 202
        code_6 = sms.get_last_otp(phone, OtpPurpose.FRAUD_REPORT)
        assert code_6 is not None
        r_f6 = client.post(
            "/api/v1/fraud-reports",
            headers=same_origin_hdr,
            json={
                "otp_request_id": r_o6.json()["otp_request_id"],
                "otp": code_6,
                "description": "Exceeds 5/day limit",
            },
        )
        assert r_f6.status_code == 429 and r_f6.json()["code"] == "REPORT_LIMIT_REACHED"

        # Metrics endpoint exposes replay & invalid alarm counters cleanly
        r_metrics = client.get("/metrics")
        assert r_metrics.status_code == 200
        assert "productensure_verify_invalid_alarm_total" in r_metrics.text
        assert "productensure_verify_beacon_replay_alarm_total 1.0" in r_metrics.text

    finally:
        with Session(migrator_engine) as s:
            _cleanup_phase7(
                s,
                company_ids=[mfr_id, rtl_id],
                user_ids=[mfr_uid],
                category_ids=[cat_id],
                unit_ids=unit_ids,
                report_ids=report_ids,
                phone_hashes=phone_hashes,
            )
