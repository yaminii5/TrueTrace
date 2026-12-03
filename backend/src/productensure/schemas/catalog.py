"""Product catalog, batch, and unit inspection schemas (api-spec §0.10, §3, §4)."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from productensure.models.enums import ActorType, UnitAction, UnitStatus


class ProductResponse(BaseModel):
    """Shared `Product` response matching api-spec §0.10."""

    id: uuid.UUID
    category_id: uuid.UUID
    category_name: str
    sku: str
    name: str
    pack_size: str | None
    mrp: str
    description: str | None
    consumer_helpline: str | None
    created_at: datetime
    updated_at: datetime


class CreateProductRequest(BaseModel):
    category_id: uuid.UUID
    sku: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=2, max_length=200)
    pack_size: str | None = Field(default=None, max_length=120)
    mrp: Decimal = Field(ge=Decimal("0"), max_digits=12, decimal_places=2)
    description: str | None = Field(default=None, max_length=2000)
    consumer_helpline: str | None = Field(default=None, max_length=120)


class UpdateProductRequest(BaseModel):
    category_id: uuid.UUID | None = None
    sku: str | None = Field(default=None, min_length=1, max_length=80)
    name: str | None = Field(default=None, min_length=2, max_length=200)
    pack_size: str | None = Field(default=None, max_length=120)
    mrp: Decimal | None = Field(default=None, ge=Decimal("0"), max_digits=12, decimal_places=2)
    description: str | None = Field(default=None, max_length=2000)
    consumer_helpline: str | None = Field(default=None, max_length=120)


class BatchResponse(BaseModel):
    """Shared `Batch` response matching api-spec §0.10."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_id: uuid.UUID
    batch_number: str
    mfg_date: date
    exp_date: date
    total_units: int
    generated_units: int
    revoked_at: datetime | None
    revoked_reason: str | None
    created_at: datetime


class CreateBatchRequest(BaseModel):
    product_id: uuid.UUID
    batch_number: str = Field(min_length=1, max_length=100)
    mfg_date: date
    exp_date: date
    total_units: int = Field(gt=0, le=10_000_000)


class UnitResponse(BaseModel):
    """Shared `Unit` response matching api-spec §0.10."""

    id: uuid.UUID
    batch_id: uuid.UUID
    product_id: uuid.UUID
    status: UnitStatus
    effective_status: UnitStatus
    expired: bool
    current_holder_id: uuid.UUID
    current_shipment_id: uuid.UUID | None
    key_version: int
    created_at: datetime


class UnitStatusEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    previous_status: UnitStatus | None
    new_status: UnitStatus
    action: UnitAction
    actor_type: ActorType
    actor_user_id: uuid.UUID | None
    company_id: uuid.UUID
    shipment_id: uuid.UUID | None
    sale_id: uuid.UUID | None
    reason: str | None
    created_at: datetime


class UnitDetailResponse(UnitResponse):
    """Unit metadata paired with chronological visible `unit_status_events` (§4.2)."""

    history: list[UnitStatusEventResponse]


class UnitLookupRequest(BaseModel):
    qr_code: str = Field(min_length=1, max_length=256)
