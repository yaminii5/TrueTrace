"""Product catalog, batch, and unit inspection schemas (api-spec §0.10, §3, §4)."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from productensure.models.enums import ActorType, CompanyType, JobStatus, UnitAction, UnitStatus
from productensure.schemas.packaging import PackagingConfigInput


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
    actor_email: str | None = None
    company_id: uuid.UUID
    company_name: str | None = None
    company_type: CompanyType | None = None
    shipment_id: uuid.UUID | None
    sale_id: uuid.UUID | None
    reason: str | None
    created_at: datetime


class UnitDetailResponse(UnitResponse):
    """Unit metadata paired with chronological visible `unit_status_events` (§4.2)."""

    current_holder_name: str | None = None
    history: list[UnitStatusEventResponse]


class UnitLookupRequest(BaseModel):
    qr_code: str = Field(min_length=1, max_length=256)


LabelFormat = Literal["A4_4x10", "THERMAL_50x25", "THERMAL_38x25", "CUSTOM"]
EmbeddingProfile = Literal["A0", "A1", "A2"]


class CustomLabelConfig(BaseModel):
    """Explicit physical dimensions (mm) and grid counts for CUSTOM label sheets."""

    page_width_mm: float = Field(gt=0, le=1000)
    page_height_mm: float = Field(gt=0, le=1000)
    label_width_mm: float = Field(ge=15.0, le=500)
    label_height_mm: float = Field(ge=15.0, le=500)
    columns: int = Field(ge=1, le=20)
    rows: int = Field(ge=1, le=50)
    margin_mm: float = Field(ge=0.0, le=100)


class CreateQrJobRequest(BaseModel):
    requested_units: int = Field(ge=1, le=100_000)
    label_format: LabelFormat = "A4_4x10"
    label_config: CustomLabelConfig | None = None
    show_product_name: bool = False
    packaging_config: PackagingConfigInput | None = None
    embedding_profile: EmbeddingProfile = "A0"
    printer_profile_id: str | None = Field(default=None, max_length=64)


class CreateQrJobResponse(BaseModel):
    """Immediate 202 acceptance payload matching api-spec §5.1."""

    job_id: uuid.UUID
    status: JobStatus
    requested_units: int
    label_format: str
    embedding_profile: str = "A0"
    printer_profile_id: str | None = None


class QrJobResponse(BaseModel):
    """QR generation job status and PDF availability matching api-spec §5.2."""

    job_id: uuid.UUID
    batch_id: uuid.UUID
    status: JobStatus
    label_format: str
    embedding_profile: str = "A0"
    printer_profile_id: str | None = None
    progress: int
    requested_units: int
    failure_reason: str | None
    created_at: datetime
    completed_at: datetime | None
    pdf_available: bool
    pdf_expires_at: datetime | None


class ConfirmPrintedResponse(BaseModel):
    """Confirmation response after deleting generated PDF (api-spec §5.4)."""

    pdf_available: bool
