"""Phase 9.2 security & penetration-test evaluation drills (PRD §9.9 & §10)."""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from productensure.core.cache import get_cache_backend
from productensure.core.config import get_settings
from productensure.core.database import reset_engine_cache
from productensure.core.security import hash_password
from productensure.main import create_app
from productensure.models import (
    ActorType,
    Batch,
    Category,
    Company,
    CompanyMember,
    CompanyRole,
    CompanyStatus,
    CompanyType,
    FraudAlert,
    IdempotencyRecord,
    PlatformRole,
    Product,
    QrGenerationJob,
    QrUnit,
    RefreshToken,
    Sale,
    ScanEvent,
    UnitAction,
    UnitStatus,
    UnitStatusEvent,
    User,
    UserStatus,
)
from productensure.services.public_security import PE_DEVICE_COOKIE, VERIFY_INVALID_ALARM_TOTAL
from productensure.services.qr_crypto import generate_qr_token_and_url


def _extract_nonce(html_text: str) -> str | None:
    m = re.search(r'data-nonce="([^"]*)"', html_text)
    if not m:
        return None
    val = m.group(1).strip()
    return val or None


def _cleanup_eval(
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
    if unit_ids:
        migrator.execute(delete(FraudAlert).where(FraudAlert.qr_unit_id.in_(unit_ids)))
        migrator.execute(delete(ScanEvent).where(ScanEvent.qr_unit_id.in_(unit_ids)))
        migrator.execute(delete(Sale).where(Sale.qr_unit_id.in_(unit_ids)))
        migrator.execute(delete(UnitStatusEvent).where(UnitStatusEvent.qr_unit_id.in_(unit_ids)))
        migrator.execute(delete(QrUnit).where(QrUnit.id.in_(unit_ids)))
    if batch_ids:
        migrator.execute(delete(QrGenerationJob).where(QrGenerationJob.batch_id.in_(batch_ids)))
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
        migrator.execute(delete(CompanyMember).where(CompanyMember.company_id.in_(company_ids)))
        migrator.execute(delete(Company).where(Company.id.in_(company_ids)))
    if user_ids:
        migrator.execute(delete(User).where(User.id.in_(user_ids)))
    if category_ids:
        migrator.execute(delete(Category).where(Category.id.in_(category_ids)))
    migrator.commit()


def test_phase9_manufactured_device_attack_brute_force_and_compromised_key_drill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify manufactured-device attack=0 counted, invalid burst alarm, & COMPROMISED->REVOKED."""
    keys_kv1 = [
        {
            "kv": 1,
            "secret": "11111111111111111111111111111111",
            "status": "ACTIVE",
            "created_at": "2026-12-01T00:00:00Z",
        }
    ]
    keys_kv2_compromised = [
        {
            "kv": 1,
            "secret": "11111111111111111111111111111111",
            "status": "COMPROMISED",
            "created_at": "2026-12-01T00:00:00Z",
        },
        {
            "kv": 2,
            "secret": "22222222222222222222222222222222",
            "status": "ACTIVE",
            "created_at": "2026-12-08T00:00:00Z",
        },
    ]
    monkeypatch.setenv("QR_KEYS_JSON", json.dumps(keys_kv1))
    get_settings.cache_clear()
    reset_engine_cache()

    settings = get_settings()
    migrator_engine = create_engine(settings.sync_migrator_database_url, future=True)
    suffix = uuid.uuid4().hex[:6]
    pw = "EvalPass#2026Sec"
    now = datetime.now(UTC)

    cids: list[uuid.UUID] = []
    uids: list[uuid.UUID] = []
    cat_ids: list[uuid.UUID] = []
    prev_invalid_alarm_total = VERIFY_INVALID_ALARM_TOTAL._value.get()

    try:
        with Session(migrator_engine) as m:
            cat = Category(
                id=uuid.uuid4(),
                name=f"Eval Cat {suffix}",
                slug=f"eval-cat-{suffix}",
                is_active=True,
                created_at=now,
                updated_at=now,
            )
            mfr = Company(
                id=uuid.uuid4(),
                name=f"Eval Mfr {suffix}",
                type=CompanyType.MANUFACTURER,
                city="Mumbai",
                state="Maharashtra",
                status=CompanyStatus.ACTIVE,
            )
            rtl = Company(
                id=uuid.uuid4(),
                name=f"Eval Rtl {suffix}",
                type=CompanyType.RETAILER,
                city="Pune",
                state="Maharashtra",
                status=CompanyStatus.ACTIVE,
            )
            mfr_user = User(
                id=uuid.uuid4(),
                email=f"eval-mfr-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )
            m.add_all([cat, mfr, rtl, mfr_user])
            m.flush()
            rtl_name = rtl.name
            cids.extend([mfr.id, rtl.id])
            uids.append(mfr_user.id)
            cat_ids.append(cat.id)

            m.add(
                CompanyMember(
                    user_id=mfr_user.id, company_id=mfr.id, role=CompanyRole.COMPANY_ADMIN
                )
            )
            prod = Product(
                id=uuid.uuid4(),
                company_id=mfr.id,
                category_id=cat.id,
                sku=f"EVAL-SKU-{suffix}",
                name=f"Eval Product {suffix}",
                pack_size="500ml",
                mrp=Decimal("599.00"),
                consumer_helpline="1800-000-999",
            )
            m.add(prod)
            m.flush()

            batch = Batch(
                id=uuid.uuid4(),
                company_id=mfr.id,
                product_id=prod.id,
                batch_number=f"EVAL-BAT-{suffix}",
                mfg_date=date(2026, 11, 1),
                exp_date=date(2028, 11, 1),
                total_units=10,
                generated_units=2,
            )
            m.add(batch)
            m.flush()
            batch_id = batch.id

            _t1, th1, kv1, url1 = generate_qr_token_and_url(settings)
            u_sold_id = uuid.uuid4()
            u_comp_id = uuid.uuid4()
            _t2, th2, kv2, url2 = generate_qr_token_and_url(settings)

            m.add_all(
                [
                    QrUnit(
                        id=u_sold_id,
                        company_id=mfr.id,
                        batch_id=batch.id,
                        public_token_hash=th1,
                        key_version=kv1,
                        status=UnitStatus.SOLD,
                        current_holder_id=rtl.id,
                    ),
                    QrUnit(
                        id=u_comp_id,
                        company_id=mfr.id,
                        batch_id=batch.id,
                        public_token_hash=th2,
                        key_version=kv2,
                        status=UnitStatus.AT_RETAILER,
                        current_holder_id=rtl.id,
                    ),
                ]
            )
            m.flush()
            m.add_all(
                [
                    UnitStatusEvent(
                        qr_unit_id=u_sold_id,
                        previous_status=None,
                        new_status=UnitStatus.SOLD,
                        action=UnitAction.SELL,
                        actor_type=ActorType.SYSTEM,
                        company_id=mfr.id,
                    ),
                    UnitStatusEvent(
                        qr_unit_id=u_comp_id,
                        previous_status=None,
                        new_status=UnitStatus.AT_RETAILER,
                        action=UnitAction.GENERATE,
                        actor_type=ActorType.SYSTEM,
                        company_id=rtl.id,
                    ),
                ]
            )
            m.commit()

        code_sold = url1.split("/v/")[-1]
        code_comp = url2.split("/v/")[-1]

        app = create_app()
        client = TestClient(app)
        cache = get_cache_backend()
        if hasattr(cache, "clear"):
            cache.clear()

        # --- Drill 1: Manufactured-device attack (cross-site, missing origin, forged pe_device) ---
        r_page = client.get(f"/v/{code_sold}")
        assert r_page.status_code == 200
        assert "fake" not in r_page.text.lower()
        assert "counterfeit" not in r_page.text.lower()
        assert rtl_name not in r_page.text
        assert "Pune" not in r_page.text
        assert r_page.headers["content-security-policy"].startswith("default-src 'self'")
        assert r_page.headers["x-robots-tag"] == "noindex, nofollow"
        nonce = _extract_nonce(r_page.text)
        assert nonce is not None

        # 1a. Cross-site beacon must be rejected (403 ORIGIN_REJECTED)
        cross_site = client.post(
            "/api/v1/scan-events",
            headers={
                "Origin": "https://attacker.evil",
                "Sec-Fetch-Site": "cross-site",
                "User-Agent": "Mozilla/5.0 Chrome/130.0.0.0",
            },
            json={"nonce": nonce},
        )
        assert cross_site.status_code == 403
        assert cross_site.json()["code"] == "ORIGIN_REJECTED"

        # 1b. Missing Origin/Sec-Fetch-Site must be rejected
        no_origin = client.post("/api/v1/scan-events", json={"nonce": nonce})
        assert no_origin.status_code == 403

        # 1c. Client-invented / forged pe_device cookie -> 204, NO_DEVICE (0 counted)
        forged_client = TestClient(app)
        forged_client.cookies.set(
            PE_DEVICE_COOKIE,
            "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        )
        forged_resp = forged_client.post(
            "/api/v1/scan-events",
            headers={
                "Origin": settings.verify_origin,
                "Sec-Fetch-Site": "same-origin",
                "User-Agent": "Mozilla/5.0 Chrome/130.0.0.0",
            },
            json={"nonce": nonce},
        )
        assert forged_resp.status_code == 204

        with Session(migrator_engine) as m:
            counted = list(
                m.scalars(
                    select(ScanEvent).where(
                        ScanEvent.qr_unit_id == u_sold_id,
                        ScanEvent.counted.is_(True),
                    )
                ).all()
            )
            alerts = list(
                m.scalars(select(FraudAlert).where(FraudAlert.qr_unit_id == u_sold_id)).all()
            )
            assert len(counted) == 0, f"Expected 0 counted attack scans, got {len(counted)}"
            assert len(alerts) == 0

        # --- Drill 2: Brute-force invalid burst -> never 429 on /v/*, alarm fires ---
        before_metrics = client.get("/metrics").text
        with patch.object(settings, "verify_invalid_alarm_ip_per_min", 2):
            for idx in range(4):
                inv = client.get(f"/v/1.InvalidGuess0000000{idx}.BadSig0000000000000000")
                assert inv.status_code == 200
                assert "INVALID QR" in inv.text
        after_metrics = client.get("/metrics").text
        assert "productensure_verify_invalid_alarm_total" in after_metrics
        assert after_metrics != before_metrics

        # --- Drill 3: COMPROMISED QR key drill (REVOKED not INVALID, new units use kv=2) ---
        monkeypatch.setenv("QR_KEYS_JSON", json.dumps(keys_kv2_compromised))
        get_settings.cache_clear()

        login_r = client.post(
            "/api/v1/auth/login",
            json={"email": f"eval-mfr-{suffix}@example.com", "password": pw},
        )
        assert login_r.status_code == 200
        mfr_tok = login_r.json()["session"]["access_token"]
        mfr_hdr = {"Authorization": f"Bearer {mfr_tok}"}

        # Revoke unit signed by compromised kv=1
        rev_r = client.post(
            f"/api/v1/units/{u_comp_id}/revoke",
            headers={**mfr_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"reason": "Compromised signing key kv=1 rotation drill"},
        )
        assert rev_r.status_code == 200

        # Public verify shows REVOKED (not INVALID) even though kv=1 is marked COMPROMISED
        v_comp = client.get(f"/v/{code_comp}")
        assert v_comp.status_code == 200
        assert "REVOKED" in v_comp.text
        assert "INVALID QR" not in v_comp.text

        # New QR job mints under ACTIVE kv=2
        job_r = client.post(
            f"/api/v1/batches/{batch_id}/qr-jobs",
            headers={**mfr_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"requested_units": 2, "label_format": "A4_4x10"},
        )
        assert job_r.status_code == 202
        with Session(migrator_engine) as m:
            new_units = list(
                m.scalars(
                    select(QrUnit).where(
                        QrUnit.batch_id == batch_id,
                        QrUnit.id.notin_([u_sold_id, u_comp_id]),
                    )
                ).all()
            )
            assert len(new_units) == 2
            assert all(u.key_version == 2 for u in new_units)
    finally:
        VERIFY_INVALID_ALARM_TOTAL._value.set(prev_invalid_alarm_total)
        get_settings.cache_clear()
        with Session(migrator_engine) as m:
            _cleanup_eval(m, company_ids=cids, user_ids=uids, category_ids=cat_ids)
