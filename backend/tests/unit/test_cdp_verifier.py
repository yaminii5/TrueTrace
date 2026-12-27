"""Unit tests for Phase 2 NeuralQR lab sheet generator, optical baseline, and session API."""

from __future__ import annotations

import io
import uuid

from fastapi.testclient import TestClient
from PIL import Image, ImageFilter
from scripts.generate_cdp_lab_sheet import build_lab_sheet

from productensure.core.cache import InMemoryCacheBackend, get_cache_backend
from productensure.core.config import Settings, get_settings
from productensure.main import create_app
from productensure.services.cdp_generator import generate_embedded_qr
from productensure.services.cdp_verifier import assess_captured_label

TEST_URL = "https://verify.productensure.com/v/1.AbCdEfGhIjKlMnOpQrStUv.WxYz0123456789AbCdEfGh"
TEST_SECRET = "test-cdp-secret-key-at-least-32-chars"


def _jpeg_blur_copy(png_bytes: bytes, *, radius: float = 1.8, quality: int = 35) -> bytes:
    with Image.open(io.BytesIO(png_bytes)) as img:
        blurred = img.convert("L").filter(ImageFilter.GaussianBlur(radius=radius))
        buf = io.BytesIO()
        blurred.save(buf, format="JPEG", quality=quality)
        return buf.getvalue()


def test_genuine_passes_and_wrong_unit_or_copy_flagged() -> None:
    uid = uuid.uuid4()
    other_uid = uuid.uuid4()
    artifact = generate_embedded_qr(
        verify_url=TEST_URL,
        unit_id=uid,
        profile="A1",
        printer_profile_id="LASER_600DPI_20MM",
        cdp_secret=TEST_SECRET,
        key_version=1,
    )

    genuine = assess_captured_label(
        capture_bytes=artifact.png_bytes,
        verify_url=TEST_URL,
        unit_id=uid,
        embedding_profile="A1",
        printer_profile_id="LASER_600DPI_20MM",
        cdp_secret=TEST_SECRET,
        key_version=1,
    )
    assert genuine.verdict == "LABEL_CHECK_PASSED"
    assert genuine.ncc is not None and genuine.ncc > 0.99
    assert genuine.hf_energy_ratio is not None and genuine.hf_energy_ratio > 0.99
    assert genuine.interior_ber == 0.0

    wrong_unit = assess_captured_label(
        capture_bytes=artifact.png_bytes,
        verify_url=TEST_URL,
        unit_id=other_uid,
        embedding_profile="A1",
        printer_profile_id="LASER_600DPI_20MM",
        cdp_secret=TEST_SECRET,
        key_version=1,
    )
    assert wrong_unit.verdict == "SUSPECTED_COPY"

    # Simulated photocopy (blur + heavy JPEG compression) collapses microtexture
    copy_bytes = _jpeg_blur_copy(artifact.png_bytes, radius=2.0, quality=30)
    copied = assess_captured_label(
        capture_bytes=copy_bytes,
        verify_url=TEST_URL,
        unit_id=uid,
        embedding_profile="A1",
        printer_profile_id="LASER_600DPI_20MM",
        cdp_secret=TEST_SECRET,
        key_version=1,
    )
    assert copied.verdict in ("SUSPECTED_COPY", "INCONCLUSIVE")
    if copied.hf_energy_ratio is not None and genuine.hf_energy_ratio is not None:
        assert copied.hf_energy_ratio < genuine.hf_energy_ratio


def test_poor_quality_and_a0_return_inconclusive() -> None:
    uid = uuid.uuid4()
    # Tiny image -> IMAGE_TOO_SMALL
    tiny_buf = io.BytesIO()
    Image.new("L", (64, 64), color=128).save(tiny_buf, format="PNG")
    res_tiny = assess_captured_label(
        capture_bytes=tiny_buf.getvalue(),
        verify_url=TEST_URL,
        unit_id=uid,
        embedding_profile="A1",
        printer_profile_id="LASER_600DPI_20MM",
        cdp_secret=TEST_SECRET,
        key_version=1,
    )
    assert res_tiny.verdict == "INCONCLUSIVE"
    assert res_tiny.reason_code == "IMAGE_TOO_SMALL"

    # All-white image -> EXCESSIVE_GLARE
    glare_buf = io.BytesIO()
    Image.new("L", (240, 240), color=255).save(glare_buf, format="PNG")
    res_glare = assess_captured_label(
        capture_bytes=glare_buf.getvalue(),
        verify_url=TEST_URL,
        unit_id=uid,
        embedding_profile="A1",
        printer_profile_id="LASER_600DPI_20MM",
        cdp_secret=TEST_SECRET,
        key_version=1,
    )
    assert res_glare.verdict == "INCONCLUSIVE"
    assert res_glare.reason_code == "EXCESSIVE_GLARE"

    # A0 profile -> IDENTITY_ONLY_PROFILE
    a0_res = assess_captured_label(
        capture_bytes=glare_buf.getvalue(),
        verify_url=TEST_URL,
        unit_id=uid,
        embedding_profile="A0",
        printer_profile_id="LASER_600DPI_20MM",
        cdp_secret=TEST_SECRET,
        key_version=1,
    )
    assert a0_res.verdict == "INCONCLUSIVE"
    assert a0_res.reason_code == "IDENTITY_ONLY_PROFILE"


def test_lab_sheet_builds_pdf_and_manifest() -> None:
    pdf_bytes, manifest = build_lab_sheet(
        printer_profile_id="LASER_600DPI_20MM",
        samples_per_profile=2,
        cdp_secret=TEST_SECRET,
        key_version=1,
    )
    assert pdf_bytes.startswith(b"%PDF")
    samples = manifest["samples"]
    assert isinstance(samples, list) and len(samples) == 6
    profiles = {s["profile"] for s in samples}
    assert profiles == {"A0", "A1", "A2"}


def test_capture_session_api_roundtrip_and_single_use() -> None:
    cache = InMemoryCacheBackend()
    settings = Settings(
        environment="test",
        database_url="postgresql+psycopg://pe_app:pw@127.0.0.1:5432/db",
        migrator_database_url="postgresql+psycopg://pe_migrator:pw@127.0.0.1:5432/db",
        jwt_secret="x" * 32,
        cdp_keys_json=(
            f'[{{"cv":1,"secret":"{TEST_SECRET}","status":"ACTIVE",'
            '"created_at":"2026-12-23T00:00:00Z"}]'
        ),
    )
    app = create_app()
    app.dependency_overrides[get_cache_backend] = lambda: cache
    app.dependency_overrides[get_settings] = lambda: settings

    uid = uuid.uuid4()
    artifact = generate_embedded_qr(
        verify_url=TEST_URL,
        unit_id=uid,
        profile="A1",
        printer_profile_id="LASER_600DPI_20MM",
        cdp_secret=TEST_SECRET,
        key_version=1,
    )

    client = TestClient(app)
    create_resp = client.post(
        "/api/v1/public/verification-sessions",
        json={
            "verify_url": TEST_URL,
            "unit_id": str(uid),
            "embedding_profile": "A1",
            "printer_profile_id": "LASER_600DPI_20MM",
        },
    )
    assert create_resp.status_code == 201
    session_id = create_resp.json()["session_id"]

    cap_resp = client.post(
        f"/api/v1/public/verification-sessions/{session_id}/capture",
        content=artifact.png_bytes,
        headers={"Content-Type": "image/png"},
    )
    assert cap_resp.status_code == 200
    body = cap_resp.json()
    assert body["verdict"] == "LABEL_CHECK_PASSED"
    assert "ncc" not in body  # Never leak raw decision metrics publicly

    # Session nonce is single-use -> replay returns 404
    replay_resp = client.post(
        f"/api/v1/public/verification-sessions/{session_id}/capture",
        content=artifact.png_bytes,
        headers={"Content-Type": "image/png"},
    )
    assert replay_resp.status_code == 404

    # Cached result retrievable
    get_resp = client.get(f"/api/v1/public/verification-sessions/{session_id}/result")
    assert get_resp.status_code == 200
    assert get_resp.json()["verdict"] == "LABEL_CHECK_PASSED"
