"""Platform admin company, staff, partner override, and audit-log services (api-spec §9)."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from productensure.core.cache import CacheBackend
from productensure.core.config import Settings
from productensure.core.errors import AppError
from productensure.core.pagination import decode_cursor, encode_cursor
from productensure.core.security import (
    normalize_e164_phone,
    normalize_email,
    normalize_gstin,
)
from productensure.core.tenancy import AuthenticatedActor, invalidate_auth_cache
from productensure.models.audit import AuditLog, UnitStatusEvent
from productensure.models.auth import User
from productensure.models.enums import (
    ActorType,
    CompanyRole,
    CompanyStatus,
    CompanyType,
    InventoryEventType,
    InventoryStatus,
    MissingResolution,
    PartnerLinkStatus,
    PlatformRole,
    ShipmentItemStatus,
    UnitAction,
    UnitStatus,
    UserStatus,
)
from productensure.models.supply_chain import Inventory, InventoryEvent
from productensure.models.tenancy import Category, Company, CompanyMember, PartnerBrandLink
from productensure.repositories.admin_repo import AdminRepository
from productensure.schemas.catalog import UnitDetailResponse, UnitResponse
from productensure.schemas.custody import ResolveMissingResponse
from productensure.services.audit import record_audit_log
from productensure.services.auth import issue_invite_link
from productensure.services.catalog import (
    apply_unit_revocation,
    serialize_unit,
    serialize_unit_detail,
)
from productensure.services.notifications import EmailProvider


def _require_reason(reason: str) -> str:
    clean = reason.strip()
    if not clean:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Admin write operations require a non-empty reason.",
            errors=[{"field": "reason", "message": "Reason is required."}],
        )
    return clean


def list_companies_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    settings: Settings,
    company_type: CompanyType | None,
    status: CompanyStatus | None,
    q: str | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[Company], str | None]:
    """List companies with automatic ADMIN_READ auditing (§9.1)."""
    filters = {
        "type": company_type.value if company_type else "",
        "status": status.value if status else "",
        "q": q or "",
    }
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = AdminRepository.list_companies(
        db, company_type=company_type, status=status, q=q, limit=limit, cursor=decoded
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
    return items, next_cursor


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
) -> tuple[Company, int, int]:
    """Fetch company summary + member count + brand link count with ADMIN_READ audit (§9.3)."""
    company = AdminRepository.get_company(db, company_id)
    if company is None:
        raise AppError("NOT_FOUND")
    member_count, link_count = AdminRepository.count_company_members_and_links(db, company_id)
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
    return company, member_count, link_count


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
    if platform_role is not None:
        user.platform_role = platform_role
    if status is not None:
        user.status = status
    user.updated_at = datetime.now(UTC)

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
    dt_from: datetime | None,
    dt_to: datetime | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[AuditLog], str | None]:
    """List paginated immutable audit log records (§9.18)."""
    filters = {
        "cid": str(company_id) if company_id else "",
        "uid": str(actor_user_id) if actor_user_id else "",
        "et": entity_type or "",
        "from": dt_from.isoformat() if dt_from else "",
        "to": dt_to.isoformat() if dt_to else "",
    }
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = AdminRepository.list_audit_logs(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        entity_type=entity_type,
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
    items = rows[:limit]
    next_cursor = (
        encode_cursor(
            settings, sort_value=items[-1].created_at, row_id=items[-1].id, filters=filters
        )
        if has_more and items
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
    return serialize_unit_detail(unit, batch, history, hide_shipment_id=False)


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
