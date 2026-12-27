"""Unit tests for Phase 0 NeuralQR deterministic CDP embedding generator."""

from __future__ import annotations

import io
import uuid

import pytest
from PIL import Image

from productensure.core.config import Settings
from productensure.core.errors import AppError
from productensure.services.cdp_generator import (
    _build_function_mask,
    generate_embedded_qr,
    select_cdp_key,
)
from productensure.services.pdf_labels import (
    QrLabelItem,
    render_qr_labels_pdf,
    resolve_label_layout,
)

TEST_URL = "https://verify.productensure.com/v/1.AbCdEfGhIjKlMnOpQrStUv.WxYz0123456789AbCdEfGh"
TEST_SECRET = "test-cdp-secret-key-at-least-32-chars"


def _pixels_from_png(png_bytes: bytes) -> tuple[int, int, list[int]]:
    with Image.open(io.BytesIO(png_bytes)) as img:
        gray = img.convert("L")
        return gray.width, gray.height, list(gray.tobytes())


def test_a1_a2_are_deterministic_and_unique_per_unit() -> None:
    uid1 = uuid.uuid4()
    uid2 = uuid.uuid4()

    for profile in ("A1", "A2"):
        a = generate_embedded_qr(
            verify_url=TEST_URL,
            unit_id=uid1,
            profile=profile,
            printer_profile_id="LASER_600DPI_20MM",
            cdp_secret=TEST_SECRET,
            key_version=1,
        )
        b = generate_embedded_qr(
            verify_url=TEST_URL,
            unit_id=uid1,
            profile=profile,
            printer_profile_id="LASER_600DPI_20MM",
            cdp_secret=TEST_SECRET,
            key_version=1,
        )
        c = generate_embedded_qr(
            verify_url=TEST_URL,
            unit_id=uid2,
            profile=profile,
            printer_profile_id="LASER_600DPI_20MM",
            cdp_secret=TEST_SECRET,
            key_version=1,
        )

        assert a.template_hash == b.template_hash
        assert a.png_bytes == b.png_bytes
        assert a.template_hash != c.template_hash
        assert a.dpi == 600
        assert a.dots_per_module >= 5


def test_function_regions_and_quiet_zone_match_a0_exactly() -> None:
    uid = uuid.uuid4()
    a0 = generate_embedded_qr(
        verify_url=TEST_URL,
        unit_id=uid,
        profile="A0",
        printer_profile_id="LASER_600DPI_20MM",
    )
    a1 = generate_embedded_qr(
        verify_url=TEST_URL,
        unit_id=uid,
        profile="A1",
        printer_profile_id="LASER_600DPI_20MM",
        cdp_secret=TEST_SECRET,
        key_version=1,
    )
    a2 = generate_embedded_qr(
        verify_url=TEST_URL,
        unit_id=uid,
        profile="A2",
        printer_profile_id="LASER_600DPI_20MM",
        cdp_secret=TEST_SECRET,
        key_version=1,
    )

    w, h, px0 = _pixels_from_png(a0.png_bytes)
    _, _, px1 = _pixels_from_png(a1.png_bytes)
    _, _, px2 = _pixels_from_png(a2.png_bytes)

    assert (w, h) == (a1.image_width_px, a1.image_height_px)
    assert px0 != px1
    assert px0 != px2

    dpm = a0.dots_per_module
    qz = a0.quiet_zone_modules
    dim = a0.matrix_dim
    fn_mask = _build_function_mask(a0.qr_version, dim)

    # Verify quiet zone is 100% pure white (255) and untouched
    for y in range(h):
        for x in range(w):
            mr = y // dpm - qz
            mc = x // dpm - qz
            in_quiet = mr < 0 or mr >= dim or mc < 0 or mc >= dim
            if in_quiet:
                assert px0[y * w + x] == 255
                assert px1[y * w + x] == 255
                assert px2[y * w + x] == 255
            elif fn_mask[mr][mc]:
                assert px1[y * w + x] == px0[y * w + x]
                assert px2[y * w + x] == px0[y * w + x]


def test_a1_a2_require_secret_and_reject_compromised_key() -> None:
    with pytest.raises(AppError) as exc_info:
        generate_embedded_qr(
            verify_url=TEST_URL,
            unit_id=uuid.uuid4(),
            profile="A1",
            printer_profile_id="LASER_600DPI_20MM",
        )
    assert exc_info.value.code == "VALIDATION_FAILED"

    settings = Settings(
        database_url="postgresql+psycopg://pe_app:pw@127.0.0.1:5432/db",
        migrator_database_url="postgresql+psycopg://pe_migrator:pw@127.0.0.1:5432/db",
        jwt_secret="x" * 32,
        cdp_keys_json=(
            '[{"cv":1,"secret":"compromised-key-123456","status":"COMPROMISED",'
            '"created_at":"2026-12-01T00:00:00Z"}]'
        ),
    )
    with pytest.raises(RuntimeError, match="COMPROMISED"):
        select_cdp_key(settings, key_version=1)


def test_pdf_renders_with_embedded_a1_label() -> None:
    layout = resolve_label_layout(
        label_format="THERMAL_50x25",
        label_config=None,
        show_product_name=False,
    )
    pdf_bytes = render_qr_labels_pdf(
        items=[
            QrLabelItem(
                verify_url=TEST_URL,
                unit_id=str(uuid.uuid4()),
                embedding_profile="A1",
                printer_profile_id="LASER_600DPI_20MM",
                cdp_secret=TEST_SECRET,
                cdp_key_version=1,
            )
        ],
        sku="SKU-CDP-001",
        batch_number="BATCH-CDP-001",
        product_name="NeuralQR Pilot Label",
        layout=layout,
    )
    assert pdf_bytes.startswith(b"%PDF")
    assert len(pdf_bytes) > 1000
