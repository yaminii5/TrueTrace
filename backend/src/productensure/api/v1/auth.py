"""Authentication & current-context routes (api-spec.md §1.1–1.10)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Header, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from productensure.core.cache import CacheBackend, get_cache_backend
from productensure.core.config import Settings, get_settings
from productensure.core.database import get_db
from productensure.core.errors import AppError
from productensure.core.security import decode_access_token
from productensure.core.tenancy import (
    AuthenticatedActor,
    TenantContext,
    get_current_user,
    require_company_allow_suspended,
)
from productensure.repositories.tenancy_repo import MemberRepository
from productensure.schemas.auth import (
    AccessTokenResponse,
    ActiveCompanySummary,
    CurrentCompanyResponse,
    ForgotPasswordRequest,
    LoginResponse,
    MembershipItem,
    MeResponse,
    OtpRequestPayload,
    OtpRequestResponse,
    OtpVerifyRequest,
    PasswordLoginRequest,
    ResetPasswordRequest,
    SelectCompanyRequest,
    SelectCompanySession,
    TokenSession,
    UserSummary,
)
from productensure.services.auth import (
    REFRESH_COOKIE_NAME,
    LoginOutcome,
    clear_refresh_cookie,
    load_user_memberships,
    login_with_password,
    logout_session,
    refresh_access_session,
    request_login_otp,
    request_password_reset,
    reset_password_with_token,
    select_company_session,
    set_refresh_cookie,
    verify_login_otp,
)
from productensure.services.notifications import (
    EmailProvider,
    SMSProvider,
    get_email_provider,
    get_sms_provider,
)

router = APIRouter(prefix="/auth", tags=["auth"])
root_auth_router = APIRouter(tags=["auth"])
_optional_bearer = HTTPBearer(auto_error=False)


def build_login_response(
    outcome: LoginOutcome, response: Response, settings: Settings
) -> LoginResponse:
    """Convert LoginOutcome to API LoginResponse and attach pe_refresh cookie when TOKENS."""
    session: TokenSession | SelectCompanySession
    if outcome.session_type == "TOKENS":
        assert outcome.access_token is not None
        assert outcome.expires_in is not None
        assert outcome.raw_refresh_token is not None
        set_refresh_cookie(response, settings, outcome.raw_refresh_token)
        session = TokenSession(
            access_token=outcome.access_token,
            expires_in=outcome.expires_in,
        )
    else:
        assert outcome.login_ticket is not None
        assert outcome.ticket_expires_in is not None
        session = SelectCompanySession(
            login_ticket=outcome.login_ticket,
            ticket_expires_in=outcome.ticket_expires_in,
        )

    return LoginResponse(
        user=UserSummary(
            id=outcome.user.id,
            email=outcome.user.email,
            phone=outcome.user.phone,
            platform_role=outcome.user.platform_role,
        ),
        memberships=[
            MembershipItem(
                company_id=m.company_id,
                company_name=m.company_name,
                company_type=m.company_type,
                role=m.role,
            )
            for m in outcome.memberships
        ],
        session=session,
    )


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.post("/login", response_model=LoginResponse)
def auth_login(
    body: PasswordLoginRequest,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> LoginResponse:
    """Email + Argon2id password login (§1.1)."""
    outcome = login_with_password(
        db,
        settings=settings,
        cache=cache,
        email=body.email,
        password=body.password,
        client_ip=_client_ip(request),
    )
    return build_login_response(outcome, response, settings)


@router.post("/otp/request", response_model=OtpRequestResponse, status_code=202)
def auth_otp_request(
    body: OtpRequestPayload,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
    sms_provider: Annotated[SMSProvider, Depends(get_sms_provider)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> OtpRequestResponse:
    """Request Mobile OTP login code identically regardless of registration (§1.2)."""
    res = request_login_otp(
        db,
        settings=settings,
        cache=cache,
        sms_provider=sms_provider,
        raw_phone=body.phone,
        client_ip=_client_ip(request),
    )
    return OtpRequestResponse(
        otp_request_id=res.otp_request_id,
        expires_in=res.expires_in,
        resend_after=res.resend_after,
        dev_otp=res.dev_otp,
    )


@router.post("/otp/verify", response_model=LoginResponse)
def auth_otp_verify(
    body: OtpVerifyRequest,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> LoginResponse:
    """Verify Mobile OTP and activate INVITED user on first login (§1.3)."""
    outcome = verify_login_otp(
        db,
        settings=settings,
        cache=cache,
        raw_phone=body.phone,
        otp_code=body.otp,
        client_ip=_client_ip(request),
    )
    return build_login_response(outcome, response, settings)


@router.post("/select-company", response_model=AccessTokenResponse)
def auth_select_company(
    body: SelectCompanyRequest,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
    settings: Annotated[Settings, Depends(get_settings)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_optional_bearer)],
    pe_refresh: Annotated[str | None, Cookie(alias=REFRESH_COOKIE_NAME)] = None,
) -> AccessTokenResponse:
    """Select active company or platform mode from login_ticket or active token (§1.4)."""
    current_user_id: uuid.UUID | None = None
    if body.login_ticket is None:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise AppError("LOGIN_TICKET_INVALID")
        payload = decode_access_token(settings, credentials.credentials)
        try:
            current_user_id = uuid.UUID(str(payload["sub"]))
        except ValueError as exc:
            raise AppError("TOKEN_INVALID") from exc

    access, exp, raw_refresh = select_company_session(
        db,
        settings=settings,
        cache=cache,
        company_id=body.company_id,
        login_ticket=body.login_ticket,
        current_user_id=current_user_id,
        raw_refresh_cookie=pe_refresh,
    )
    set_refresh_cookie(response, settings, raw_refresh)
    return AccessTokenResponse(access_token=access, expires_in=exp)


@router.post("/refresh", response_model=AccessTokenResponse)
def auth_refresh(
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    origin: Annotated[str | None, Header()] = None,
    pe_refresh: Annotated[str | None, Cookie(alias=REFRESH_COOKIE_NAME)] = None,
) -> AccessTokenResponse:
    """Rotate refresh cookie and issue new short-lived access token (§1.5)."""
    access, exp, new_refresh = refresh_access_session(
        db,
        settings=settings,
        raw_refresh_cookie=pe_refresh,
        origin_header=origin,
    )
    set_refresh_cookie(response, settings, new_refresh)
    return AccessTokenResponse(access_token=access, expires_in=exp)


@router.post("/logout", status_code=204)
def auth_logout(
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    pe_refresh: Annotated[str | None, Cookie(alias=REFRESH_COOKIE_NAME)] = None,
) -> Response:
    """Revoke refresh token family and clear pe_refresh cookie (§1.6)."""
    logout_session(db, raw_refresh_cookie=pe_refresh)
    out = Response(status_code=204)
    clear_refresh_cookie(out, settings)
    return out


@router.post("/password/forgot", status_code=202)
def auth_password_forgot(
    body: ForgotPasswordRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
    email_provider: Annotated[EmailProvider, Depends(get_email_provider)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, str]:
    """Send password reset email unconditionally returning 202 (§1.7)."""
    request_password_reset(
        db,
        settings=settings,
        cache=cache,
        email_provider=email_provider,
        email=body.email,
        client_ip=_client_ip(request),
    )
    return {"status": "accepted"}


@router.post("/password/reset", status_code=204)
def auth_password_reset(
    body: ResetPasswordRequest,
    db: Annotated[Session, Depends(get_db)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    """Reset password (or activate INVITE token) with policy enforcement (§1.8)."""
    reset_password_with_token(
        db,
        settings=settings,
        cache=cache,
        raw_token=body.token,
        new_password=body.new_password,
    )
    return Response(status_code=204)


@root_auth_router.get("/me", response_model=MeResponse)
def get_me(
    actor: Annotated[AuthenticatedActor, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> MeResponse:
    """Return authenticated user, memberships & optional active company summary (allowed if suspended, §1.9)."""
    active_company: ActiveCompanySummary | None = None
    if (
        actor.company_id is not None
        and actor.company_name is not None
        and actor.company_type is not None
        and actor.company_status is not None
        and actor.company_role is not None
    ):
        active_company = ActiveCompanySummary(
            id=actor.company_id,
            name=actor.company_name,
            type=actor.company_type,
            status=actor.company_status,
            role=actor.company_role,
        )
    memberships = load_user_memberships(db, actor.user_id)
    return MeResponse(
        user=UserSummary(
            id=actor.user_id,
            email=actor.email,
            phone=actor.phone,
            platform_role=actor.platform_role,
        ),
        active_company=active_company,
        memberships=[
            MembershipItem(
                company_id=m.company_id,
                company_name=m.company_name,
                company_type=m.company_type,
                role=m.role,
            )
            for m in memberships
        ],
    )


@root_auth_router.get("/companies/current", response_model=CurrentCompanyResponse)
def get_current_company(
    actor: Annotated[AuthenticatedActor, Depends(require_company_allow_suspended)],
    db: Annotated[Session, Depends(get_db)],
) -> CurrentCompanyResponse:
    """Return full active company details (allowed when company is suspended, §1.10)."""
    assert (
        actor.company_id is not None
        and actor.company_type is not None
        and actor.company_role is not None
    )
    ctx = TenantContext(
        user_id=actor.user_id,
        company_id=actor.company_id,
        company_type=actor.company_type,
        company_role=actor.company_role,
    )
    company = MemberRepository.get_company(db, ctx)
    if company is None:
        raise AppError("NOT_FOUND")
    return CurrentCompanyResponse(
        id=company.id,
        name=company.name,
        type=company.type,
        gstin=company.gstin,
        primary_category_id=company.primary_category_id,
        city=company.city,
        state=company.state,
        country=company.country,
        status=company.status,
        my_role=actor.company_role,
    )
