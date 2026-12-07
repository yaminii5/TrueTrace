"""Cryptographic QR code generation & constant-time verification helpers (PRD §2.1)."""

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass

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


def compute_qr_signature(secret: str, *, kv: int, token: str) -> str:
    """Compute Base62-encoded first 128 bits of HMAC-SHA256 over `pe1|{kv}|{token}`."""
    msg = f"pe1|{kv}|{token}".encode()
    digest = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).digest()
    first_128 = int.from_bytes(digest[:16], "big")
    # Zero-left-pad Base62 representation to fixed 22 chars so lengths stay uniform
    return base62_encode_int(first_128).rjust(22, "0")


def generate_qr_token_and_url(
    settings: Settings,
) -> tuple[str, str, int, str]:
    """Generate new `(token, token_hash, key_version, full_verify_url)` using ACTIVE QR key."""
    active_keys = [k for k in settings.qr_keys if k.status == "ACTIVE"]
    if not active_keys:
        raise RuntimeError("No ACTIVE QR signing key configured in QR_KEYS_JSON")
    active = active_keys[0]
    raw_128 = int.from_bytes(secrets.token_bytes(16), "big")
    token = base62_encode_int(raw_128).rjust(22, "0")
    sig = compute_qr_signature(active.secret, kv=active.kv, token=token)
    kv_b62 = base62_encode_int(active.kv)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    base = settings.public_verify_base_url.rstrip("/")
    return token, token_hash, active.kv, f"{base}/v/{kv_b62}.{token}.{sig}"


def extract_qr_compact_payload(raw_code: str) -> str | None:
    """Extract `{kv}.{token}.{sig}` from full verify URL, `/v/...` path, or compact code."""
    cleaned = raw_code.strip()
    if not cleaned or len(cleaned) > 256:
        return None
    if "/v/" in cleaned:
        _, _, tail = cleaned.partition("/v/")
        compact = tail.split("?", 1)[0].split("#", 1)[0].strip()
    else:
        compact = cleaned
    if not _QR_PATH_RE.fullmatch(compact):
        return None
    return compact


def parse_and_verify_qr_code(
    settings: Settings,
    raw_code: str,
) -> VerifiedQrCode | None:
    """Execute PRD §2.1 steps 1–4: pattern check, kv lookup, constant-time HMAC, SHA-256 hash."""
    compact = extract_qr_compact_payload(raw_code)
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
    if key_cfg is None:
        return None

    expected_sig = compute_qr_signature(key_cfg.secret, kv=kv, token=token)
    if not hmac.compare_digest(sig, expected_sig):
        return None

    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return VerifiedQrCode(key_version=kv, token=token, token_hash=token_hash)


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
