"""Multi-tier supply chain shipment, inventory & Stock 360° schemas (api-spec §3.10, §6, §7)."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field

from productensure.models.enums import (
    CompanyType,
    InventoryStatus,
    MissingResolution,
    RejectionReason,
    ShipmentItemStatus,
    ShipmentStatus,
    UnitStatus,
)


class InTransitLeg(BaseModel):
    """Dispatched shipment leg between two supply chain tiers."""

    from_tier: str
    to_tier: str
    quantity: int


class StageBatchProgress(BaseModel):
    """Per-batch dispatched vs total units at a single supply chain stage."""

    stage: str
    batch_id: uuid.UUID
    batch_number: str
    dispatched_units: int
    total_units: int


class Stock360Response(BaseModel):
    """Live 5-tier brand custody distribution (`GET /api/v1/stock-360`, api-spec §3.10)."""

    brand_company_id: uuid.UUID
    total_units: int
    manufactured: int
    in_transit: int
    at_distributor: int
    at_supplier: int
    at_dealer: int
    at_retailer: int
    sold: int
    missing: int
    revoked: int
    in_transit_legs: list[InTransitLeg] = Field(default_factory=list)
    stage_batches: list[StageBatchProgress] = Field(default_factory=list)


class CustodyBatchOption(BaseModel):
    """Batch option available in the Canonical Custody Track selector."""

    batch_id: uuid.UUID
    batch_number: str


class CustodyTrackResponse(BaseModel):
    """Tenant-scoped live canonical custody track counts (`GET /api/v1/custody-track`)."""

    company_id: uuid.UUID
    company_type: CompanyType
    manufacturer: int = 0
    distributor: int = 0
    supplier: int = 0
    dealer: int = 0
    retailer: int = 0
    customer: int = 0
    in_transit: int = 0
    total_units: int = 0
    selected_batch_id: uuid.UUID | None = None
    batches: list[CustodyBatchOption] = Field(default_factory=list)
    in_transit_legs: list[InTransitLeg] = Field(default_factory=list)
    stage_batches: list[StageBatchProgress] = Field(default_factory=list)


class ShipmentParty(BaseModel):
    """Shared shipment participant identity (`api-spec §0.10`)."""

    id: uuid.UUID
    name: str
    type: CompanyType


class ShipmentResponse(BaseModel):
    """Shared `Shipment` summary (`api-spec §0.10`)."""

    id: uuid.UUID
    brand: ShipmentParty
    sender: ShipmentParty
    receiver: ShipmentParty
    status: ShipmentStatus
    expected_qty: int
    accepted_qty: int
    missing_qty: int
    dispatched_at: datetime
    dispatched_by: uuid.UUID
    accepted_at: datetime | None
    accepted_by: uuid.UUID | None
    cancelled_at: datetime | None
    created_at: datetime


class ShipmentItemResponse(BaseModel):
    qr_unit_id: uuid.UUID
    status: ShipmentItemStatus
    resolution: MissingResolution | None = None
    resolved_at: datetime | None = None
    resolved_by: uuid.UUID | None = None


class ShipmentDetailResponse(ShipmentResponse):
    """Shipment metadata paired with `qr_unit_id`-ordered items (`api-spec §6.2–6.3`)."""

    items: list[ShipmentItemResponse]


class CreateShipmentRequest(BaseModel):
    """Dispatch payload accepting either `qr_codes[]` or `batch_id + count` (`api-spec §6.2`)."""

    receiver_company_id: uuid.UUID
    qr_codes: list[str] | None = None
    batch_id: uuid.UUID | None = None
    count: int | None = None


class AcceptShipmentRequest(BaseModel):
    """Shipment receipt confirmation payload (`api-spec §6.5`)."""

    qr_codes: list[str] = Field(default_factory=list)
    confirm_missing: bool = False


class AcceptSummaryResponse(BaseModel):
    accepted: int
    missing: int
    rejected: int


class RejectedScanResponse(BaseModel):
    index: int
    reason: RejectionReason


class AcceptShipmentItemResult(BaseModel):
    qr_unit_id: uuid.UUID
    status: ShipmentItemStatus


class AcceptShipmentResponse(BaseModel):
    """Atomic acceptance reconciliation response (`api-spec §6.5`)."""

    shipment: ShipmentResponse
    summary: AcceptSummaryResponse
    items: list[AcceptShipmentItemResult]
    rejected: list[RejectedScanResponse]


class ResolveMissingResponse(BaseModel):
    """Result of resolving a `MISSING` shipment item (`api-spec §6.6 & §9.9`)."""

    qr_unit_id: uuid.UUID
    resolution: MissingResolution
    unit_status: UnitStatus


class ShipmentRejectionResponse(BaseModel):
    """Logged delivery rejection row (`api-spec §6.7`; `qr_unit_id` visible to brand only)."""

    id: uuid.UUID
    reason: RejectionReason
    scanned_by: uuid.UUID
    qr_unit_id: uuid.UUID | None
    created_at: datetime


class InventoryBrandInfo(BaseModel):
    id: uuid.UUID
    name: str


class InventoryBatchInfo(BaseModel):
    id: uuid.UUID
    batch_number: str
    exp_date: date


class InventoryProductInfo(BaseModel):
    id: uuid.UUID
    name: str
    sku: str
    pack_size: str | None


class InventoryItemResponse(BaseModel):
    """Unit-level holder inventory entry (`api-spec §7.1`)."""

    id: uuid.UUID
    qr_unit_id: uuid.UUID
    brand: InventoryBrandInfo
    batch: InventoryBatchInfo
    product: InventoryProductInfo
    status: InventoryStatus
    created_at: datetime


class InventorySummaryResponse(BaseModel):
    """FEFO batch inventory summary (`api-spec §7.2`)."""

    brand_id: uuid.UUID
    brand_name: str
    batch_id: uuid.UUID
    batch_number: str
    product_id: uuid.UUID
    product_sku: str
    product_name: str
    pack_size: str | None
    exp_date: date
    available_qty: int
    reserved_qty: int
    total_qty: int
