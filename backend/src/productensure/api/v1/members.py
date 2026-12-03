"""Tenant-scoped company member routes (api-spec.md §2.1–2.4)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy.orm import Session

from productensure.core.cache import CacheBackend, get_cache_backend
from productensure.core.config import Settings, get_settings
from productensure.core.database import get_db
from productensure.core.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from productensure.core.tenancy import TenantContext, require_tenant
from productensure.models.enums import CompanyRole
from productensure.schemas.common import PageResponse
from productensure.schemas.tenancy import (
    InviteMemberRequest,
    InviteMemberResponse,
    MemberItemResponse,
    UpdateMemberRoleRequest,
)
from productensure.services.idempotency import execute_idempotent
from productensure.services.members import (
    invite_company_member,
    list_company_members,
    remove_company_member,
    update_company_member_role,
)
from productensure.services.notifications import EmailProvider, get_email_provider

router = APIRouter(prefix="/company/members", tags=["members"])

CAOnlyContext = Annotated[
    TenantContext,
    Depends(require_tenant(allowed_roles=(CompanyRole.COMPANY_ADMIN,))),
]


@router.get("", response_model=PageResponse[MemberItemResponse])
def list_members_route(
    ctx: CAOnlyContext,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[MemberItemResponse]:
    """List paginated members of the active company (COMPANY_ADMIN only, §2.1)."""
    items, next_cursor = list_company_members(
        db, ctx, settings=settings, limit=limit, cursor=cursor
    )
    return PageResponse(
        items=[
            MemberItemResponse(
                user_id=user.id,
                email=user.email,
                phone=user.phone,
                role=member.role,
                status=user.status,
                created_at=member.created_at,
            )
            for member, user in items
        ],
        next_cursor=next_cursor,
    )


@router.post("", response_model=InviteMemberResponse, status_code=202)
async def invite_member_route(
    body: InviteMemberRequest,
    request: Request,
    ctx: CAOnlyContext,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    email_provider: Annotated[EmailProvider, Depends(get_email_provider)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Invite or attach a user to the active company [I] (COMPANY_ADMIN only, §2.2)."""

    def _action() -> tuple[int, dict[str, object]]:
        dev_invite_url = invite_company_member(
            db,
            ctx,
            settings=settings,
            email_provider=email_provider,
            email=body.email,
            role=body.role,
        )
        out = InviteMemberResponse(
            email=body.email.strip().lower(),
            role=body.role,
            dev_invite_url=dev_invite_url,
        )
        return 202, out.model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=ctx.user_id,
        company_id=ctx.company_id,
        idempotency_key_header=idempotency_key,
        action=_action,
    )


@router.patch("/{user_id}", response_model=MemberItemResponse)
def update_member_route(
    user_id: uuid.UUID,
    body: UpdateMemberRoleRequest,
    ctx: CAOnlyContext,
    db: Annotated[Session, Depends(get_db)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
) -> MemberItemResponse:
    """Update a team member's role guarding against removing the last CA (§2.3)."""
    member, user = update_company_member_role(
        db, ctx, cache=cache, target_user_id=user_id, new_role=body.role
    )
    db.commit()
    return MemberItemResponse(
        user_id=user.id,
        email=user.email,
        phone=user.phone,
        role=member.role,
        status=user.status,
        created_at=member.created_at,
    )


@router.delete("/{user_id}", status_code=204)
def remove_member_route(
    user_id: uuid.UUID,
    ctx: CAOnlyContext,
    db: Annotated[Session, Depends(get_db)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
) -> Response:
    """Remove a team member guarding against self-removal or last CA (§2.4)."""
    remove_company_member(db, ctx, cache=cache, target_user_id=user_id)
    db.commit()
    return Response(status_code=204)
