"""Manufacturer redacted fraud alerts, sanitized scan views & admin investigation schemas."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from productensure.models.enums import (
    AlertDisposition,
    AlertStatus,
    AlertType,
    Confidence,
    ExclusionReason,
    LocationSource,
    ReportStatus,
    ScanResult,
    ScanSource,
    Severity,
)


class BrandAlertResponse(BaseModel):
    """Manufacturer read-only fraud alert excluding internal `reason` and `disposition` (§8.1)."""

    id: uuid.UUID
    alert_type: AlertType
    severity: Severity
    confidence: Confidence
    status: AlertStatus
    qr_unit_id: uuid.UUID | None
    shipment_id: uuid.UUID | None
    detected_at: datetime
    resolved_at: datetime | None


class BrandScanEventResponse(BaseModel):
    """Sanitized manufacturer scan event excluding device/IP hashes & exclusions (§8.3)."""

    created_at: datetime
    scan_result: ScanResult
    counted: bool
    region_code: str | None


class AdminAlertResponse(BaseModel):
    """Full platform investigation view of a `FraudAlert` (§9.10–9.11)."""

    id: uuid.UUID
    company_id: uuid.UUID
    company_name: str
    qr_unit_id: uuid.UUID | None
    shipment_id: uuid.UUID | None
    alert_type: AlertType
    severity: Severity
    confidence: Confidence
    reason: str
    status: AlertStatus
    disposition: AlertDisposition | None
    assigned_to: uuid.UUID | None
    resolution_reason: str | None
    detected_at: datetime
    resolved_at: datetime | None
    updated_at: datetime


class AdminAlertScanResponse(BaseModel):
    """Scan event within an alert window containing hashed device/IP for Fraud Analysts (§9.12)."""

    id: uuid.UUID
    qr_unit_id: uuid.UUID | None
    source: ScanSource
    scan_result: ScanResult
    device_id_hash: str | None
    ip_prefix_hash: str
    region_code: str | None
    location_source: LocationSource | None
    counted: bool
    exclusion_reason: ExclusionReason | None
    is_blocked: bool
    created_at: datetime


class UpdateAdminAlertRequest(BaseModel):
    """Investigate or resolve an alert (§9.13)."""

    status: AlertStatus
    assigned_to: uuid.UUID | None = None
    reason: str | None = Field(default=None, max_length=1000)
    disposition: AlertDisposition | None = None
    resolution_reason: str | None = Field(default=None, max_length=1000)
    block_device_hashes: list[str] | None = None


class DeviceBlocklistItemResponse(BaseModel):
    """Blocked synthetic/attack device hash record (§9.14)."""

    device_id_hash: str
    reason: str
    alert_id: uuid.UUID
    created_by: uuid.UUID
    created_at: datetime


class AdminFraudReportItemResponse(BaseModel):
    """Redacted customer OTP fraud report row (never returns code or phone hash, §9.16)."""

    id: uuid.UUID
    qr_unit_id: uuid.UUID | None
    reported_code_present: bool
    description: str
    status: ReportStatus
    created_at: datetime
    updated_at: datetime


class UpdateAdminFraudReportRequest(BaseModel):
    """Resolve an `OPEN` public fraud report (`Fraud` write role, §9.17)."""

    status: Literal["RESOLVED"]
    reason: str = Field(min_length=1, max_length=1000)
