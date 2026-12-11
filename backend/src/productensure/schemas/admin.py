"""Platform admin router schemas matching api-spec.md §9."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from productensure.models.enums import (
    ActorType,
    CompanyRole,
    CompanyStatus,
    CompanyType,
    PlatformRole,
    UserStatus,
)
from productensure.schemas.common import NormalizedEmail


class AdminCompanyItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    type: CompanyType
    gstin: str | None
    primary_category_id: uuid.UUID | None
    city: str | None
    state: str | None
    country: str | None = None
    status: CompanyStatus
    created_at: datetime
    updated_at: datetime
    dev_invite_url: str | None = None


class AdminCompanyDetail(AdminCompanyItem):
    member_count: int
    partner_link_count: int


class CreateCompanyAdminRequest(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    type: CompanyType
    gstin: str | None = Field(default=None, max_length=20)
    primary_category_id: uuid.UUID | None = None
    city: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=120)
    country: str | None = Field(default=None, max_length=120)
    admin_email: NormalizedEmail | None = None
    admin_phone: str | None = Field(default=None, max_length=20)
    reason: str = Field(min_length=1, max_length=1000)


class AdminReasonRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


class AdminInviteMemberRequest(BaseModel):
    email: NormalizedEmail
    role: CompanyRole
    reason: str = Field(min_length=1, max_length=1000)


class AdminStaffItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str | None
    phone: str | None
    platform_role: PlatformRole
    status: UserStatus
    created_at: datetime
    dev_invite_url: str | None = None


class CreateStaffRequest(BaseModel):
    email: NormalizedEmail
    phone: str | None = Field(default=None, max_length=20)
    platform_role: PlatformRole
    reason: str = Field(min_length=1, max_length=1000)


class UpdateStaffRequest(BaseModel):
    platform_role: PlatformRole | None = None
    status: UserStatus | None = None
    reason: str = Field(min_length=1, max_length=1000)


class AuditLogItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    actor_user_id: uuid.UUID | None
    actor_type: ActorType
    company_id: uuid.UUID | None
    action: str
    entity_type: str
    entity_id: uuid.UUID | None
    previous_value: dict[str, Any] | list[Any] | None
    new_value: dict[str, Any] | list[Any] | None
    reason: str | None
    created_at: datetime


class CreateCategoryAdminRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    slug: str = Field(min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    reason: str = Field(min_length=1, max_length=1000)


class UpdateCategoryAdminRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None
    reason: str = Field(min_length=1, max_length=1000)
