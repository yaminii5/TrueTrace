"""Public Mobile OTP self-onboarding routes for invited retailers (api-spec.md §2.13–2.14)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from productensure.api.v1.auth import build_login_response
from productensure.core.cache import CacheBackend, get_cache_backend
from productensure.core.config import Settings, get_settings
from productensure.core.database import get_db
from productensure.schemas.auth import OtpRequestResponse
from productensure.schemas.tenancy import (
    OnboardingOtpRequest,
    OnboardingRetailerRequest,
    OnboardingRetailerResponse,
)
from productensure.services.notifications import (
    EmailProvider,
    SMSProvider,
    get_email_provider,
    get_sms_provider,
)
from productensure.services.partners import (
    complete_retailer_onboarding,
    request_retailer_onboarding_otp,
)

router = APIRouter(prefix="/onboarding", tags=["onboarding"])


@router.post("/otp", response_model=OtpRequestResponse, status_code=202)
def onboarding_otp_route(
    body: OnboardingOtpRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
    sms_provider: Annotated[SMSProvider, Depends(get_sms_provider)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> OtpRequestResponse:
    """Validate invite token and send Mobile OTP for shop self-onboarding (§2.13)."""
    res = request_retailer_onboarding_otp(
        db,
        settings=settings,
        cache=cache,
        sms_provider=sms_provider,
        invite_token=body.invite_token,
        raw_phone=body.phone,
        client_ip=request.client.host if request.client else None,
    )
    return OtpRequestResponse(
        otp_request_id=res.otp_request_id,
        expires_in=res.expires_in,
        resend_after=res.resend_after,
        dev_otp=res.dev_otp,
    )


@router.post("/retailer", response_model=OnboardingRetailerResponse, status_code=201)
def onboarding_retailer_route(
    body: OnboardingRetailerRequest,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
    email_provider: Annotated[EmailProvider, Depends(get_email_provider)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> OnboardingRetailerResponse:
    """Complete OTP-verified retailer onboarding with multi-brand deduplication (§2.14)."""
    outcome = complete_retailer_onboarding(
        db,
        settings=settings,
        cache=cache,
        email_provider=email_provider,
        invite_token=body.invite_token,
        otp_request_id=body.otp_request_id,
        otp_code=body.otp,
        shop_name=body.shop_name,
        gstin=body.gstin,
        city=body.city,
        state=body.state,
        country=body.country,
    )
    login_resp = build_login_response(outcome.login_outcome, response, settings)
    return OnboardingRetailerResponse(
        company_id=outcome.company_id,
        brand_company_id=outcome.brand_company_id,
        link_status=outcome.link_status,
        session=login_resp.session,
    )
