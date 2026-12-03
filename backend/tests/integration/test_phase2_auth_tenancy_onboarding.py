"""Integration tests for Phase 2 auth, OTP, tenancy, partner deduplication, & admin."""

import uuid
from collections.abc import Generator

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.orm import Session

from productensure.core.cache import get_cache_backend
from productensure.core.config import get_settings
from productensure.core.database import reset_engine_cache
from productensure.core.security import hash_password
from productensure.main import create_app
from productensure.models.audit import AuditLog
from productensure.models.auth import IdempotencyRecord, PasswordToken, RefreshToken, User
from productensure.models.enums import (
    CompanyType,
    OtpPurpose,
    PlatformRole,
    UserStatus,
)
from productensure.models.tenancy import Company, CompanyMember, PartnerBrandLink, PartnerInvite
from productensure.models.verification import OtpChallenge
from productensure.services.notifications import get_console_sms_provider, get_email_provider

ORIGIN = "http://127.0.0.1:5173"


@pytest.fixture(autouse=True)
def reset_state() -> Generator[None, None, None]:
    """Reset singletons and clean test state safely before/after each test."""
    get_cache_backend()
    cache = get_cache_backend()
    if hasattr(cache, "clear"):
        cache.clear()
    get_console_sms_provider().clear()
    emp = get_email_provider()
    if hasattr(emp, "clear"):
        emp.clear()
    get_settings.cache_clear()
    reset_engine_cache()
    yield
    if hasattr(cache, "clear"):
        cache.clear()
    get_settings.cache_clear()
    reset_engine_cache()


def _create_isolated_user(
    migrator: Session,
    *,
    email: str | None = None,
    phone: str | None = None,
    password: str | None = None,
    platform_role: PlatformRole = PlatformRole.NONE,
    status: UserStatus = UserStatus.ACTIVE,
) -> User:
    u = User(
        id=uuid.uuid4(),
        email=email,
        phone=phone,
        password_hash=hash_password(password) if password else None,
        platform_role=platform_role,
        status=status,
    )
    migrator.add(u)
    migrator.flush()
    return u


def _cleanup_entities(
    migrator: Session,
    *,
    user_ids: list[uuid.UUID],
    company_ids: list[uuid.UUID],
) -> None:
    all_user_ids = set(user_ids)
    if company_ids:
        member_uids = migrator.scalars(
            select(CompanyMember.user_id).where(CompanyMember.company_id.in_(company_ids))
        ).all()
        all_user_ids.update(member_uids)

    uid_list = list(all_user_ids)
    if company_ids or uid_list:
        migrator.execute(
            delete(PartnerInvite).where(
                PartnerInvite.brand_company_id.in_(company_ids)
                | PartnerInvite.inviter_company_id.in_(company_ids)
                | PartnerInvite.created_by.in_(uid_list)
            )
        )
        migrator.execute(
            delete(PartnerBrandLink).where(
                PartnerBrandLink.brand_company_id.in_(company_ids)
                | PartnerBrandLink.partner_company_id.in_(company_ids)
                | PartnerBrandLink.invited_by_company_id.in_(company_ids)
            )
        )
        migrator.execute(
            delete(RefreshToken).where(
                RefreshToken.company_id.in_(company_ids) | RefreshToken.user_id.in_(uid_list)
            )
        )
        migrator.execute(
            delete(IdempotencyRecord).where(
                IdempotencyRecord.company_id.in_(company_ids)
                | IdempotencyRecord.user_id.in_(uid_list)
            )
        )
        migrator.execute(
            delete(AuditLog).where(
                AuditLog.company_id.in_(company_ids) | AuditLog.actor_user_id.in_(uid_list)
            )
        )
        migrator.execute(
            delete(CompanyMember).where(
                CompanyMember.company_id.in_(company_ids) | CompanyMember.user_id.in_(uid_list)
            )
        )
    if uid_list:
        migrator.execute(delete(PasswordToken).where(PasswordToken.user_id.in_(uid_list)))
    if company_ids:
        migrator.execute(delete(Company).where(Company.id.in_(company_ids)))
    if uid_list:
        migrator.execute(delete(OtpChallenge).where(OtpChallenge.created_at.is_not(None)))
        migrator.execute(delete(User).where(User.id.in_(uid_list)))
    migrator.commit()


def test_password_login_jwt_claims_refresh_reuse_and_throttling() -> None:
    settings = get_settings()
    migrator_engine = create_engine(settings.sync_migrator_database_url, future=True)
    client = TestClient(create_app())

    uid_list: list[uuid.UUID] = []
    cid_list: list[uuid.UUID] = []
    suffix = uuid.uuid4().hex[:8]
    email = f"phase2-auth-{suffix}@example.com"
    pw = "StrongPass#2026Auth"

    try:
        digits = str(int(uuid.uuid4().hex[:10], 16))[:10]
        phone = f"+91{digits}"
        with Session(migrator_engine) as m:
            u = _create_isolated_user(m, email=email, phone=phone, password=pw)
            c1 = Company(
                id=uuid.uuid4(),
                name=f"Mfr One {suffix}",
                type=CompanyType.MANUFACTURER,
                status="ACTIVE",
            )
            c2 = Company(
                id=uuid.uuid4(),
                name=f"Dist Two {suffix}",
                type=CompanyType.DISTRIBUTOR,
                status="ACTIVE",
            )
            m.add_all([c1, c2])
            m.flush()
            m.add_all(
                [
                    CompanyMember(user_id=u.id, company_id=c1.id, role="COMPANY_ADMIN"),
                    CompanyMember(user_id=u.id, company_id=c2.id, role="STAFF"),
                ]
            )
            m.commit()
            uid_list.append(u.id)
            cid_list.extend([c1.id, c2.id])

        # 1. Wrong password returns identical 401 and throttles after 10 failures
        for _ in range(10):
            bad = client.post("/api/v1/auth/login", json={"email": email, "password": "wrong"})
            assert bad.status_code == 401
            assert bad.json()["code"] == "INVALID_CREDENTIALS"
        throttled = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        assert throttled.status_code == 429
        assert throttled.json()["code"] == "LOGIN_THROTTLED"

        # Reset throttle cache to test valid multi-company login flow
        cache = get_cache_backend()
        if hasattr(cache, "clear"):
            cache.clear()

        ok_login = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        assert ok_login.status_code == 200
        body = ok_login.json()
        assert body["session"]["type"] == "SELECT_COMPANY"
        ticket = body["session"]["login_ticket"]
        assert "pe_refresh" not in ok_login.cookies

        # 2. Select company with single-use login_ticket
        sel = client.post(
            "/api/v1/auth/select-company",
            json={"login_ticket": ticket, "company_id": str(cid_list[0])},
        )
        assert sel.status_code == 200
        access1 = sel.json()["access_token"]
        refresh1 = sel.cookies.get("pe_refresh")
        assert refresh1 is not None
        assert "refresh_token" not in sel.json()

        # Replaying same login_ticket fails
        replay_ticket = client.post(
            "/api/v1/auth/select-company",
            json={"login_ticket": ticket, "company_id": str(cid_list[0])},
        )
        assert replay_ticket.status_code == 401
        assert replay_ticket.json()["code"] == "LOGIN_TICKET_INVALID"

        # 3. JWT claims must NOT contain company_role
        claims = jwt.decode(access1, settings.jwt_secret, algorithms=["HS256"])
        assert claims["sub"] == str(uid_list[0])
        assert claims["cid"] == str(cid_list[0])
        assert "role" not in claims and "company_role" not in claims

        # 4. Refresh without Origin fails 403 ORIGIN_REJECTED
        bad_ref = client.post("/api/v1/auth/refresh", cookies={"pe_refresh": refresh1})
        assert bad_ref.status_code == 403
        assert bad_ref.json()["code"] == "ORIGIN_REJECTED"

        # Valid refresh rotates token
        good_ref = client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": ORIGIN},
            cookies={"pe_refresh": refresh1},
        )
        assert good_ref.status_code == 200
        refresh2 = good_ref.cookies.get("pe_refresh")
        assert refresh2 is not None and refresh2 != refresh1

        # 5. Reusing old refresh1 triggers family revocation -> even refresh2 stops working
        reused = client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": ORIGIN},
            cookies={"pe_refresh": refresh1},
        )
        assert reused.status_code == 401
        assert reused.json()["code"] == "TOKEN_INVALID"

        after_reuse = client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": ORIGIN},
            cookies={"pe_refresh": refresh2},
        )
        assert after_reuse.status_code == 401
        assert after_reuse.json()["code"] == "TOKEN_INVALID"
    finally:
        with Session(migrator_engine) as m:
            _cleanup_entities(m, user_ids=uid_list, company_ids=cid_list)
        migrator_engine.dispose()


def test_otp_login_activation_and_dev_otp_privacy_boundary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    migrator_engine = create_engine(settings.sync_migrator_database_url, future=True)
    app = create_app()
    client = TestClient(app)

    uid_list: list[uuid.UUID] = []
    cid_list: list[uuid.UUID] = []
    digits = str(int(uuid.uuid4().hex[:10], 16))[:10]
    phone = f"+91{digits}"
    unknown_phone = f"+91{str(int(digits) - 1).zfill(10)}"

    try:
        with Session(migrator_engine) as m:
            u = _create_isolated_user(m, phone=phone, status=UserStatus.INVITED)
            co = Company(
                id=uuid.uuid4(),
                name=f"OTP Shop {digits}",
                type=CompanyType.RETAILER,
                status="ACTIVE",
            )
            m.add(co)
            m.flush()
            m.add(CompanyMember(user_id=u.id, company_id=co.id, role="COMPANY_ADMIN"))
            m.commit()
            uid_list.append(u.id)
            cid_list.append(co.id)

        # In test mode (environment="dev" disabled for test), dev_otp MUST NEVER appear
        monkeypatch.setenv("ENVIRONMENT", "test")
        monkeypatch.setenv("DEV_EXPOSE_OTP", "true")
        get_settings.cache_clear()

        r_known = client.post("/api/v1/auth/otp/request", json={"phone": phone})
        r_unknown = client.post("/api/v1/auth/otp/request", json={"phone": unknown_phone})
        assert r_known.status_code == 202
        assert r_unknown.status_code == 202
        assert r_known.json().get("dev_otp") is None
        assert r_unknown.json().get("dev_otp") is None

        # Verify cooldown blocks immediate resend
        r_cool = client.post("/api/v1/auth/otp/request", json={"phone": phone})
        assert r_cool.status_code == 429
        assert r_cool.json()["code"] == "OTP_COOLDOWN"

        # Verify OTP activates INVITED -> ACTIVE & writes audit_logs
        sent_otp = get_console_sms_provider().get_last_otp(phone, OtpPurpose.AUTH_LOGIN)
        assert sent_otp is not None
        verified = client.post("/api/v1/auth/otp/verify", json={"phone": phone, "otp": sent_otp})
        assert verified.status_code == 200
        assert verified.json()["session"]["type"] == "TOKENS"

        with Session(migrator_engine) as m:
            refreshed_user = m.get(User, uid_list[0])
            assert refreshed_user is not None
            assert refreshed_user.status == UserStatus.ACTIVE
            act_log = m.execute(
                select(AuditLog).where(
                    AuditLog.entity_id == uid_list[0],
                    AuditLog.action == "USER_ACTIVATED_VIA_OTP",
                )
            ).scalar_one_or_none()
            assert act_log is not None

        # Verify dev_otp IS exposed when ENVIRONMENT=dev & DEV_EXPOSE_OTP=true
        cache = get_cache_backend()
        if hasattr(cache, "clear"):
            cache.clear()
        monkeypatch.setenv("ENVIRONMENT", "dev")
        monkeypatch.setenv("DEV_EXPOSE_OTP", "true")
        get_settings.cache_clear()

        r_dev = client.post("/api/v1/auth/otp/request", json={"phone": phone})
        assert r_dev.status_code == 202
        assert r_dev.json()["dev_otp"] is not None
    finally:
        with Session(migrator_engine) as m:
            _cleanup_entities(m, user_ids=uid_list, company_ids=cid_list)
        migrator_engine.dispose()


def test_multibrand_dedup_killswitches_tier_rules_and_admin_matrix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    migrator_engine = create_engine(settings.sync_migrator_database_url, future=True)
    client = TestClient(create_app())

    uid_list: list[uuid.UUID] = []
    cid_list: list[uuid.UUID] = []
    suffix = uuid.uuid4().hex[:6]
    pw = "StrongPass#2026Admin"
    rtl_phone = f"+91{str(int(uuid.uuid4().hex[:10], 16))[:10]}"
    pan_letters = "".join(chr(ord("A") + int(ch, 16)) for ch in suffix[:5])
    rtl_gstin = f"27{pan_letters}1234A1Z5"

    try:
        with Session(migrator_engine) as m:
            super_admin = _create_isolated_user(
                m,
                email=f"sa-{suffix}@productensure.local",
                password=pw,
                platform_role=PlatformRole.SUPER_ADMIN,
            )
            ops_user = _create_isolated_user(
                m,
                email=f"ops-{suffix}@example.com",
                password=pw,
                platform_role=PlatformRole.PLATFORM_OPS,
            )
            m.commit()
            uid_list.extend([super_admin.id, ops_user.id])

        # Login as PLATFORM_OPS
        ops_login = client.post(
            "/api/v1/auth/login",
            json={"email": f"ops-{suffix}@example.com", "password": pw},
        ).json()
        ops_token = ops_login["session"]["access_token"]
        ops_hdr = {"Authorization": f"Bearer {ops_token}"}

        # OPS cannot hit SUPER_ADMIN-only /admin/staff
        staff_denied = client.get("/api/v1/admin/staff", headers=ops_hdr)
        assert staff_denied.status_code == 403
        assert staff_denied.json()["code"] == "PLATFORM_ROLE_FORBIDDEN"

        # OPS creates Brand A and Brand B Manufacturers
        brand_tokens: list[str] = []
        brand_ids: list[str] = []
        for idx in ("A", "B"):
            co_res = client.post(
                "/api/v1/admin/companies",
                headers={**ops_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={
                    "name": f"Brand {idx} {suffix}",
                    "type": "MANUFACTURER",
                    "city": "Mumbai",
                    "state": "Maharashtra",
                    "admin_email": f"mfr{idx}-{suffix}@example.com",
                    "reason": "Phase 2 test brand creation",
                },
            )
            assert co_res.status_code == 201
            cid = co_res.json()["id"]
            brand_ids.append(cid)
            cid_list.append(uuid.UUID(cid))

            # Activate invited brand CA via generated invite link
            ep = get_email_provider()
            link_url = ep.get_last_link(f"mfr{idx}-{suffix}@example.com")  # type: ignore[attr-defined]
            assert link_url is not None
            assert co_res.json().get("dev_invite_url") == link_url
            raw_tok = link_url.split("token=")[-1]
            rst = client.post(
                "/api/v1/auth/password/reset",
                json={"token": raw_tok, "new_password": pw},
            )
            assert rst.status_code == 204
            tok = client.post(
                "/api/v1/auth/login",
                json={"email": f"mfr{idx}-{suffix}@example.com", "password": pw},
            ).json()["session"]["access_token"]
            brand_tokens.append(tok)

        mfr_a_hdr = {"Authorization": f"Bearer {brand_tokens[0]}"}
        mfr_b_hdr = {"Authorization": f"Bearer {brand_tokens[1]}"}

        # Company token rejected by /admin/* (403 ADMIN_ONLY)
        assert client.get("/api/v1/admin/companies", headers=mfr_a_hdr).status_code == 403

        # Brand A generates a Retailer invite & Brand B generates a Retailer invite
        inv_a = client.post(
            "/api/v1/partner-invites",
            headers={**mfr_a_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"target_type": "RETAILER", "max_uses": 5},
        ).json()["invite_url"].split("invite=")[-1]
        inv_b = client.post(
            "/api/v1/partner-invites",
            headers={**mfr_b_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"target_type": "RETAILER", "max_uses": 5},
        ).json()["invite_url"].split("invite=")[-1]

        # Retailer self-onboards for Brand A
        cache = get_cache_backend()
        otp_a_resp = client.post(
            "/api/v1/onboarding/otp", json={"invite_token": inv_a, "phone": rtl_phone}
        )
        assert otp_a_resp.status_code == 202
        ch_id_a = otp_a_resp.json()["otp_request_id"]
        otp_a_code = get_console_sms_provider().get_last_otp(
            rtl_phone, OtpPurpose.PARTNER_ONBOARDING
        )
        assert otp_a_code is not None

        onb_a = client.post(
            "/api/v1/onboarding/retailer",
            json={
                "invite_token": inv_a,
                "otp_request_id": str(ch_id_a),
                "otp": otp_a_code,
                "shop_name": f"Star Mart {suffix}",
                "gstin": rtl_gstin,
                "city": "Pune",
                "state": "Maharashtra",
            },
        )
        assert onb_a.status_code == 201
        rtl_company_id = onb_a.json()["company_id"]
        cid_list.append(uuid.UUID(rtl_company_id))

        # Clear OTP cooldown/rate cache and onboard SAME retailer for Brand B
        if hasattr(cache, "clear"):
            cache.clear()
        otp_b_resp = client.post(
            "/api/v1/onboarding/otp", json={"invite_token": inv_b, "phone": rtl_phone}
        )
        assert otp_b_resp.status_code == 202
        ch_id_b = otp_b_resp.json()["otp_request_id"]
        otp_b_code = get_console_sms_provider().get_last_otp(
            rtl_phone, OtpPurpose.PARTNER_ONBOARDING
        )
        assert otp_b_code is not None

        # Mismatched GSTIN must trigger 422 GSTIN_CONFLICT
        bad_gstin_res = client.post(
            "/api/v1/onboarding/retailer",
            json={
                "invite_token": inv_b,
                "otp_request_id": ch_id_b,
                "otp": otp_b_code,
                "shop_name": f"Star Mart {suffix}",
                "gstin": "29BBBBB9999B1Z5",
                "city": "Pune",
                "state": "Maharashtra",
            },
        )
        assert bad_gstin_res.status_code == 422
        assert bad_gstin_res.json()["code"] == "GSTIN_CONFLICT"

        # Request fresh OTP for Brand B onboarding cleanly with matching GSTIN
        if hasattr(cache, "clear"):
            cache.clear()
        otp_b2 = client.post(
            "/api/v1/onboarding/otp", json={"invite_token": inv_b, "phone": rtl_phone}
        ).json()["otp_request_id"]
        otp_b2_code = get_console_sms_provider().get_last_otp(
            rtl_phone, OtpPurpose.PARTNER_ONBOARDING
        )
        assert otp_b2_code is not None
        onb_b = client.post(
            "/api/v1/onboarding/retailer",
            json={
                "invite_token": inv_b,
                "otp_request_id": otp_b2,
                "otp": otp_b2_code,
                "shop_name": f"Star Mart {suffix}",
                "gstin": rtl_gstin,
                "city": "Pune",
                "state": "Maharashtra",
            },
        )
        assert onb_b.status_code == 201
        assert onb_b.json()["company_id"] == rtl_company_id  # Single shared shop account!

        # Brand A suspends partner link; Retailer stays ACTIVE globally & linked to Brand B
        susp_link = client.post(
            f"/api/v1/partners/{rtl_company_id}/suspend",
            headers={**mfr_a_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"reason": "Brand A compliance hold"},
        )
        assert susp_link.status_code == 200
        assert susp_link.json()["status"] == "SUSPENDED"

        rtl_tok = onb_b.json()["session"]["access_token"]
        me_rtl = client.get("/api/v1/me", headers={"Authorization": f"Bearer {rtl_tok}"})
        assert me_rtl.status_code == 200
        assert me_rtl.json()["active_company"]["status"] == "ACTIVE"

        # OPS globally suspends Brand A -> Brand A hits 403 COMPANY_SUSPENDED except /me & /current
        g_susp = client.post(
            f"/api/v1/admin/companies/{brand_ids[0]}/suspend",
            headers={**ops_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"reason": "Global platform hold"},
        )
        assert g_susp.status_code == 200
        assert client.get("/api/v1/partners", headers=mfr_a_hdr).status_code == 403
        assert client.get("/api/v1/me", headers=mfr_a_hdr).status_code == 200
        assert client.get("/api/v1/companies/current", headers=mfr_a_hdr).status_code == 200

        # Reactivate Brand A, then test Distributor -> PENDING_APPROVAL Supplier -> terminal REJECT
        client.post(
            f"/api/v1/admin/companies/{brand_ids[0]}/reactivate",
            headers={**ops_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"reason": "Resolved"},
        )
        dist_res = client.post(
            "/api/v1/partners",
            headers={**mfr_a_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "type": "DISTRIBUTOR",
                "name": f"Dist Hub {suffix}",
                "city": "Mumbai",
                "state": "Maharashtra",
                "contact_email": f"dist-{suffix}@example.com",
            },
        )
        assert dist_res.status_code == 201
        dist_id = dist_res.json()["partner"]["id"]
        cid_list.append(uuid.UUID(dist_id))

        # Activate Distributor & submit PENDING_APPROVAL Supplier
        ep = get_email_provider()
        dist_tok_url = ep.get_last_link(f"dist-{suffix}@example.com")  # type: ignore[attr-defined]
        assert dist_tok_url is not None
        client.post(
            "/api/v1/auth/password/reset",
            json={"token": dist_tok_url.split("token=")[-1], "new_password": pw},
        )
        dist_jwt = client.post(
            "/api/v1/auth/login",
            json={"email": f"dist-{suffix}@example.com", "password": pw},
        ).json()["session"]["access_token"]
        dist_hdr = {"Authorization": f"Bearer {dist_jwt}"}

        # Backward tier add fails 422 INVALID_TIER_DIRECTION
        bad_tier = client.post(
            "/api/v1/partners",
            headers={**dist_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "brand_company_id": brand_ids[0],
                "type": "DISTRIBUTOR",
                "name": "Same Tier",
                "contact_email": f"badtier-{suffix}@example.com",
            },
        )
        assert bad_tier.status_code == 422
        assert bad_tier.json()["code"] == "INVALID_TIER_DIRECTION"

        sup_email = f"sup-{suffix}@example.com"
        sup_res = client.post(
            "/api/v1/partners",
            headers={**dist_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "brand_company_id": brand_ids[0],
                "type": "SUPPLIER",
                "name": f"Sub Stockist {suffix}",
                "contact_email": sup_email,
            },
        )
        assert sup_res.status_code == 201
        assert sup_res.json()["status"] == "PENDING_APPROVAL"
        sup_id = sup_res.json()["partner"]["id"]
        cid_list.append(uuid.UUID(sup_id))

        # Brand A terminally rejects Supplier -> cannot reactivate or re-add without Admin clear
        rej = client.post(
            f"/api/v1/partners/{sup_id}/reject",
            headers={**mfr_a_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"reason": "Unverified warehouse"},
        )
        assert rej.status_code == 200
        assert rej.json()["status"] == "REJECTED"

        re_add = client.post(
            "/api/v1/partners",
            headers={**dist_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "brand_company_id": brand_ids[0],
                "type": "SUPPLIER",
                "name": f"Sub Stockist {suffix}",
                "contact_email": sup_email,
            },
        )
        assert re_add.status_code == 409
        assert re_add.json()["code"] == "PREVIOUSLY_REJECTED"

        # OPS clears REJECTED link -> now Supplier can be re-invited cleanly
        clr = client.post(
            f"/api/v1/admin/companies/{brand_ids[0]}/partners/{sup_id}/clear-rejected",
            headers={**ops_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"reason": "Re-verified offline documents"},
        )
        assert clr.status_code == 200

        re_add_ok = client.post(
            "/api/v1/partners",
            headers={**dist_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "brand_company_id": brand_ids[0],
                "type": "SUPPLIER",
                "name": f"Sub Stockist {suffix}",
                "contact_email": sup_email,
            },
        )
        assert re_add_ok.status_code == 201

        # Team invite non-enumeration + LAST_ADMIN protection
        m1 = client.post(
            "/api/v1/company/members",
            headers={**mfr_a_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"email": f"new-staff-{suffix}@example.com", "role": "MANAGER"},
        )
        assert m1.status_code == 202
        assert m1.json().get("dev_invite_url") is not None

        # Outside dev mode, dev_invite_url MUST NOT be returned in API payloads
        monkeypatch.setenv("ENVIRONMENT", "test")
        get_settings.cache_clear()
        new_staff_priv = client.post(
            "/api/v1/company/members",
            headers={**mfr_a_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"email": f"priv-staff-{suffix}@example.com", "role": "STAFF"},
        )
        assert new_staff_priv.status_code == 202
        assert new_staff_priv.json().get("dev_invite_url") is None
        monkeypatch.setenv("ENVIRONMENT", "dev")
        get_settings.cache_clear()
        members_list = client.get("/api/v1/company/members", headers=mfr_a_hdr).json()["items"]
        ca_member = next(it for it in members_list if it["role"] == "COMPANY_ADMIN")
        self_del = client.delete(
            f"/api/v1/company/members/{ca_member['user_id']}", headers=mfr_a_hdr
        )
        assert self_del.status_code == 409
        assert self_del.json()["code"] == "LAST_ADMIN"

        # SUPER_ADMIN manages /admin/staff and /admin/audit-logs contains ADMIN_READ
        sa_tok = client.post(
            "/api/v1/auth/login",
            json={"email": f"sa-{suffix}@productensure.local", "password": pw},
        ).json()["session"]["access_token"]
        sa_hdr = {"Authorization": f"Bearer {sa_tok}"}
        assert client.get("/api/v1/admin/staff", headers=sa_hdr).status_code == 200
        new_staff = client.post(
            "/api/v1/admin/staff",
            headers={**sa_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "email": f"analyst-{suffix}@example.com",
                "platform_role": "FRAUD_ANALYST",
                "reason": "Phase 2 staff test",
            },
        )
        assert new_staff.status_code == 202
        uid_list.append(uuid.UUID(new_staff.json()["id"]))

        logs = client.get("/api/v1/admin/audit-logs", headers=sa_hdr).json()["items"]
        assert any(entry["action"] == "ADMIN_READ" for entry in logs)

        with Session(migrator_engine) as m:
            for c_id in cid_list:
                rows = m.execute(
                    text("SELECT user_id FROM company_members WHERE company_id = :cid"),
                    {"cid": c_id},
                ).all()
                for (u_id,) in rows:
                    if u_id not in uid_list:
                        uid_list.append(u_id)
    finally:
        with Session(migrator_engine) as m:
            _cleanup_entities(m, user_ids=uid_list, company_ids=cid_list)
        migrator_engine.dispose()
