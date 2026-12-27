"""Supply chain tier topology & company sales capabilities routes."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from productensure.core.database import get_db
from productensure.core.errors import AppError
from productensure.core.tenancy import TenantContext, require_tenant
from productensure.models.enums import CompanyRole, CompanyType, PartnerLinkStatus
from productensure.models.tenancy import PartnerBrandLink
from productensure.repositories.custody_repo import CustodyRepository
from productensure.schemas.company_settings import (
    CompanySalesCapabilitiesResponse,
    EnabledTiersResponse,
    SalesCapabilitiesSchema,
    UpdateEnabledTiersRequest,
)
from productensure.services.company_settings import (
    get_company_sales_capabilities,
    get_manufacturer_enabled_tiers,
    update_company_sales_capabilities,
    update_manufacturer_enabled_tiers,
)

router = APIRouter(prefix="/settings", tags=["settings"])

AnyB2BTenant = Annotated[TenantContext, Depends(require_tenant())]
CompanyAdminActor = Annotated[
    TenantContext,
    Depends(require_tenant(allowed_roles=(CompanyRole.COMPANY_ADMIN,))),
]
ManufacturerAdmin = Annotated[
    TenantContext,
    Depends(
        require_tenant(
            allowed_types=(CompanyType.MANUFACTURER,),
            allowed_roles=(CompanyRole.COMPANY_ADMIN,),
        )
    ),
]


@router.get("/enabled-tiers", response_model=EnabledTiersResponse)
def get_enabled_tiers_route(
    ctx: AnyB2BTenant,
    db: Annotated[Session, Depends(get_db)],
    brand_company_id: Annotated[uuid.UUID | None, Query()] = None,
) -> EnabledTiersResponse:
    """Get enabled supply chain tiers for a manufacturer (defaults to active manufacturer)."""
    if brand_company_id is None:
        if ctx.company_type != CompanyType.MANUFACTURER:
            raise AppError(
                "COMPANY_TYPE_FORBIDDEN",
                detail="brand_company_id is required for non-manufacturer accounts.",
            )
        target_mfr = ctx.company_id
    elif brand_company_id == ctx.company_id:
        if ctx.company_type != CompanyType.MANUFACTURER:
            raise AppError("COMPANY_TYPE_FORBIDDEN")
        target_mfr = ctx.company_id
    else:
        if ctx.company_type == CompanyType.MANUFACTURER:
            raise AppError(
                "BRAND_LINK_NOT_FOUND",
                detail="Cannot read another manufacturer's tier configuration.",
            )
        link: PartnerBrandLink | None = CustodyRepository.get_brand_link(
            db,
            ctx,
            brand_company_id=brand_company_id,
            partner_company_id=ctx.company_id,
        )
        if link is None or link.status != PartnerLinkStatus.ACTIVE:
            raise AppError(
                "BRAND_LINK_NOT_FOUND",
                detail="No active brand link exists for the requested manufacturer.",
            )
        target_mfr = brand_company_id
    return get_manufacturer_enabled_tiers(db, manufacturer_id=target_mfr)


@router.put("/enabled-tiers", response_model=EnabledTiersResponse)
def update_enabled_tiers_route(
    body: UpdateEnabledTiersRequest,
    ctx: ManufacturerAdmin,
    db: Annotated[Session, Depends(get_db)],
) -> EnabledTiersResponse:
    """Toggle optional supply chain tiers (DISTRIBUTOR, SUPPLIER, DEALER) for this brand."""
    return update_manufacturer_enabled_tiers(db, ctx, tiers=body.tiers)


@router.get("/sales-capabilities", response_model=CompanySalesCapabilitiesResponse)
def get_sales_capabilities_route(
    ctx: AnyB2BTenant,
    db: Annotated[Session, Depends(get_db)],
) -> CompanySalesCapabilitiesResponse:
    """Get sales channel capabilities for the active company."""
    return get_company_sales_capabilities(
        db, company_id=ctx.company_id, company_type=ctx.company_type
    )


@router.put("/sales-capabilities", response_model=CompanySalesCapabilitiesResponse)
def update_sales_capabilities_route(
    body: SalesCapabilitiesSchema,
    ctx: CompanyAdminActor,
    db: Annotated[Session, Depends(get_db)],
) -> CompanySalesCapabilitiesResponse:
    """Update sales channel capabilities for the active company."""
    return update_company_sales_capabilities(db, ctx, payload=body)
