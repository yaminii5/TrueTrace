"""Retailer POS sale request and receipt schemas (api-spec §7.3–7.4)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from productensure.schemas.custody import (
    InventoryBatchInfo,
    InventoryBrandInfo,
    InventoryProductInfo,
)


class CreateSaleRequest(BaseModel):
    """POS scan-to-sell request carrying a verify URL or compact signed QR payload (§7.3)."""

    qr_code: str = Field(min_length=1, max_length=256)


class SaleProductInfo(InventoryProductInfo):
    """Sold product display summary including MRP for POS checkout receipts."""

    mrp: str


class SaleResponse(BaseModel):
    """Confirmed POS sale record returned on sell and in retailer sales history (§7.3–7.4)."""

    id: uuid.UUID
    qr_unit_id: uuid.UUID
    sold_by: uuid.UUID
    sold_by_email: str | None = None
    sold_at: datetime
    brand: InventoryBrandInfo
    batch: InventoryBatchInfo
    product: SaleProductInfo
