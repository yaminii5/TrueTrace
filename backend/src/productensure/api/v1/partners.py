"""Tenant-scoped categories, partner directory, brand kill-switches, and invites (§2.5–2.12)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy.orm import Session

from productensure.core.config import Settings, get_settings
from productensure.core.database import get_db
from productensure.core.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from productensure.core.tenancy import TenantContext, require_tenant
from productensure.models.enums import (
    CompanyRole,
    CompanyType,
    PartnerLinkStatus,
)
from productensure.models.tenancy import Company, PartnerBrandLink
from productensure.schemas.common import CategoryResponse, PageResponse
from productensure.schemas.tenancy import (
    AddPartnerRequest,
    AuthorizedBrandResponse,
    CreatePartnerInviteRequest,
    PartnerInviteResponse,
    PartnerLinkResponse,
    PartnerSummary,
    ReasonRequest,
)
from productensure.services.idempotency import execute_idempotent
from productensure.services.notifications import EmailProvider, get_email_provider
from productensure.services.partners import (
    add_partner_for_brand,
    approve_partner_link,
    create_partner_invite,
    list_active_categories,
    list_authorized_brands,
    list_partners,
    reactivate_partner_link,
    reject_partner_link,
    suspend_partner_link,
)

router = APIRouter(tags=["partners"])

AnyActiveTenant = Annotated[TenantContext, Depends(require_tenant())]
UpstreamAnyRole = Annotated[
    TenantContext,
    Depends(
        require_tenant(
            allowed_types=(
                CompanyType.MANUFACTURER,
                CompanyType.DISTRIBUTOR,
                CompanyType.SUPPLIER,
                CompanyType.DEALER,
            )
        )
    ),
]
PartnerAddManager = Annotated[
    TenantContext,
    Depends(
        require_tenant(
            allowed_types=(
                CompanyType.MANUFACTURER,
                CompanyType.DISTRIBUTOR,
                CompanyType.SUPPLIER,
            ),
            allowed_roles=(CompanyRole.COMPANY_ADMIN, CompanyRole.MANAGER),
        )
    ),
]
MfrManager = Annotated[
    TenantContext,
    Depends(
        require_tenant(
            allowed_types=(CompanyType.MANUFACTURER,),
            allowed_roles=(CompanyRole.COMPANY_ADMIN, CompanyRole.MANAGER),
        )
    ),
]
UpstreamInviteManager = Annotated[
    TenantContext,
    Depends(
        require_tenant(
            allowed_types=(
                CompanyType.MANUFACTURER,
                CompanyType.DISTRIBUTOR,
                CompanyType.SUPPLIER,
                CompanyType.DEALER,
            ),
            allowed_roles=(CompanyRole.COMPANY_ADMIN, CompanyRole.MANAGER),
        )
    ),
]


def _serialize_partner_link(link: PartnerBrandLink, partner: Company) -> PartnerLinkResponse:
    return PartnerLinkResponse(
        id=link.id,
        brand_company_id=link.brand_company_id,
        partner=PartnerSummary(
            id=partner.id,
            name=partner.name,
            type=partner.type,
            city=partner.city,
            state=partner.state,
            country=partner.country,
            status=partner.status,
        ),
        status=link.status,
        invited_by_company_id=link.invited_by_company_id,
        approved_at=link.approved_at,
        suspended_at=link.suspended_at,
        created_at=link.created_at,
    )


@router.get("/categories", response_model=PageResponse[CategoryResponse])
def list_categories_route(
    ctx: AnyActiveTenant,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    q: str | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[CategoryResponse]:
    """List active industry categories readable by any active tenant user (§2.5)."""
    rows, next_cursor = list_active_categories(
        db, ctx, settings=settings, q=q, limit=limit, cursor=cursor
    )
    return PageResponse(
        items=[CategoryResponse.model_validate(c) for c in rows],
        next_cursor=next_cursor,
    )


@router.get("/partners", response_model=PageResponse[PartnerLinkResponse])
def list_partners_route(
    ctx: UpstreamAnyRole,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    brand_id: uuid.UUID | None = None,
    partner_type: Annotated[CompanyType | None, Query(alias="type")] = None,
    status: PartnerLinkStatus | None = None,
    q: str | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[PartnerLinkResponse]:
    """List authorized partners visible to active company per database.md §4 (§2.6)."""
    rows, next_cursor = list_partners(
        db,
        ctx,
        settings=settings,
        brand_id=brand_id,
        partner_type=partner_type,
        status=status,
        q=q,
        limit=limit,
        cursor=cursor,
    )
    return PageResponse(
        items=[_serialize_partner_link(link, partner) for link, partner in rows],
        next_cursor=next_cursor,
    )


@router.get("/partners/brands", response_model=list[AuthorizedBrandResponse])
def list_authorized_brands_route(
    ctx: UpstreamAnyRole,
    db: Annotated[Session, Depends(get_db)],
) -> list[AuthorizedBrandResponse]:
    """List active brand manufacturers linked to the active upstream company."""
    rows = list_authorized_brands(db, ctx)
    return [
        AuthorizedBrandResponse(brand_company_id=bid, brand_name=bname) for bid, bname in rows
    ]


@router.post("/partners", response_model=PartnerLinkResponse, status_code=201)
async def add_partner_route(
    body: AddPartnerRequest,
    request: Request,
    ctx: PartnerAddManager,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    email_provider: Annotated[EmailProvider, Depends(get_email_provider)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Create or link downstream partner with GSTIN/contact deduplication [I] (§2.7)."""

    def _action() -> tuple[int, dict[str, object]]:
        link, partner, dev_invite_url = add_partner_for_brand(
            db,
            ctx,
            settings=settings,
            email_provider=email_provider,
            brand_company_id=body.brand_company_id,
            partner_type=body.type,
            name=body.name,
            gstin=body.gstin,
            city=body.city,
            state=body.state,
            country=body.country,
            contact_email=body.contact_email,
            contact_phone=body.contact_phone,
        )
        payload = _serialize_partner_link(link, partner).model_dump(mode="json")
        if dev_invite_url is not None:
            payload["dev_invite_url"] = dev_invite_url
        return 201, payload

    return await execute_idempotent(
        request,
        db,
        user_id=ctx.user_id,
        company_id=ctx.company_id,
        idempotency_key_header=idempotency_key,
        action=_action,
    )


@router.post("/partners/{partner_company_id}/approve", response_model=PartnerLinkResponse)
async def approve_partner_route(
    partner_company_id: uuid.UUID,
    request: Request,
    ctx: MfrManager,
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Manufacturer approves a PENDING_APPROVAL partner link [I] (§2.8)."""

    def _action() -> tuple[int, dict[str, object]]:
        link, partner = approve_partner_link(
            db, ctx, partner_company_id=partner_company_id
        )
        return 200, _serialize_partner_link(link, partner).model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=ctx.user_id,
        company_id=ctx.company_id,
        idempotency_key_header=idempotency_key,
        action=_action,
    )


@router.post("/partners/{partner_company_id}/reject", response_model=PartnerLinkResponse)
async def reject_partner_route(
    partner_company_id: uuid.UUID,
    body: ReasonRequest,
    request: Request,
    ctx: MfrManager,
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Manufacturer terminally rejects a PENDING_APPROVAL partner link [I] (§2.9)."""

    def _action() -> tuple[int, dict[str, object]]:
        link, partner = reject_partner_link(
            db, ctx, partner_company_id=partner_company_id, reason=body.reason
        )
        return 200, _serialize_partner_link(link, partner).model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=ctx.user_id,
        company_id=ctx.company_id,
        idempotency_key_header=idempotency_key,
        action=_action,
    )


@router.post("/partners/{partner_company_id}/suspend", response_model=PartnerLinkResponse)
async def suspend_partner_route(
    partner_company_id: uuid.UUID,
    body: ReasonRequest,
    request: Request,
    ctx: MfrManager,
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Brand-level kill-switch suspending only this brand's partner link [I] (§2.10)."""

    def _action() -> tuple[int, dict[str, object]]:
        link, partner = suspend_partner_link(
            db, ctx, partner_company_id=partner_company_id, reason=body.reason
        )
        return 200, _serialize_partner_link(link, partner).model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=ctx.user_id,
        company_id=ctx.company_id,
        idempotency_key_header=idempotency_key,
        action=_action,
    )


@router.post("/partners/{partner_company_id}/reactivate", response_model=PartnerLinkResponse)
async def reactivate_partner_route(
    partner_company_id: uuid.UUID,
    body: ReasonRequest,
    request: Request,
    ctx: MfrManager,
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Reactivate a suspended partner link (fails if terminally REJECTED) [I] (§2.11)."""

    def _action() -> tuple[int, dict[str, object]]:
        link, partner = reactivate_partner_link(
            db, ctx, partner_company_id=partner_company_id, reason=body.reason
        )
        return 200, _serialize_partner_link(link, partner).model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=ctx.user_id,
        company_id=ctx.company_id,
        idempotency_key_header=idempotency_key,
        action=_action,
    )


@router.post("/partner-invites", response_model=PartnerInviteResponse, status_code=201)
async def create_partner_invite_route(
    body: CreatePartnerInviteRequest,
    request: Request,
    ctx: UpstreamInviteManager,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Generate downstream retailer/dealer invite link [I] (§2.12)."""

    def _action() -> tuple[int, dict[str, object]]:
        created = create_partner_invite(
            db,
            ctx,
            settings=settings,
            brand_company_id=body.brand_company_id,
            target_type=body.target_type,
            max_uses=body.max_uses,
            expires_in_hours=body.expires_in_hours,
        )
        out = PartnerInviteResponse(
            id=created.invite.id,
            invite_url=created.invite_url,
            target_type=created.invite.target_type,
            max_uses=created.invite.max_uses,
            expires_at=created.invite.expires_at,
        )
        return 201, out.model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=ctx.user_id,
        company_id=ctx.company_id,
        idempotency_key_header=idempotency_key,
        action=_action,
    )
