"""Phase 9.2 load & concurrency benchmarks matching PRD §9.9 targets."""

from __future__ import annotations

import shutil
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select, update
from sqlalchemy.orm import Session

from productensure.core.cache import reset_cache_backend
from productensure.core.config import get_settings
from productensure.core.database import reset_engine_cache
from productensure.core.security import hash_password
from productensure.main import create_app
from productensure.models import (
    ActorType,
    AuditLog,
    Batch,
    Category,
    Company,
    CompanyMember,
    CompanyRole,
    CompanyStatus,
    CompanyType,
    IdempotencyRecord,
    Inventory,
    InventoryEvent,
    PartnerBrandLink,
    PartnerLinkStatus,
    PlatformRole,
    Product,
    QrGenerationJob,
    QrUnit,
    RefreshToken,
    Sale,
    ScanEvent,
    Shipment,
    ShipmentItem,
    UnitAction,
    UnitStatus,
    UnitStatusEvent,
    User,
    UserStatus,
)
from productensure.services.qr_crypto import generate_qr_token_and_url
from productensure.services.qr_jobs import run_qr_generation_job
from productensure.services.storage import _cached_local_provider


def _percentile(sorted_ms: list[float], pct: float) -> float:
    if not sorted_ms:
        return 0.0
    idx = min(len(sorted_ms) - 1, max(0, int(len(sorted_ms) * pct)))
    return sorted_ms[idx]


def _cleanup_load(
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
    ship_ids = list(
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
    if inv_ids:
        migrator.execute(delete(InventoryEvent).where(InventoryEvent.inventory_id.in_(inv_ids)))
        migrator.execute(delete(Inventory).where(Inventory.id.in_(inv_ids)))
    if unit_ids:
        migrator.execute(delete(ScanEvent).where(ScanEvent.qr_unit_id.in_(unit_ids)))
        migrator.execute(delete(Sale).where(Sale.qr_unit_id.in_(unit_ids)))
        migrator.execute(
            update(QrUnit).where(QrUnit.id.in_(unit_ids)).values(current_shipment_id=None)
        )
        migrator.execute(delete(UnitStatusEvent).where(UnitStatusEvent.qr_unit_id.in_(unit_ids)))
    if ship_ids:
        migrator.execute(delete(ShipmentItem).where(ShipmentItem.shipment_id.in_(ship_ids)))
        migrator.execute(delete(Shipment).where(Shipment.id.in_(ship_ids)))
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
        migrator.execute(delete(AuditLog).where(AuditLog.company_id.in_(company_ids)))
        migrator.execute(delete(CompanyMember).where(CompanyMember.company_id.in_(company_ids)))
        migrator.execute(delete(Company).where(Company.id.in_(company_ids)))
    if user_ids:
        migrator.execute(delete(User).where(User.id.in_(user_ids)))
    if category_ids:
        migrator.execute(delete(Category).where(Category.id.in_(category_ids)))
    migrator.commit()


def run_benchmarks() -> None:
    """Execute Phase 9.2 load benchmarks against PostgreSQL and FastAPI."""
    import os

    tmp_dir = Path(tempfile.mkdtemp(prefix="pe_load_"))
    os.environ["CACHE_BACKEND"] = "memory"
    os.environ["STORAGE_BACKEND"] = "local"
    os.environ["LOCAL_STORAGE_DIR"] = str(tmp_dir)
    os.environ["JOB_RUNNER"] = "background"
    get_settings.cache_clear()
    _cached_local_provider.cache_clear()
    reset_cache_backend()
    reset_engine_cache()

    settings = get_settings()
    migrator_engine = create_engine(settings.sync_migrator_database_url, future=True)
    suffix = uuid.uuid4().hex[:6]
    pw = "LoadBench#2026Pass"
    now = datetime.now(UTC)

    cids: list[uuid.UUID] = []
    uids: list[uuid.UUID] = []
    cat_ids: list[uuid.UUID] = []

    try:
        with Session(migrator_engine) as m:
            cat = Category(
                id=uuid.uuid4(),
                name=f"Load Cat {suffix}",
                slug=f"load-cat-{suffix}",
                is_active=True,
                created_at=now,
                updated_at=now,
            )
            mfr = Company(
                id=uuid.uuid4(),
                name=f"Load Mfr {suffix}",
                type=CompanyType.MANUFACTURER,
                city="Mumbai",
                state="Maharashtra",
                status=CompanyStatus.ACTIVE,
            )
            rtl = Company(
                id=uuid.uuid4(),
                name=f"Load Rtl {suffix}",
                type=CompanyType.RETAILER,
                city="Pune",
                state="Maharashtra",
                status=CompanyStatus.ACTIVE,
            )
            mfr_user = User(
                id=uuid.uuid4(),
                email=f"load-mfr-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )
            rtl_user = User(
                id=uuid.uuid4(),
                email=f"load-rtl-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )
            m.add_all([cat, mfr, rtl, mfr_user, rtl_user])
            m.flush()
            mfr_id, rtl_id = mfr.id, rtl.id
            cids.extend([mfr_id, rtl_id])
            uids.extend([mfr_user.id, rtl_user.id])
            cat_ids.append(cat.id)

            m.add_all(
                [
                    CompanyMember(
                        user_id=mfr_user.id, company_id=mfr_id, role=CompanyRole.COMPANY_ADMIN
                    ),
                    CompanyMember(
                        user_id=rtl_user.id, company_id=rtl_id, role=CompanyRole.COMPANY_ADMIN
                    ),
                    PartnerBrandLink(
                        brand_company_id=mfr_id,
                        partner_company_id=rtl_id,
                        status=PartnerLinkStatus.ACTIVE,
                        invited_by_company_id=mfr_id,
                        approved_at=now,
                    ),
                ]
            )
            m.commit()

        app = create_app()
        client = TestClient(app)

        m_tok = client.post(
            "/api/v1/auth/login",
            json={"email": f"load-mfr-{suffix}@example.com", "password": pw},
        ).json()["session"]["access_token"]
        r_tok = client.post(
            "/api/v1/auth/login",
            json={"email": f"load-rtl-{suffix}@example.com", "password": pw},
        ).json()["session"]["access_token"]
        m_hdr = {"Authorization": f"Bearer {m_tok}"}
        r_hdr = {"Authorization": f"Bearer {r_tok}"}

        prod_id = client.post(
            "/api/v1/products",
            headers={**m_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "category_id": str(cat_ids[0]),
                "sku": f"LOAD-SKU-{suffix}",
                "name": "Load Benchmark Oil",
                "mrp": "1200.00",
            },
        ).json()["id"]

        # 1. Parallel 5,000-unit QR PDF generation (2 x 2,500-unit jobs)
        b_qr_id = client.post(
            "/api/v1/batches",
            headers={**m_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "product_id": prod_id,
                "batch_number": f"LOAD-QR-{suffix}",
                "mfg_date": "2026-11-01",
                "exp_date": "2028-11-01",
                "total_units": 5000,
            },
        ).json()["id"]

        with Session(migrator_engine) as m:
            from productensure.core.tenancy import TenantContext
            from productensure.services.qr_jobs import reserve_qr_job

            ctx = TenantContext(
                user_id=uids[0],
                company_id=mfr_id,
                company_type=CompanyType.MANUFACTURER,
                company_role=CompanyRole.COMPANY_ADMIN,
            )
            j1 = reserve_qr_job(
                m,
                ctx,
                batch_id=uuid.UUID(b_qr_id),
                requested_units=2500,
                label_format="A4_4x10",
                label_config=None,
                show_product_name=False,
            )
            j2 = reserve_qr_job(
                m,
                ctx,
                batch_id=uuid.UUID(b_qr_id),
                requested_units=2500,
                label_format="A4_4x10",
                label_config=None,
                show_product_name=False,
            )
            m.commit()

        t0 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(run_qr_generation_job, j1.job_id)
            f2 = pool.submit(run_qr_generation_job, j2.job_id)
            f1.result()
            f2.result()
        qr_elapsed = time.perf_counter() - t0
        for jid in (j1.job_id, j2.job_id):
            st = client.get(f"/api/v1/qr-jobs/{jid}", headers=m_hdr).json()
            assert st["status"] == "COMPLETED" and st["progress"] == 2500
            assert st["pdf_available"] is True
        print(f"[BENCH 1] Parallel 5,000-unit QR PDF jobs (2x2,500): {qr_elapsed:.2f}s")

        # 2. Bulk 5,000-unit shipment dispatch & accept
        b_bulk_id = client.post(
            "/api/v1/batches",
            headers={**m_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "product_id": prod_id,
                "batch_number": f"LOAD-SHIP-{suffix}",
                "mfg_date": "2026-11-01",
                "exp_date": "2028-11-01",
                "total_units": 5000,
            },
        ).json()["id"]

        bulk_codes: list[str] = []
        with Session(migrator_engine) as m:
            b_row = m.get(Batch, uuid.UUID(b_bulk_id))
            assert b_row is not None
            b_row.generated_units = 5000
            unit_rows: list[QrUnit] = []
            evt_rows: list[UnitStatusEvent] = []
            for _ in range(5000):
                _t, th, kv, full_url = generate_qr_token_and_url(settings)
                uid = uuid.uuid4()
                unit_rows.append(
                    QrUnit(
                        id=uid,
                        company_id=mfr_id,
                        batch_id=b_row.id,
                        public_token_hash=th,
                        key_version=kv,
                        status=UnitStatus.MANUFACTURED,
                        current_holder_id=mfr_id,
                    )
                )
                evt_rows.append(
                    UnitStatusEvent(
                        qr_unit_id=uid,
                        previous_status=None,
                        new_status=UnitStatus.MANUFACTURED,
                        action=UnitAction.GENERATE,
                        actor_type=ActorType.SYSTEM,
                        company_id=mfr_id,
                    )
                )
                bulk_codes.append(full_url.split("/v/")[-1])
            m.add_all(unit_rows)
            m.flush()
            m.add_all(evt_rows)
            m.commit()

        t_disp = time.perf_counter()
        ship_r = client.post(
            "/api/v1/shipments",
            headers={**m_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"receiver_company_id": str(rtl_id), "batch_id": b_bulk_id, "count": 5000},
        )
        assert ship_r.status_code == 201, ship_r.text
        disp_elapsed = time.perf_counter() - t_disp
        ship_id = ship_r.json()["id"]

        t_acc = time.perf_counter()
        acc_r = client.post(
            f"/api/v1/shipments/{ship_id}/accept",
            headers={**r_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"qr_codes": bulk_codes, "confirm_missing": False},
        )
        assert acc_r.status_code == 200, acc_r.text
        assert acc_r.json()["summary"]["accepted"] == 5000
        acc_elapsed = time.perf_counter() - t_acc
        print(
            f"[BENCH 2] Bulk 5,000-unit dispatch={disp_elapsed:.2f}s, "
            f"accept={acc_elapsed:.2f}s"
        )

        # 3. GET /v/{path} under >600 req/min prefix CGNAT traffic (150 burst requests)
        sample_code = bulk_codes[0]

        def _hit_verify(_i: int) -> tuple[int, float]:
            s0 = time.perf_counter()
            resp = client.get(f"/v/{sample_code}")
            return resp.status_code, (time.perf_counter() - s0) * 1000.0

        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(_hit_verify, range(150)))
        statuses = {code for code, _ in results}
        assert statuses == {200}, f"Unexpected GET /v status codes: {statuses}"
        latencies = sorted(ms for _, ms in results)
        p50 = _percentile(latencies, 0.50)
        p95 = _percentile(latencies, 0.95)
        assert p95 < 1500.0, f"GET /v p95 exceeded 1500ms: {p95:.1f}ms"
        print(
            f"[BENCH 3] GET /v/{{path}} 150-req burst (CGNAT >600/min): "
            f"p50={p50:.1f}ms, p95={p95:.1f}ms"
        )

        # 4. Concurrent POS /sales contention (10 threads racing on 1 unit)
        def _race_sale(_i: int) -> int:
            return client.post(
                "/api/v1/sales",
                headers={**r_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"qr_code": sample_code},
            ).status_code

        with ThreadPoolExecutor(max_workers=10) as pool:
            pos_codes = list(pool.map(_race_sale, range(10)))
        assert pos_codes.count(201) == 1 and pos_codes.count(409) == 9, pos_codes
        print("[BENCH 4] Concurrent 10-thread POS /sales race: 1 x 201, 9 x 409 ALREADY_SOLD")
    finally:
        with Session(migrator_engine) as m:
            _cleanup_load(m, company_ids=cids, user_ids=uids, category_ids=cat_ids)
        shutil.rmtree(tmp_dir, ignore_errors=True)
        get_settings.cache_clear()


if __name__ == "__main__":
    run_benchmarks()
