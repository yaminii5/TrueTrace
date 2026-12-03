"""Integration tests for Migration 001 schema, UTC columns, and pe_app privileges."""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import psycopg
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

from productensure.core.config import get_settings
from productensure.models.enums import (
    ENUM_SPECS,
    ActorType,
    AlertStatus,
    AlertType,
    CompanyStatus,
    CompanyType,
    Confidence,
    IdempotencyStatus,
    InventoryStatus,
    Severity,
    UnitStatus,
    UserStatus,
)

APPEND_ONLY_TABLES = (
    "unit_status_events",
    "scan_events",
    "audit_logs",
    "inventory_events",
    "shipment_scan_rejections",
)

ALL_27_TABLES = {
    "users",
    "refresh_tokens",
    "idempotency_records",
    "password_tokens",
    "categories",
    "companies",
    "company_members",
    "partner_brand_links",
    "partner_invites",
    "products",
    "batches",
    "qr_units",
    "qr_generation_jobs",
    "shipments",
    "shipment_items",
    "shipment_scan_rejections",
    "inventory",
    "inventory_events",
    "sales",
    "scan_events",
    "fraud_alerts",
    "fraud_reports",
    "otp_challenges",
    "unit_status_events",
    "audit_logs",
    "device_blocklist",
    "region_centroids",
}


def test_schema_has_all_29_enums_and_27_tables_with_utc_timestamps() -> None:
    settings = get_settings()
    engine = create_engine(settings.sync_app_database_url, future=True)
    try:
        with engine.connect() as conn:
            tables = {
                row[0]
                for row in conn.execute(
                    text(
                        "SELECT tablename FROM pg_tables "
                        "WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
                    )
                )
            }
            assert tables == ALL_27_TABLES

            enums = {
                row[0]
                for row in conn.execute(
                    text(
                        "SELECT t.typname FROM pg_type t "
                        "JOIN pg_namespace n ON n.oid = t.typnamespace "
                        "WHERE n.nspname = 'public' AND t.typtype = 'e'"
                    )
                )
            }
            assert enums == {name for name, _ in ENUM_SPECS}

            has_citext = conn.execute(
                text("SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname = 'citext')")
            ).scalar_one()
            assert has_citext is True

            naive_timestamps = list(
                conn.execute(
                    text(
                        "SELECT table_name, column_name FROM information_schema.columns "
                        "WHERE table_schema = 'public' "
                        "AND data_type = 'timestamp without time zone'"
                    )
                )
            )
            assert naive_timestamps == []
    finally:
        engine.dispose()


def test_pe_app_cannot_update_or_delete_append_only_or_modify_region_centroids() -> None:
    settings = get_settings()
    app_engine = create_engine(settings.sync_app_database_url, future=True)
    migrator_engine = create_engine(settings.sync_migrator_database_url, future=True)
    inserted_audit_id = uuid.uuid4()

    try:
        with Session(app_engine) as session:
            session.execute(
                text(
                    "INSERT INTO audit_logs (id, actor_type, action, entity_type) "
                    "VALUES (:id, CAST(:actor_type AS actor_type), 'PRIV_TEST', 'test')"
                ),
                {"id": inserted_audit_id, "actor_type": ActorType.SYSTEM.value},
            )
            session.commit()

        # pe_app must get InsufficientPrivilege on UPDATE/DELETE for all 5 append-only tables
        for tbl in APPEND_ONLY_TABLES:
            for verb, sql in (
                ("UPDATE", f"UPDATE {tbl} SET created_at = now()"),
                ("DELETE", f"DELETE FROM {tbl}"),
            ):
                with Session(app_engine) as session:
                    with pytest.raises(ProgrammingError) as exc_info:
                        session.execute(text(sql))
                    assert isinstance(
                        exc_info.value.orig, psycopg.errors.InsufficientPrivilege
                    ), f"{verb} on {tbl} did not raise InsufficientPrivilege"
                    session.rollback()

        # pe_app must fail with InsufficientPrivilege on mutations to region_centroids
        for verb, sql in (
            (
                "INSERT",
                "INSERT INTO region_centroids (region_code, name, lat, long) "
                "VALUES ('TEST', 'Test', 10.0, 20.0)",
            ),
            ("UPDATE", "UPDATE region_centroids SET name = 'X'"),
            ("DELETE", "DELETE FROM region_centroids"),
        ):
            with Session(app_engine) as session:
                with pytest.raises(ProgrammingError) as exc_info:
                    session.execute(text(sql))
                assert isinstance(
                    exc_info.value.orig, psycopg.errors.InsufficientPrivilege
                ), f"{verb} on region_centroids did not raise InsufficientPrivilege"
                session.rollback()
    finally:
        with Session(migrator_engine) as session:
            session.execute(
                text("DELETE FROM audit_logs WHERE id = :id"),
                {"id": inserted_audit_id},
            )
            session.commit()
        app_engine.dispose()
        migrator_engine.dispose()


def test_core_integrity_constraints_rolled_back() -> None:
    """Verify partial UQs, composite FKs, and NULLS NOT DISTINCT in a rolled-back tx."""
    settings = get_settings()
    engine = create_engine(settings.sync_app_database_url, future=True)
    try:
        with engine.connect() as conn:
            outer_tx = conn.begin()
            try:
                cat_id = uuid.uuid4()
                user_id = uuid.uuid4()
                mfr_a = uuid.uuid4()
                mfr_b = uuid.uuid4()
                dist_1 = uuid.uuid4()
                dist_2 = uuid.uuid4()
                prod_a = uuid.uuid4()
                batch_a = uuid.uuid4()
                unit_id = uuid.uuid4()

                conn.execute(
                    text(
                        "INSERT INTO categories (id, name, slug) "
                        "VALUES (:id, 'TestCat', 'test-cat')"
                    ),
                    {"id": cat_id},
                )
                conn.execute(
                    text(
                        "INSERT INTO users (id, email, status) "
                        "VALUES (:id, 'owner@example.com', CAST(:st AS user_status))"
                    ),
                    {"id": user_id, "st": UserStatus.ACTIVE.value},
                )

                for cid, cname in ((mfr_a, "Brand A"), (mfr_b, "Brand B")):
                    conn.execute(
                        text(
                            "INSERT INTO companies (id, name, type, status) "
                            "VALUES (:id, :name, CAST(:tp AS company_type), "
                            "CAST(:st AS company_status))"
                        ),
                        {
                            "id": cid,
                            "name": cname,
                            "tp": CompanyType.MANUFACTURER.value,
                            "st": CompanyStatus.ACTIVE.value,
                        },
                    )

                gstin = "27AAACP1234A1Z5"
                ins_dist_sql = text(
                    "INSERT INTO companies (id, name, type, gstin, status) "
                    "VALUES (:id, :name, CAST(:tp AS company_type), :gstin, "
                    "CAST(:st AS company_status))"
                )
                conn.execute(
                    ins_dist_sql,
                    {
                        "id": dist_1,
                        "name": "Dist 1",
                        "tp": CompanyType.DISTRIBUTOR.value,
                        "gstin": gstin,
                        "st": CompanyStatus.ACTIVE.value,
                    },
                )

                sp = conn.begin_nested()
                with pytest.raises(IntegrityError):
                    conn.execute(
                        ins_dist_sql,
                        {
                            "id": dist_2,
                            "name": "Dist Dup",
                            "tp": CompanyType.DISTRIBUTOR.value,
                            "gstin": gstin,
                            "st": CompanyStatus.ACTIVE.value,
                        },
                    )
                sp.rollback()

                conn.execute(
                    text(
                        "INSERT INTO products (id, company_id, category_id, sku, name, mrp) "
                        "VALUES (:id, :cid, :cat, 'SKU-1', 'Oil', :mrp)"
                    ),
                    {"id": prod_a, "cid": mfr_a, "cat": cat_id, "mrp": Decimal("100.00")},
                )
                batch_sql = text(
                    "INSERT INTO batches "
                    "(id, company_id, product_id, batch_number, mfg_date, exp_date, total_units) "
                    "VALUES (:id, :cid, :pid, :bn, :mfg, :exp, 10)"
                )
                sp = conn.begin_nested()
                with pytest.raises(IntegrityError):
                    conn.execute(
                        batch_sql,
                        {
                            "id": uuid.uuid4(),
                            "cid": mfr_b,
                            "pid": prod_a,
                            "bn": "B-CROSS",
                            "mfg": date(2026, 1, 1),
                            "exp": date(2027, 1, 1),
                        },
                    )
                sp.rollback()

                conn.execute(
                    batch_sql,
                    {
                        "id": batch_a,
                        "cid": mfr_a,
                        "pid": prod_a,
                        "bn": "B-OK",
                        "mfg": date(2026, 1, 1),
                        "exp": date(2027, 1, 1),
                    },
                )
                conn.execute(
                    text(
                        "INSERT INTO qr_units "
                        "(id, company_id, batch_id, public_token_hash, "
                        "key_version, status, current_holder_id) "
                        "VALUES (:id, :cid, :bid, 'hash-1', 1, "
                        "CAST(:st AS unit_status), :holder)"
                    ),
                    {
                        "id": unit_id,
                        "cid": mfr_a,
                        "bid": batch_a,
                        "st": UnitStatus.IN_CUSTODY.value,
                        "holder": dist_1,
                    },
                )

                conn.execute(
                    text(
                        "INSERT INTO companies (id, name, type, status) "
                        "VALUES (:id, 'Dist 2', CAST(:tp AS company_type), "
                        "CAST(:st AS company_status))"
                    ),
                    {
                        "id": dist_2,
                        "tp": CompanyType.DISTRIBUTOR.value,
                        "st": CompanyStatus.ACTIVE.value,
                    },
                )
                inv_sql = text(
                    "INSERT INTO inventory (id, company_id, qr_unit_id, status) "
                    "VALUES (:id, :cid, :uid, CAST(:st AS inventory_status))"
                )
                conn.execute(
                    inv_sql,
                    {
                        "id": uuid.uuid4(),
                        "cid": dist_1,
                        "uid": unit_id,
                        "st": InventoryStatus.ACTIVE.value,
                    },
                )
                sp = conn.begin_nested()
                with pytest.raises(IntegrityError):
                    conn.execute(
                        inv_sql,
                        {
                            "id": uuid.uuid4(),
                            "cid": dist_2,
                            "uid": unit_id,
                            "st": InventoryStatus.ACTIVE.value,
                        },
                    )
                sp.rollback()

                idem_key = uuid.uuid4()
                idem_sql = text(
                    "INSERT INTO idempotency_records "
                    "(id, user_id, company_id, endpoint, idempotency_key, "
                    "request_hash, status, expires_at) "
                    "VALUES (:id, :uid, NULL, 'POST /api/v1/admin/categories', "
                    ":key, 'h1', CAST(:st AS idempotency_status), :exp)"
                )
                idem_params = {
                    "id": uuid.uuid4(),
                    "uid": user_id,
                    "key": idem_key,
                    "st": IdempotencyStatus.PROCESSING.value,
                    "exp": datetime.now(UTC) + timedelta(hours=24),
                }
                conn.execute(idem_sql, idem_params)
                sp = conn.begin_nested()
                with pytest.raises(IntegrityError):
                    conn.execute(idem_sql, {**idem_params, "id": uuid.uuid4()})
                sp.rollback()

                alert_sql = text(
                    "INSERT INTO fraud_alerts "
                    "(id, company_id, qr_unit_id, alert_type, severity, "
                    "confidence, reason, status, detected_at) "
                    "VALUES (:id, :cid, :uid, CAST(:at AS alert_type), "
                    "CAST(:sev AS severity), CAST(:conf AS confidence), "
                    "'3 devices', CAST(:st AS alert_status), :det)"
                )
                conn.execute(
                    alert_sql,
                    {
                        "id": uuid.uuid4(),
                        "cid": mfr_a,
                        "uid": unit_id,
                        "at": AlertType.MULTI_DEVICE.value,
                        "sev": Severity.HIGH.value,
                        "conf": Confidence.HIGH.value,
                        "st": AlertStatus.DETECTED.value,
                        "det": datetime.now(UTC),
                    },
                )
                sp = conn.begin_nested()
                with pytest.raises(IntegrityError):
                    conn.execute(
                        alert_sql,
                        {
                            "id": uuid.uuid4(),
                            "cid": mfr_a,
                            "uid": unit_id,
                            "at": AlertType.MULTI_DEVICE.value,
                            "sev": Severity.HIGH.value,
                            "conf": Confidence.HIGH.value,
                            "st": AlertStatus.INVESTIGATING.value,
                            "det": datetime.now(UTC),
                        },
                    )
                sp.rollback()
            finally:
                outer_tx.rollback()
    finally:
        engine.dispose()
