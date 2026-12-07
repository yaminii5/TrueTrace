"""Database-backed integration tests for ops endpoints, seeding, and idempotency."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from scripts.seed import bootstrap_prod_super_admin, run_seed
from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.orm import Session

from productensure.core.config import get_settings
from productensure.core.errors import AppError
from productensure.core.security import verify_password
from productensure.main import create_app
from productensure.models.auth import IdempotencyRecord, User
from productensure.models.enums import IdempotencyStatus, PlatformRole, UserStatus
from productensure.services.idempotency import (
    abandon_idempotency_key,
    build_replay_response,
    claim_idempotency_key,
    complete_idempotency_key,
    purge_expired_idempotency_records,
)


def test_ops_endpoints_and_problem_details() -> None:
    client = TestClient(create_app())

    health = client.get("/healthz")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    not_found = client.get("/api/v1/nonexistent")
    assert not_found.status_code == 404
    assert not_found.headers["content-type"] == "application/problem+json"
    assert not_found.json()["code"] == "NOT_FOUND"

    ready = client.get("/readyz")
    assert ready.status_code == 200
    assert ready.json() == {"db": "ok", "redis": "ok"}

    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert "python_info" in metrics.text


def test_seed_idempotency_regions_and_categories() -> None:
    regions, cats, demo = run_seed(include_demo=False)
    assert regions >= 10
    assert cats >= 7
    assert demo is False

    # Running twice stays idempotent
    regions2, cats2, _ = run_seed(include_demo=False)
    assert regions2 == regions
    assert cats2 == cats


def test_prod_super_admin_bootstrap_idempotency_and_guards() -> None:
    settings = get_settings()
    migrator_engine = create_engine(settings.sync_migrator_database_url, future=True)
    suffix = uuid.uuid4().hex[:8]
    admin_email = f"Prod.Admin+{suffix}@example.com"
    non_admin_email = f"regular-{suffix}@example.com"
    admin_pw = "Phase9ProdAdmin#2026Safe"

    try:
        with Session(migrator_engine) as s:
            created = bootstrap_prod_super_admin(
                s,
                email=admin_email,
                password=admin_pw,
                settings=settings,
            )
            assert created is True
            s.commit()

            # Second call is idempotent
            created_again = bootstrap_prod_super_admin(
                s,
                email=admin_email.lower(),
                password=admin_pw,
                settings=settings,
            )
            assert created_again is False

            usr = s.scalar(select(User).where(User.email == admin_email.lower()))
            assert usr is not None
            assert usr.platform_role == PlatformRole.SUPER_ADMIN
            assert usr.status == UserStatus.ACTIVE
            assert usr.password_hash is not None and verify_password(usr.password_hash, admin_pw)

            # Non-SUPER_ADMIN collision refuses elevation
            s.add(
                User(
                    id=uuid.uuid4(),
                    email=non_admin_email,
                    platform_role=PlatformRole.NONE,
                    status=UserStatus.ACTIVE,
                )
            )
            s.commit()
            with pytest.raises(RuntimeError, match="refusing automatic privilege escalation"):
                bootstrap_prod_super_admin(
                    s,
                    email=non_admin_email,
                    password=admin_pw,
                    settings=settings,
                )
    finally:
        with Session(migrator_engine) as s:
            s.execute(
                delete(User).where(User.email.in_([admin_email.lower(), non_admin_email]))
            )
            s.commit()
        migrator_engine.dispose()


def test_idempotency_claim_replay_conflict_reclaim_and_cleanup() -> None:
    settings = get_settings()
    app_engine = create_engine(settings.sync_app_database_url, future=True)
    migrator_engine = create_engine(settings.sync_migrator_database_url, future=True)

    user_id = uuid.uuid4()
    key1 = uuid.uuid4()
    key2 = uuid.uuid4()
    key_expired = uuid.uuid4()
    endpoint = "POST /api/v1/admin/categories"

    try:
        with Session(migrator_engine) as m_session:
            m_session.add(
                User(
                    id=user_id,
                    email=f"idem-{user_id}@example.com",
                    status=UserStatus.ACTIVE,
                )
            )
            m_session.commit()

        with Session(app_engine) as session:
            # 1. Initial claim succeeds
            claim1 = claim_idempotency_key(
                session,
                user_id=user_id,
                company_id=None,
                endpoint=endpoint,
                idempotency_key=key1,
                request_hash="hash-alpha",
            )
            assert claim1.record_id is not None
            assert claim1.replay is None
            session.commit()

            # 2. Concurrent in-flight request raises 409 REQUEST_IN_PROGRESS
            with pytest.raises(AppError) as in_prog:
                claim_idempotency_key(
                    session,
                    user_id=user_id,
                    company_id=None,
                    endpoint=endpoint,
                    idempotency_key=key1,
                    request_hash="hash-alpha",
                )
            assert in_prog.value.code == "REQUEST_IN_PROGRESS"

            # 3. Different payload raises 422 IDEMPOTENCY_KEY_REUSED
            with pytest.raises(AppError) as reused:
                claim_idempotency_key(
                    session,
                    user_id=user_id,
                    company_id=None,
                    endpoint=endpoint,
                    idempotency_key=key1,
                    request_hash="hash-beta",
                )
            assert reused.value.code == "IDEMPOTENCY_KEY_REUSED"

            # 4. Completing stores response & replays deterministically with Location header
            created_id = str(uuid.uuid4())
            complete_idempotency_key(
                session,
                record_id=claim1.record_id,
                status_code=201,
                response_body={"id": created_id, "name": "Auto"},
            )
            session.commit()

            replay_claim = claim_idempotency_key(
                session,
                user_id=user_id,
                company_id=None,
                endpoint=endpoint,
                idempotency_key=key1,
                request_hash="hash-alpha",
            )
            assert replay_claim.replay is not None
            resp = build_replay_response(
                replay_claim.replay,
                location_builder=lambda b: f"/api/v1/admin/categories/{b['id']}",
            )
            assert resp.status_code == 201
            assert resp.headers["Location"] == f"/api/v1/admin/categories/{created_id}"

            # 5. Stale >60s PROCESSING row can be reclaimed
            claim2 = claim_idempotency_key(
                session,
                user_id=user_id,
                company_id=None,
                endpoint=endpoint,
                idempotency_key=key2,
                request_hash="hash-stale",
            )
            assert claim2.record_id is not None
            rec2 = session.get(IdempotencyRecord, claim2.record_id)
            assert rec2 is not None
            rec2.created_at = datetime.now(UTC) - timedelta(seconds=65)
            session.commit()

            reclaimed = claim_idempotency_key(
                session,
                user_id=user_id,
                company_id=None,
                endpoint=endpoint,
                idempotency_key=key2,
                request_hash="hash-stale",
            )
            assert reclaimed.record_id == claim2.record_id

            # 6. 5xx abandon deletes the PROCESSING record so client can retry
            abandon_idempotency_key(session, record_id=claim2.record_id)
            session.commit()
            assert (
                session.execute(
                    select(IdempotencyRecord).where(IdempotencyRecord.id == claim2.record_id)
                ).scalar_one_or_none()
                is None
            )

            # 7. Purge deletes expired records past 24h
            session.add(
                IdempotencyRecord(
                    id=uuid.uuid4(),
                    user_id=user_id,
                    company_id=None,
                    endpoint=endpoint,
                    idempotency_key=key_expired,
                    request_hash="hash-old",
                    status=IdempotencyStatus.COMPLETED,
                    response_status=200,
                    response_body={"ok": True},
                    expires_at=datetime.now(UTC) - timedelta(minutes=5),
                )
            )
            session.commit()
            deleted_count = purge_expired_idempotency_records(session)
            session.commit()
            assert deleted_count >= 1
    finally:
        with Session(migrator_engine) as m_session:
            m_session.execute(
                delete(IdempotencyRecord).where(IdempotencyRecord.user_id == user_id)
            )
            m_session.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": user_id})
            m_session.commit()
        app_engine.dispose()
        migrator_engine.dispose()
