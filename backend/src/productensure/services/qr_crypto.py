"""Cryptographic QR code generation & constant-time verification helpers (PRD §2.1)."""

import hashlib
import hmac
import re
import secrets
import uuid
from dataclasses import dataclass
from typing import Literal

from productensure.core.config import Settings

BASE62_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
BASE62_INDEX = {ch: idx for idx, ch in enumerate(BASE62_ALPHABET)}

# Strict Base62 {kv}.{token}.{sig} after stripping optional https://verify.../v/ prefix.
_QR_PATH_RE = re.compile(r"^[1-9A-Za-z][0-9A-Za-z]{0,7}\.[0-9A-Za-z]{18,32}\.[0-9A-Za-z]{18,32}$")


@dataclass(frozen=True, slots=True)
class VerifiedQrCode:
    """Result of verifying a QR payload's structural and HMAC integrity."""

    key_version: int
    token: str
    token_hash: str


def base62_encode_int(num: int) -> str:
    """Encode a non-negative integer into canonical Base62 string."""
    if num < 0:
        raise ValueError("num must be non-negative")
    if num == 0:
        return "0"
    digits: list[str] = []
    while num > 0:
        num, rem = divmod(num, 62)
        digits.append(BASE62_ALPHABET[rem])
    digits.reverse()
    return "".join(digits)


def base62_decode_int(raw: str) -> int:
    """Decode canonical Base62 string into a non-negative integer."""
    if not raw:
        raise ValueError("empty Base62 value")
    acc = 0
    for ch in raw:
        idx = BASE62_INDEX.get(ch)
        if idx is None:
            raise ValueError(f"invalid Base62 character: {ch!r}")
        acc = acc * 62 + idx
    return acc


def _compute_hmac_signature(secret: str, *, prefix: str, kv: int, token: str) -> str:
    """Compute Base62-encoded first 128 bits of HMAC-SHA256 over `{prefix}|{kv}|{token}`."""
    msg = f"{prefix}|{kv}|{token}".encode()
    digest = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).digest()
    first_128 = int.from_bytes(digest[:16], "big")
    # Zero-left-pad Base62 representation to fixed 22 chars so lengths stay uniform
    return base62_encode_int(first_128).rjust(22, "0")


def compute_qr_signature(secret: str, *, kv: int, token: str) -> str:
    """Compute Base62-encoded first 128 bits of HMAC-SHA256 over `pe1|{kv}|{token}`."""
    return _compute_hmac_signature(secret, prefix="pe1", kv=kv, token=token)


def compute_package_qr_signature(secret: str, *, kv: int, token: str) -> str:
    """Compute Base62-encoded first 128 bits of HMAC-SHA256 over `pkg1|{kv}|{token}`."""
    return _compute_hmac_signature(secret, prefix="pkg1", kv=kv, token=token)


def _generate_signed_token_and_url(
    settings: Settings,
    *,
    prefix: str,
    url_segment: str,
) -> tuple[str, str, int, str]:
    active_keys = [k for k in settings.qr_keys if k.status == "ACTIVE"]
    if not active_keys:
        raise RuntimeError("No ACTIVE QR signing key configured in QR_KEYS_JSON")
    active = active_keys[0]
    raw_128 = int.from_bytes(secrets.token_bytes(16), "big")
    token = base62_encode_int(raw_128).rjust(22, "0")
    sig = _compute_hmac_signature(active.secret, prefix=prefix, kv=active.kv, token=token)
    kv_b62 = base62_encode_int(active.kv)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    base = settings.public_verify_base_url.rstrip("/")
    return token, token_hash, active.kv, f"{base}/{url_segment}/{kv_b62}.{token}.{sig}"


def generate_qr_token_and_url(
    settings: Settings,
) -> tuple[str, str, int, str]:
    """Generate new `(token, token_hash, key_version, full_verify_url)` using ACTIVE QR key."""
    return _generate_signed_token_and_url(settings, prefix="pe1", url_segment="v")


def generate_package_qr_token_and_url(
    settings: Settings,
) -> tuple[str, str, int, str]:
    """Generate new `(token, token_hash, key_version, full_package_url)` for packaging QRs."""
    return _generate_signed_token_and_url(settings, prefix="pkg1", url_segment="p")


def derive_package_qr_token_and_url(
    settings: Settings,
    *,
    package_id: uuid.UUID,
    key_version: int | None = None,
) -> tuple[str, str, int, str]:
    """Derive deterministic `(token, token_hash, key_version, full_package_url)` for a package.

    Derives the package token via HMAC-SHA256 from `(package_id, key_version)` using the
    configured QR signing secret so on-demand PDF label rendering can reconstruct the exact
    cryptographically signed `/p/{kv}.{token}.{sig}` URL without storing plaintext tokens.
    """
    if key_version is None:
        active_keys = [k for k in settings.qr_keys if k.status == "ACTIVE"]
        if not active_keys:
            raise RuntimeError("No ACTIVE QR signing key configured in QR_KEYS_JSON")
        key_cfg = active_keys[0]
    else:
        matched = next((k for k in settings.qr_keys if k.kv == key_version), None)
        if matched is None:
            raise RuntimeError(f"QR signing key version {key_version} not found in QR_KEYS_JSON")
        if matched.status == "COMPROMISED":
            raise RuntimeError(f"QR signing key version {key_version} is COMPROMISED")
        key_cfg = matched

    raw_digest = hmac.new(
        key_cfg.secret.encode(),
        f"pkg-token|{key_cfg.kv}|{package_id}".encode(),
        hashlib.sha256,
    ).digest()
    raw_128 = int.from_bytes(raw_digest[:16], "big")
    token = base62_encode_int(raw_128).rjust(22, "0")
    sig = compute_package_qr_signature(key_cfg.secret, kv=key_cfg.kv, token=token)
    kv_b62 = base62_encode_int(key_cfg.kv)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    base = settings.public_verify_base_url.rstrip("/")
    return token, token_hash, key_cfg.kv, f"{base}/p/{kv_b62}.{token}.{sig}"


def _extract_compact_payload(raw_code: str, *, url_segment: str) -> str | None:
    cleaned = raw_code.strip()
    if not cleaned or len(cleaned) > 256:
        return None
    marker = f"/{url_segment}/"
    if marker in cleaned:
        _, _, tail = cleaned.partition(marker)
        compact = tail.split("?", 1)[0].split("#", 1)[0].strip()
    else:
        compact = cleaned
    if not _QR_PATH_RE.fullmatch(compact):
        return None
    return compact


def extract_qr_compact_payload(raw_code: str) -> str | None:
    """Extract `{kv}.{token}.{sig}` from full verify URL, `/v/...` path, or compact code."""
    return _extract_compact_payload(raw_code, url_segment="v")


def extract_package_qr_compact_payload(raw_code: str) -> str | None:
    """Extract `{kv}.{token}.{sig}` from full package URL, `/p/...` path, or compact code."""
    return _extract_compact_payload(raw_code, url_segment="p")


def _parse_and_verify_with_prefix(
    settings: Settings,
    raw_code: str,
    *,
    prefix: str,
    url_segment: str,
) -> VerifiedQrCode | None:
    compact = _extract_compact_payload(raw_code, url_segment=url_segment)
    if compact is None:
        return None

    parts = compact.split(".")
    if len(parts) != 3:
        return None
    kv_b62, token, sig = parts

    try:
        kv = base62_decode_int(kv_b62)
    except ValueError:
        return None
    if kv <= 0:
        return None

    key_cfg = next((k for k in settings.qr_keys if k.kv == kv), None)
    if key_cfg is None or key_cfg.status == "COMPROMISED":
        return None

    expected_sig = _compute_hmac_signature(key_cfg.secret, prefix=prefix, kv=kv, token=token)
    if not hmac.compare_digest(sig, expected_sig):
        return None

    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return VerifiedQrCode(key_version=kv, token=token, token_hash=token_hash)


def parse_and_verify_qr_code(
    settings: Settings,
    raw_code: str,
) -> VerifiedQrCode | None:
    """Execute PRD §2.1 steps 1–4: pattern check, kv lookup, constant-time HMAC, SHA-256 hash."""
    return _parse_and_verify_with_prefix(settings, raw_code, prefix="pe1", url_segment="v")


def parse_and_verify_package_qr_code(
    settings: Settings,
    raw_code: str,
) -> VerifiedQrCode | None:
    """Verify a packaging QR (`/p/{kv}.{token}.{sig}` or compact `pkg1` token)."""
    return _parse_and_verify_with_prefix(settings, raw_code, prefix="pkg1", url_segment="p")


def normalize_b2b_qr_input(
    settings: Settings,
    raw_code: str,
) -> tuple[str, VerifiedQrCode | None]:
    """Normalize B2B QR scan input & enforce exact verify origin for full URLs (§0.6)."""
    cleaned = raw_code.strip()
    if not cleaned or len(cleaned) > 200:
        return cleaned, None

    lowered = cleaned.lower()
    if "://" in cleaned or lowered.startswith(("http:", "https:")):
        expected_prefix = f"{settings.public_verify_base_url.rstrip('/')}/v/".lower()
        if not lowered.startswith(expected_prefix):
            return cleaned, None
        compact = cleaned[len(expected_prefix) :].split("?", 1)[0].split("#", 1)[0].strip()
        verified = parse_and_verify_qr_code(settings, compact)
        return (compact if verified is not None else cleaned), verified

    verified = parse_and_verify_qr_code(settings, cleaned)
    if verified is not None:
        extracted = extract_qr_compact_payload(cleaned)
        return (extracted if extracted is not None else cleaned), verified
    return cleaned, None


def normalize_b2b_package_or_unit_qr_input(
    settings: Settings,
    raw_code: str,
) -> tuple[str, Literal["UNIT", "PACKAGE"] | None, VerifiedQrCode | None]:
    """Normalize B2B scan input for either a Unit QR (`/v/`) or a Package QR (`/p/`)."""
    cleaned = raw_code.strip()
    if not cleaned or len(cleaned) > 200:
        return cleaned, None, None

    lowered = cleaned.lower()
    base = settings.public_verify_base_url.rstrip("/")
    if "://" in cleaned or lowered.startswith(("http:", "https:")):
        if lowered.startswith(f"{base}/v/".lower()):
            compact = cleaned[len(f"{base}/v/") :].split("?", 1)[0].split("#", 1)[0].strip()
            verified = parse_and_verify_qr_code(settings, compact)
            if verified is not None:
                return compact, "UNIT", verified
            return cleaned, None, None
        if lowered.startswith(f"{base}/p/".lower()):
            compact = cleaned[len(f"{base}/p/") :].split("?", 1)[0].split("#", 1)[0].strip()
            verified = parse_and_verify_package_qr_code(settings, compact)
            if verified is not None:
                return compact, "PACKAGE", verified
            return cleaned, None, None
        return cleaned, None, None

    if "/p/" in cleaned:
        verified_pkg = parse_and_verify_package_qr_code(settings, cleaned)
        if verified_pkg is not None:
            extracted = extract_package_qr_compact_payload(cleaned)
            return (extracted if extracted is not None else cleaned), "PACKAGE", verified_pkg
        return cleaned, None, None

    verified_unit = parse_and_verify_qr_code(settings, cleaned)
    if verified_unit is not None:
        extracted = extract_qr_compact_payload(cleaned)
        return (extracted if extracted is not None else cleaned), "UNIT", verified_unit

    verified_pkg = parse_and_verify_package_qr_code(settings, cleaned)
    if verified_pkg is not None:
        extracted = extract_package_qr_compact_payload(cleaned)
        return (extracted if extracted is not None else cleaned), "PACKAGE", verified_pkg

    return cleaned, None, None
