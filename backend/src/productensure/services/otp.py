"""Shared Mobile OTP challenge engine & rate limiting matching PRD §2.4 and §7."""

import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from productensure.core.cache import CacheBackend
from productensure.core.config import Settings
from productensure.core.errors import AppError
from productensure.core.security import (
    constant_time_equals,
    hash_ip_prefix,
    hmac_sha256_hex,
    normalize_e164_phone,
)
from productensure.models.enums import OtpPurpose
from productensure.models.verification import OtpChallenge
from productensure.services.notifications import SMSProvider

OTP_EXPIRY_SECONDS = 300
OTP_RESEND_COOLDOWN_SECONDS = 60
OTP_MAX_ATTEMPTS = 3
OTP_PHONE_DAILY_LIMIT = 5
OTP_PREFIX_HOURLY_LIMIT = 20


@dataclass(frozen=True, slots=True)
class OtpDispatchResult:
    """Metadata returned after an OTP request is processed."""

    otp_request_id: uuid.UUID
    expires_in: int
    resend_after: int
    dev_otp: str | None = None


def _hash_otp_code(settings: Settings, *, phone_hash: str, code: str) -> str:
    return hmac_sha256_hex(settings, "phone", f"otp:{phone_hash}:{code}")


def hash_phone(settings: Settings, phone: str) -> str:
    """Compute peppered HMAC of normalized E.164 phone number."""
    return hmac_sha256_hex(settings, "phone", f"num:{phone}")


def issue_otp_challenge(
    db: Session,
    *,
    settings: Settings,
    cache: CacheBackend,
    sms_provider: SMSProvider,
    raw_phone: str,
    purpose: OtpPurpose,
    client_ip: str | None,
    send_sms: bool = True,
) -> OtpDispatchResult:
    """Validate cooldown/rate caps, persist OtpChallenge, and optionally send OTP SMS.

    When `send_sms=False` (e.g., AUTH_LOGIN for an unregistered phone), limits are still
    checked and a synthetic challenge UUID is returned so callers cannot enumerate users.
    """
    phone = normalize_e164_phone(raw_phone)
    p_hash = hash_phone(settings, phone)
    ip_hash = hash_ip_prefix(settings, client_ip)

    cooldown_key = f"otp:cooldown:{purpose.value}:{p_hash}"
    if cache.get(cooldown_key) is not None:
        raise AppError(
            "OTP_COOLDOWN",
            headers={"Retry-After": str(OTP_RESEND_COOLDOWN_SECONDS)},
        )

    daily_count, daily_ttl = cache.incr_with_ttl(
        f"otp:phone_day:{p_hash}", ttl_seconds=86400
    )
    if daily_count > OTP_PHONE_DAILY_LIMIT:
        raise AppError("OTP_RATE_LIMITED", headers={"Retry-After": str(daily_ttl)})

    prefix_count, prefix_ttl = cache.incr_with_ttl(
        f"otp:ip_hour:{ip_hash}", ttl_seconds=3600
    )
    if prefix_count > OTP_PREFIX_HOURLY_LIMIT:
        raise AppError("OTP_RATE_LIMITED", headers={"Retry-After": str(prefix_ttl)})

    cache.set(cooldown_key, "1", ttl_seconds=OTP_RESEND_COOLDOWN_SECONDS)

    if not send_sms:
        return OtpDispatchResult(
            otp_request_id=uuid.uuid4(),
            expires_in=OTP_EXPIRY_SECONDS,
            resend_after=OTP_RESEND_COOLDOWN_SECONDS,
            dev_otp=None,
        )

    now = datetime.now(UTC)
    code = f"{secrets.randbelow(1_000_000):06d}"
    challenge = OtpChallenge(
        id=uuid.uuid4(),
        phone_hash=p_hash,
        code_hash=_hash_otp_code(settings, phone_hash=p_hash, code=code),
        purpose=purpose,
        attempts=0,
        expires_at=now + timedelta(seconds=OTP_EXPIRY_SECONDS),
        last_sent_at=now,
        ip_prefix_hash=ip_hash,
        created_at=now,
    )
    db.add(challenge)
    db.flush()

    sms_provider.send_otp(phone=phone, code=code, purpose=purpose)

    return OtpDispatchResult(
        otp_request_id=challenge.id,
        expires_in=OTP_EXPIRY_SECONDS,
        resend_after=OTP_RESEND_COOLDOWN_SECONDS,
        dev_otp=code if settings.should_expose_dev_otp else None,
    )


def verify_and_consume_otp(
    db: Session,
    *,
    settings: Settings,
    purpose: OtpPurpose,
    otp_code: str,
    raw_phone: str | None = None,
    otp_request_id: uuid.UUID | None = None,
    mark_consumed: bool = True,
) -> OtpChallenge:
    """Verify OTP against challenge by request ID or latest unconsumed phone challenge."""
    challenge: OtpChallenge | None = None
    if otp_request_id is not None:
        challenge = db.execute(
            select(OtpChallenge)
            .where(
                OtpChallenge.id == otp_request_id,
                OtpChallenge.purpose == purpose,
            )
            .with_for_update()
        ).scalar_one_or_none()
    elif raw_phone is not None:
        phone = normalize_e164_phone(raw_phone)
        p_hash = hash_phone(settings, phone)
        challenge = db.execute(
            select(OtpChallenge)
            .where(
                OtpChallenge.phone_hash == p_hash,
                OtpChallenge.purpose == purpose,
                OtpChallenge.consumed_at.is_(None),
            )
            .order_by(OtpChallenge.created_at.desc(), OtpChallenge.id.desc())
            .limit(1)
            .with_for_update()
        ).scalar_one_or_none()

    if challenge is None:
        raise AppError("OTP_INVALID")

    if challenge.consumed_at is not None:
        raise AppError("OTP_ALREADY_USED")

    now = datetime.now(UTC)
    if challenge.expires_at <= now:
        raise AppError("OTP_EXPIRED")

    if challenge.attempts >= OTP_MAX_ATTEMPTS:
        raise AppError("OTP_ATTEMPTS_EXCEEDED")

    expected = _hash_otp_code(settings, phone_hash=challenge.phone_hash, code=otp_code.strip())
    if not constant_time_equals(challenge.code_hash, expected):
        challenge.attempts += 1
        db.flush()
        db.commit()
        if challenge.attempts >= OTP_MAX_ATTEMPTS:
            raise AppError("OTP_ATTEMPTS_EXCEEDED")
        raise AppError("OTP_INVALID")

    if mark_consumed:
        challenge.consumed_at = now
        db.flush()
    return challenge
