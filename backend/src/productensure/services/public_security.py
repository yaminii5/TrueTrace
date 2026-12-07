"""Public verification security primitives: Origin check, pe_device, scan nonces, GeoIP."""

import hashlib
import hmac
import ipaddress
import json
import math
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from fastapi import Request, Response
from prometheus_client import Counter
from sqlalchemy.orm import Session

from productensure.core.config import BACKEND_DIR, Settings
from productensure.core.errors import AppError
from productensure.core.security import hmac_sha256_hex
from productensure.models.enums import LocationSource, ScanResult
from productensure.repositories.verify_repo import VerifyRepository

PE_DEVICE_COOKIE = "pe_device"
NONCE_TTL_SECONDS = 600
NONCE_FUTURE_SKEW_SECONDS = 300
DEVICE_COOKIE_MAX_AGE_SECONDS = 31536000
BEACON_REPLAY_ALARM_PER_MIN = 50

VERIFY_INVALID_ALARM_TOTAL = Counter(
    "productensure_verify_invalid_alarm_total",
    "Total invalid QR attempt bursts exceeding per-IP alarm threshold on public verify endpoints.",
)
VERIFY_BEACON_REPLAY_ALARM_TOTAL = Counter(
    "productensure_verify_beacon_replay_alarm_total",
    "Total repeated beacon nonce replay bursts exceeding 50/min/IP.",
)


@dataclass(frozen=True, slots=True)
class VerifiedNonce:
    """Decoded and HMAC-verified scan nonce extracted from POST /api/v1/scan-events."""

    nkv: int
    subject: str
    result_shown: ScanResult
    issued_at: int


@dataclass(frozen=True, slots=True)
class GeoRegionResult:
    """Approximate region metadata derived from offline GeoIP2 without storing raw IP."""

    region_code: str | None
    region_lat: Decimal | None
    region_long: Decimal | None
    location_source: LocationSource | None


def enforce_verify_origin(request: Request, settings: Settings) -> None:
    """Enforce exact Verify Origin + Sec-Fetch-Site same-origin check (api-spec §10)."""
    origin_raw = (request.headers.get("origin") or "").strip()
    sec_fetch_raw = (request.headers.get("sec-fetch-site") or "").strip().lower()
    expected_origin = settings.verify_origin.strip().rstrip("/").lower()

    if not origin_raw and not sec_fetch_raw:
        raise AppError("ORIGIN_REJECTED")
    if origin_raw and origin_raw.rstrip("/").lower() != expected_origin:
        raise AppError("ORIGIN_REJECTED")
    if sec_fetch_raw and sec_fetch_raw != "same-origin":
        raise AppError("ORIGIN_REJECTED")


def extract_client_ip(request: Request) -> str | None:
    """Return remote IP address from connection peer cleanly without trusting arbitrary headers."""
    return request.client.host if request.client else None


def _sign_device_id(settings: Settings, device_id: str) -> str:
    return hmac_sha256_hex(settings, "cookie", f"pe_device:{device_id}")[:32]


def parse_and_hash_device_cookie(settings: Settings, raw_cookie: str | None) -> str | None:
    """Validate server-issued `pe_device` cookie and return its peppered HMAC hash."""
    if not raw_cookie:
        return None
    cleaned = raw_cookie.strip()
    parts = cleaned.split(".")
    if len(parts) != 2:
        return None
    device_id, sig = parts
    if len(device_id) != 32 or len(sig) != 32:
        return None
    expected_sig = _sign_device_id(settings, device_id)
    if not hmac.compare_digest(sig, expected_sig):
        return None
    return hmac_sha256_hex(settings, "device", f"dev:{device_id}")


def mint_device_cookie_value(settings: Settings) -> tuple[str, str]:
    """Generate `(cookie_value, device_id_hash)` for a new server-issued `pe_device` ID."""
    device_id = secrets.token_hex(16)
    sig = _sign_device_id(settings, device_id)
    cookie_val = f"{device_id}.{sig}"
    device_hash = hmac_sha256_hex(settings, "device", f"dev:{device_id}")
    return cookie_val, device_hash


def attach_device_cookie(response: Response, settings: Settings, cookie_val: str) -> None:
    """Attach `pe_device` cookie matching PRD §5.5 (`HttpOnly; SameSite=Lax; Path=/; 1y`)."""
    response.set_cookie(
        key=PE_DEVICE_COOKIE,
        value=cookie_val,
        max_age=DEVICE_COOKIE_MAX_AGE_SECONDS,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def _sign_nonce_body(secret: str, body: str) -> str:
    return hmac.new(secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def issue_scan_nonce(
    settings: Settings,
    *,
    subject: str,
    result_shown: ScanResult,
    now: datetime | None = None,
) -> str:
    """Mint a signed 10-minute single-use scan nonce using the active nonce key (PRD §5.6)."""
    active_keys = [k for k in settings.nonce_keys if k.status == "ACTIVE"]
    if not active_keys:
        raise RuntimeError("No ACTIVE nonce signing key configured in NONCE_KEYS_JSON")
    key = active_keys[0]
    ts = int((now or datetime.now(UTC)).timestamp())
    rand_hex = secrets.token_hex(16)
    body = f"pe2|{key.nkv}|{subject}|{result_shown.value}|{ts}|{rand_hex}"
    sig = _sign_nonce_body(key.secret, body)
    return f"{body}.{sig}"


def verify_scan_nonce(
    settings: Settings,
    raw_nonce: str,
    *,
    now: datetime | None = None,
) -> VerifiedNonce:
    """Validate nonce structure, key version, constant-time HMAC & 10-min TTL (§10.3)."""
    cleaned = raw_nonce.strip()
    body, sep, sig = cleaned.rpartition(".")
    if not sep or len(sig) != 32:
        raise AppError("INVALID_NONCE")

    parts = body.split("|")
    if len(parts) != 6 or parts[0] != "pe2":
        raise AppError("INVALID_NONCE")
    _prefix, nkv_str, subject, result_str, ts_str, rand_hex = parts
    if not subject or len(rand_hex) != 32:
        raise AppError("INVALID_NONCE")

    try:
        nkv = int(nkv_str)
        issued_at = int(ts_str)
        result_shown = ScanResult(result_str)
    except ValueError as exc:
        raise AppError("INVALID_NONCE") from exc

    key_cfg = next((k for k in settings.nonce_keys if k.nkv == nkv), None)
    if key_cfg is None:
        raise AppError("INVALID_NONCE")

    expected_sig = _sign_nonce_body(key_cfg.secret, body)
    if not hmac.compare_digest(sig, expected_sig):
        raise AppError("INVALID_NONCE")

    now_ts = int((now or datetime.now(UTC)).timestamp())
    if (now_ts - issued_at) > NONCE_TTL_SECONDS or (issued_at - now_ts) > NONCE_FUTURE_SKEW_SECONDS:
        raise AppError("INVALID_NONCE")

    return VerifiedNonce(
        nkv=nkv,
        subject=subject,
        result_shown=result_shown,
        issued_at=issued_at,
    )


def _resolve_backend_path(path_str: str) -> Path:
    path = Path(path_str)
    return path if path.is_absolute() else BACKEND_DIR / path


@lru_cache(maxsize=4)
def _load_bot_patterns(path_str: str) -> tuple[str, ...]:
    target = _resolve_backend_path(path_str)
    if not target.exists():
        return ()
    items = json.loads(target.read_text(encoding="utf-8"))
    return tuple(str(item).strip().lower() for item in items if str(item).strip())


@lru_cache(maxsize=4)
def _load_datacenter_networks(
    path_str: str,
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    target = _resolve_backend_path(path_str)
    if not target.exists():
        return ()
    items = json.loads(target.read_text(encoding="utf-8"))
    nets: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for raw in items:
        try:
            nets.append(ipaddress.ip_network(str(raw).strip(), strict=False))
        except ValueError:
            continue
    return tuple(nets)


def is_bot_user_agent(settings: Settings, user_agent: str | None) -> bool:
    """Return True if request User-Agent matches configured bot/preview patterns."""
    if not user_agent:
        return False
    lowered = user_agent.lower()
    return any(pat in lowered for pat in _load_bot_patterns(settings.bot_ua_patterns_path))


def is_datacenter_ip(settings: Settings, client_ip: str | None) -> bool:
    """Return True if remote IP belongs to a configured datacenter/cloud CIDR range."""
    if not client_ip:
        return False
    try:
        addr = ipaddress.ip_address(client_ip.strip())
    except ValueError:
        return False
    for net in _load_datacenter_networks(settings.datacenter_cidrs_path):
        if addr.version == net.version and addr in net:
            return True
    return False


@lru_cache(maxsize=2)
def _open_geoip_reader(path_str: str) -> object | None:
    target = _resolve_backend_path(path_str)
    if not target.exists():
        return None
    try:
        import geoip2.database

        return geoip2.database.Reader(str(target))
    except Exception:
        return None


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * (math.sin(dl / 2) ** 2)
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def lookup_coarse_region(
    db: Session,
    *,
    settings: Settings,
    client_ip: str | None,
) -> GeoRegionResult:
    """Map client IP to nearest `RegionCentroid` via offline GeoLite2 (never stores raw IP)."""
    if not client_ip:
        return GeoRegionResult(None, None, None, None)

    reader = _open_geoip_reader(settings.geoip_db_path)
    if reader is None:
        return GeoRegionResult(None, None, None, None)

    try:
        resp = reader.city(client_ip.strip())  # type: ignore[attr-defined]
        lat_raw = resp.location.latitude
        lon_raw = resp.location.longitude
    except Exception:
        return GeoRegionResult(None, None, None, None)

    if lat_raw is None or lon_raw is None:
        return GeoRegionResult(None, None, None, None)

    centroids = VerifyRepository.list_region_centroids(db)
    if not centroids:
        return GeoRegionResult(None, None, None, None)

    best = min(
        centroids,
        key=lambda c: _haversine_km(float(lat_raw), float(lon_raw), float(c.lat), float(c.long)),
    )
    return GeoRegionResult(
        region_code=best.region_code,
        region_lat=Decimal(f"{float(best.lat):.1f}"),
        region_long=Decimal(f"{float(best.long):.1f}"),
        location_source=LocationSource.IP,
    )
