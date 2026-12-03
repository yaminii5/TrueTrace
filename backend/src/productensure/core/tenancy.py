"""TenantContext, get_current_user (30s cache), B2B rate limiting, and role matrix guards."""

import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from productensure.core.cache import CacheBackend, get_cache_backend
from productensure.core.config import Settings, get_settings
from productensure.core.database import get_db
from productensure.core.errors import AppError
from productensure.core.security import decode_access_token
from productensure.models.auth import User
from productensure.models.enums import (
    CompanyRole,
    CompanyStatus,
    CompanyType,
    PlatformRole,
    UserStatus,
)
from productensure.models.tenancy import Company, CompanyMember

AUTH_CACHE_TTL_SECONDS = 30
_bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True, slots=True)
class AuthenticatedActor:
    """Verified caller identity hydrated from DB / <=30s cache on every request."""

    user_id: uuid.UUID
    email: str | None
    phone: str | None
    platform_role: PlatformRole
    user_status: UserStatus
    company_id: uuid.UUID | None = None
    company_name: str | None = None
    company_type: CompanyType | None = None
    company_status: CompanyStatus | None = None
    company_role: CompanyRole | None = None


@dataclass(frozen=True, slots=True)
class TenantContext:
    """Required tenant capability token injected into every tenant repository call."""

    user_id: uuid.UUID
    company_id: uuid.UUID
    company_type: CompanyType
    company_role: CompanyRole


def auth_cache_key(user_id: uuid.UUID, company_id: uuid.UUID | None) -> str:
    """Canonical auth cache key scoped by `(sub, cid)`."""
    cid_part = str(company_id) if company_id is not None else "platform"
    return f"auth_ctx:{user_id}:{cid_part}"


def invalidate_auth_cache(
    cache: CacheBackend,
    *,
    user_id: uuid.UUID,
    company_id: uuid.UUID | None = None,
) -> None:
    """Best-effort eviction of cached actor record."""
    cache.delete(auth_cache_key(user_id, company_id))


def _load_actor_from_db(
    db: Session,
    *,
    user_id: uuid.UUID,
    company_id: uuid.UUID | None,
) -> AuthenticatedActor:
    user = db.get(User, user_id)
    if user is None:
        raise AppError("TOKEN_INVALID")
    if user.status == UserStatus.SUSPENDED:
        raise AppError("USER_SUSPENDED")
    if user.status != UserStatus.ACTIVE:
        raise AppError("TOKEN_INVALID")

    if company_id is None:
        return AuthenticatedActor(
            user_id=user.id,
            email=user.email,
            phone=user.phone,
            platform_role=user.platform_role,
            user_status=user.status,
        )

    row = db.execute(
        select(Company, CompanyMember)
        .join(CompanyMember, CompanyMember.company_id == Company.id)
        .where(CompanyMember.user_id == user.id, Company.id == company_id)
    ).first()
    if row is None:
        raise AppError("NOT_A_MEMBER")
    company, member = row
    return AuthenticatedActor(
        user_id=user.id,
        email=user.email,
        phone=user.phone,
        platform_role=user.platform_role,
        user_status=user.status,
        company_id=company.id,
        company_name=company.name,
        company_type=company.type,
        company_status=company.status,
        company_role=member.role,
    )


def _enforce_b2b_rate_limit(
    *,
    settings: Settings,
    cache: CacheBackend,
    user_id: uuid.UUID,
    response: Response,
) -> None:
    limit = settings.b2b_rate_limit_per_min
    window_bucket = int(time.time() // 60)
    key = f"b2b_rl:{user_id}:{window_bucket}"
    count, ttl = cache.incr_with_ttl(key, ttl_seconds=60)
    remaining = max(0, limit - count)
    reset_at = (window_bucket + 1) * 60
    headers = {
        "X-RateLimit-Limit": str(limit),
        "X-RateLimit-Remaining": str(remaining),
        "X-RateLimit-Reset": str(reset_at),
    }
    response.headers.update(headers)
    if count > limit:
        raise AppError(
            "RATE_LIMITED",
            headers={**headers, "Retry-After": str(ttl)},
        )


def _deserialize_actor(raw_json: str) -> AuthenticatedActor:
    data = json.loads(raw_json)
    return AuthenticatedActor(
        user_id=uuid.UUID(data["user_id"]),
        email=data["email"],
        phone=data["phone"],
        platform_role=PlatformRole(data["platform_role"]),
        user_status=UserStatus(data["user_status"]),
        company_id=uuid.UUID(data["company_id"]) if data["company_id"] else None,
        company_name=data["company_name"],
        company_type=CompanyType(data["company_type"]) if data["company_type"] else None,
        company_status=CompanyStatus(data["company_status"]) if data["company_status"] else None,
        company_role=CompanyRole(data["company_role"]) if data["company_role"] else None,
    )


def _serialize_actor(actor: AuthenticatedActor) -> str:
    return json.dumps(
        {
            "user_id": str(actor.user_id),
            "email": actor.email,
            "phone": actor.phone,
            "platform_role": actor.platform_role.value,
            "user_status": actor.user_status.value,
            "company_id": str(actor.company_id) if actor.company_id else None,
            "company_name": actor.company_name,
            "company_type": actor.company_type.value if actor.company_type else None,
            "company_status": actor.company_status.value if actor.company_status else None,
            "company_role": actor.company_role.value if actor.company_role else None,
        }
    )


def get_current_user(
    request: Request,
    response: Response,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    db: Annotated[Session, Depends(get_db)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthenticatedActor:
    """Resolve current user + optional company membership with <=30s `(sub, cid)` cache."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AppError("TOKEN_INVALID")

    payload = decode_access_token(settings, credentials.credentials)
    try:
        user_id = uuid.UUID(str(payload["sub"]))
        raw_cid = payload.get("cid")
        company_id = uuid.UUID(str(raw_cid)) if raw_cid is not None else None
    except ValueError as exc:
        raise AppError("TOKEN_INVALID") from exc

    _enforce_b2b_rate_limit(
        settings=settings,
        cache=cache,
        user_id=user_id,
        response=response,
    )

    c_key = auth_cache_key(user_id, company_id)
    cached = cache.get(c_key)
    if cached is not None:
        actor = _deserialize_actor(cached)
        # Re-check non-active statuses in case cached state was stale/invalid
        if actor.user_status == UserStatus.SUSPENDED:
            raise AppError("USER_SUSPENDED")
        return actor

    actor = _load_actor_from_db(db, user_id=user_id, company_id=company_id)
    cache.set(c_key, _serialize_actor(actor), ttl_seconds=AUTH_CACHE_TTL_SECONDS)
    return actor


def require_company_allow_suspended(
    actor: Annotated[AuthenticatedActor, Depends(get_current_user)],
) -> AuthenticatedActor:
    """Require company-scoped token (allows SUSPENDED company; used by GET /companies/current)."""
    if actor.company_id is None or actor.company_role is None or actor.company_type is None:
        raise AppError("NO_ACTIVE_COMPANY")
    return actor


def require_tenant(
    *,
    allowed_types: tuple[CompanyType, ...] | None = None,
    allowed_roles: tuple[CompanyRole, ...] | None = None,
) -> Callable[[AuthenticatedActor], TenantContext]:
    """Dependency factory returning required TenantContext after status/type/role validation."""

    def _dependency(
        actor: Annotated[AuthenticatedActor, Depends(get_current_user)],
    ) -> TenantContext:
        if actor.company_id is None or actor.company_type is None or actor.company_role is None:
            raise AppError("NO_ACTIVE_COMPANY")
        if actor.company_status == CompanyStatus.SUSPENDED:
            raise AppError("COMPANY_SUSPENDED")
        if allowed_types is not None and actor.company_type not in allowed_types:
            raise AppError("COMPANY_TYPE_FORBIDDEN")
        if allowed_roles is not None and actor.company_role not in allowed_roles:
            raise AppError("ROLE_FORBIDDEN")
        return TenantContext(
            user_id=actor.user_id,
            company_id=actor.company_id,
            company_type=actor.company_type,
            company_role=actor.company_role,
        )

    return _dependency


def require_platform_admin(
    *allowed_roles: PlatformRole,
) -> Callable[[AuthenticatedActor], AuthenticatedActor]:
    """Dependency factory enforcing platform-mode token (`cid IS NULL`) and PRD §2.3 matrix."""

    def _dependency(
        actor: Annotated[AuthenticatedActor, Depends(get_current_user)],
    ) -> AuthenticatedActor:
        if actor.company_id is not None:
            raise AppError("ADMIN_ONLY")
        if actor.platform_role == PlatformRole.NONE:
            raise AppError("PLATFORM_ROLE_FORBIDDEN")
        if allowed_roles and actor.platform_role not in allowed_roles:
            raise AppError("PLATFORM_ROLE_FORBIDDEN")
        return actor

    return _dependency
