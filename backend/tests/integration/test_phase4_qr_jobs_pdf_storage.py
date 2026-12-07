"""Integration tests for Phase 4 QR generation jobs, ReportLab/segno PDFs & local storage."""

import base64
import contextlib
import json
import re
import time
import uuid
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from productensure.core.config import get_settings
from productensure.core.database import get_session_factory, reset_engine_cache
from productensure.core.errors import AppError
from productensure.core.jobs import get_job_runner
from productensure.core.security import hash_password
from productensure.main import create_app
from productensure.models.audit import AuditLog, UnitStatusEvent
from productensure.models.auth import IdempotencyRecord, PasswordToken, RefreshToken, User
from productensure.models.catalog import Batch, Product, QrGenerationJob, QrUnit
from productensure.models.enums import (
    CompanyRole,
    CompanyStatus,
    CompanyType,
    JobStatus,
    PlatformRole,
    UnitAction,
    UnitStatus,
    UserStatus,
)
from productensure.models.tenancy import Category, Company, CompanyMember
from productensure.services import qr_jobs as qr_jobs_service
from productensure.services.pdf_labels import (
    QrLabelItem,
    render_qr_labels_pdf,
    resolve_label_layout,
)
from productensure.services.qr_crypto import (
    compute_qr_signature,
    generate_qr_token_and_url,
    parse_and_verify_qr_code,
)
from productensure.services.storage import (
    _cached_local_provider,
    get_storage_provider,
    sign_local_storage_path,
)


def _extract_pdf_text_streams(pdf_bytes: bytes) -> str:
    """Decode ASCII85 + FlateDecode streams inside a ReportLab PDF for text assertions."""
    chunks: list[str] = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", pdf_bytes, flags=re.S):
        raw = match.group(1).strip()
        if raw.endswith(b"~>"):
            with contextlib.suppress(ValueError):
                raw = base64.a85decode(raw.removesuffix(b"~>"), ignorechars=b" \t\r\n")
        try:
            chunks.append(zlib.decompress(raw).decode("latin-1", errors="ignore"))
        except zlib.error:
            chunks.append(raw.decode("latin-1", errors="ignore"))
    return "\n".join(chunks)


def _cleanup_phase4(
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
        migrator.execute(
            delete(UnitStatusEvent).where(UnitStatusEvent.qr_unit_id.in_(unit_ids))
        )
        migrator.execute(delete(QrUnit).where(QrUnit.id.in_(unit_ids)))
    if batch_ids:
        migrator.execute(
            delete(QrGenerationJob).where(QrGenerationJob.batch_id.in_(batch_ids))
        )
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


def test_pdf_layout_and_renderer_no_raw_token_printed() -> None:
    """Verify presets, custom validation bounds, mandatory text, and zero raw token leaks."""
    get_settings.cache_clear()
    settings = get_settings()

    # Preset rejection when non-product label_config keys are supplied
    with pytest.raises(AppError) as preset_exc:
        resolve_label_layout(
            label_format="A4_4x10",
            label_config={"page_width_mm": 210},
            show_product_name=False,
        )
    assert preset_exc.value.code == "VALIDATION_FAILED"

    # Custom overflow rejection
    with pytest.raises(AppError) as custom_exc:
        resolve_label_layout(
            label_format="CUSTOM",
            label_config={
                "page_width_mm": 100.0,
                "page_height_mm": 100.0,
                "label_width_mm": 40.0,
                "label_height_mm": 40.0,
                "columns": 3,
                "rows": 2,
                "margin_mm": 5.0,
            },
            show_product_name=False,
        )
    assert custom_exc.value.code == "VALIDATION_FAILED"

    layout = resolve_label_layout(
        label_format="THERMAL_50x25",
        label_config={"show_product_name": True},
        show_product_name=True,
    )
    tok1, _h1, _kv1, url1 = generate_qr_token_and_url(settings)
    tok2, _h2, _kv2, url2 = generate_qr_token_and_url(settings)

    pdf_bytes = render_qr_labels_pdf(
        items=[QrLabelItem(verify_url=url1), QrLabelItem(verify_url=url2)],
        sku="OIL-SYN-5W30",
        batch_number="BAT-2026-99",
        product_name="Synthetic Motor Oil",
        layout=layout,
    )
    assert pdf_bytes.startswith(b"%PDF-1.")
    stream_text = _extract_pdf_text_streams(pdf_bytes)
    assert "SKU: OIL-SYN-5W30" in stream_text
    assert "BATCH: BAT-2026-99" in stream_text
    assert "Synthetic Motor Oil" in stream_text
    # Raw token / verification URL must NEVER appear as human-readable text (PRD §4.6)
    assert tok1 not in stream_text
    assert tok2 not in stream_text
    assert "/v/" not in stream_text


def test_qr_key_ring_retired_and_compromised_states(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify PRD §2.1 key ring: only ACTIVE signs, RETIRED/COMPROMISED remain verifiable."""
    keys_payload = [
        {
            "kv": 1,
            "secret": "11" * 32,
            "status": "RETIRED",
            "created_at": "2026-11-01T00:00:00Z",
        },
        {
            "kv": 2,
            "secret": "22" * 32,
            "status": "ACTIVE",
            "created_at": "2026-12-01T00:00:00Z",
        },
        {
            "kv": 3,
            "secret": "33" * 32,
            "status": "COMPROMISED",
            "created_at": "2026-12-02T00:00:00Z",
        },
    ]
    monkeypatch.setenv("QR_KEYS_JSON", json.dumps(keys_payload))
    get_settings.cache_clear()
    try:
        settings = get_settings()
        _tok, _th, kv, _url = generate_qr_token_and_url(settings)
        assert kv == 2

        retired_sig = compute_qr_signature("11" * 32, kv=1, token="0000000000000000000001")
        verified_retired = parse_and_verify_qr_code(
            settings, f"1.0000000000000000000001.{retired_sig}"
        )
        assert verified_retired is not None and verified_retired.key_version == 1

        comp_sig = compute_qr_signature("33" * 32, kv=3, token="0000000000000000000003")
        verified_comp = parse_and_verify_qr_code(
            settings, f"3.0000000000000000000003.{comp_sig}"
        )
        assert verified_comp is not None and verified_comp.key_version == 3

        monkeypatch.setenv("QR_KEYS_JSON", json.dumps([keys_payload[2]]))
        get_settings.cache_clear()
        with pytest.raises(RuntimeError, match="ACTIVE QR signing key"):
            generate_qr_token_and_url(get_settings())
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_phase4_qr_jobs_end_to_end_concurrent_capacity_and_purge(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise Phase 4 QR reservation concurrency, async PDF generation, signed DL & purge."""
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(tmp_path))
    monkeypatch.setenv("JOB_RUNNER", "background")
    get_settings.cache_clear()
    _cached_local_provider.cache_clear()
    reset_engine_cache()

    settings = get_settings()
    migrator_engine = create_engine(settings.sync_migrator_database_url, future=True)
    app = create_app()
    client = TestClient(app)

    uid_list: list[uuid.UUID] = []
    cid_list: list[uuid.UUID] = []
    cat_list: list[uuid.UUID] = []
    suffix = uuid.uuid4().hex[:6]
    pw = "StrongPass#2026Phase4"
    now = datetime.now(UTC)

    try:
        with Session(migrator_engine) as m:
            mfr_ca = User(
                id=uuid.uuid4(),
                email=f"ca4-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )
            mfr_mgr = User(
                id=uuid.uuid4(),
                email=f"mgr4-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )
            mfr_staff = User(
                id=uuid.uuid4(),
                email=f"staff4-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )
            other_ca = User(
                id=uuid.uuid4(),
                email=f"other4-{suffix}@example.com",
                password_hash=hash_password(pw),
                platform_role=PlatformRole.NONE,
                status=UserStatus.ACTIVE,
            )
            mfr_a = Company(
                id=uuid.uuid4(),
                name=f"Mfr Phase4 {suffix}",
                type=CompanyType.MANUFACTURER,
                status=CompanyStatus.ACTIVE,
            )
            mfr_b = Company(
                id=uuid.uuid4(),
                name=f"Other Mfr {suffix}",
                type=CompanyType.MANUFACTURER,
                status=CompanyStatus.ACTIVE,
            )
            cat = Category(
                id=uuid.uuid4(),
                name=f"Auto Parts {suffix}",
                slug=f"auto-parts-{suffix}",
                is_active=True,
                created_at=now,
                updated_at=now,
            )
            m.add_all([mfr_ca, mfr_mgr, mfr_staff, other_ca, mfr_a, mfr_b, cat])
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
                        user_id=other_ca.id, company_id=mfr_b.id, role=CompanyRole.COMPANY_ADMIN
                    ),
                ]
            )
            product = Product(
                id=uuid.uuid4(),
                company_id=mfr_a.id,
                category_id=cat.id,
                sku=f"PH4-{suffix}",
                name="Phase 4 Synthetic Oil",
                pack_size="1L",
                mrp=Decimal("999.00"),
                created_at=now,
                updated_at=now,
            )
            m.add(product)
            m.flush()
            active_batch = Batch(
                id=uuid.uuid4(),
                company_id=mfr_a.id,
                product_id=product.id,
                batch_number=f"BAT4-{suffix}",
                mfg_date=date(2026, 11, 1),
                exp_date=date(2028, 11, 1),
                total_units=10,
                generated_units=0,
                created_at=now,
            )
            revoked_batch = Batch(
                id=uuid.uuid4(),
                company_id=mfr_a.id,
                product_id=product.id,
                batch_number=f"REV4-{suffix}",
                mfg_date=date(2026, 11, 1),
                exp_date=date(2028, 11, 1),
                total_units=10,
                generated_units=0,
                revoked_at=now,
                revoked_reason="QC fail",
                created_at=now,
            )
            m.add_all([active_batch, revoked_batch])
            m.commit()

            uid_list.extend([mfr_ca.id, mfr_mgr.id, mfr_staff.id, other_ca.id])
            cid_list.extend([mfr_a.id, mfr_b.id])
            cat_list.append(cat.id)
            mfr_a_id = mfr_a.id
            product_id = product.id
            active_batch_id = active_batch.id
            revoked_batch_id = revoked_batch.id

        def _login_hdr(email: str) -> dict[str, str]:
            resp = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
            assert resp.status_code == 200
            tok = resp.json()["session"]["access_token"]
            return {"Authorization": f"Bearer {tok}"}

        ca_hdr = _login_hdr(mfr_ca.email)
        mgr_hdr = _login_hdr(mfr_mgr.email)
        staff_hdr = _login_hdr(mfr_staff.email)
        other_hdr = _login_hdr(other_ca.email)

        # 1. RBAC + batch capacity + revoked + layout validation checks
        r_staff_post = client.post(
            f"/api/v1/batches/{active_batch_id}/qr-jobs",
            headers={**staff_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"requested_units": 2},
        )
        assert r_staff_post.status_code == 403

        r_revoked = client.post(
            f"/api/v1/batches/{revoked_batch_id}/qr-jobs",
            headers={**mgr_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"requested_units": 2},
        )
        assert r_revoked.status_code == 409
        assert r_revoked.json()["code"] == "ALREADY_REVOKED"

        r_exceed = client.post(
            f"/api/v1/batches/{active_batch_id}/qr-jobs",
            headers={**mgr_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"requested_units": 11},
        )
        assert r_exceed.status_code == 422
        assert r_exceed.json()["code"] == "UNITS_EXCEED_BATCH"
        assert r_exceed.json()["available"] == 10

        r_bad_custom = client.post(
            f"/api/v1/batches/{active_batch_id}/qr-jobs",
            headers={**mgr_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "requested_units": 2,
                "label_format": "CUSTOM",
                "label_config": {
                    "page_width_mm": 60,
                    "page_height_mm": 60,
                    "label_width_mm": 40,
                    "label_height_mm": 40,
                    "columns": 2,
                    "rows": 2,
                    "margin_mm": 5,
                },
            },
        )
        assert r_bad_custom.status_code == 422
        assert r_bad_custom.json()["code"] == "VALIDATION_FAILED"

        # 2. Create QR job + test idempotent replay does not reserve twice
        idem_key = str(uuid.uuid4())
        r_create = client.post(
            f"/api/v1/batches/{active_batch_id}/qr-jobs",
            headers={**mgr_hdr, "Idempotency-Key": idem_key},
            json={
                "requested_units": 4,
                "label_format": "A4_4x10",
                "show_product_name": True,
            },
        )
        assert r_create.status_code == 202
        created_body = r_create.json()
        job_id = uuid.UUID(created_body["job_id"])
        assert created_body["status"] == "PENDING"
        assert created_body["requested_units"] == 4
        assert r_create.headers["Location"] == f"/api/v1/qr-jobs/{job_id}"

        r_replay = client.post(
            f"/api/v1/batches/{active_batch_id}/qr-jobs",
            headers={**mgr_hdr, "Idempotency-Key": idem_key},
            json={
                "requested_units": 4,
                "label_format": "A4_4x10",
                "show_product_name": True,
            },
        )
        assert r_replay.status_code == 202
        assert r_replay.json()["job_id"] == str(job_id)

        # 3. Poll job & batch job list (STAFF can read)
        r_poll = client.get(f"/api/v1/qr-jobs/{job_id}", headers=staff_hdr)
        assert r_poll.status_code == 200
        poll_body = r_poll.json()
        assert poll_body["status"] == "COMPLETED"
        assert poll_body["progress"] == 4
        assert poll_body["pdf_available"] is True
        assert poll_body["pdf_expires_at"] is not None

        r_list = client.get(f"/api/v1/batches/{active_batch_id}/qr-jobs", headers=staff_hdr)
        assert r_list.status_code == 200
        assert len(r_list.json()["items"]) == 1

        with Session(migrator_engine) as m:
            batch_row = m.get(Batch, active_batch_id)
            assert batch_row is not None
            assert batch_row.generated_units == 4
            units = list(
                m.scalars(select(QrUnit).where(QrUnit.batch_id == active_batch_id)).all()
            )
            assert len(units) == 4
            assert all(u.status == UnitStatus.MANUFACTURED for u in units)
            events = list(
                m.scalars(
                    select(UnitStatusEvent).where(
                        UnitStatusEvent.qr_unit_id.in_([u.id for u in units])
                    )
                ).all()
            )
            assert len(events) == 4
            assert all(ev.action == UnitAction.GENERATE for ev in events)
            job_row = m.get(QrGenerationJob, job_id)
            assert job_row is not None and job_row.output_pdf_key is not None
            pdf_key = job_row.output_pdf_key

        # 4. Signed PDF download (302 <= 5m) + Audit + Bad/Expired sig
        assert client.get(f"/api/v1/qr-jobs/{job_id}/pdf", headers=staff_hdr).status_code == 403

        r_pdf = client.get(
            f"/api/v1/qr-jobs/{job_id}/pdf",
            headers=ca_hdr,
            follow_redirects=False,
        )
        assert r_pdf.status_code == 302
        signed_location = r_pdf.headers["location"]
        assert signed_location.startswith("/api/v1/storage/local/")
        expires_match = re.search(r"expires=(\d+)", signed_location)
        assert expires_match is not None
        ttl_remaining = int(expires_match.group(1)) - int(time.time())
        assert 0 < ttl_remaining <= 300

        r_bin = client.get(signed_location)
        assert r_bin.status_code == 200
        assert r_bin.headers["content-type"].startswith("application/pdf")
        assert r_bin.content.startswith(b"%PDF-1.")
        pdf_stream = _extract_pdf_text_streams(r_bin.content)
        assert f"SKU: PH4-{suffix}" in pdf_stream
        assert f"BATCH: BAT4-{suffix}" in pdf_stream
        assert "Phase 4 Synthetic Oil" in pdf_stream

        with Session(migrator_engine) as m:
            dl_audits = list(
                m.scalars(
                    select(AuditLog).where(
                        AuditLog.entity_id == job_id,
                        AuditLog.action == "QR_PDF_DOWNLOAD",
                    )
                ).all()
            )
            assert len(dl_audits) == 1

        # Tampered signature -> 401; expired timestamp -> 410
        assert client.get(f"{signed_location}x").status_code == 401
        expired_unix = int(time.time()) - 10
        expired_sig = sign_local_storage_path(settings, pdf_key, expired_unix)
        r_exp_sig = client.get(
            f"/api/v1/storage/local/{pdf_key}?expires={expired_unix}&sig={expired_sig}"
        )
        assert r_exp_sig.status_code == 410
        assert r_exp_sig.json()["code"] == "PDF_EXPIRED"

        # 5. Cross-tenant isolation -> 404 across all endpoints
        assert client.get(f"/api/v1/qr-jobs/{job_id}", headers=other_hdr).status_code == 404
        assert (
            client.get(f"/api/v1/batches/{active_batch_id}/qr-jobs", headers=other_hdr).status_code
            == 404
        )
        assert client.get(f"/api/v1/qr-jobs/{job_id}/pdf", headers=other_hdr).status_code == 404
        assert (
            client.post(
                f"/api/v1/qr-jobs/{job_id}/confirm-printed",
                headers={**other_hdr, "Idempotency-Key": str(uuid.uuid4())},
            ).status_code
            == 404
        )

        # 6. Confirm printed immediately deletes PDF from storage
        r_printed = client.post(
            f"/api/v1/qr-jobs/{job_id}/confirm-printed",
            headers={**mgr_hdr, "Idempotency-Key": str(uuid.uuid4())},
        )
        assert r_printed.status_code == 200
        assert r_printed.json() == {"pdf_available": False}
        assert not get_storage_provider().exists(pdf_key)

        assert (
            client.get(f"/api/v1/qr-jobs/{job_id}/pdf", headers=mgr_hdr).json()["code"]
            == "PDF_EXPIRED"
        )

        # 7. Concurrent reservations respect FOR UPDATE row lock (remaining = 6 out of 10)
        def _reserve_five() -> int:
            resp = client.post(
                f"/api/v1/batches/{active_batch_id}/qr-jobs",
                headers={**mgr_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"requested_units": 5, "label_format": "THERMAL_38x25"},
            )
            return resp.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(lambda _: _reserve_five(), range(2)))
        assert sorted(statuses) == [202, 422]

        with Session(migrator_engine) as m:
            batch_after_race = m.get(Batch, active_batch_id)
            assert batch_after_race is not None
            assert batch_after_race.generated_units == 9  # 4 + 5 = 9 <= 10

        # 8. Pending state (409 JOB_NOT_COMPLETED) + Mid-job failure refund + 30d purge
        # Create second batch of 10 to test chunked partial refund & purge cleanly
        with Session(migrator_engine) as m:
            refund_batch = Batch(
                id=uuid.uuid4(),
                company_id=mfr_a_id,
                product_id=product_id,
                batch_number=f"REF4-{suffix}",
                mfg_date=date(2026, 11, 1),
                exp_date=date(2028, 11, 1),
                total_units=10,
                generated_units=0,
                created_at=now,
            )
            m.add(refund_batch)
            m.commit()
            refund_batch_id = refund_batch.id

        class _NoopRunner:
            def enqueue(self, fn: object, *args: object, **kwargs: object) -> None:
                del fn, args, kwargs

        app.dependency_overrides[get_job_runner] = lambda: _NoopRunner()
        try:
            r_pending = client.post(
                f"/api/v1/batches/{refund_batch_id}/qr-jobs",
                headers={**mgr_hdr, "Idempotency-Key": str(uuid.uuid4())},
                json={"requested_units": 6, "label_format": "THERMAL_50x25"},
            )
            assert r_pending.status_code == 202
            pending_job_id = uuid.UUID(r_pending.json()["job_id"])
        finally:
            app.dependency_overrides.clear()

        # While still PENDING -> 409 JOB_NOT_COMPLETED on download & confirm-printed
        r_not_done_dl = client.get(f"/api/v1/qr-jobs/{pending_job_id}/pdf", headers=mgr_hdr)
        assert r_not_done_dl.status_code == 409
        assert r_not_done_dl.json()["code"] == "JOB_NOT_COMPLETED"

        r_not_done_cp = client.post(
            f"/api/v1/qr-jobs/{pending_job_id}/confirm-printed",
            headers={**mgr_hdr, "Idempotency-Key": str(uuid.uuid4())},
        )
        assert r_not_done_cp.status_code == 409
        assert r_not_done_cp.json()["code"] == "JOB_NOT_COMPLETED"

        # Fail chunk 2 cleanly after chunk 1 commits 2 units -> refunds 6 - 2 = 4 units!
        orig_chunk = qr_jobs_service._persist_qr_chunk
        call_count = 0

        def _failing_second_chunk(*args: object, **kwargs: object) -> object:
            nonlocal call_count
            call_count += 1
            if call_count >= 2:
                raise RuntimeError("simulated chunk write crash")
            return orig_chunk(*args, **kwargs)  # type: ignore[arg-type]

        with monkeypatch.context() as mp:
            mp.setattr(qr_jobs_service, "_persist_qr_chunk", _failing_second_chunk)
            qr_jobs_service.run_qr_generation_job(pending_job_id, chunk_size=2)

        with Session(migrator_engine) as m:
            failed_job = m.get(QrGenerationJob, pending_job_id)
            refund_b = m.get(Batch, refund_batch_id)
            assert failed_job is not None and refund_b is not None
            assert failed_job.status == JobStatus.FAILED
            assert failed_job.progress == 2
            assert failed_job.retry_count == 1
            assert failed_job.failure_reason is not None
            assert refund_b.generated_units == 2  # 6 reserved - 4 refunded == 2 minted units

        # Complete another job on remaining capacity & verify configured retention sweep
        r_purge_job = client.post(
            f"/api/v1/batches/{refund_batch_id}/qr-jobs",
            headers={**mgr_hdr, "Idempotency-Key": str(uuid.uuid4())},
            json={"requested_units": 3, "label_format": "THERMAL_50x25"},
        )
        assert r_purge_job.status_code == 202
        purge_job_id = uuid.UUID(r_purge_job.json()["job_id"])

        with get_session_factory()() as app_db:
            purge_job = app_db.get(QrGenerationJob, purge_job_id)
            assert purge_job is not None and purge_job.output_pdf_key is not None
            purge_key = purge_job.output_pdf_key
            assert get_storage_provider().exists(purge_key)
            purged = qr_jobs_service.purge_expired_qr_pdfs(
                app_db,
                storage=get_storage_provider(),
                now=datetime.now(UTC) + timedelta(days=get_settings().pdf_retention_days + 1),
                company_id=mfr_a_id,
            )
            app_db.commit()
            assert purged >= 1
            assert not get_storage_provider().exists(purge_key)

        r_after_purge = client.get(f"/api/v1/qr-jobs/{purge_job_id}/pdf", headers=mgr_hdr)
        assert r_after_purge.status_code == 410
        assert r_after_purge.json()["code"] == "PDF_EXPIRED"
    finally:
        with Session(migrator_engine) as m:
            _cleanup_phase4(
                m,
                company_ids=cid_list,
                user_ids=uid_list,
                category_ids=cat_list,
            )
        migrator_engine.dispose()
        get_settings.cache_clear()
        _cached_local_provider.cache_clear()
        reset_engine_cache()
