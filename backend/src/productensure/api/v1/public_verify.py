"""Public verification origin JSON API endpoints (api-spec §10.3–10.6)."""

from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Request, Response
from sqlalchemy.orm import Session

from productensure.core.cache import CacheBackend, get_cache_backend
from productensure.core.config import Settings, get_settings
from productensure.core.database import get_db
from productensure.schemas.verify import (
    CreateFraudReportRequest,
    FraudReportCreatedResponse,
    FraudReportOtpRequest,
    FraudReportOtpResponse,
    PublicVerifyRequest,
    PublicVerifyResponse,
    ScanEventBeaconRequest,
)
from productensure.services.notifications import SMSProvider, get_sms_provider
from productensure.services.public_security import PE_DEVICE_COOKIE
from productensure.services.verify import (
    record_beacon_scan,
    request_fraud_report_otp,
    submit_fraud_report,
    verify_in_app,
)

router = APIRouter(tags=["public-verify"])


@router.post("/scan-events", status_code=204)
def scan_events_beacon_route(
    body: ScanEventBeaconRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
    settings: Annotated[Settings, Depends(get_settings)],
    pe_device: Annotated[str | None, Cookie(alias=PE_DEVICE_COOKIE)] = None,
) -> Response:
    """Ingest visibility-gated scan beacon returning 204 for valid nonces (§10.3)."""
    record_beacon_scan(
        db,
        settings=settings,
        cache=cache,
        request=request,
        nonce=body.nonce,
        raw_device_cookie=pe_device,
    )
    return Response(status_code=204)


@router.post("/verify", response_model=PublicVerifyResponse)
def verify_in_app_route(
    body: PublicVerifyRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
    settings: Annotated[Settings, Depends(get_settings)],
    pe_device: Annotated[str | None, Cookie(alias=PE_DEVICE_COOKIE)] = None,
) -> PublicVerifyResponse:
    """Verify QR code for the customer PWA scanner without leaking count/party internals (§10.4)."""
    return verify_in_app(
        db,
        settings=settings,
        cache=cache,
        request=request,
        qr_code=body.qr_code,
        raw_device_cookie=pe_device,
    )


@router.post("/fraud-reports/otp", response_model=FraudReportOtpResponse, status_code=202)
def fraud_report_otp_route(
    body: FraudReportOtpRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
    sms_provider: Annotated[SMSProvider, Depends(get_sms_provider)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> FraudReportOtpResponse:
    """Dispatch mobile OTP for submitting a public fraud report (§10.5)."""
    res = request_fraud_report_otp(
        db,
        settings=settings,
        cache=cache,
        sms_provider=sms_provider,
        request=request,
        raw_phone=body.phone,
    )
    return FraudReportOtpResponse(
        otp_request_id=res.otp_request_id,
        expires_in=res.expires_in,
        resend_after=res.resend_after,
        dev_otp=res.dev_otp,
    )


@router.post("/fraud-reports", response_model=FraudReportCreatedResponse, status_code=201)
def fraud_report_create_route(
    body: CreateFraudReportRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> FraudReportCreatedResponse:
    """Submit an OTP-verified customer fraud report with idempotent retry support (§10.6)."""
    return submit_fraud_report(
        db,
        settings=settings,
        request=request,
        otp_request_id=body.otp_request_id,
        otp=body.otp,
        qr_code=body.qr_code,
        description=body.description,
    )
