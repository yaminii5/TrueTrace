"""Members, partner directory, brand links, invites, and onboarding schemas (api-spec §2)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from productensure.models.enums import (
    CompanyRole,
    CompanyStatus,
    CompanyType,
    PartnerLinkStatus,
    UserStatus,
)
from productensure.schemas.auth import SelectCompanySession, TokenSession
from productensure.schemas.common import NormalizedEmail


class MemberItemResponse(BaseModel):
    user_id: uuid.UUID
    email: str | None
    phone: str | None
    role: CompanyRole
    status: UserStatus
    created_at: datetime


class InviteMemberRequest(BaseModel):
    email: NormalizedEmail
    role: CompanyRole


class InviteMemberResponse(BaseModel):
    email: str
    role: CompanyRole
    dev_invite_url: str | None = None


class UpdateMemberRoleRequest(BaseModel):
    role: CompanyRole


class PartnerSummary(BaseModel):
    id: uuid.UUID
    name: str
    type: CompanyType
    city: str | None
    state: str | None
    country: str | None = None
    status: CompanyStatus


class PartnerLinkResponse(BaseModel):
    id: uuid.UUID
    brand_company_id: uuid.UUID
    partner: PartnerSummary
    status: PartnerLinkStatus
    invited_by_company_id: uuid.UUID | None
    approved_at: datetime | None
    suspended_at: datetime | None
    created_at: datetime
    dev_invite_url: str | None = None


class AddPartnerRequest(BaseModel):
    brand_company_id: uuid.UUID | None = None
    type: CompanyType
    name: str = Field(min_length=2, max_length=200)
    gstin: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=120)
    country: str | None = Field(default=None, max_length=120)
    contact_email: NormalizedEmail | None = None
    contact_phone: str | None = Field(default=None, max_length=20)


class ReasonRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


class CreatePartnerInviteRequest(BaseModel):
    brand_company_id: uuid.UUID | None = None
    target_type: CompanyType
    max_uses: int = Field(default=1, ge=1, le=500)
    expires_in_hours: int = Field(default=168, ge=1, le=720)


class PartnerInviteResponse(BaseModel):
    id: uuid.UUID
    invite_url: str
    target_type: CompanyType
    max_uses: int
    expires_at: datetime


class OnboardingOtpRequest(BaseModel):
    invite_token: str = Field(min_length=8, max_length=256)
    phone: str = Field(min_length=8, max_length=20)


class OnboardingRetailerRequest(BaseModel):
    invite_token: str = Field(min_length=8, max_length=256)
    otp_request_id: uuid.UUID
    otp: str = Field(min_length=4, max_length=12)
    shop_name: str = Field(min_length=2, max_length=200)
    gstin: str | None = Field(default=None, max_length=20)
    city: str = Field(min_length=2, max_length=120)
    state: str = Field(min_length=2, max_length=120)
    country: str | None = Field(default=None, min_length=2, max_length=120)


class AuthorizedBrandResponse(BaseModel):
    brand_company_id: uuid.UUID
    brand_name: str


class OnboardingRetailerResponse(BaseModel):
    company_id: uuid.UUID
    brand_company_id: uuid.UUID
    link_status: PartnerLinkStatus
    session: TokenSession | SelectCompanySession
