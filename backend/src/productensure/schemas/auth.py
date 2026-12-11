"""Authentication and session request/response schemas matching api-spec.md §1."""

import uuid

from pydantic import BaseModel, Field

from productensure.models.enums import (
    CompanyRole,
    CompanyStatus,
    CompanyType,
    PlatformRole,
)
from productensure.schemas.common import NormalizedEmail


class PasswordLoginRequest(BaseModel):
    email: NormalizedEmail
    password: str = Field(min_length=1, max_length=256)


class OtpRequestPayload(BaseModel):
    phone: str = Field(min_length=8, max_length=20)


class OtpRequestResponse(BaseModel):
    otp_request_id: uuid.UUID
    expires_in: int
    resend_after: int
    dev_otp: str | None = None


class OtpVerifyRequest(BaseModel):
    phone: str = Field(min_length=8, max_length=20)
    otp: str = Field(min_length=4, max_length=12)


class SelectCompanyRequest(BaseModel):
    login_ticket: str | None = None
    company_id: uuid.UUID | None = None


class ForgotPasswordRequest(BaseModel):
    email: NormalizedEmail


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=8, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class UserSummary(BaseModel):
    id: uuid.UUID
    email: str | None
    phone: str | None
    platform_role: PlatformRole


class MembershipItem(BaseModel):
    company_id: uuid.UUID
    company_name: str
    company_type: CompanyType
    role: CompanyRole


class TokenSession(BaseModel):
    type: str = "TOKENS"
    access_token: str
    expires_in: int


class SelectCompanySession(BaseModel):
    type: str = "SELECT_COMPANY"
    login_ticket: str
    ticket_expires_in: int


class LoginResponse(BaseModel):
    user: UserSummary
    memberships: list[MembershipItem]
    session: TokenSession | SelectCompanySession


class AccessTokenResponse(BaseModel):
    access_token: str
    expires_in: int


class ActiveCompanySummary(BaseModel):
    id: uuid.UUID
    name: str
    type: CompanyType
    status: CompanyStatus
    role: CompanyRole


class MeResponse(BaseModel):
    user: UserSummary
    active_company: ActiveCompanySummary | None
    memberships: list[MembershipItem] = []


class CurrentCompanyResponse(BaseModel):
    id: uuid.UUID
    name: str
    type: CompanyType
    gstin: str | None
    primary_category_id: uuid.UUID | None
    city: str | None
    state: str | None
    country: str | None = None
    status: CompanyStatus
    my_role: CompanyRole
