"""Platform admin company, staff, partner override, and audit-log services (api-spec §9)."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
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
from productensure.core.tenancy import AuthenticatedActor, invalidate_auth_cache
from productensure.models.audit import UnitStatusEvent
from productensure.models.auth import RefreshToken, User
from productensure.models.enums import (
    ActorType,
    AlertStatus,
    CompanyRole,
    CompanyStatus,
    CompanyType,
    InventoryEventType,
    InventoryStatus,
    MissingResolution,
    PartnerLinkStatus,
    PlatformRole,
    ReportStatus,
    ShipmentItemStatus,
    UnitAction,
    UnitStatus,
    UserStatus,
)
from productensure.models.supply_chain import Inventory, InventoryEvent
from productensure.models.tenancy import (
    Category,
    Company,
    CompanyMember,
    PartnerBrandLink,
    PartnerInvite,
)
from productensure.models.verification import FraudAlert, FraudReport
from productensure.repositories.admin_repo import AdminRepository
from productensure.schemas.admin import (
    AdminCompanyBrandSummary,
    AdminCompanyDetail,
    AdminCompanyItem,
    AdminCompanyMemberItem,
    AdminCompanyPartnerLinkItem,
    AdminOverviewResponse,
    AdminStaffAssigneeItem,
    AdminUnitDetailResponse,
    AuditLogItem,
    FraudSummaryResponse,
    OpsActionQueueResponse,
    OpsMissingShipmentItem,
    OpsSummaryResponse,
    OpsSuspendedCompanyItem,
    SupportEscalateEntityType,
    SupportEscalateTarget,
    SupportEscalationItem,
    SupportInvitesResponse,
    SupportInviteStatus,
    SupportMemberInviteItem,
    SupportPartnerInviteItem,
    SupportResendMemberInviteResponse,
    SupportResendPartnerInviteResponse,
    SupportSummaryResponse,
)
from productensure.schemas.catalog import UnitDetailResponse, UnitResponse
from productensure.schemas.custody import ResolveMissingResponse
from productensure.services.audit import record_audit_log
from productensure.services.auth import issue_invite_link
from productensure.services.catalog import (
    apply_unit_revocation,
    serialize_unit,
    serialize_unit_detail,
)
from productensure.services.notifications import EmailProvider, expose_dev_url


def _require_reason(reason: str) -> str:
    clean = reason.strip()
    if not clean:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Admin write operations require a non-empty reason.",
            errors=[{"field": "reason", "message": "Reason is required."}],
        )
    return clean


def _serialize_admin_companies(
    db: Session, companies: list[Company]
) -> list[AdminCompanyItem]:
    company_ids = [c.id for c in companies]
    member_counts, link_counts, linked_brands = AdminRepository.get_companies_summaries(
        db, company_ids
    )
    out: list[AdminCompanyItem] = []
    for c in companies:
        base = AdminCompanyItem.model_validate(c)
        brands = [
            AdminCompanyBrandSummary(
                link_id=b["link_id"],
                brand_company_id=b["brand_company_id"],
                brand_name=b["brand_name"],
                status=b["status"],
            )
            for b in linked_brands.get(c.id, [])
        ]
        out.append(
            base.model_copy(
                update={
                    "member_count": member_counts.get(c.id, 0),
                    "partner_link_count": link_counts.get(c.id, 0),
                    "linked_brands": brands,
                }
            )
        )
    return out


def get_platform_overview_admin(db: Session) -> AdminOverviewResponse:
    """Fetch platform-wide governance & trust counts for the Admin Dashboard."""
    raw = AdminRepository.get_platform_overview(db)
    return AdminOverviewResponse.model_validate(raw)


def list_companies_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    settings: Settings,
    company_type: CompanyType | None,
    downstream_only: bool = False,
    status: CompanyStatus | None,
    q: str | None,
    brand_company_id: uuid.UUID | None = None,
    link_status: PartnerLinkStatus | None = None,
    limit: int,
    cursor: str | None,
) -> tuple[list[AdminCompanyItem], str | None]:
    """List companies with automatic ADMIN_READ auditing (§9.1)."""
    filters = {
        "type": company_type.value if company_type else "",
        "ds": "1" if downstream_only else "",
        "status": status.value if status else "",
        "q": q or "",
        "brand": str(brand_company_id) if brand_company_id else "",
        "lstatus": link_status.value if link_status else "",
    }
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = AdminRepository.list_companies(
        db,
        company_type=company_type,
        downstream_only=downstream_only,
        status=status,
        q=q,
        brand_company_id=brand_company_id,
        link_status=link_status,
        limit=limit,
        cursor=decoded,
    )
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=None,
        action="ADMIN_READ",
        entity_type="companies_list",
    )
    db.commit()
    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = (
        encode_cursor(
            settings, sort_value=items[-1].created_at, row_id=items[-1].id, filters=filters
        )
        if has_more and items
        else None
    )
    return _serialize_admin_companies(db, items), next_cursor


def create_company_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    settings: Settings,
    email_provider: EmailProvider,
    name: str,
    company_type: CompanyType,
    gstin: str | None,
    primary_category_id: uuid.UUID | None,
    city: str | None,
    state: str | None,
    country: str | None = None,
    admin_email: str | None,
    admin_phone: str | None,
    reason: str,
) -> tuple[Company, str | None]:
    """Create ACTIVE company (typically Manufacturer) and invite its first CA (§9.2)."""
    clean_reason = _require_reason(reason)
    norm_email = normalize_email(admin_email) if admin_email else None
    norm_phone = normalize_e164_phone(admin_phone) if admin_phone else None
    if not norm_email and not norm_phone:
        raise AppError(
            "VALIDATION_FAILED",
            detail="At least one of admin_email or admin_phone is required.",
            errors=[{"field": "admin_email", "message": "Provide admin_email or admin_phone."}],
        )

    norm_gstin = normalize_gstin(gstin)
    if norm_gstin:
        dup = db.execute(select(Company).where(Company.gstin == norm_gstin)).scalar_one_or_none()
        if dup is not None:
            raise AppError("GSTIN_CONFLICT", detail="A company with this GSTIN already exists.")

    now = datetime.now(UTC)
    company = Company(
        id=uuid.uuid4(),
        name=name.strip(),
        type=company_type,
        gstin=norm_gstin,
        primary_category_id=primary_category_id,
        city=city.strip() if city else None,
        state=state.strip() if state else None,
        country=country.strip() if country else None,
        status=CompanyStatus.ACTIVE,
        created_at=now,
        updated_at=now,
    )
    db.add(company)
    db.flush()

    user: User | None = None
    if norm_email:
        user = db.execute(select(User).where(User.email == norm_email)).scalar_one_or_none()
    if user is None and norm_phone:
        user = db.execute(select(User).where(User.phone == norm_phone)).scalar_one_or_none()

    dev_invite_url: str | None = None
    if user is None:
        user = User(
            id=uuid.uuid4(),
            email=norm_email,
            phone=norm_phone,
            platform_role=PlatformRole.NONE,
            status=UserStatus.INVITED,
            created_at=now,
            updated_at=now,
        )
        db.add(user)
        db.flush()
        if norm_email:
            dev_invite_url = issue_invite_link(
                db,
                settings=settings,
                email_provider=email_provider,
                user_id=user.id,
                email=norm_email,
            )

    db.add(
        CompanyMember(
            user_id=user.id,
            company_id=company.id,
            role=CompanyRole.COMPANY_ADMIN,
            created_at=now,
        )
    )
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=company.id,
        action="COMPANY_CREATE",
        entity_type="company",
        entity_id=company.id,
        new_value={"name": company.name, "type": company.type.value, "gstin": company.gstin},
        reason=clean_reason,
    )
    db.flush()
    return company, dev_invite_url


def get_company_detail_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    company_id: uuid.UUID,
) -> AdminCompanyDetail:
    """Fetch company summary + member count + brand link summary with ADMIN_READ audit (§9.3)."""
    company = AdminRepository.get_company(db, company_id)
    if company is None:
        raise AppError("NOT_FOUND")
    serialized = _serialize_admin_companies(db, [company])[0]
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=company.id,
        action="ADMIN_READ",
        entity_type="company",
        entity_id=company.id,
    )
    db.commit()
    return AdminCompanyDetail(**serialized.model_dump())


def list_company_partners_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    settings: Settings,
    company_id: uuid.UUID,
    status: PartnerLinkStatus | None,
    partner_type: CompanyType | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[AdminCompanyPartnerLinkItem], str | None]:
    """List brand-to-partner links for a company (brand's downstream or partner's brands)."""
    company = AdminRepository.get_company(db, company_id)
    if company is None:
        raise AppError("NOT_FOUND")
    is_brand = company.type == CompanyType.MANUFACTURER
    filters = {
        "cid": str(company_id),
        "status": status.value if status else "",
        "ptype": partner_type.value if partner_type else "",
    }
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = AdminRepository.list_company_partners(
        db,
        company_id=company_id,
        is_brand=is_brand,
        status=status,
        partner_type=partner_type,
        limit=limit,
        cursor=decoded,
    )
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=company.id,
        action="ADMIN_READ",
        entity_type="company_partners",
        entity_id=company.id,
    )
    db.commit()
    has_more = len(rows) > limit
    page = rows[:limit]
    items = [
        AdminCompanyPartnerLinkItem(
            link_id=link.id,
            brand_company_id=brand.id,
            brand_name=brand.name,
            partner_company_id=partner.id,
            partner_name=partner.name,
            partner_type=partner.type,
            partner_city=partner.city,
            partner_state=partner.state,
            partner_country=partner.country,
            partner_status=partner.status,
            invited_by_company_id=link.invited_by_company_id,
            invited_by_company_name=inviter.name if inviter is not None else None,
            status=link.status,
            approved_at=link.approved_at,
            suspended_at=link.suspended_at,
            suspension_reason=link.suspension_reason,
            rejected_at=link.rejected_at,
            rejection_reason=link.rejection_reason,
            created_at=link.created_at,
        )
        for link, brand, partner, inviter in page
    ]
    next_cursor = (
        encode_cursor(
            settings, sort_value=page[-1][0].created_at, row_id=page[-1][0].id, filters=filters
        )
        if has_more and page
        else None
    )
    return items, next_cursor


def list_company_members_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    company_id: uuid.UUID,
) -> list[AdminCompanyMemberItem]:
    """List existing members belonging to `company_id`."""
    company = AdminRepository.get_company(db, company_id)
    if company is None:
        raise AppError("NOT_FOUND")
    rows = AdminRepository.list_company_members(db, company_id)
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=company.id,
        action="ADMIN_READ",
        entity_type="company_members",
        entity_id=company.id,
    )
    db.commit()
    return [
        AdminCompanyMemberItem(
            user_id=user.id,
            email=user.email,
            phone=user.phone,
            role=member.role,
            status=user.status,
            created_at=member.created_at,
        )
        for member, user in rows
    ]


def list_staff_assignees_admin(db: Session) -> list[AdminStaffAssigneeItem]:
    """Return active internal platform staff options for fraud alert assignment."""
    users = AdminRepository.list_staff_assignees(db)
    return [AdminStaffAssigneeItem.model_validate(u) for u in users]


def get_unit_by_id_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    unit_id: uuid.UUID,
) -> AdminUnitDetailResponse:
    """Global admin inspection of any QR unit without requiring company_id upfront."""
    row = AdminRepository.get_unit_with_context(db, unit_id=unit_id)
    if row is None:
        raise AppError("NOT_FOUND")
    unit, batch, product, brand, holder = row
    history = AdminRepository.list_unit_history(db, unit_id=unit.id)
    detail = serialize_unit_detail(unit, batch, history, hide_shipment_id=False, db=db)
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=unit.company_id,
        action="ADMIN_READ",
        entity_type="qr_unit",
        entity_id=unit.id,
    )
    db.commit()
    return AdminUnitDetailResponse(
        **detail.model_dump(exclude={"current_holder_name"}),
        brand_company_id=brand.id,
        brand_name=brand.name,
        current_holder_name=holder.name,
        product_name=product.name,
        product_sku=product.sku,
        batch_number=batch.batch_number,
    )


def set_company_status_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    cache: CacheBackend,
    company_id: uuid.UUID,
    target_status: CompanyStatus,
    reason: str,
) -> Company:
    """Global platform kill-switch: suspend or reactivate `companies.status` (§9.4, §9.5)."""
    clean_reason = _require_reason(reason)
    company = AdminRepository.get_company(db, company_id)
    if company is None:
        raise AppError("NOT_FOUND")

    prev = company.status
    company.status = target_status
    company.updated_at = datetime.now(UTC)

    member_ids = [
        uid
        for uid, in db.execute(
            select(CompanyMember.user_id).where(CompanyMember.company_id == company_id)
        ).all()
    ]
    action = (
        "COMPANY_SUSPEND"
        if target_status == CompanyStatus.SUSPENDED
        else "COMPANY_REACTIVATE"
    )
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=company.id,
        action=action,
        entity_type="company",
        entity_id=company.id,
        previous_value={"status": prev.value},
        new_value={"status": target_status.value},
        reason=clean_reason,
    )
    db.flush()
    for uid in member_ids:
        invalidate_auth_cache(cache, user_id=uid, company_id=company.id)
    return company


def invite_company_member_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    settings: Settings,
    email_provider: EmailProvider,
    company_id: uuid.UUID,
    email: str,
    role: CompanyRole,
    reason: str,
) -> str | None:
    """Admin invites or adds a member to an explicit target `company_id` (§9.6)."""
    clean_reason = _require_reason(reason)
    company = AdminRepository.get_company(db, company_id)
    if company is None:
        raise AppError("NOT_FOUND")

    norm_email = normalize_email(email)
    existing = db.execute(select(User).where(User.email == norm_email)).scalar_one_or_none()
    now = datetime.now(UTC)
    dev_invite_url: str | None = None
    if existing is not None:
        dup = db.execute(
            select(CompanyMember).where(
                CompanyMember.user_id == existing.id,
                CompanyMember.company_id == company.id,
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise AppError("ALREADY_MEMBER")
        user = existing
        if existing.status == UserStatus.INVITED:
            dev_invite_url = issue_invite_link(
                db,
                settings=settings,
                email_provider=email_provider,
                user_id=user.id,
                email=norm_email,
            )
        else:
            email_provider.send_invite(
                email=norm_email,
                invite_url=f"{settings.public_app_base_url}/login",
            )
    else:
        user = User(
            id=uuid.uuid4(),
            email=norm_email,
            platform_role=PlatformRole.NONE,
            status=UserStatus.INVITED,
            created_at=now,
            updated_at=now,
        )
        db.add(user)
        db.flush()
        dev_invite_url = issue_invite_link(
            db,
            settings=settings,
            email_provider=email_provider,
            user_id=user.id,
            email=norm_email,
        )

    db.add(
        CompanyMember(
            user_id=user.id,
            company_id=company.id,
            role=role,
            created_at=now,
        )
    )
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=company.id,
        action="ADMIN_MEMBER_INVITE",
        entity_type="company_member",
        entity_id=user.id,
        new_value={"email": norm_email, "role": role.value},
        reason=clean_reason,
    )
    db.flush()
    return dev_invite_url


def list_staff_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    settings: Settings,
    limit: int,
    cursor: str | None,
) -> tuple[list[User], str | None]:
    """List internal platform staff (`SUPER_ADMIN` only) (§9.22)."""
    decoded = decode_cursor(settings, cursor=cursor, filters={}) if cursor else None
    rows = AdminRepository.list_staff(db, limit=limit, cursor=decoded)
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=None,
        action="ADMIN_READ",
        entity_type="platform_staff_list",
    )
    db.commit()
    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = (
        encode_cursor(settings, sort_value=items[-1].created_at, row_id=items[-1].id)
        if has_more and items
        else None
    )
    return items, next_cursor


def invite_or_promote_staff_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    settings: Settings,
    cache: CacheBackend,
    email_provider: EmailProvider,
    email: str,
    phone: str | None,
    platform_role: PlatformRole,
    reason: str,
) -> tuple[User, str | None]:
    """Create/invite or promote internal platform staff (`SUPER_ADMIN` only) (§9.23)."""
    clean_reason = _require_reason(reason)
    if platform_role == PlatformRole.NONE:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Staff must be assigned a valid platform role.",
            errors=[
                {
                    "field": "platform_role",
                    "message": "Cannot assign NONE when creating staff.",
                }
            ],
        )

    norm_email = normalize_email(email)
    norm_phone = normalize_e164_phone(phone) if phone else None
    now = datetime.now(UTC)

    user = db.execute(select(User).where(User.email == norm_email)).scalar_one_or_none()
    dev_invite_url: str | None = None
    if user is None:
        user = User(
            id=uuid.uuid4(),
            email=norm_email,
            phone=norm_phone,
            platform_role=platform_role,
            status=UserStatus.INVITED,
            created_at=now,
            updated_at=now,
        )
        db.add(user)
        db.flush()
        dev_invite_url = issue_invite_link(
            db,
            settings=settings,
            email_provider=email_provider,
            user_id=user.id,
            email=norm_email,
        )
        prev_role = PlatformRole.NONE.value
    else:
        prev_role = user.platform_role.value
        user.platform_role = platform_role
        if norm_phone and user.phone is None:
            user.phone = norm_phone
        user.updated_at = now
        db.flush()

    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=None,
        action="STAFF_ASSIGN",
        entity_type="user",
        entity_id=user.id,
        previous_value={"platform_role": prev_role},
        new_value={"platform_role": platform_role.value},
        reason=clean_reason,
    )
    db.flush()
    invalidate_auth_cache(cache, user_id=user.id, company_id=None)
    return user, dev_invite_url


def update_staff_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    cache: CacheBackend,
    target_user_id: uuid.UUID,
    platform_role: PlatformRole | None,
    status: UserStatus | None,
    reason: str,
) -> User:
    """Update staff platform_role or status (`SUPER_ADMIN` only) (§9.24)."""
    clean_reason = _require_reason(reason)
    user = db.get(User, target_user_id)
    if user is None:
        raise AppError("NOT_FOUND")

    prev = {"platform_role": user.platform_role.value, "status": user.status.value}
    new_role = platform_role if platform_role is not None else user.platform_role
    new_status = status if status is not None else user.status

    if user.id == actor.user_id and (
        new_status == UserStatus.SUSPENDED or new_role != PlatformRole.SUPER_ADMIN
    ):
        raise AppError(
            "VALIDATION_FAILED",
            detail="You cannot suspend or demote your own SUPER_ADMIN account.",
        )

    if platform_role is not None:
        user.platform_role = platform_role
    if status is not None:
        user.status = status
    now = datetime.now(UTC)
    user.updated_at = now

    should_revoke_tokens = status == UserStatus.SUSPENDED or (
        platform_role is not None and platform_role.value != prev["platform_role"]
    )
    if should_revoke_tokens:
        db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.user_id == user.id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )

    member_company_ids = list(
        db.scalars(
            select(CompanyMember.company_id).where(CompanyMember.user_id == user.id)
        ).all()
    )

    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=None,
        action="STAFF_UPDATE",
        entity_type="user",
        entity_id=user.id,
        previous_value=prev,
        new_value={"platform_role": user.platform_role.value, "status": user.status.value},
        reason=clean_reason,
    )
    db.commit()
    invalidate_auth_cache(cache, user_id=user.id, company_id=None)
    for cid in member_company_ids:
        invalidate_auth_cache(cache, user_id=user.id, company_id=cid)
    return user


def clear_rejected_partner_link_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    company_id: uuid.UUID,
    partner_company_id: uuid.UUID,
    reason: str,
) -> None:
    """Admin override removing a terminal REJECTED brand link so re-invite succeeds (§9.25)."""
    clean_reason = _require_reason(reason)
    link = db.execute(
        select(PartnerBrandLink)
        .where(
            PartnerBrandLink.brand_company_id == company_id,
            PartnerBrandLink.partner_company_id == partner_company_id,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if link is None:
        raise AppError("NOT_FOUND")
    if link.status != PartnerLinkStatus.REJECTED:
        raise AppError(
            "PARTNER_NOT_PENDING",
            detail="Only terminally REJECTED brand links can be cleared by admin override.",
        )

    link_id = link.id
    db.delete(link)
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=company_id,
        action="PARTNER_REJECTED_CLEARED",
        entity_type="partner_brand_link",
        entity_id=link_id,
        previous_value={
            "status": PartnerLinkStatus.REJECTED.value,
            "partner_company_id": str(partner_company_id),
        },
        new_value=None,
        reason=clean_reason,
    )
    db.flush()


def list_audit_logs_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    settings: Settings,
    company_id: uuid.UUID | None,
    actor_user_id: uuid.UUID | None,
    entity_type: str | None,
    action: str | None = None,
    exclude_reads: bool = False,
    dt_from: datetime | None,
    dt_to: datetime | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[AuditLogItem], str | None]:
    """List paginated immutable audit log records (§9.18)."""
    filters = {
        "cid": str(company_id) if company_id else "",
        "uid": str(actor_user_id) if actor_user_id else "",
        "et": entity_type or "",
        "act": action or "",
        "exr": "1" if exclude_reads else "",
        "from": dt_from.isoformat() if dt_from else "",
        "to": dt_to.isoformat() if dt_to else "",
    }
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = AdminRepository.list_audit_logs(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        entity_type=entity_type,
        action=action,
        exclude_reads=exclude_reads,
        dt_from=dt_from,
        dt_to=dt_to,
        limit=limit,
        cursor=decoded,
    )
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=company_id,
        action="ADMIN_READ",
        entity_type="audit_logs",
    )
    db.commit()
    has_more = len(rows) > limit
    page = rows[:limit]
    actor_emails, company_names = AdminRepository.resolve_audit_context(db, page)
    items = [
        AuditLogItem.model_validate(row).model_copy(
            update={
                "actor_email": actor_emails.get(row.actor_user_id)
                if row.actor_user_id is not None
                else None,
                "company_name": company_names.get(row.company_id)
                if row.company_id is not None
                else None,
            }
        )
        for row in page
    ]
    next_cursor = (
        encode_cursor(
            settings, sort_value=page[-1].created_at, row_id=page[-1].id, filters=filters
        )
        if has_more and page
        else None
    )
    return items, next_cursor


_SLUG_RE_ALLOWED = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-")


def _normalize_slug(slug: str) -> str:
    clean = slug.strip().lower()
    if (
        len(clean) < 2
        or clean.startswith("-")
        or clean.endswith("-")
        or "--" in clean
        or any(ch not in _SLUG_RE_ALLOWED for ch in clean)
    ):
        raise AppError(
            "VALIDATION_FAILED",
            detail="Category slug must use lowercase letters, digits, and single hyphens.",
            errors=[{"field": "slug", "message": "Invalid lowercase slug format."}],
        )
    return clean


def list_categories_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    settings: Settings,
    is_active: bool | None,
    q: str | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[Category], str | None]:
    """List paginated categories for platform administration (§9.19)."""
    filters = {
        "active": "" if is_active is None else str(is_active).lower(),
        "q": q or "",
    }
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = AdminRepository.list_categories(
        db, is_active=is_active, q=q, limit=limit, cursor=decoded
    )
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=None,
        action="ADMIN_READ",
        entity_type="category_list",
    )
    db.commit()
    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = (
        encode_cursor(
            settings, sort_value=items[-1].created_at, row_id=items[-1].id, filters=filters
        )
        if has_more and items
        else None
    )
    return items, next_cursor


def create_category_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    name: str,
    slug: str,
    description: str | None,
    reason: str,
) -> Category:
    """Create platform industry category (`Ops` only) (§9.20)."""
    clean_reason = _require_reason(reason)
    clean_name = name.strip()
    clean_slug = _normalize_slug(slug)

    dup_name = db.execute(
        select(Category).where(Category.name == clean_name)
    ).scalar_one_or_none()
    if dup_name is not None:
        raise AppError(
            "VALIDATION_FAILED",
            detail="A category with this name already exists.",
            errors=[{"field": "name", "message": "Category name already exists."}],
        )
    dup_slug = db.execute(
        select(Category).where(Category.slug == clean_slug)
    ).scalar_one_or_none()
    if dup_slug is not None:
        raise AppError(
            "VALIDATION_FAILED",
            detail="A category with this slug already exists.",
            errors=[{"field": "slug", "message": "Category slug already exists."}],
        )

    now = datetime.now(UTC)
    cat = Category(
        id=uuid.uuid4(),
        name=clean_name,
        slug=clean_slug,
        description=description.strip() if description and description.strip() else None,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    db.add(cat)
    db.flush()
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=None,
        action="CATEGORY_CREATE",
        entity_type="category",
        entity_id=cat.id,
        new_value={"name": cat.name, "slug": cat.slug, "is_active": cat.is_active},
        reason=clean_reason,
    )
    db.flush()
    return cat


def update_category_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    category_id: uuid.UUID,
    fields_set: set[str],
    name: str | None,
    description: str | None,
    is_active: bool | None,
    reason: str,
) -> Category:
    """Update platform industry category (`Ops` only) (§9.21)."""
    clean_reason = _require_reason(reason)
    cat = db.execute(
        select(Category).where(Category.id == category_id).with_for_update()
    ).scalar_one_or_none()
    if cat is None:
        raise AppError("NOT_FOUND")

    prev = {"name": cat.name, "description": cat.description, "is_active": cat.is_active}
    if "name" in fields_set:
        if name is None or len(name.strip()) < 2:
            raise AppError(
                "VALIDATION_FAILED",
                errors=[{"field": "name", "message": "Category name is required."}],
            )
        clean_name = name.strip()
        dup = db.execute(
            select(Category).where(Category.name == clean_name, Category.id != cat.id)
        ).scalar_one_or_none()
        if dup is not None:
            raise AppError(
                "VALIDATION_FAILED",
                detail="A category with this name already exists.",
                errors=[{"field": "name", "message": "Category name already exists."}],
            )
        cat.name = clean_name
    if "description" in fields_set:
        cat.description = description.strip() if description and description.strip() else None
    if "is_active" in fields_set:
        if is_active is None:
            raise AppError(
                "VALIDATION_FAILED",
                errors=[{"field": "is_active", "message": "Boolean value required."}],
            )
        cat.is_active = is_active

    cat.updated_at = datetime.now(UTC)
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=None,
        action="CATEGORY_UPDATE",
        entity_type="category",
        entity_id=cat.id,
        previous_value=prev,
        new_value={"name": cat.name, "description": cat.description, "is_active": cat.is_active},
        reason=clean_reason,
    )
    db.commit()
    return cat


def get_company_unit_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    company_id: uuid.UUID,
    unit_id: uuid.UUID,
) -> UnitDetailResponse:
    """Inspect a unit owned by or held by `company_id` with full lifecycle history (§9.7)."""
    row = AdminRepository.get_company_unit_with_batch(db, company_id=company_id, unit_id=unit_id)
    if row is None:
        raise AppError("NOT_FOUND")
    unit, batch = row
    history = AdminRepository.list_unit_history(db, unit_id=unit.id)
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=company_id,
        action="ADMIN_READ",
        entity_type="qr_unit",
        entity_id=unit.id,
    )
    db.commit()
    return serialize_unit_detail(unit, batch, history, hide_shipment_id=False, db=db)


def revoke_company_unit_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    company_id: uuid.UUID,
    unit_id: uuid.UUID,
    reason: str,
) -> UnitResponse:
    """Emergency unit revocation (`Ops` only) scoped cleanly to `company_id` (§9.8)."""
    clean_reason = _require_reason(reason)
    row = AdminRepository.get_company_unit_with_batch(
        db, company_id=company_id, unit_id=unit_id, for_update=True
    )
    if row is None:
        raise AppError("NOT_FOUND")
    unit, batch = row
    active_inv = AdminRepository.get_active_inventory_for_unit(db, unit_id=unit.id)
    apply_unit_revocation(
        db,
        unit=unit,
        batch=batch,
        active_inventory=active_inv,
        actor_type=ActorType.ADMIN,
        actor_user_id=actor.user_id,
        acting_company_id=company_id,
        reason=clean_reason,
    )
    return serialize_unit(unit, batch, hide_shipment_id=False)


def resolve_missing_found_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    company_id: uuid.UUID,
    shipment_id: uuid.UUID,
    unit_id: uuid.UUID,
    reason: str,
) -> ResolveMissingResponse:
    """Admin correction restoring a `MISSING` shipment item as found at receiver (§9.9)."""
    clean_reason = _require_reason(reason)
    shipment = AdminRepository.get_company_shipment(
        db, company_id=company_id, shipment_id=shipment_id, for_update=True
    )
    if shipment is None:
        raise AppError("NOT_FOUND")

    item = AdminRepository.get_shipment_item(
        db, shipment_id=shipment.id, unit_id=unit_id, for_update=True
    )
    if item is None:
        raise AppError("NOT_FOUND")
    if item.status != ShipmentItemStatus.MISSING or item.resolution is not None:
        raise AppError("ITEM_NOT_MISSING")

    unit = AdminRepository.get_unit_by_id(db, unit_id=unit_id, for_update=True)
    if unit is None:
        raise AppError("NOT_FOUND")
    if unit.status != UnitStatus.MISSING:
        raise AppError("ITEM_NOT_MISSING")

    receiver = AdminRepository.get_company(db, company_id=shipment.receiver_company_id)
    if receiver is None:
        raise AppError("NOT_FOUND")

    target_status = (
        UnitStatus.AT_RETAILER
        if receiver.type == CompanyType.RETAILER
        else UnitStatus.IN_CUSTODY
    )
    now = datetime.now(UTC)

    item.resolution = MissingResolution.FOUND
    item.resolved_at = now
    item.resolved_by = actor.user_id

    unit.status = target_status
    unit.current_holder_id = receiver.id
    unit.current_shipment_id = None
    unit.updated_at = now

    db.add(
        UnitStatusEvent(
            id=uuid.uuid4(),
            qr_unit_id=unit.id,
            previous_status=UnitStatus.MISSING,
            new_status=target_status,
            action=UnitAction.RESOLVE_FOUND,
            actor_type=ActorType.ADMIN,
            actor_user_id=actor.user_id,
            company_id=receiver.id,
            shipment_id=shipment.id,
            reason=clean_reason,
            created_at=now,
        )
    )

    inv = AdminRepository.get_inventory_for_company_unit(
        db, company_id=receiver.id, unit_id=unit.id
    )
    if inv is None:
        inv = Inventory(
            id=uuid.uuid4(),
            company_id=receiver.id,
            qr_unit_id=unit.id,
            status=InventoryStatus.ACTIVE,
            created_at=now,
            updated_at=now,
        )
        db.add(inv)
    else:
        inv.status = InventoryStatus.ACTIVE
        inv.updated_at = now
    db.flush()

    db.add(
        InventoryEvent(
            id=uuid.uuid4(),
            inventory_id=inv.id,
            company_id=receiver.id,
            event_type=InventoryEventType.RECEIVED,
            actor_user_id=actor.user_id,
            created_at=now,
        )
    )
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=receiver.id,
        action="SHIPMENT_ITEM_RESOLVE_FOUND",
        entity_type="shipment",
        entity_id=shipment.id,
        new_value={
            "qr_unit_id": str(unit.id),
            "resolution": "FOUND",
            "unit_status": target_status.value,
        },
        reason=clean_reason,
    )
    db.flush()
    return ResolveMissingResponse(
        qr_unit_id=unit.id,
        resolution=MissingResolution.FOUND,
        unit_status=target_status,
    )


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


def _classify_partner_invite_status(
    invite: PartnerInvite, *, now: datetime
) -> SupportInviteStatus:
    if invite.revoked_at is not None:
        return "REVOKED"
    if invite.used_count >= invite.max_uses:
        return "EXHAUSTED"
    if _as_utc(invite.expires_at) <= now:
        return "EXPIRED"
    return "ACTIVE"


def get_support_summary_admin(db: Session) -> SupportSummaryResponse:
    """Aggregate real Support Desk counts (invites, member activations, escalations)."""
    return SupportSummaryResponse.model_validate(AdminRepository.get_support_summary(db))


def list_support_invites_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    status_filter: str | None = None,
    q: str | None = None,
    limit: int = 25,
) -> SupportInvitesResponse:
    """List delegated partner invites and INVITED company members for Support assist."""
    now = datetime.now(UTC)
    partner_rows = AdminRepository.list_partner_invites(
        db, status_filter=status_filter, q=q, limit=limit
    )
    member_rows = AdminRepository.list_invited_members(db, q=q, limit=limit)
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=None,
        action="ADMIN_READ",
        entity_type="support_invites",
    )
    db.commit()

    return SupportInvitesResponse(
        partner_invites=[
            SupportPartnerInviteItem(
                id=inv.id,
                brand_company_id=inv.brand_company_id,
                brand_name=bname,
                inviter_company_id=inv.inviter_company_id,
                inviter_name=iname,
                target_type=inv.target_type,
                invited_email=inv.invited_email,
                invited_phone=inv.invited_phone,
                max_uses=inv.max_uses,
                used_count=inv.used_count,
                expires_at=inv.expires_at,
                revoked_at=inv.revoked_at,
                created_at=inv.created_at,
                invite_status=_classify_partner_invite_status(inv, now=now),
            )
            for inv, bname, iname in partner_rows
        ],
        member_invites=[
            SupportMemberInviteItem(
                user_id=u.id,
                company_id=co.id,
                company_name=co.name,
                company_type=co.type,
                role=cm.role,
                email=u.email,
                phone=u.phone,
                created_at=cm.created_at,
            )
            for u, cm, co in member_rows
        ],
    )


def resend_partner_invite_support(
    db: Session,
    actor: AuthenticatedActor,
    *,
    settings: Settings,
    email_provider: EmailProvider,
    invite_id: uuid.UUID,
    reason: str,
) -> SupportResendPartnerInviteResponse:
    """Safely rotate & extend a pending/expired partner onboarding link for Support assist."""
    clean_reason = _require_reason(reason)
    row = AdminRepository.get_partner_invite(db, invite_id=invite_id, for_update=True)
    if row is None:
        raise AppError("NOT_FOUND")
    invite, brand_name = row

    if invite.revoked_at is not None:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Revoked partner invites cannot be resent.",
            errors=[{"field": "invite_id", "message": "Invite has been revoked."}],
        )
    if invite.used_count >= invite.max_uses:
        raise AppError(
            "VALIDATION_FAILED",
            detail="This partner invite has already been fully redeemed.",
            errors=[{"field": "invite_id", "message": "Invite usage limit reached."}],
        )

    now = datetime.now(UTC)
    prev_expires = _as_utc(invite.expires_at).isoformat()
    raw_token = generate_opaque_token(24)
    invite.token_hash = sha256_hex(raw_token)
    invite.expires_at = now + timedelta(days=7)

    invite_url = f"{settings.public_app_base_url}/onboarding?invite={raw_token}"
    if invite.invited_email:
        email_provider.send_invite(email=invite.invited_email, invite_url=invite_url)

    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=invite.brand_company_id,
        action="SUPPORT_RESEND_PARTNER_INVITE",
        entity_type="partner_invite",
        entity_id=invite.id,
        previous_value={"expires_at": prev_expires},
        new_value={"expires_at": invite.expires_at.isoformat()},
        reason=clean_reason,
    )
    db.flush()
    return SupportResendPartnerInviteResponse(
        id=invite.id,
        brand_company_id=invite.brand_company_id,
        brand_name=brand_name,
        target_type=invite.target_type,
        expires_at=invite.expires_at,
        dev_invite_url=expose_dev_url(settings, email_provider, invite_url),
    )


def resend_member_invite_support(
    db: Session,
    actor: AuthenticatedActor,
    *,
    settings: Settings,
    email_provider: EmailProvider,
    company_id: uuid.UUID,
    user_id: uuid.UUID,
    reason: str,
) -> SupportResendMemberInviteResponse:
    """Safely re-issue a 7-day activation link strictly for an INVITED company member."""
    clean_reason = _require_reason(reason)
    row = AdminRepository.get_company_member_with_user(
        db, company_id=company_id, user_id=user_id, for_update=True
    )
    if row is None:
        raise AppError("NOT_FOUND")
    _member, user, _company = row

    if user.status != UserStatus.INVITED:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Only INVITED accounts can receive a fresh activation link.",
            errors=[{"field": "user_id", "message": "User is not in INVITED status."}],
        )
    if not user.email:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Invited user has no registered email for activation link delivery.",
            errors=[{"field": "email", "message": "Member email is required."}],
        )

    dev_invite_url = issue_invite_link(
        db,
        settings=settings,
        email_provider=email_provider,
        user_id=user.id,
        email=user.email,
    )
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=company_id,
        action="SUPPORT_RESEND_MEMBER_INVITE",
        entity_type="user",
        entity_id=user.id,
        new_value={"email": user.email},
        reason=clean_reason,
    )
    db.flush()
    return SupportResendMemberInviteResponse(
        user_id=user.id,
        company_id=company_id,
        email=user.email,
        dev_invite_url=dev_invite_url,
    )


def create_support_escalation_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    target_team: SupportEscalateTarget,
    entity_type: SupportEscalateEntityType,
    entity_id: uuid.UUID,
    summary: str,
    reason: str,
) -> SupportEscalationItem:
    """Record a validated Support escalation handoff to Fraud Analyst or Platform Ops."""
    clean_reason = _require_reason(reason)
    clean_summary = summary.strip()
    if len(clean_summary) < 3:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Escalation summary must be at least 3 characters.",
            errors=[{"field": "summary", "message": "Summary is too short."}],
        )

    resolved_company_id: uuid.UUID | None = None
    company_name: str | None = None
    live_status: str = "QUEUED"
    assigned_to_email: str | None = None

    if entity_type == "fraud_report":
        rep = db.execute(
            select(FraudReport).where(FraudReport.id == entity_id)
        ).scalar_one_or_none()
        if rep is None:
            raise AppError("NOT_FOUND")
        if rep.qr_unit_id is not None:
            unit = AdminRepository.get_unit_by_id(db, unit_id=rep.qr_unit_id)
            if unit is not None:
                resolved_company_id = unit.company_id
        live_status = "RESOLVED" if rep.status == ReportStatus.RESOLVED else "QUEUED"
    elif entity_type == "fraud_alert":
        al = db.execute(
            select(FraudAlert).where(FraudAlert.id == entity_id)
        ).scalar_one_or_none()
        if al is None:
            raise AppError("NOT_FOUND")
        resolved_company_id = al.company_id
        if al.status == AlertStatus.RESOLVED:
            live_status = "RESOLVED"
        elif al.status == AlertStatus.INVESTIGATING:
            live_status = "IN_REVIEW"
        if al.assigned_to is not None:
            assigned_to_email = db.execute(
                select(User.email).where(User.id == al.assigned_to)
            ).scalar_one_or_none()
    elif entity_type == "company":
        co = AdminRepository.get_company(db, company_id=entity_id)
        if co is None:
            raise AppError("NOT_FOUND")
        resolved_company_id = co.id
        company_name = co.name
    elif entity_type == "qr_unit":
        unit = AdminRepository.get_unit_by_id(db, unit_id=entity_id)
        if unit is None:
            raise AppError("NOT_FOUND")
        resolved_company_id = unit.company_id

    if resolved_company_id is not None and company_name is None:
        co_row = AdminRepository.get_company(db, company_id=resolved_company_id)
        if co_row is not None:
            company_name = co_row.name

    log = record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=resolved_company_id,
        action="SUPPORT_ESCALATE",
        entity_type=entity_type,
        entity_id=entity_id,
        new_value={"target_team": target_team, "summary": clean_summary},
        reason=clean_reason,
    )
    db.flush()

    actor_email = db.execute(
        select(User.email).where(User.id == actor.user_id)
    ).scalar_one_or_none()

    return SupportEscalationItem(
        id=log.id,
        target_team=target_team,
        entity_type=entity_type,
        entity_id=entity_id,
        company_id=resolved_company_id,
        company_name=company_name,
        summary=clean_summary,
        reason=clean_reason,
        actor_email=actor_email,
        live_status=live_status,  # type: ignore[arg-type]
        assigned_to_email=assigned_to_email,
        created_at=log.created_at,
    )


def list_support_escalations_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    limit: int = 15,
) -> list[SupportEscalationItem]:
    """List recent Support escalation handoffs enriched with live target status."""
    rows = AdminRepository.list_support_escalations(db, limit=limit)
    report_ids: list[uuid.UUID] = []
    alert_ids: list[uuid.UUID] = []
    for log, _actor_email, _cname in rows:
        if log.entity_id is None:
            continue
        if log.entity_type == "fraud_report":
            report_ids.append(log.entity_id)
        elif log.entity_type == "fraud_alert":
            alert_ids.append(log.entity_id)

    report_status_map: dict[uuid.UUID, ReportStatus] = {}
    if report_ids:
        for rid, st in db.execute(
            select(FraudReport.id, FraudReport.status).where(FraudReport.id.in_(report_ids))
        ).all():
            report_status_map[rid] = st

    alert_map: dict[uuid.UUID, tuple[AlertStatus, str | None]] = {}
    if alert_ids:
        for aid, st, a_email in db.execute(
            select(FraudAlert.id, FraudAlert.status, User.email)
            .outerjoin(User, User.id == FraudAlert.assigned_to)
            .where(FraudAlert.id.in_(alert_ids))
        ).all():
            alert_map[aid] = (st, str(a_email) if a_email is not None else None)

    out: list[SupportEscalationItem] = []
    for log, actor_email, cname in rows:
        if log.entity_id is None:
            continue
        payload = log.new_value if isinstance(log.new_value, dict) else {}
        target_team = (
            "PLATFORM_OPS"
            if payload.get("target_team") == "PLATFORM_OPS"
            else "FRAUD_ANALYST"
        )
        summary = str(payload.get("summary") or log.reason or log.entity_type)
        etype: SupportEscalateEntityType = (
            log.entity_type
            if log.entity_type in ("fraud_report", "fraud_alert", "company", "qr_unit")
            else "company"
        )  # type: ignore[assignment]

        live_status: str = "QUEUED"
        assigned_to_email: str | None = None
        if etype == "fraud_report" and log.entity_id in report_status_map:
            live_status = (
                "RESOLVED"
                if report_status_map[log.entity_id] == ReportStatus.RESOLVED
                else "QUEUED"
            )
        elif etype == "fraud_alert" and log.entity_id in alert_map:
            al_st, assigned_to_email = alert_map[log.entity_id]
            if al_st == AlertStatus.RESOLVED:
                live_status = "RESOLVED"
            elif al_st == AlertStatus.INVESTIGATING:
                live_status = "IN_REVIEW"

        out.append(
            SupportEscalationItem(
                id=log.id,
                target_team=target_team,  # type: ignore[arg-type]
                entity_type=etype,
                entity_id=log.entity_id,
                company_id=log.company_id,
                company_name=cname,
                summary=summary,
                reason=log.reason,
                actor_email=actor_email,
                live_status=live_status,  # type: ignore[arg-type]
                assigned_to_email=assigned_to_email,
                created_at=log.created_at,
            )
        )
    return out


def get_ops_summary_admin(db: Session) -> OpsSummaryResponse:
    """Fetch Platform Ops summary counts (categories, links, suspended orgs, missing items)."""
    return OpsSummaryResponse.model_validate(AdminRepository.get_ops_summary(db))


def get_ops_action_queue_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    limit: int = 20,
) -> OpsActionQueueResponse:
    """Fetch actionable Platform Ops interventions: rejected links, suspended orgs, missing units, and escalations."""
    rejected_rows = AdminRepository.list_rejected_partner_links(db, limit=limit)
    suspended_rows = AdminRepository.list_suspended_companies_with_reason(db, limit=limit)
    missing_rows = AdminRepository.list_unresolved_missing_items(db, limit=limit)
    all_escalations = list_support_escalations_admin(db, actor, limit=limit * 2)
    ops_escalations = [e for e in all_escalations if e.target_team == "PLATFORM_OPS"][:limit]

    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=None,
        action="ADMIN_READ",
        entity_type="ops_action_queue",
    )
    db.commit()

    rejected_links = [
        AdminCompanyPartnerLinkItem(
            link_id=link.id,
            brand_company_id=brand.id,
            brand_name=brand.name,
            partner_company_id=partner.id,
            partner_name=partner.name,
            partner_type=partner.type,
            partner_city=partner.city,
            partner_state=partner.state,
            partner_country=partner.country,
            partner_status=partner.status,
            invited_by_company_id=link.invited_by_company_id,
            invited_by_company_name=inviter.name if inviter is not None else None,
            status=link.status,
            approved_at=link.approved_at,
            suspended_at=link.suspended_at,
            suspension_reason=link.suspension_reason,
            rejected_at=link.rejected_at,
            rejection_reason=link.rejection_reason,
            created_at=link.created_at,
        )
        for link, brand, partner, inviter in rejected_rows
    ]

    suspended_companies = [
        OpsSuspendedCompanyItem(
            id=co.id,
            name=co.name,
            type=co.type,
            gstin=co.gstin,
            city=co.city,
            state=co.state,
            country=co.country,
            updated_at=co.updated_at,
            suspension_reason=rsn,
        )
        for co, rsn in suspended_rows
    ]

    missing_items = [
        OpsMissingShipmentItem(
            shipment_id=sh.id,
            qr_unit_id=si.qr_unit_id,
            brand_company_id=sh.brand_company_id,
            brand_name=bname,
            sender_company_id=sh.sender_company_id,
            sender_name=sname,
            receiver_company_id=sh.receiver_company_id,
            receiver_name=rname,
            dispatched_at=sh.dispatched_at,
        )
        for si, sh, bname, sname, rname in missing_rows
    ]

    return OpsActionQueueResponse(
        rejected_links=rejected_links,
        suspended_companies=suspended_companies,
        missing_items=missing_items,
        ops_escalations=ops_escalations,
    )


def get_fraud_summary_admin(db: Session) -> FraudSummaryResponse:
    """Fetch open alert breakdown by rule type, severity, and Fraud Analyst escalations."""
    return FraudSummaryResponse.model_validate(AdminRepository.get_fraud_summary(db))
