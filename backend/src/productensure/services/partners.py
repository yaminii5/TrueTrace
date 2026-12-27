"""Categories, multi-tier partner graph, brand kill-switches, and delegated onboarding."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from productensure.core.cache import CacheBackend
from productensure.core.config import Settings
from productensure.core.errors import AppError
from productensure.core.pagination import decode_cursor, encode_cursor
from productensure.core.security import (
    generate_opaque_token,
    normalize_e164_phone,
    normalize_email,
    normalize_gstin,
    sha256_hex,
)
from productensure.core.tenancy import TenantContext, invalidate_auth_cache
from productensure.models.auth import User
from productensure.models.enums import (
    COMPANY_TIER_RANK,
    ActorType,
    CompanyRole,
    CompanyStatus,
    CompanyType,
    OtpPurpose,
    PartnerLinkStatus,
    PlatformRole,
    UserStatus,
)
from productensure.models.tenancy import (
    Category,
    Company,
    CompanyMember,
    PartnerBrandLink,
    PartnerInvite,
)
from productensure.repositories.tenancy_repo import PartnerRepository
from productensure.services.audit import record_audit_log
from productensure.services.auth import (
    LoginOutcome,
    issue_invite_link,
    resolve_login_session,
)
from productensure.services.company_settings import assert_tier_enabled_for_brand
from productensure.services.notifications import EmailProvider, SMSProvider
from productensure.services.otp import (
    OTP_EXPIRY_SECONDS,
    OtpDispatchResult,
    issue_otp_challenge,
    verify_and_consume_otp,
)


@dataclass(frozen=True, slots=True)
class PartnerInviteCreated:
    invite: PartnerInvite
    invite_url: str


@dataclass(frozen=True, slots=True)
class RetailerOnboardingOutcome:
    company_id: uuid.UUID
    brand_company_id: uuid.UUID
    link_status: PartnerLinkStatus
    login_outcome: LoginOutcome


def assert_brand_link_is_active(link: PartnerBrandLink | None) -> PartnerBrandLink:
    """Validate an intermediary/retailer holds an ACTIVE PartnerBrandLink."""
    if link is None:
        raise AppError("BRAND_LINK_NOT_FOUND")
    if link.status == PartnerLinkStatus.SUSPENDED:
        raise AppError("BRAND_LINK_SUSPENDED")
    if link.status == PartnerLinkStatus.REJECTED:
        raise AppError("BRAND_LINK_REJECTED")
    if link.status == PartnerLinkStatus.PENDING_APPROVAL:
        raise AppError("BRAND_LINK_PENDING")
    return link


def list_active_categories(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    q: str | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[Category], str | None]:
    """List paginated active categories readable by all authenticated B2B users (§2.5)."""
    filters = {"q": q or ""}
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = PartnerRepository.list_active_categories(
        db, ctx, q=q, limit=limit, cursor=decoded
    )
    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = (
        encode_cursor(
            settings,
            sort_value=items[-1].created_at,
            row_id=items[-1].id,
            filters=filters,
        )
        if has_more and items
        else None
    )
    return items, next_cursor


def list_partners(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    brand_id: uuid.UUID | None,
    partner_type: CompanyType | None,
    status: PartnerLinkStatus | None,
    q: str | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[tuple[PartnerBrandLink, Company]], str | None]:
    """List authorized partners visible to active company per database.md §4 (§2.6)."""
    if ctx.company_type == CompanyType.RETAILER:
        raise AppError("COMPANY_TYPE_FORBIDDEN")

    filters = {
        "cid": str(ctx.company_id),
        "brand_id": str(brand_id) if brand_id else "",
        "type": partner_type.value if partner_type else "",
        "status": status.value if status else "",
        "q": q or "",
    }
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = PartnerRepository.list_partner_links(
        db,
        ctx,
        brand_id=brand_id,
        partner_type=partner_type,
        status=status,
        q=q,
        limit=limit,
        cursor=decoded,
    )
    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = (
        encode_cursor(
            settings,
            sort_value=items[-1][0].created_at,
            row_id=items[-1][0].id,
            filters=filters,
        )
        if has_more and items
        else None
    )
    return items, next_cursor


def list_authorized_brands(
    db: Session,
    ctx: TenantContext,
) -> list[tuple[uuid.UUID, str]]:
    """List active brand manufacturers authorizing the active company."""
    return PartnerRepository.list_authorized_brands(db, ctx)


def _resolve_or_create_partner_entity(
    db: Session,
    *,
    settings: Settings,
    email_provider: EmailProvider,
    target_type: CompanyType,
    name: str,
    gstin: str | None,
    city: str | None,
    state: str | None,
    country: str | None = None,
    contact_email: str | None,
    contact_phone: str | None,
    activate_user_immediately: bool,
) -> tuple[Company, User, str | None]:
    """Deduplicate business by GSTIN or contact phone/email to preserve one account per shop."""
    norm_gstin = normalize_gstin(gstin)
    norm_phone = normalize_e164_phone(contact_phone) if contact_phone else None
    norm_email = normalize_email(contact_email) if contact_email else None

    existing_by_gstin: Company | None = None
    if norm_gstin is not None:
        existing_by_gstin = db.execute(
            select(Company).where(Company.gstin == norm_gstin)
        ).scalar_one_or_none()
        if existing_by_gstin is not None and existing_by_gstin.type != target_type:
            raise AppError(
                "GSTIN_CONFLICT",
                detail="This GSTIN is already registered under a different company tier.",
            )

    matched_user: User | None = None
    if norm_phone is not None:
        matched_user = db.execute(
            select(User).where(User.phone == norm_phone)
        ).scalar_one_or_none()
    if matched_user is None and norm_email is not None:
        matched_user = db.execute(
            select(User).where(User.email == norm_email)
        ).scalar_one_or_none()

    existing_by_contact: Company | None = None
    if matched_user is not None:
        existing_by_contact = db.execute(
            select(Company)
            .join(CompanyMember, CompanyMember.company_id == Company.id)
            .where(CompanyMember.user_id == matched_user.id, Company.type == target_type)
            .order_by(Company.created_at.asc(), Company.id.asc())
            .limit(1)
        ).scalar_one_or_none()

    if (
        existing_by_gstin is not None
        and existing_by_contact is not None
        and existing_by_gstin.id != existing_by_contact.id
    ):
        raise AppError(
            "GSTIN_CONFLICT",
            detail="Contact details belong to a different existing company than this GSTIN.",
        )

    if existing_by_gstin is not None and existing_by_contact is None:
        raise AppError(
            "GSTIN_CONFLICT",
            detail="This GSTIN is already registered to an existing company.",
        )

    company = existing_by_gstin or existing_by_contact
    if company is not None and norm_gstin is not None and company.gstin != norm_gstin:
        if company.gstin is not None:
            raise AppError(
                "GSTIN_CONFLICT",
                detail="Existing business profile already carries a different GSTIN.",
            )
        company.gstin = norm_gstin
        db.flush()

    now = datetime.now(UTC)
    if company is None:
        company = Company(
            id=uuid.uuid4(),
            name=name.strip(),
            type=target_type,
            gstin=norm_gstin,
            city=city.strip() if city else None,
            state=state.strip() if state else None,
            country=country.strip() if country else None,
            status=CompanyStatus.ACTIVE,
            created_at=now,
            updated_at=now,
        )
        db.add(company)
        db.flush()

    dev_invite_url: str | None = None
    if matched_user is None:
        if not norm_email and not norm_phone:
            raise AppError(
                "VALIDATION_FAILED",
                detail="At least one contact_email or contact_phone is required.",
                errors=[{"field": "contact_phone", "message": "Phone or email is required."}],
            )
        matched_user = User(
            id=uuid.uuid4(),
            email=norm_email,
            phone=norm_phone,
            platform_role=PlatformRole.NONE,
            status=UserStatus.ACTIVE if activate_user_immediately else UserStatus.INVITED,
            created_at=now,
            updated_at=now,
        )
        db.add(matched_user)
        db.flush()
        if norm_email and not activate_user_immediately:
            dev_invite_url = issue_invite_link(
                db,
                settings=settings,
                email_provider=email_provider,
                user_id=matched_user.id,
                email=norm_email,
            )
    elif activate_user_immediately and matched_user.status == UserStatus.INVITED:
        matched_user.status = UserStatus.ACTIVE
        db.flush()

    existing_member = db.execute(
        select(CompanyMember).where(
            CompanyMember.user_id == matched_user.id,
            CompanyMember.company_id == company.id,
        )
    ).scalar_one_or_none()
    if existing_member is None:
        db.add(
            CompanyMember(
                user_id=matched_user.id,
                company_id=company.id,
                role=CompanyRole.COMPANY_ADMIN,
                created_at=now,
            )
        )
        db.flush()

    return company, matched_user, dev_invite_url


def _validate_target_tier_for_partner_add(
    sender_type: CompanyType,
    target_type: CompanyType,
) -> None:
    if sender_type not in (
        CompanyType.MANUFACTURER,
        CompanyType.DISTRIBUTOR,
        CompanyType.SUPPLIER,
    ):
        raise AppError("COMPANY_TYPE_FORBIDDEN")

    if COMPANY_TIER_RANK[sender_type] >= COMPANY_TIER_RANK[target_type]:
        raise AppError("INVALID_TIER_DIRECTION")

    if sender_type == CompanyType.DISTRIBUTOR and target_type not in (
        CompanyType.SUPPLIER,
        CompanyType.DEALER,
    ):
        raise AppError(
            "INVALID_TIER_DIRECTION",
            detail=(
                "Distributors may submit SUPPLIER or DEALER partners here; "
                "use invites for RETAILERS."
            ),
        )
    if sender_type == CompanyType.SUPPLIER and target_type != CompanyType.DEALER:
        raise AppError(
            "INVALID_TIER_DIRECTION",
            detail="Suppliers may submit DEALER partners here; use invites for RETAILERS.",
        )


def add_partner_for_brand(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    email_provider: EmailProvider,
    brand_company_id: uuid.UUID | None,
    partner_type: CompanyType,
    name: str,
    gstin: str | None,
    city: str | None,
    state: str | None,
    country: str | None = None,
    contact_email: str | None,
    contact_phone: str | None,
) -> tuple[PartnerBrandLink, Company, str | None]:
    """Add downstream partner (`ACTIVE` if Mfr, `PENDING_APPROVAL` if Dst/Sup) (§2.7)."""
    _validate_target_tier_for_partner_add(ctx.company_type, partner_type)

    if ctx.company_type == CompanyType.MANUFACTURER:
        resolved_brand_id = ctx.company_id
        initial_status = PartnerLinkStatus.ACTIVE
    else:
        if brand_company_id is None:
            raise AppError(
                "VALIDATION_FAILED",
                detail="brand_company_id is required when submitting downstream partners.",
                errors=[{"field": "brand_company_id", "message": "Required for intermediaries."}],
            )
        inviter_link = PartnerRepository.get_inviter_brand_link(
            db, ctx, brand_company_id=brand_company_id
        )
        assert_brand_link_is_active(inviter_link)
        resolved_brand_id = brand_company_id
        initial_status = PartnerLinkStatus.PENDING_APPROVAL

    assert_tier_enabled_for_brand(
        db, brand_company_id=resolved_brand_id, target_tier=partner_type
    )

    partner_company, _, dev_invite_url = _resolve_or_create_partner_entity(
        db,
        settings=settings,
        email_provider=email_provider,
        target_type=partner_type,
        name=name,
        gstin=gstin,
        city=city,
        state=state,
        country=country,
        contact_email=contact_email,
        contact_phone=contact_phone,
        activate_user_immediately=False,
    )

    if partner_company.id == resolved_brand_id:
        raise AppError("INVALID_TIER_DIRECTION")

    existing_link = PartnerRepository.get_existing_brand_partner_link(
        db,
        ctx,
        brand_company_id=resolved_brand_id,
        partner_company_id=partner_company.id,
    )
    if existing_link is not None:
        if existing_link.status == PartnerLinkStatus.REJECTED:
            raise AppError("PREVIOUSLY_REJECTED")
        raise AppError("PARTNER_LINK_EXISTS")

    now = datetime.now(UTC)
    link = PartnerBrandLink(
        id=uuid.uuid4(),
        brand_company_id=resolved_brand_id,
        partner_company_id=partner_company.id,
        invited_by_company_id=ctx.company_id,
        invited_by_user_id=ctx.user_id,
        status=initial_status,
        approved_by=ctx.user_id if initial_status == PartnerLinkStatus.ACTIVE else None,
        approved_at=now if initial_status == PartnerLinkStatus.ACTIVE else None,
        created_at=now,
        updated_at=now,
    )
    db.add(link)
    db.flush()
    return link, partner_company, dev_invite_url


def approve_partner_link(
    db: Session,
    ctx: TenantContext,
    *,
    partner_company_id: uuid.UUID,
) -> tuple[PartnerBrandLink, Company]:
    """Manufacturer approves a `PENDING_APPROVAL` partner link (§2.8)."""
    row = PartnerRepository.get_brand_link_for_brand(
        db, ctx, partner_company_id=partner_company_id
    )
    if row is None:
        raise AppError("NOT_FOUND")
    link, partner = row
    if link.status != PartnerLinkStatus.PENDING_APPROVAL:
        raise AppError("PARTNER_NOT_PENDING")

    now = datetime.now(UTC)
    link.status = PartnerLinkStatus.ACTIVE
    link.approved_by = ctx.user_id
    link.approved_at = now
    link.updated_at = now
    db.flush()
    record_audit_log(
        db,
        actor_user_id=ctx.user_id,
        actor_type=ActorType.USER,
        company_id=ctx.company_id,
        action="PARTNER_LINK_APPROVE",
        entity_type="partner_brand_link",
        entity_id=link.id,
        previous_value={"status": PartnerLinkStatus.PENDING_APPROVAL.value},
        new_value={"status": PartnerLinkStatus.ACTIVE.value},
    )
    return link, partner


def reject_partner_link(
    db: Session,
    ctx: TenantContext,
    *,
    partner_company_id: uuid.UUID,
    reason: str,
) -> tuple[PartnerBrandLink, Company]:
    """Manufacturer terminally rejects a `PENDING_APPROVAL` link with required reason (§2.9)."""
    clean_reason = reason.strip()
    if not clean_reason:
        raise AppError(
            "VALIDATION_FAILED",
            detail="A rejection reason is required.",
            errors=[{"field": "reason", "message": "Reason cannot be blank."}],
        )
    row = PartnerRepository.get_brand_link_for_brand(
        db, ctx, partner_company_id=partner_company_id
    )
    if row is None:
        raise AppError("NOT_FOUND")
    link, partner = row
    if link.status != PartnerLinkStatus.PENDING_APPROVAL:
        raise AppError("PARTNER_NOT_PENDING")

    now = datetime.now(UTC)
    link.status = PartnerLinkStatus.REJECTED
    link.rejected_by = ctx.user_id
    link.rejected_at = now
    link.rejection_reason = clean_reason
    link.updated_at = now
    db.flush()
    record_audit_log(
        db,
        actor_user_id=ctx.user_id,
        actor_type=ActorType.USER,
        company_id=ctx.company_id,
        action="PARTNER_LINK_REJECT",
        entity_type="partner_brand_link",
        entity_id=link.id,
        previous_value={"status": PartnerLinkStatus.PENDING_APPROVAL.value},
        new_value={"status": PartnerLinkStatus.REJECTED.value},
        reason=clean_reason,
    )
    return link, partner


def suspend_partner_link(
    db: Session,
    ctx: TenantContext,
    *,
    partner_company_id: uuid.UUID,
    reason: str,
) -> tuple[PartnerBrandLink, Company]:
    """Suspend partner authorization strictly for the calling brand (brand kill-switch) (§2.10)."""
    clean_reason = reason.strip()
    if not clean_reason:
        raise AppError(
            "VALIDATION_FAILED",
            detail="A suspension reason is required.",
            errors=[{"field": "reason", "message": "Reason cannot be blank."}],
        )
    row = PartnerRepository.get_brand_link_for_brand(
        db, ctx, partner_company_id=partner_company_id
    )
    if row is None:
        raise AppError("NOT_FOUND")
    link, partner = row
    if link.status == PartnerLinkStatus.REJECTED:
        raise AppError("PREVIOUSLY_REJECTED")

    now = datetime.now(UTC)
    prev = link.status.value
    link.status = PartnerLinkStatus.SUSPENDED
    link.suspended_by = ctx.user_id
    link.suspended_at = now
    link.suspension_reason = clean_reason
    link.updated_at = now
    db.flush()
    record_audit_log(
        db,
        actor_user_id=ctx.user_id,
        actor_type=ActorType.USER,
        company_id=ctx.company_id,
        action="PARTNER_LINK_SUSPEND",
        entity_type="partner_brand_link",
        entity_id=link.id,
        previous_value={"status": prev},
        new_value={"status": PartnerLinkStatus.SUSPENDED.value},
        reason=clean_reason,
    )
    return link, partner


def reactivate_partner_link(
    db: Session,
    ctx: TenantContext,
    *,
    partner_company_id: uuid.UUID,
    reason: str,
) -> tuple[PartnerBrandLink, Company]:
    """Reactivate a suspended brand link; terminally REJECTED links require Admin (§2.11)."""
    clean_reason = reason.strip()
    if not clean_reason:
        raise AppError(
            "VALIDATION_FAILED",
            detail="A reactivation reason is required.",
            errors=[{"field": "reason", "message": "Reason cannot be blank."}],
        )
    row = PartnerRepository.get_brand_link_for_brand(
        db, ctx, partner_company_id=partner_company_id
    )
    if row is None:
        raise AppError("NOT_FOUND")
    link, partner = row
    if link.status == PartnerLinkStatus.REJECTED:
        raise AppError("PREVIOUSLY_REJECTED")

    now = datetime.now(UTC)
    prev = link.status.value
    link.status = PartnerLinkStatus.ACTIVE
    link.suspended_by = None
    link.suspended_at = None
    link.suspension_reason = None
    if link.approved_at is None:
        link.approved_by = ctx.user_id
        link.approved_at = now
    link.updated_at = now
    db.flush()
    record_audit_log(
        db,
        actor_user_id=ctx.user_id,
        actor_type=ActorType.USER,
        company_id=ctx.company_id,
        action="PARTNER_LINK_REACTIVATE",
        entity_type="partner_brand_link",
        entity_id=link.id,
        previous_value={"status": prev},
        new_value={"status": PartnerLinkStatus.ACTIVE.value},
        reason=clean_reason,
    )
    return link, partner


def create_partner_invite(
    db: Session,
    ctx: TenantContext,
    *,
    settings: Settings,
    brand_company_id: uuid.UUID | None,
    target_type: CompanyType,
    max_uses: int,
    expires_in_hours: int,
) -> PartnerInviteCreated:
    """Create delegated downstream self-onboarding invite URL (§2.12)."""
    if ctx.company_type == CompanyType.RETAILER:
        raise AppError("COMPANY_TYPE_FORBIDDEN")
    if target_type not in (CompanyType.DEALER, CompanyType.RETAILER):
        raise AppError("INVALID_TIER_DIRECTION")
    if COMPANY_TIER_RANK[ctx.company_type] >= COMPANY_TIER_RANK[target_type]:
        raise AppError("INVALID_TIER_DIRECTION")
    if ctx.company_type == CompanyType.DEALER and target_type != CompanyType.RETAILER:
        raise AppError(
            "INVALID_TIER_DIRECTION",
            detail="Dealers may only generate invites for RETAILER shops.",
        )

    if ctx.company_type == CompanyType.MANUFACTURER:
        resolved_brand_id = ctx.company_id
    else:
        if brand_company_id is None:
            raise AppError(
                "VALIDATION_FAILED",
                detail="brand_company_id is required for intermediary invites.",
                errors=[{"field": "brand_company_id", "message": "Required for intermediaries."}],
            )
        inviter_link = PartnerRepository.get_inviter_brand_link(
            db, ctx, brand_company_id=brand_company_id
        )
        assert_brand_link_is_active(inviter_link)
        resolved_brand_id = brand_company_id

    assert_tier_enabled_for_brand(
        db, brand_company_id=resolved_brand_id, target_tier=target_type
    )

    raw_token = generate_opaque_token(24)
    invite = PartnerRepository.save_partner_invite(
        db,
        ctx,
        token_hash=sha256_hex(raw_token),
        brand_company_id=resolved_brand_id,
        target_type=target_type,
        invited_email=None,
        invited_phone=None,
        max_uses=max_uses,
        expires_at=datetime.now(UTC) + timedelta(hours=expires_in_hours),
    )
    return PartnerInviteCreated(
        invite=invite,
        invite_url=f"{settings.public_app_base_url}/onboarding?invite={raw_token}",
    )


def _validate_invite_row(invite: PartnerInvite | None) -> PartnerInvite:
    if invite is None or invite.revoked_at is not None:
        raise AppError("INVITE_TOKEN_INVALID")
    now = datetime.now(UTC)
    if invite.expires_at <= now or invite.used_count >= invite.max_uses:
        raise AppError("INVITE_EXPIRED")
    return invite


def request_retailer_onboarding_otp(
    db: Session,
    *,
    settings: Settings,
    cache: CacheBackend,
    sms_provider: SMSProvider,
    invite_token: str,
    raw_phone: str,
    client_ip: str | None,
) -> OtpDispatchResult:
    """Validate invite link and dispatch OTP for retailer self-onboarding (§2.13)."""
    invite = db.execute(
        select(PartnerInvite).where(PartnerInvite.token_hash == sha256_hex(invite_token.strip()))
    ).scalar_one_or_none()
    _validate_invite_row(invite)

    phone = normalize_e164_phone(raw_phone)
    result = issue_otp_challenge(
        db,
        settings=settings,
        cache=cache,
        sms_provider=sms_provider,
        raw_phone=phone,
        purpose=OtpPurpose.PARTNER_ONBOARDING,
        client_ip=client_ip,
        send_sms=True,
    )
    # Temporarily hold raw E.164 phone for 5m in CacheBackend (never written to otp_challenges).
    cache.set(f"onb_phone:{result.otp_request_id}", phone, ttl_seconds=OTP_EXPIRY_SECONDS)
    db.commit()
    return result


def complete_retailer_onboarding(
    db: Session,
    *,
    settings: Settings,
    cache: CacheBackend,
    email_provider: EmailProvider,
    invite_token: str,
    otp_request_id: uuid.UUID,
    otp_code: str,
    shop_name: str,
    gstin: str | None,
    city: str,
    state: str,
    country: str | None = None,
) -> RetailerOnboardingOutcome:
    """Verify OTP, deduplicate multi-brand shop, and create ACTIVE link & session (§2.14)."""
    invite_row = db.execute(
        select(PartnerInvite)
        .where(PartnerInvite.token_hash == sha256_hex(invite_token.strip()))
        .with_for_update()
    ).scalar_one_or_none()
    invite = _validate_invite_row(invite_row)

    verified_phone = cache.get(f"onb_phone:{otp_request_id}")
    verify_and_consume_otp(
        db,
        settings=settings,
        purpose=OtpPurpose.PARTNER_ONBOARDING,
        otp_code=otp_code,
        otp_request_id=otp_request_id,
        mark_consumed=True,
    )
    if not verified_phone:
        raise AppError("OTP_EXPIRED")

    company, user, _ = _resolve_or_create_partner_entity(
        db,
        settings=settings,
        email_provider=email_provider,
        target_type=invite.target_type,
        name=shop_name,
        gstin=gstin,
        city=city,
        state=state,
        country=country,
        contact_email=None,
        contact_phone=verified_phone,
        activate_user_immediately=True,
    )

    existing_link = db.execute(
        select(PartnerBrandLink).where(
            PartnerBrandLink.brand_company_id == invite.brand_company_id,
            PartnerBrandLink.partner_company_id == company.id,
        )
    ).scalar_one_or_none()
    if existing_link is not None:
        if existing_link.status == PartnerLinkStatus.REJECTED:
            raise AppError("PREVIOUSLY_REJECTED")
        raise AppError("PARTNER_LINK_EXISTS")

    now = datetime.now(UTC)
    db.add(
        PartnerBrandLink(
            id=uuid.uuid4(),
            brand_company_id=invite.brand_company_id,
            partner_company_id=company.id,
            invited_by_company_id=invite.inviter_company_id,
            invited_by_user_id=invite.created_by,
            status=PartnerLinkStatus.ACTIVE,
            approved_by=invite.created_by,
            approved_at=now,
            created_at=now,
            updated_at=now,
        )
    )
    invite.used_count += 1
    db.flush()

    login_outcome = resolve_login_session(db, settings=settings, cache=cache, user=user)
    cache.delete(f"onb_phone:{otp_request_id}")
    db.commit()
    invalidate_auth_cache(cache, user_id=user.id, company_id=company.id)

    return RetailerOnboardingOutcome(
        company_id=company.id,
        brand_company_id=invite.brand_company_id,
        link_status=PartnerLinkStatus.ACTIVE,
        login_outcome=login_outcome,
    )
