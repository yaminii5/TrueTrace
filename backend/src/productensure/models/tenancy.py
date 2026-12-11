"""§3.2 Tenancy, categories, and delegated partner graph models (5 tables)."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import CITEXT
from sqlalchemy.orm import Mapped, mapped_column

from productensure.core.database import Base
from productensure.models.enums import (
    CompanyRole,
    CompanyStatus,
    CompanyType,
    PartnerLinkStatus,
    pg_enum,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Category(Base):
    """Platform-managed industry product category (`categories`)."""

    __tablename__ = "categories"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    name: Mapped[str] = mapped_column(CITEXT, unique=True, nullable=False)
    slug: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), onupdate=_utcnow, nullable=False
    )


class Company(Base):
    """Single B2B entity account per business (`companies`)."""

    __tablename__ = "companies"
    __table_args__ = (
        CheckConstraint(
            r"gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$'",
            name="ck_companies_gstin_format",
        ),
        Index(
            "uq_companies_gstin_not_null",
            "gstin",
            unique=True,
            postgresql_where=text("gstin IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    type: Mapped[CompanyType] = mapped_column(
        pg_enum(CompanyType, "company_type"), nullable=False
    )
    gstin: Mapped[str | None] = mapped_column(Text, nullable=True)
    primary_category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("categories.id"), nullable=True
    )
    city: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[str | None] = mapped_column(Text, nullable=True)
    country: Mapped[str | None] = mapped_column(Text, nullable=True)
    shop_photo_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[CompanyStatus] = mapped_column(
        pg_enum(CompanyStatus, "company_status"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), onupdate=_utcnow, nullable=False
    )


class CompanyMember(Base):
    """Membership & role mapping user to company (`company_members`)."""

    __tablename__ = "company_members"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id"), primary_key=True)
    role: Mapped[CompanyRole] = mapped_column(
        pg_enum(CompanyRole, "company_role"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )


class PartnerBrandLink(Base):
    """Per-brand partner authorization & brand-level kill-switch (`partner_brand_links`)."""

    __tablename__ = "partner_brand_links"
    __table_args__ = (
        UniqueConstraint("brand_company_id", "partner_company_id", name="uq_brand_partner_link"),
        CheckConstraint("brand_company_id <> partner_company_id", name="ck_pbl_distinct_parties"),
        CheckConstraint(
            "(status <> 'SUSPENDED' OR "
            "(suspended_at IS NOT NULL AND suspension_reason IS NOT NULL)) "
            "AND (status <> 'ACTIVE' OR (suspended_at IS NULL AND rejected_at IS NULL)) "
            "AND (status <> 'REJECTED' OR "
            "(rejected_at IS NOT NULL AND rejection_reason IS NOT NULL))",
            name="ck_pbl_status_fields",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    brand_company_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("companies.id"), nullable=False
    )
    partner_company_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("companies.id"), nullable=False
    )
    invited_by_company_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("companies.id"), nullable=True
    )
    invited_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    status: Mapped[PartnerLinkStatus] = mapped_column(
        pg_enum(PartnerLinkStatus, "partner_link_status"), nullable=False
    )
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(nullable=True)
    suspended_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    suspended_at: Mapped[datetime | None] = mapped_column(nullable=True)
    suspension_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    rejected_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    rejected_at: Mapped[datetime | None] = mapped_column(nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), onupdate=_utcnow, nullable=False
    )


class PartnerInvite(Base):
    """Delegated downstream self-onboarding invite token hash (`partner_invites`)."""

    __tablename__ = "partner_invites"
    __table_args__ = (
        CheckConstraint("target_type <> 'MANUFACTURER'", name="ck_invite_not_manufacturer"),
        CheckConstraint(
            r"invited_phone IS NULL OR invited_phone ~ '^\+[1-9][0-9]{6,14}$'",
            name="ck_invite_phone_e164",
        ),
        CheckConstraint("max_uses > 0", name="ck_invite_max_uses_pos"),
        CheckConstraint("used_count BETWEEN 0 AND max_uses", name="ck_invite_used_bounds"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    token_hash: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    brand_company_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("companies.id"), nullable=False
    )
    inviter_company_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("companies.id"), nullable=False
    )
    target_type: Mapped[CompanyType] = mapped_column(
        pg_enum(CompanyType, "company_type"), nullable=False
    )
    invited_email: Mapped[str | None] = mapped_column(CITEXT, nullable=True)
    invited_phone: Mapped[str | None] = mapped_column(Text, nullable=True)
    max_uses: Mapped[int] = mapped_column(
        Integer, default=1, server_default=text("1"), nullable=False
    )
    used_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        server_default=text("now() + interval '7 days'"), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        default=_utcnow, server_default=text("now()"), nullable=False
    )
