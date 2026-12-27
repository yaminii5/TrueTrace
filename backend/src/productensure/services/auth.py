"""Authentication, session rotation, OTP login, password reset, and company switching."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from productensure.core.cache import CacheBackend
from productensure.core.config import Settings
from productensure.core.errors import AppError
from productensure.core.security import (
    create_access_token,
    create_login_ticket,
    decode_login_ticket,
    generate_opaque_token,
    hash_ip_prefix,
    hash_password,
    hmac_sha256_hex,
    normalize_e164_phone,
    normalize_email,
    sha256_hex,
    validate_password_strength,
    verify_password,
)
from productensure.core.tenancy import invalidate_auth_cache
from productensure.models.auth import PasswordToken, RefreshToken, User
from productensure.models.enums import (
    ActorType,
    CompanyRole,
    CompanyStatus,
    CompanyType,
    OtpPurpose,
    PasswordTokenPurpose,
    PlatformRole,
    UserStatus,
)
from productensure.models.tenancy import Company, CompanyMember
from productensure.services.audit import record_audit_log
from productensure.services.notifications import EmailProvider, SMSProvider, expose_dev_url
from productensure.services.otp import (
    OtpDispatchResult,
    issue_otp_challenge,
    verify_and_consume_otp,
)

REFRESH_COOKIE_NAME = "pe_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth"
LOGIN_WINDOW_SECONDS = 900
LOGIN_MAX_ACCOUNT_FAILURES = 10
LOGIN_MAX_IP_FAILURES = 50
DUMMY_ARGON2_HASH = hash_password("ProductEnsureDummyTimingPad!2026")


@dataclass(frozen=True, slots=True)
class MembershipSummary:
    company_id: uuid.UUID
    company_name: str
    company_type: CompanyType
    company_status: CompanyStatus
    role: CompanyRole


@dataclass(frozen=True, slots=True)
class LoginOutcome:
    user: User
    memberships: list[MembershipSummary]
    session_type: str  # "TOKENS" | "SELECT_COMPANY"
    access_token: str | None = None
    expires_in: int | None = None
    raw_refresh_token: str | None = None
    login_ticket: str | None = None
    ticket_expires_in: int | None = None


def set_refresh_cookie(response: Response, settings: Settings, raw_token: str) -> None:
    """Attach `pe_refresh` cookie (`HttpOnly; SameSite=Strict; Path=/api/v1/auth`)."""
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=raw_token,
        max_age=settings.refresh_token_ttl_days * 86400,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )


def clear_refresh_cookie(response: Response, settings: Settings) -> None:
    """Expire `pe_refresh` cookie using identical attributes."""
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )


def _check_login_throttle(
    *,
    settings: Settings,
    cache: CacheBackend,
    account_identifier: str,
    client_ip: str | None,
) -> tuple[str, str]:
    acct_hash = hmac_sha256_hex(settings, "phone", f"acct:{account_identifier}")
    ip_hash = hash_ip_prefix(settings, client_ip)
    acct_key = f"login_fail:acct:{acct_hash}"
    ip_key = f"login_fail:ip:{ip_hash}"

    acct_raw = cache.get(acct_key)
    if acct_raw is not None and int(acct_raw) >= LOGIN_MAX_ACCOUNT_FAILURES:
        raise AppError(
            "LOGIN_THROTTLED",
            headers={"Retry-After": str(LOGIN_WINDOW_SECONDS)},
        )
    ip_raw = cache.get(ip_key)
    if ip_raw is not None and int(ip_raw) >= LOGIN_MAX_IP_FAILURES:
        raise AppError(
            "LOGIN_THROTTLED",
            headers={"Retry-After": str(LOGIN_WINDOW_SECONDS)},
        )
    return acct_key, ip_key


def _record_login_failure(*, cache: CacheBackend, acct_key: str, ip_key: str) -> None:
    cache.incr_with_ttl(acct_key, ttl_seconds=LOGIN_WINDOW_SECONDS)
    cache.incr_with_ttl(ip_key, ttl_seconds=LOGIN_WINDOW_SECONDS)


def load_user_memberships(db: Session, user_id: uuid.UUID) -> list[MembershipSummary]:
    """Fetch all company memberships for a user."""
    rows = db.execute(
        select(Company, CompanyMember)
        .join(CompanyMember, CompanyMember.company_id == Company.id)
        .where(CompanyMember.user_id == user_id)
        .order_by(Company.created_at.asc(), Company.id.asc())
    ).all()
    return [
        MembershipSummary(
            company_id=co.id,
            company_name=co.name,
            company_type=co.type,
            company_status=co.status,
            role=cm.role,
        )
        for co, cm in rows
    ]


def issue_session_for_scope(
    db: Session,
    *,
    settings: Settings,
    user: User,
    company_id: uuid.UUID | None,
    family_id: uuid.UUID | None = None,
) -> tuple[str, int, str]:
    """Mint access JWT + persisted RefreshToken row inside same or new family."""
    now = datetime.now(UTC)
    access_token, expires_in = create_access_token(
        settings,
        user_id=user.id,
        company_id=company_id,
        platform_role=user.platform_role.value,
    )
    raw_refresh = generate_opaque_token(32)
    refresh_row = RefreshToken(
        id=uuid.uuid4(),
        user_id=user.id,
        company_id=company_id,
        token_hash=sha256_hex(raw_refresh),
        family_id=family_id or uuid.uuid4(),
        expires_at=now + timedelta(days=settings.refresh_token_ttl_days),
        created_at=now,
    )
    db.add(refresh_row)
    db.flush()
    return access_token, expires_in, raw_refresh


def resolve_login_session(
    db: Session,
    *,
    settings: Settings,
    cache: CacheBackend,
    user: User,
) -> LoginOutcome:
    """Issue direct TOKENS or multi-company SELECT_COMPANY ticket after credential validation."""
    memberships = load_user_memberships(db, user.id)
    has_platform = user.platform_role != PlatformRole.NONE

    if len(memberships) == 0 and not has_platform:
        raise AppError("NO_MEMBERSHIP")

    if len(memberships) == 1 and not has_platform:
        target_cid: uuid.UUID | None = memberships[0].company_id
        access, exp, raw_refresh = issue_session_for_scope(
            db, settings=settings, user=user, company_id=target_cid
        )
        return LoginOutcome(
            user=user,
            memberships=memberships,
            session_type="TOKENS",
            access_token=access,
            expires_in=exp,
            raw_refresh_token=raw_refresh,
        )

    if len(memberships) == 0 and has_platform:
        access, exp, raw_refresh = issue_session_for_scope(
            db, settings=settings, user=user, company_id=None
        )
        return LoginOutcome(
            user=user,
            memberships=memberships,
            session_type="TOKENS",
            access_token=access,
            expires_in=exp,
            raw_refresh_token=raw_refresh,
        )

    ticket, jti, ttl = create_login_ticket(settings, user_id=user.id)
    cache.set(f"login_ticket:{jti}", str(user.id), ttl_seconds=ttl)
    return LoginOutcome(
        user=user,
        memberships=memberships,
        session_type="SELECT_COMPANY",
        login_ticket=ticket,
        ticket_expires_in=ttl,
    )


def login_with_password(
    db: Session,
    *,
    settings: Settings,
    cache: CacheBackend,
    email: str,
    password: str,
    client_ip: str | None,
) -> LoginOutcome:
    """Authenticate email + Argon2id password with throttling & constant errors (api-spec §1.1)."""
    norm_email = normalize_email(email)
    acct_key, ip_key = _check_login_throttle(
        settings=settings,
        cache=cache,
        account_identifier=norm_email,
        client_ip=client_ip,
    )

    user = db.execute(select(User).where(User.email == norm_email)).scalar_one_or_none()
    if user is None or user.password_hash is None:
        verify_password(DUMMY_ARGON2_HASH, password)
        _record_login_failure(cache=cache, acct_key=acct_key, ip_key=ip_key)
        raise AppError("INVALID_CREDENTIALS")

    if not verify_password(user.password_hash, password):
        _record_login_failure(cache=cache, acct_key=acct_key, ip_key=ip_key)
        raise AppError("INVALID_CREDENTIALS")

    # Suspension is revealed only after valid password verification (api-spec §1.1)
    if user.status == UserStatus.SUSPENDED:
        raise AppError("USER_SUSPENDED")
    if user.status != UserStatus.ACTIVE:
        raise AppError("INVALID_CREDENTIALS")

    cache.delete(acct_key)
    outcome = resolve_login_session(db, settings=settings, cache=cache, user=user)
    db.commit()
    return outcome


def request_login_otp(
    db: Session,
    *,
    settings: Settings,
    cache: CacheBackend,
    sms_provider: SMSProvider,
    raw_phone: str,
    client_ip: str | None,
) -> OtpDispatchResult:
    """Request login OTP identically whether or not phone is registered (api-spec §1.2)."""
    phone = normalize_e164_phone(raw_phone)
    user = db.execute(select(User).where(User.phone == phone)).scalar_one_or_none()
    can_send = user is not None and user.status in (UserStatus.ACTIVE, UserStatus.INVITED)
    result = issue_otp_challenge(
        db,
        settings=settings,
        cache=cache,
        sms_provider=sms_provider,
        raw_phone=phone,
        purpose=OtpPurpose.AUTH_LOGIN,
        client_ip=client_ip,
        send_sms=can_send,
    )
    db.commit()
    return result


def verify_login_otp(
    db: Session,
    *,
    settings: Settings,
    cache: CacheBackend,
    raw_phone: str,
    otp_code: str,
    client_ip: str | None,
) -> LoginOutcome:
    """Verify Mobile OTP, activating INVITED users on first OTP verify (api-spec §1.3)."""
    phone = normalize_e164_phone(raw_phone)
    acct_key, ip_key = _check_login_throttle(
        settings=settings,
        cache=cache,
        account_identifier=phone,
        client_ip=client_ip,
    )

    try:
        verify_and_consume_otp(
            db,
            settings=settings,
            purpose=OtpPurpose.AUTH_LOGIN,
            otp_code=otp_code,
            raw_phone=phone,
            mark_consumed=True,
        )
    except AppError as exc:
        if exc.code in ("OTP_INVALID", "OTP_ATTEMPTS_EXCEEDED"):
            _record_login_failure(cache=cache, acct_key=acct_key, ip_key=ip_key)
        raise

    user = db.execute(select(User).where(User.phone == phone)).scalar_one_or_none()
    if user is None:
        _record_login_failure(cache=cache, acct_key=acct_key, ip_key=ip_key)
        raise AppError("OTP_INVALID")

    if user.status == UserStatus.SUSPENDED:
        raise AppError("USER_SUSPENDED")

    if user.status == UserStatus.INVITED:
        user.status = UserStatus.ACTIVE
        db.flush()
        record_audit_log(
            db,
            actor_user_id=user.id,
            actor_type=ActorType.USER,
            company_id=None,
            action="USER_ACTIVATED_VIA_OTP",
            entity_type="user",
            entity_id=user.id,
            previous_value={"status": UserStatus.INVITED.value},
            new_value={"status": UserStatus.ACTIVE.value},
        )

    cache.delete(acct_key)
    outcome = resolve_login_session(db, settings=settings, cache=cache, user=user)
    db.commit()
    return outcome


def select_company_session(
    db: Session,
    *,
    settings: Settings,
    cache: CacheBackend,
    company_id: uuid.UUID | None,
    login_ticket: str | None,
    current_user_id: uuid.UUID | None,
    raw_refresh_cookie: str | None,
) -> tuple[str, int, str]:
    """Select active company (or platform mode) from single-use ticket or live session (§1.4)."""
    if login_ticket is not None:
        ticket_user_id, jti = decode_login_ticket(settings, login_ticket)
        cache_key = f"login_ticket:{jti}"
        stored = cache.get_and_delete(cache_key)
        if stored != str(ticket_user_id):
            raise AppError("LOGIN_TICKET_INVALID")
        user_id = ticket_user_id
    elif current_user_id is not None:
        user_id = current_user_id
    else:
        raise AppError("LOGIN_TICKET_INVALID")

    user = db.get(User, user_id)
    if user is None:
        raise AppError("LOGIN_TICKET_INVALID")
    if user.status == UserStatus.SUSPENDED:
        raise AppError("USER_SUSPENDED")
    if user.status != UserStatus.ACTIVE:
        raise AppError("LOGIN_TICKET_INVALID")

    if company_id is None:
        if user.platform_role == PlatformRole.NONE:
            raise AppError("NOT_A_MEMBER")
    else:
        member = db.execute(
            select(CompanyMember).where(
                CompanyMember.user_id == user.id,
                CompanyMember.company_id == company_id,
            )
        ).scalar_one_or_none()
        if member is None:
            raise AppError("NOT_A_MEMBER")

    # Revoke prior refresh family when switching live sessions
    if raw_refresh_cookie:
        prior = db.execute(
            select(RefreshToken)
            .where(
                RefreshToken.token_hash == sha256_hex(raw_refresh_cookie),
                RefreshToken.user_id == user.id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if prior is not None:
            db.execute(
                update(RefreshToken)
                .where(
                    RefreshToken.family_id == prior.family_id,
                    RefreshToken.revoked_at.is_(None),
                )
                .values(revoked_at=datetime.now(UTC))
            )

    access, exp, raw_refresh = issue_session_for_scope(
        db, settings=settings, user=user, company_id=company_id
    )
    db.commit()
    return access, exp, raw_refresh


def refresh_access_session(
    db: Session,
    *,
    settings: Settings,
    raw_refresh_cookie: str | None,
    origin_header: str | None,
) -> tuple[str, int, str]:
    """Rotate refresh token & revoke entire family if a revoked token is replayed (§1.5)."""
    if not origin_header or origin_header not in settings.allowed_b2b_origins:
        raise AppError("ORIGIN_REJECTED")
    if not raw_refresh_cookie:
        raise AppError("TOKEN_INVALID")

    now = datetime.now(UTC)
    token_row = db.execute(
        select(RefreshToken)
        .where(RefreshToken.token_hash == sha256_hex(raw_refresh_cookie))
        .with_for_update()
    ).scalar_one_or_none()

    if token_row is None:
        raise AppError("TOKEN_INVALID")

    if token_row.revoked_at is not None:
        # Refresh token reuse detected -> revoke entire family immediately (PRD §2.4).
        db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.family_id == token_row.family_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        db.commit()
        raise AppError("TOKEN_INVALID")

    if token_row.expires_at <= now:
        raise AppError("TOKEN_INVALID")

    user = db.get(User, token_row.user_id)
    if user is None or user.status != UserStatus.ACTIVE:
        token_row.revoked_at = now
        db.commit()
        code = (
            "USER_SUSPENDED"
            if user and user.status == UserStatus.SUSPENDED
            else "TOKEN_INVALID"
        )
        raise AppError(code)

    if token_row.company_id is not None:
        member = db.execute(
            select(CompanyMember).where(
                CompanyMember.user_id == user.id,
                CompanyMember.company_id == token_row.company_id,
            )
        ).scalar_one_or_none()
        if member is None:
            token_row.revoked_at = now
            db.commit()
            raise AppError("NOT_A_MEMBER")

    token_row.revoked_at = now
    access, exp, new_raw_refresh = issue_session_for_scope(
        db,
        settings=settings,
        user=user,
        company_id=token_row.company_id,
        family_id=token_row.family_id,
    )
    db.commit()
    return access, exp, new_raw_refresh


def logout_session(db: Session, *, raw_refresh_cookie: str | None) -> None:
    """Revoke entire refresh token family on logout (§1.6)."""
    if not raw_refresh_cookie:
        return
    token_row = db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == sha256_hex(raw_refresh_cookie))
    ).scalar_one_or_none()
    if token_row is None:
        return
    now = datetime.now(UTC)
    db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.family_id == token_row.family_id,
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    db.commit()


def create_password_token(
    db: Session,
    *,
    settings: Settings,
    user_id: uuid.UUID,
    purpose: PasswordTokenPurpose,
) -> str:
    """Persist single-use reset (1h) or invite (7d) token hash and return raw opaque token."""
    ttl = timedelta(days=7) if purpose == PasswordTokenPurpose.INVITE else timedelta(hours=1)
    now = datetime.now(UTC)
    raw = generate_opaque_token(32)
    db.add(
        PasswordToken(
            id=uuid.uuid4(),
            user_id=user_id,
            token_hash=sha256_hex(raw),
            purpose=purpose,
            expires_at=now + ttl,
            created_at=now,
        )
    )
    db.flush()
    return raw


def issue_invite_link(
    db: Session,
    *,
    settings: Settings,
    email_provider: EmailProvider,
    user_id: uuid.UUID,
    email: str,
) -> str | None:
    """Mint 7-day INVITE token, send invite URL, and return dev preview URL when enabled."""
    raw_tok = create_password_token(
        db, settings=settings, user_id=user_id, purpose=PasswordTokenPurpose.INVITE
    )
    invite_url = f"{settings.public_app_base_url}/reset-password?token={raw_tok}"
    email_provider.send_invite(email=email, invite_url=invite_url)
    return expose_dev_url(settings, email_provider, invite_url)


def request_password_reset(
    db: Session,
    *,
    settings: Settings,
    cache: CacheBackend,
    email_provider: EmailProvider,
    email: str,
    client_ip: str | None,
) -> None:
    """Initiate password reset unconditionally returning 202 (§1.7)."""
    ip_hash = hash_ip_prefix(settings, client_ip)
    count, ttl = cache.incr_with_ttl(f"pw_forgot:{ip_hash}", ttl_seconds=3600)
    if count > 20:
        raise AppError("RATE_LIMITED", headers={"Retry-After": str(ttl)})

    norm_email = normalize_email(email)
    user = db.execute(select(User).where(User.email == norm_email)).scalar_one_or_none()
    if user is not None and user.status in (UserStatus.ACTIVE, UserStatus.INVITED):
        raw_token = create_password_token(
            db, settings=settings, user_id=user.id, purpose=PasswordTokenPurpose.RESET
        )
        reset_url = f"{settings.public_app_base_url}/reset-password?token={raw_token}"
        email_provider.send_password_reset(email=norm_email, reset_url=reset_url)
        db.commit()


def reset_password_with_token(
    db: Session,
    *,
    settings: Settings,
    cache: CacheBackend,
    raw_token: str,
    new_password: str,
) -> None:
    """Consume single-use INVITE or RESET token, set password, and activate INVITED user (§1.8)."""
    validate_password_strength(new_password, settings)
    now = datetime.now(UTC)
    tok = db.execute(
        select(PasswordToken)
        .where(PasswordToken.token_hash == sha256_hex(raw_token))
        .with_for_update()
    ).scalar_one_or_none()
    if tok is None or tok.used_at is not None or tok.expires_at <= now:
        raise AppError("RESET_TOKEN_INVALID")

    user = db.get(User, tok.user_id)
    if user is None or user.status == UserStatus.SUSPENDED:
        raise AppError("RESET_TOKEN_INVALID")

    user.password_hash = hash_password(new_password)
    if tok.purpose == PasswordTokenPurpose.INVITE and user.status == UserStatus.INVITED:
        user.status = UserStatus.ACTIVE
    tok.used_at = now

    # Revoke active refresh sessions after password reset
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    db.commit()
    invalidate_auth_cache(cache, user_id=user.id, company_id=None)
