"""Phase 2 statistical optical baseline verifier for NeuralQR CDP embeddings.

Pure Python + Pillow (zero heavy ML/OpenCV dependencies) so it runs natively inside the
existing FastAPI backend while implementing:
- Safe bounded image decoding (byte cap, pixel-bomb cap, format allowlist, EXIF stripping)
- Image quality gating (minimum resolution, Laplacian blur variance, glare ratio)
- Interior data-module comparison against the deterministically regenerated reference:
  - Normalized Cross-Correlation (NCC)
  - High-Frequency Laplacian Energy Ratio (HF ratio)
  - Interior Bit-Error Rate (BER)
- Fail-safe verdicts: LABEL_CHECK_PASSED | SUSPECTED_COPY | INCONCLUSIVE
"""

from __future__ import annotations

import io
import math
import uuid
from dataclasses import dataclass
from typing import Literal

import segno
from PIL import Image, UnidentifiedImageError

from productensure.core.errors import AppError
from productensure.services.cdp_generator import (
    EmbeddingProfile,
    _build_function_mask,
    generate_embedded_qr,
)

OpticalVerdict = Literal["LABEL_CHECK_PASSED", "SUSPECTED_COPY", "INCONCLUSIVE"]

MAX_CAPTURE_BYTES = 5 * 1024 * 1024  # 5 MB upload ceiling
MAX_CAPTURE_PIXELS = 16_000_000  # Decompression-bomb guard
ALLOWED_IMAGE_FORMATS = frozenset({"PNG", "JPEG", "WEBP"})
MIN_CAPTURE_SIDE_PX = 160

# Initial statistical baseline thresholds (to be calibrated on real print-lab data at Gate G1)
MIN_BLUR_VARIANCE = 25.0
# Crisp white-background QRs with a 4-module quiet zone naturally have ~60-75% white pixels.
MAX_GLARE_RATIO = 0.85
PASS_MIN_NCC = 0.45
PASS_MIN_HF_RATIO = 0.35
PASS_MAX_BER = 0.25


@dataclass(frozen=True, slots=True)
class QualityMetrics:
    """Image quality gate diagnostics computed before optical comparison."""

    width: int
    height: int
    blur_variance: float
    glare_ratio: float
    passed: bool
    reason_code: str | None = None


@dataclass(frozen=True, slots=True)
class OpticalAssessment:
    """Result returned by the statistical optical baseline check."""

    verdict: OpticalVerdict
    reason_code: str
    quality: QualityMetrics
    ncc: float | None = None
    hf_energy_ratio: float | None = None
    interior_ber: float | None = None


def decode_and_strip_capture(raw_bytes: bytes) -> Image.Image:
    """Safely decode an uploaded capture image and strip all EXIF/metadata."""
    if not raw_bytes or len(raw_bytes) > MAX_CAPTURE_BYTES:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Capture image must be non-empty and at most 5 MB.",
        )

    previous_max = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_CAPTURE_PIXELS
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            fmt = (img.format or "").upper()
            if fmt not in ALLOWED_IMAGE_FORMATS:
                raise AppError(
                    "VALIDATION_FAILED",
                    detail="Unsupported capture image format. Use PNG, JPEG, or WebP.",
                )
            gray = img.convert("L")
            # Copy raw pixel bytes into a fresh Image to guarantee zero EXIF/metadata retention
            clean = Image.frombytes("L", gray.size, gray.tobytes())
            return clean
    except UnidentifiedImageError as exc:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Uploaded file is not a valid image.",
        ) from exc
    except Image.DecompressionBombError as exc:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Uploaded image dimensions exceed safety limits.",
        ) from exc
    finally:
        Image.MAX_IMAGE_PIXELS = previous_max


def _laplacian_energy_and_variance(
    gray_bytes: bytes,
    width: int,
    height: int,
) -> tuple[float, float]:
    """Compute discrete 4-neighbor Laplacian mean-abs energy and variance."""
    if width < 3 or height < 3:
        return 0.0, 0.0

    # Sample stride for very large images to keep CPU latency predictable
    step = max(1, max(width, height) // 320)
    total = 0.0
    total_sq = 0.0
    abs_sum = 0.0
    count = 0

    for y in range(step, height - step, step):
        row_c = y * width
        row_u = (y - step) * width
        row_d = (y + step) * width
        for x in range(step, width - step, step):
            center = gray_bytes[row_c + x]
            lap = (
                gray_bytes[row_u + x]
                + gray_bytes[row_d + x]
                + gray_bytes[row_c + x - step]
                + gray_bytes[row_c + x + step]
                - 4 * center
            )
            total += lap
            total_sq += lap * lap
            abs_sum += abs(lap)
            count += 1

    if count == 0:
        return 0.0, 0.0
    mean = total / count
    var = max(0.0, (total_sq / count) - (mean * mean))
    return (abs_sum / count), var


def assess_image_quality(img: Image.Image) -> QualityMetrics:
    """Gate out tiny, blurry, or severely glared captures before scoring."""
    w, h = img.size
    if w < MIN_CAPTURE_SIDE_PX or h < MIN_CAPTURE_SIDE_PX:
        return QualityMetrics(
            width=w,
            height=h,
            blur_variance=0.0,
            glare_ratio=0.0,
            passed=False,
            reason_code="IMAGE_TOO_SMALL",
        )

    px = img.tobytes()
    _, blur_var = _laplacian_energy_and_variance(px, w, h)
    # Only count saturated white pixels (> 248) relative to total area
    saturated = sum(1 for v in px[::4] if v >= 248)
    glare_ratio = saturated / max(1, len(px[::4]))

    if glare_ratio > MAX_GLARE_RATIO:
        return QualityMetrics(
            width=w,
            height=h,
            blur_variance=round(blur_var, 2),
            glare_ratio=round(glare_ratio, 4),
            passed=False,
            reason_code="EXCESSIVE_GLARE",
        )
    if blur_var < MIN_BLUR_VARIANCE:
        return QualityMetrics(
            width=w,
            height=h,
            blur_variance=round(blur_var, 2),
            glare_ratio=round(glare_ratio, 4),
            passed=False,
            reason_code="IMAGE_TOO_BLURRY",
        )

    return QualityMetrics(
        width=w,
        height=h,
        blur_variance=round(blur_var, 2),
        glare_ratio=round(glare_ratio, 4),
        passed=True,
        reason_code=None,
    )


def _compute_interior_metrics(
    *,
    ref_bytes: bytes,
    cap_bytes: bytes,
    width: int,
    matrix: tuple[tuple[int, ...], ...],
    qr_version: int,
    quiet_zone: int,
    dpm: int,
) -> tuple[float, float, float]:
    """Compute (NCC, HF_energy_ratio, BER) strictly inside dark data-module interiors."""
    dim = len(matrix)
    fn_mask = _build_function_mask(qr_version, dim)

    ref_vals: list[float] = []
    cap_vals: list[float] = []
    bit_errors = 0
    total_bits = 0
    ref_hf = 0.0
    cap_hf = 0.0

    for r_idx, row in enumerate(matrix):
        if r_idx >= dim:
            break
        origin_y = (r_idx + quiet_zone) * dpm
        for c_idx, cell in enumerate(row):
            if not cell or fn_mask[r_idx][c_idx]:
                continue
            origin_x = (c_idx + quiet_zone) * dpm
            for dy in range(1, dpm - 1):
                y = origin_y + dy
                row_off = y * width
                for dx in range(1, dpm - 1):
                    x = origin_x + dx
                    idx = row_off + x
                    rv = float(ref_bytes[idx])
                    cv = float(cap_bytes[idx])
                    ref_vals.append(rv)
                    cap_vals.append(cv)

                    # Binarize around midpoint (128) for texture BER estimate
                    if (rv >= 128.0) != (cv >= 128.0):
                        bit_errors += 1
                    total_bits += 1

                    # Local high-frequency Laplacian magnitude inside the module
                    r_lap = abs(
                        ref_bytes[idx - width]
                        + ref_bytes[idx + width]
                        + ref_bytes[idx - 1]
                        + ref_bytes[idx + 1]
                        - 4 * ref_bytes[idx]
                    )
                    c_lap = abs(
                        cap_bytes[idx - width]
                        + cap_bytes[idx + width]
                        + cap_bytes[idx - 1]
                        + cap_bytes[idx + 1]
                        - 4 * cap_bytes[idx]
                    )
                    ref_hf += r_lap
                    cap_hf += c_lap

    if total_bits == 0:
        return 0.0, 0.0, 1.0

    mean_r = sum(ref_vals) / total_bits
    mean_c = sum(cap_vals) / total_bits
    num = 0.0
    den_r = 0.0
    den_c = 0.0
    for rv, cv in zip(ref_vals, cap_vals, strict=True):
        dr = rv - mean_r
        dc = cv - mean_c
        num += dr * dc
        den_r += dr * dr
        den_c += dc * dc

    denom = math.sqrt(den_r * den_c)
    ncc = (num / denom) if denom > 1e-9 else 0.0
    hf_ratio = (cap_hf / ref_hf) if ref_hf > 1e-9 else 0.0
    ber = bit_errors / total_bits
    return ncc, hf_ratio, ber


def assess_captured_label(
    *,
    capture_bytes: bytes,
    verify_url: str,
    unit_id: uuid.UUID | str,
    embedding_profile: EmbeddingProfile,
    printer_profile_id: str,
    cdp_secret: str,
    key_version: int,
) -> OpticalAssessment:
    """Run quality gate + statistical baseline comparison against regenerated reference."""
    img = decode_and_strip_capture(capture_bytes)
    quality = assess_image_quality(img)

    if embedding_profile == "A0":
        return OpticalAssessment(
            verdict="INCONCLUSIVE",
            reason_code="IDENTITY_ONLY_PROFILE",
            quality=quality,
        )

    if not quality.passed:
        return OpticalAssessment(
            verdict="INCONCLUSIVE",
            reason_code=quality.reason_code or "POOR_QUALITY",
            quality=quality,
        )

    ref_artifact = generate_embedded_qr(
        verify_url=verify_url,
        unit_id=unit_id,
        profile=embedding_profile,
        printer_profile_id=printer_profile_id,
        cdp_secret=cdp_secret,
        key_version=key_version,
    )
    with Image.open(io.BytesIO(ref_artifact.png_bytes)) as ref_raw:
        ref_gray = ref_raw.convert("L")
        ref_w, ref_h = ref_gray.size
        ref_bytes = ref_gray.tobytes()

    cap_aligned = img.resize((ref_w, ref_h), resample=Image.Resampling.BILINEAR)
    cap_bytes = cap_aligned.tobytes()

    qr = segno.make_qr(verify_url, error="m")
    ncc, hf_ratio, ber = _compute_interior_metrics(
        ref_bytes=ref_bytes,
        cap_bytes=cap_bytes,
        width=ref_w,
        matrix=qr.matrix,  # type: ignore[arg-type]
        qr_version=ref_artifact.qr_version,
        quiet_zone=ref_artifact.quiet_zone_modules,
        dpm=ref_artifact.dots_per_module,
    )

    if ncc >= PASS_MIN_NCC and hf_ratio >= PASS_MIN_HF_RATIO and ber <= PASS_MAX_BER:
        return OpticalAssessment(
            verdict="LABEL_CHECK_PASSED",
            reason_code="TEXTURE_CONSISTENT",
            quality=quality,
            ncc=round(ncc, 4),
            hf_energy_ratio=round(hf_ratio, 4),
            interior_ber=round(ber, 4),
        )

    return OpticalAssessment(
        verdict="SUSPECTED_COPY",
        reason_code="TEXTURE_DEGRADED_OR_MISMATCH",
        quality=quality,
        ncc=round(ncc, 4),
        hf_energy_ratio=round(hf_ratio, 4),
        interior_ber=round(ber, 4),
    )
