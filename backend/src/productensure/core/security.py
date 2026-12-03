"""Cryptographic, password policy, JWT, E.164/GSTIN, and IP prefix utilities."""

import hashlib
import hmac
import ipaddress
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from jwt import InvalidTokenError

from productensure.core.config import BACKEND_DIR, Settings, get_settings
from productensure.core.errors import AppError

E164_REGEX = re.compile(r"^\+[1-9][0-9]{6,14}$")
GSTIN_REGEX = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$")
MIN_PASSWORD_LENGTH = 12

_ph = PasswordHasher()


def sha256_hex(raw_value: str) -> str:
    """Return lowercase hex SHA-256 digest of a raw string."""
    return hashlib.sha256(raw_value.encode("utf-8")).hexdigest()


def hmac_sha256_hex(settings: Settings, purpose: str, value: str) -> str:
    """Compute keyed HMAC-SHA256 digest using purpose-specific configured pepper."""
    secret = settings.hmac_peppers.get(purpose) or f"{settings.jwt_secret}:{purpose}"
    return hmac.new(secret.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    """Constant-time string comparison."""
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def generate_opaque_token(nbytes: int = 32) -> str:
    """Generate a high-entropy URL-safe opaque token."""
    return secrets.token_urlsafe(nbytes)


def normalize_e164_phone(raw_phone: str) -> str:
    """Validate and normalize E.164 mobile number."""
    cleaned = raw_phone.strip()
    if not E164_REGEX.match(cleaned):
        raise AppError(
            "VALIDATION_FAILED",
            detail="Phone number must be valid E.164 format (e.g. +919876543210).",
            errors=[{"field": "phone", "message": "Invalid E.164 phone number."}],
        )
    return cleaned


def normalize_gstin(raw_gstin: str | None) -> str | None:
    """Normalize and validate optional 15-character Indian GSTIN."""
    if raw_gstin is None:
        return None
    cleaned = raw_gstin.strip().upper()
    if not cleaned:
        return None
    if not GSTIN_REGEX.match(cleaned):
        raise AppError(
            "VALIDATION_FAILED",
            detail="GSTIN must be 15 alphanumeric characters in valid format.",
            errors=[{"field": "gstin", "message": "Invalid 15-character GSTIN format."}],
        )
    return cleaned


def normalize_email(raw_email: str) -> str:
    """Trim and lowercase email for canonical matching."""
    return raw_email.strip().lower()


def extract_ip_prefix(client_ip: str | None) -> str:
    """Normalize client IP into /24 (IPv4) or /48 (IPv6) network CIDR without storing raw IP."""
    if not client_ip:
        return "0.0.0.0/24"
    try:
        addr = ipaddress.ip_address(client_ip.strip())
    except ValueError:
        return "0.0.0.0/24"
    if isinstance(addr, ipaddress.IPv4Address):
        net = ipaddress.ip_network(f"{addr}/24", strict=False)
    else:
        net = ipaddress.ip_network(f"{addr}/48", strict=False)
    return str(net)


def hash_ip_prefix(settings: Settings, client_ip: str | None) -> str:
    """Return peppered HMAC-SHA256 of IP prefix (/24 or /48)."""
    prefix = extract_ip_prefix(client_ip)
    return hmac_sha256_hex(settings, "ip_prefix", prefix)


@lru_cache(maxsize=4)
def _load_breached_passwords(path_str: str) -> frozenset[str]:
    path = BACKEND_DIR / path_str if not path_str.startswith(("/", "\\")) else None
    target = path if path is not None else (BACKEND_DIR / path_str)
    if not target.exists():
        return frozenset()
    words = {
        line.strip().lower()
        for line in target.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    return frozenset(words)


def validate_password_strength(password: str, settings: Settings | None = None) -> None:
    """Enforce >= 12 char length and reject known breached passwords (PRD §2.4)."""
    cfg = settings or get_settings()
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AppError(
            "PASSWORD_TOO_WEAK",
            detail=f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.",
        )
    breached = _load_breached_passwords(cfg.breached_passwords_path)
    if password.strip().lower() in breached:
        raise AppError(
            "PASSWORD_TOO_WEAK",
            detail="This password appears in a known breached-password list; choose another.",
        )


def hash_password(password: str) -> str:
    """Hash password with Argon2id."""
    return _ph.hash(password)


def verify_password(password_hash: str, plain_password: str) -> bool:
    """Verify Argon2id password hash safely."""
    try:
        return _ph.verify(password_hash, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def create_access_token(
    settings: Settings,
    *,
    user_id: uuid.UUID,
    company_id: uuid.UUID | None,
    platform_role: str,
) -> tuple[str, int]:
    """Mint 15-minute access JWT with {sub, cid, prole, jti, exp} and NO company-role claim."""
    now = datetime.now(UTC)
    ttl = settings.jwt_access_ttl_seconds
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "cid": str(company_id) if company_id is not None else None,
        "prole": platform_role,
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl)).timestamp()),
        "token_use": "access",
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm="HS256")
    return token, ttl


def decode_access_token(settings: Settings, token: str) -> dict[str, Any]:
    """Decode and validate an access JWT."""
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    except InvalidTokenError as exc:
        raise AppError("TOKEN_INVALID") from exc
    if payload.get("token_use") != "access" or not payload.get("sub"):
        raise AppError("TOKEN_INVALID")
    return dict(payload)


def create_login_ticket(settings: Settings, *, user_id: uuid.UUID) -> tuple[str, uuid.UUID, int]:
    """Mint single-use 5-minute login ticket JWT for multi-company selection."""
    now = datetime.now(UTC)
    ttl = settings.login_ticket_ttl_seconds
    jti = uuid.uuid4()
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "jti": str(jti),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl)).timestamp()),
        "token_use": "login_ticket",
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm="HS256")
    return token, jti, ttl


def decode_login_ticket(settings: Settings, ticket: str) -> tuple[uuid.UUID, uuid.UUID]:
    """Decode and validate a login ticket JWT."""
    try:
        payload = jwt.decode(ticket, settings.jwt_secret, algorithms=["HS256"])
    except InvalidTokenError as exc:
        raise AppError("LOGIN_TICKET_INVALID") from exc
    if payload.get("token_use") != "login_ticket":
        raise AppError("LOGIN_TICKET_INVALID")
    try:
        user_id = uuid.UUID(str(payload["sub"]))
        jti = uuid.UUID(str(payload["jti"]))
    except (KeyError, ValueError) as exc:
        raise AppError("LOGIN_TICKET_INVALID") from exc
    return user_id, jti
