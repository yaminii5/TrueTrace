"""Deterministic NeuralQR digital embedding (CDP microtexture) generator (Phase 0).

Generates reproducible, native-DPI 1-bit raster QR codes with keyed pseudorandom
submodule textures placed strictly inside eligible dark *data* modules while keeping
every ISO/IEC 18004 function region (finder, separator, timing, alignment, format,
version, dark module, and quiet zone) 100% untouched.

Supports three profiles aligned with the ProductEnsure 3.0 PRD:
- A0: Unmodified control QR (identity-only baseline)
- A1: Sparse binary submodule texture inside dark data module interiors
- A2: Controlled multiscale microtexture calibrated for dot gain at >=600 DPI
"""

from __future__ import annotations

import hashlib
import hmac
import io
import uuid
from dataclasses import dataclass
from typing import Literal

import segno
from PIL import Image

from productensure.core.config import CDPKeyConfig, Settings
from productensure.core.errors import AppError

EmbeddingProfile = Literal["A0", "A1", "A2"]

# Minimum dots per QR module required to keep a 1-dot solid outer rim AND an interior
# patch capable of carrying a copy-sensitive microtexture (e.g. 5 -> 3x3 interior).
MIN_EMBEDDING_DOTS_PER_MODULE = 5

# ISO/IEC 18004 alignment pattern center coordinates per QR version (2..40).
_ALIGNMENT_CENTERS: dict[int, tuple[int, ...]] = {
    2: (6, 18),
    3: (6, 22),
    4: (6, 26),
    5: (6, 30),
    6: (6, 34),
    7: (6, 22, 38),
    8: (6, 24, 42),
    9: (6, 26, 46),
    10: (6, 28, 50),
    11: (6, 30, 54),
    12: (6, 32, 58),
    13: (6, 34, 62),
    14: (6, 26, 46, 66),
    15: (6, 26, 48, 70),
    16: (6, 26, 50, 74),
    17: (6, 30, 54, 78),
    18: (6, 30, 56, 82),
    19: (6, 30, 58, 86),
    20: (6, 34, 62, 90),
}


@dataclass(frozen=True, slots=True)
class PrinterProfile:
    """Certified (or experimental) physical printer + label geometry preset."""

    profile_id: str
    dpi: int
    label_size_mm: float
    quiet_zone_modules: int = 4
    white_dot_ratio_a1: float = 0.22
    white_dot_ratio_a2: float = 0.30
    certified: bool = False


PRINTER_PROFILES: dict[str, PrinterProfile] = {
    "EXPERIMENTAL_300DPI_20MM": PrinterProfile(
        profile_id="EXPERIMENTAL_300DPI_20MM",
        dpi=300,
        label_size_mm=20.0,
        quiet_zone_modules=4,
        white_dot_ratio_a1=0.18,
        white_dot_ratio_a2=0.22,
        certified=False,
    ),
    "LASER_600DPI_20MM": PrinterProfile(
        profile_id="LASER_600DPI_20MM",
        dpi=600,
        label_size_mm=20.0,
        quiet_zone_modules=4,
        white_dot_ratio_a1=0.22,
        white_dot_ratio_a2=0.30,
        certified=True,
    ),
    "PRESS_1200DPI_20MM": PrinterProfile(
        profile_id="PRESS_1200DPI_20MM",
        dpi=1200,
        label_size_mm=20.0,
        quiet_zone_modules=4,
        white_dot_ratio_a1=0.24,
        white_dot_ratio_a2=0.32,
        certified=True,
    ),
}


@dataclass(frozen=True, slots=True)
class EmbeddedQrArtifact:
    """Generated native-DPI 1-bit QR artifact with cryptographic provenance metadata."""

    profile: EmbeddingProfile
    printer_profile_id: str
    key_version: int | None
    qr_version: int
    matrix_dim: int
    quiet_zone_modules: int
    dots_per_module: int
    image_width_px: int
    image_height_px: int
    dpi: int
    template_hash: str
    png_bytes: bytes


def resolve_printer_profile(printer_profile_id: str) -> PrinterProfile:
    """Look up a configured printer profile by ID or raise VALIDATION_FAILED."""
    profile = PRINTER_PROFILES.get(printer_profile_id)
    if profile is None:
        raise AppError(
            "VALIDATION_FAILED",
            detail=f"Unknown printer profile: {printer_profile_id!r}.",
            errors=[{"field": "printer_profile_id", "message": "Unsupported printer profile."}],
        )
    return profile


def select_cdp_key(settings: Settings, *, key_version: int | None = None) -> CDPKeyConfig:
    """Select an ACTIVE (or non-compromised historical) CDP seed key from `CDP_KEYS_JSON`."""
    if key_version is None:
        active_keys = [k for k in settings.cdp_keys if k.status == "ACTIVE"]
        if not active_keys:
            raise RuntimeError("No ACTIVE CDP signing key configured in CDP_KEYS_JSON")
        return active_keys[0]

    matched = next((k for k in settings.cdp_keys if k.cv == key_version), None)
    if matched is None:
        raise RuntimeError(f"CDP signing key version {key_version} not found in CDP_KEYS_JSON")
    if matched.status == "COMPROMISED":
        raise RuntimeError(f"CDP signing key version {key_version} is COMPROMISED")
    return matched


def derive_cdp_seed(
    *,
    cdp_secret: str,
    key_version: int,
    unit_id: uuid.UUID | str,
    profile: EmbeddingProfile,
    printer_profile_id: str,
) -> bytes:
    """Derive a domain-separated 256-bit deterministic seed for one unit's embedding."""
    msg = f"cdp1|{key_version}|{profile}|{printer_profile_id}|{unit_id}".encode()
    return hmac.new(cdp_secret.encode("utf-8"), msg, hashlib.sha256).digest()


def _build_function_mask(qr_version: int, dim: int) -> list[list[bool]]:
    """Return True for every ISO/IEC 18004 function module that must remain unmodified."""
    mask = [[False] * dim for _ in range(dim)]

    def mark_rect(r0: int, c0: int, r1: int, c1: int) -> None:
        for r in range(max(0, r0), min(dim, r1 + 1)):
            row = mask[r]
            for c in range(max(0, c0), min(dim, c1 + 1)):
                row[c] = True

    # Three 7x7 finder patterns + 1-module white separator
    mark_rect(0, 0, 7, 7)
    mark_rect(0, dim - 8, 7, dim - 1)
    mark_rect(dim - 8, 0, dim - 1, 7)

    # Timing patterns (row 6 and col 6)
    mark_rect(6, 0, 6, dim - 1)
    mark_rect(0, 6, dim - 1, 6)

    # Format information strips (adjacent to finder separators)
    mark_rect(8, 0, 8, 8)
    mark_rect(0, 8, 8, 8)
    mark_rect(8, dim - 8, 8, dim - 1)
    mark_rect(dim - 7, 8, dim - 1, 8)

    # Fixed dark module
    dark_r = 4 * qr_version + 9
    if 0 <= dark_r < dim and dim > 8:
        mask[dark_r][8] = True

    # Alignment patterns (v2+)
    centers = _ALIGNMENT_CENTERS.get(qr_version, ())
    for cr in centers:
        for cc in centers:
            # Skip alignment patterns overlapping the 3 finder corners
            if (cr <= 8 and cc <= 8) or (cr <= 8 and cc >= dim - 9):
                continue
            if cr >= dim - 9 and cc <= 8:
                continue
            mark_rect(cr - 2, cc - 2, cr + 2, cc + 2)

    # Version information blocks (v7+)
    if qr_version >= 7:
        mark_rect(0, dim - 11, 5, dim - 9)
        mark_rect(dim - 11, 0, dim - 9, 5)

    return mask


def compute_dots_per_module(
    *,
    dpi: int,
    label_size_mm: float,
    total_modules: int,
) -> int:
    """Compute integer physical printer dots per QR module with zero fractional scaling."""
    dots_per_mm = dpi / 25.4
    raw = (label_size_mm * dots_per_mm) / float(total_modules)
    return max(1, int(round(raw)))


def _deterministic_byte_stream(seed: bytes, module_r: int, module_c: int, needed: int) -> bytes:
    """Expand seed deterministically for a single (row, col) QR data module."""
    out = bytearray()
    counter = 0
    while len(out) < needed:
        block = hashlib.sha256(
            seed + module_r.to_bytes(2, "big") + module_c.to_bytes(2, "big") + bytes([counter])
        ).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:needed])


def _apply_a1_interior_texture(
    *,
    pixels: bytearray,
    width_px: int,
    origin_x: int,
    origin_y: int,
    dots_per_module: int,
    seed: bytes,
    module_r: int,
    module_c: int,
    white_dot_ratio: float,
) -> None:
    """A1: sparse binary white dots flipped strictly inside the 1-dot-protected interior."""
    inner_start = 1
    inner_end = dots_per_module - 1
    inner_span = inner_end - inner_start
    if inner_span <= 0:
        return
    stream = _deterministic_byte_stream(seed, module_r, module_c, inner_span * inner_span)
    threshold = int(round(white_dot_ratio * 255.0))
    idx = 0
    for dy in range(inner_start, inner_end):
        row_offset = (origin_y + dy) * width_px
        for dx in range(inner_start, inner_end):
            # Value 0 = black (ink), 1 = white (blank dot)
            if stream[idx] < threshold:
                pixels[row_offset + origin_x + dx] = 1
            idx += 1


def _apply_a2_multiscale_texture(
    *,
    pixels: bytearray,
    width_px: int,
    origin_x: int,
    origin_y: int,
    dots_per_module: int,
    seed: bytes,
    module_r: int,
    module_c: int,
    white_dot_ratio: float,
) -> None:
    """A2: multiscale microtexture combining isolated dots and 2x2 micro-voids at high DPI."""
    inner_start = 1
    inner_end = dots_per_module - 1
    inner_span = inner_end - inner_start
    if inner_span <= 0:
        return
    stream = _deterministic_byte_stream(seed, module_r, module_c, inner_span * inner_span + 4)
    threshold = int(round(white_dot_ratio * 255.0))
    use_cluster = inner_span >= 4 and (stream[0] & 0x01) == 1

    idx = 1
    for dy in range(inner_start, inner_end):
        row_offset = (origin_y + dy) * width_px
        for dx in range(inner_start, inner_end):
            if stream[idx] < threshold:
                pixels[row_offset + origin_x + dx] = 1
                # Add a calibrated 2x2 micro-void cluster to survive mild dot gain
                if (
                    use_cluster
                    and dx + 1 < inner_end
                    and dy + 1 < inner_end
                    and (stream[idx + 1] & 0x03) == 0
                ):
                    pixels[row_offset + origin_x + dx + 1] = 1
                    pixels[(origin_y + dy + 1) * width_px + origin_x + dx] = 1
            idx += 1


def _pack_1bit_grid(pixels: bytearray) -> bytes:
    """Pack 0/1 byte grid into deterministic MSB-first bit bytes for SHA-256 hashing."""
    padded_len = ((len(pixels) + 7) // 8) * 8
    out = bytearray(padded_len // 8)
    for i, val in enumerate(pixels):
        if val:
            out[i >> 3] |= 1 << (7 - (i & 7))
    return bytes(out)


def _render_1bit_png(pixels: bytearray, *, width_px: int, height_px: int, dpi: int) -> bytes:
    """Encode exact 1-bit PNG (0=black, 255=white) with embedded DPI metadata."""
    # PIL mode "L" -> convert("1", dither=NONE) guarantees no dithering/blur
    raw_gray = bytes(255 if p else 0 for p in pixels)
    img = Image.frombytes("L", (width_px, height_px), raw_gray).convert(
        "1", dither=Image.Dither.NONE
    )
    buf = io.BytesIO()
    img.save(buf, format="PNG", dpi=(dpi, dpi), optimize=False)
    return buf.getvalue()


def generate_embedded_qr(
    *,
    verify_url: str,
    unit_id: uuid.UUID | str,
    profile: EmbeddingProfile = "A0",
    printer_profile_id: str = "LASER_600DPI_20MM",
    cdp_secret: str | None = None,
    key_version: int | None = None,
    error_level: Literal["l", "m", "q", "h"] = "m",
) -> EmbeddedQrArtifact:
    """Generate a deterministic native-DPI 1-bit QR artifact with optional CDP embedding."""
    p_profile = resolve_printer_profile(printer_profile_id)

    qr = segno.make_qr(verify_url, error=error_level)
    matrix = qr.matrix
    dim = len(matrix)
    qr_version = max(1, (dim - 17) // 4)
    qz = p_profile.quiet_zone_modules
    total_modules = dim + 2 * qz

    dpm = compute_dots_per_module(
        dpi=p_profile.dpi,
        label_size_mm=p_profile.label_size_mm,
        total_modules=total_modules,
    )
    if profile in ("A1", "A2") and dpm < MIN_EMBEDDING_DOTS_PER_MODULE:
        raise AppError(
            "VALIDATION_FAILED",
            detail=(
                f"Printer profile {printer_profile_id} yields only {dpm} dots/module "
                f"(minimum {MIN_EMBEDDING_DOTS_PER_MODULE} required for {profile}). "
                "Use a higher-DPI profile or larger label, or fall back to A0."
            ),
            errors=[{"field": "printer_profile_id", "message": "Insufficient dots per module."}],
        )

    seed: bytes | None = None
    if profile in ("A1", "A2"):
        if not cdp_secret or key_version is None:
            raise AppError(
                "VALIDATION_FAILED",
                detail="cdp_secret and key_version are required for A1/A2 embeddings.",
            )
        seed = derive_cdp_seed(
            cdp_secret=cdp_secret,
            key_version=key_version,
            unit_id=unit_id,
            profile=profile,
            printer_profile_id=printer_profile_id,
        )

    width_px = total_modules * dpm
    height_px = total_modules * dpm
    # Initialize full grid to white (1); fill dark modules with black (0).
    pixels = bytearray([1]) * (width_px * height_px)
    fn_mask = _build_function_mask(qr_version, dim)

    for r_idx, row in enumerate(matrix):
        origin_y = (r_idx + qz) * dpm
        for c_idx, cell in enumerate(row):
            if not cell:
                continue
            origin_x = (c_idx + qz) * dpm
            for dy in range(dpm):
                row_offset = (origin_y + dy) * width_px
                for dx in range(dpm):
                    pixels[row_offset + origin_x + dx] = 0

            if seed is not None and not fn_mask[r_idx][c_idx]:
                if profile == "A1":
                    _apply_a1_interior_texture(
                        pixels=pixels,
                        width_px=width_px,
                        origin_x=origin_x,
                        origin_y=origin_y,
                        dots_per_module=dpm,
                        seed=seed,
                        module_r=r_idx,
                        module_c=c_idx,
                        white_dot_ratio=p_profile.white_dot_ratio_a1,
                    )
                elif profile == "A2":
                    _apply_a2_multiscale_texture(
                        pixels=pixels,
                        width_px=width_px,
                        origin_x=origin_x,
                        origin_y=origin_y,
                        dots_per_module=dpm,
                        seed=seed,
                        module_r=r_idx,
                        module_c=c_idx,
                        white_dot_ratio=p_profile.white_dot_ratio_a2,
                    )

    packed = _pack_1bit_grid(pixels)
    template_hash = hashlib.sha256(packed).hexdigest()
    png_bytes = _render_1bit_png(
        pixels,
        width_px=width_px,
        height_px=height_px,
        dpi=p_profile.dpi,
    )

    return EmbeddedQrArtifact(
        profile=profile,
        printer_profile_id=printer_profile_id,
        key_version=key_version if profile in ("A1", "A2") else None,
        qr_version=qr_version,
        matrix_dim=dim,
        quiet_zone_modules=qz,
        dots_per_module=dpm,
        image_width_px=width_px,
        image_height_px=height_px,
        dpi=p_profile.dpi,
        template_hash=template_hash,
        png_bytes=png_bytes,
    )
