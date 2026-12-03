"""Manufacturer product catalog routes (api-spec.md §3.1–3.5)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy.orm import Session

from productensure.core.config import Settings, get_settings
from productensure.core.database import get_db
from productensure.core.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from productensure.core.tenancy import TenantContext, require_tenant
from productensure.models.enums import CompanyRole, CompanyType
from productensure.schemas.catalog import (
    CreateProductRequest,
    ProductResponse,
    UpdateProductRequest,
)
from productensure.schemas.common import PageResponse
from productensure.services.catalog import (
    create_product,
    delete_product,
    get_product,
    list_products,
    update_product,
)
from productensure.services.idempotency import execute_idempotent

router = APIRouter(prefix="/products", tags=["products"])

MfrAny = Annotated[
    TenantContext,
    Depends(require_tenant(allowed_types=(CompanyType.MANUFACTURER,))),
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
MfrAdmin = Annotated[
    TenantContext,
    Depends(
        require_tenant(
            allowed_types=(CompanyType.MANUFACTURER,),
            allowed_roles=(CompanyRole.COMPANY_ADMIN,),
        )
    ),
]


@router.get("", response_model=PageResponse[ProductResponse])
def list_products_route(
    ctx: MfrAny,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    q: str | None = None,
    sku: str | None = None,
    category_id: uuid.UUID | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[ProductResponse]:
    """List paginated manufacturer SKUs (§3.1)."""
    items, next_cursor = list_products(
        db,
        ctx,
        settings=settings,
        q=q,
        sku=sku,
        category_id=category_id,
        limit=limit,
        cursor=cursor,
    )
    return PageResponse(items=items, next_cursor=next_cursor)


@router.post("", response_model=ProductResponse, status_code=201)
async def create_product_route(
    body: CreateProductRequest,
    request: Request,
    ctx: MfrManager,
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Create a product SKU under the active manufacturer [I] (§3.2)."""

    def _action() -> tuple[int, dict[str, object]]:
        product = create_product(
            db,
            ctx,
            category_id=body.category_id,
            sku=body.sku,
            name=body.name,
            pack_size=body.pack_size,
            mrp=body.mrp,
            description=body.description,
            consumer_helpline=body.consumer_helpline,
        )
        return 201, product.model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=ctx.user_id,
        company_id=ctx.company_id,
        idempotency_key_header=idempotency_key,
        action=_action,
        location_builder=lambda b: f"/api/v1/products/{b['id']}",
    )


@router.get("/{product_id}", response_model=ProductResponse)
def get_product_route(
    product_id: uuid.UUID,
    ctx: MfrAny,
    db: Annotated[Session, Depends(get_db)],
) -> ProductResponse:
    """Fetch a single product SKU owned by the active manufacturer (§3.3)."""
    return get_product(db, ctx, product_id=product_id)


@router.patch("/{product_id}", response_model=ProductResponse)
def update_product_route(
    product_id: uuid.UUID,
    body: UpdateProductRequest,
    ctx: MfrManager,
    db: Annotated[Session, Depends(get_db)],
) -> ProductResponse:
    """Update product fields for the active manufacturer (§3.4)."""
    return update_product(
        db,
        ctx,
        product_id=product_id,
        fields_set=body.model_fields_set,
        category_id=body.category_id,
        sku=body.sku,
        name=body.name,
        pack_size=body.pack_size,
        mrp=body.mrp,
        description=body.description,
        consumer_helpline=body.consumer_helpline,
    )


@router.delete("/{product_id}", status_code=204)
def delete_product_route(
    product_id: uuid.UUID,
    ctx: MfrAdmin,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Delete an unused product SKU (fails 409 HAS_BATCHES if batches exist, §3.5)."""
    delete_product(db, ctx, product_id=product_id)
    return Response(status_code=204)
