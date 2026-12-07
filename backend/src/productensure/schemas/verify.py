"""Public verify origin request/response schemas (api-spec §10.3–10.6)."""

import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from productensure.models.enums import ReportStatus, ScanResult


class ScanEventBeaconRequest(BaseModel):
    """Visibility-gated public beacon payload (§10.3)."""

    nonce: str = Field(min_length=10, max_length=512)


class PublicVerifyRequest(BaseModel):
    """Customer PWA in-app QR verification payload (§10.4)."""

    qr_code: str = Field(min_length=1, max_length=200)


class PublicVerifyProductInfo(BaseModel):
    """Safe customer-facing product package metadata (never leaks B2B parties)."""

    brand_name: str
    name: str
    category: str
    pack_size: str | None
    mrp: str
    consumer_helpline: str | None


class PublicVerifyBatchInfo(BaseModel):
    """Safe customer-facing batch metadata."""

    batch_number: str
    mfg_date: date
    exp_date: date


class PublicVerifyResponse(BaseModel):
    """Public verification outcome returned by POST /api/v1/verify (§10.4)."""

    scan_result: ScanResult
    message: str
    label: Literal["SOLD", "IN_STOCK"] | None
    expired: bool
    expires_on: date | None
    product: PublicVerifyProductInfo | None
    batch: PublicVerifyBatchInfo | None


class FraudReportOtpRequest(BaseModel):
    """Public fraud report OTP dispatch payload (§10.5)."""

    phone: str = Field(min_length=4, max_length=32)


class FraudReportOtpResponse(BaseModel):
    """Public OTP challenge metadata (phone number is never echoed)."""

    otp_request_id: uuid.UUID
    expires_in: int
    resend_after: int
    dev_otp: str | None = None


class CreateFraudReportRequest(BaseModel):
    """Public OTP-authenticated fraud report payload (§10.6)."""

    otp_request_id: uuid.UUID
    otp: str = Field(min_length=4, max_length=12)
    qr_code: str | None = Field(default=None, max_length=200)
    description: str = Field(min_length=1, max_length=2000)


class FraudReportCreatedResponse(BaseModel):
    """Public fraud report confirmation receipt."""

    id: uuid.UUID
    status: ReportStatus
