"""Manufacturer Stock 360° route (api-spec.md §3.10)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from productensure.core.database import get_db
from productensure.core.tenancy import TenantContext, require_tenant
from productensure.models.enums import CompanyType
from productensure.schemas.custody import Stock360Response
from productensure.services.custody import get_stock_360

router = APIRouter(tags=["stock-360"])

MfrAny = Annotated[
    TenantContext,
    Depends(require_tenant(allowed_types=(CompanyType.MANUFACTURER,))),
]


@router.get("/stock-360", response_model=Stock360Response)
def get_stock_360_route(
    ctx: MfrAny,
    db: Annotated[Session, Depends(get_db)],
    product_id: uuid.UUID | None = None,
    batch_id: uuid.UUID | None = None,
) -> Stock360Response:
    """Return live 5-tier brand custody distribution optionally filtered by product or batch."""
    return get_stock_360(db, ctx, product_id=product_id, batch_id=batch_id)
