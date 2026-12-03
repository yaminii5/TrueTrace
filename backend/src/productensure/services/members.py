"""Tenant-scoped company team member management (api-spec §2.1–2.4)."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from productensure.core.cache import CacheBackend
from productensure.core.config import Settings
from productensure.core.errors import AppError
from productensure.core.pagination import decode_cursor, encode_cursor
from productensure.core.security import normalize_email
from productensure.core.tenancy import TenantContext, invalidate_auth_cache
from productensure.models.auth import User
from productensure.models.enums import (
    CompanyRole,
    PlatformRole,
    UserStatus,
)
from productensure.models.tenancy import CompanyMember
from productensure.repositories.tenancy_repo import MemberRepository
from productensure.services.auth import issue_invite_link
from productensure.services.notifications import EmailProvider


def list_company_members(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    limit: int,
    cursor: str | None,
) -> tuple[list[tuple[CompanyMember, User]], str | None]:
    """List paginated members of the active company (COMPANY_ADMIN only)."""
    decoded = (
        decode_cursor(settings, cursor=cursor, filters={"cid": str(ctx.company_id)})
        if cursor
        else None
    )
    rows = MemberRepository.list_members(db, ctx, limit=limit, cursor=decoded)
    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = (
        encode_cursor(
            settings,
            sort_value=items[-1][0].created_at,
            row_id=items[-1][0].user_id,
            filters={"cid": str(ctx.company_id)},
        )
        if has_more and items
        else None
    )
    return items, next_cursor


def invite_company_member(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    email_provider: EmailProvider,
    email: str,
    role: CompanyRole,
) -> str | None:
    """Add an existing user or create INVITED account + 7-day invite link (api-spec §2.2)."""
    norm_email = normalize_email(email)
    existing_user = db.execute(
        select(User).where(User.email == norm_email)
    ).scalar_one_or_none()

    dev_invite_url: str | None = None
    if existing_user is not None:
        existing_member = MemberRepository.get_member(
            db, ctx, user_id=existing_user.id
        )
        if existing_member is not None:
            raise AppError("ALREADY_MEMBER")
        user = existing_user
        if existing_user.status == UserStatus.INVITED:
            dev_invite_url = issue_invite_link(
                db,
                settings=settings,
                email_provider=email_provider,
                user_id=user.id,
                email=norm_email,
            )
        else:
            email_provider.send_invite(
                email=norm_email,
                invite_url=f"{settings.public_app_base_url}/login",
            )
    else:
        user = User(
            id=uuid.uuid4(),
            email=norm_email,
            platform_role=PlatformRole.NONE,
            status=UserStatus.INVITED,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        db.add(user)
        db.flush()
        dev_invite_url = issue_invite_link(
            db,
            settings=settings,
            email_provider=email_provider,
            user_id=user.id,
            email=norm_email,
        )

    db.add(
        CompanyMember(
            user_id=user.id,
            company_id=ctx.company_id,
            role=role,
            created_at=datetime.now(UTC),
        )
    )
    db.flush()
    return dev_invite_url


def update_company_member_role(
    db: Session,
    ctx: TenantContext,
    *,
    cache: CacheBackend,
    target_user_id: uuid.UUID,
    new_role: CompanyRole,
) -> tuple[CompanyMember, User]:
    """Update a team member's role, guarding against demoting the last COMPANY_ADMIN (§2.3)."""
    member = MemberRepository.get_member(db, ctx, user_id=target_user_id)
    if member is None:
        raise AppError("NOT_FOUND")
    if (
        member.role == CompanyRole.COMPANY_ADMIN
        and new_role != CompanyRole.COMPANY_ADMIN
        and MemberRepository.count_admins(db, ctx) <= 1
    ):
        raise AppError("LAST_ADMIN")
    member.role = new_role
    db.flush()
    user = db.get(User, target_user_id)
    assert user is not None
    invalidate_auth_cache(cache, user_id=target_user_id, company_id=ctx.company_id)
    return member, user


def remove_company_member(
    db: Session,
    ctx: TenantContext,
    *,
    cache: CacheBackend,
    target_user_id: uuid.UUID,
) -> None:
    """Remove a member from the active company, blocking self or last admin (§2.4)."""
    if target_user_id == ctx.user_id:
        raise AppError("LAST_ADMIN", detail="You cannot remove yourself from your active company.")
    member = MemberRepository.get_member(db, ctx, user_id=target_user_id)
    if member is None:
        raise AppError("NOT_FOUND")
    if (
        member.role == CompanyRole.COMPANY_ADMIN
        and MemberRepository.count_admins(db, ctx) <= 1
    ):
        raise AppError("LAST_ADMIN")
    db.delete(member)
    db.flush()
    invalidate_auth_cache(cache, user_id=target_user_id, company_id=ctx.company_id)
