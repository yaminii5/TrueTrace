"""Platform admin routes (/api/v1/admin/*, platform tokens only, api-spec.md §9)."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy.orm import Session

from productensure.core.cache import CacheBackend, get_cache_backend
from productensure.core.config import Settings, get_settings
from productensure.core.database import get_db
from productensure.core.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from productensure.core.tenancy import AuthenticatedActor, require_platform_admin
from productensure.models.enums import (
    AlertStatus,
    AlertType,
    CompanyStatus,
    CompanyType,
    PlatformRole,
    ReportStatus,
    Severity,
)
from productensure.schemas.admin import (
    AdminCompanyDetail,
    AdminCompanyItem,
    AdminInviteMemberRequest,
    AdminReasonRequest,
    AdminStaffItem,
    AuditLogItem,
    CreateCategoryAdminRequest,
    CreateCompanyAdminRequest,
    CreateStaffRequest,
    UpdateCategoryAdminRequest,
    UpdateStaffRequest,
)
from productensure.schemas.alerts import (
    AdminAlertResponse,
    AdminAlertScanResponse,
    AdminFraudReportItemResponse,
    DeviceBlocklistItemResponse,
    UpdateAdminAlertRequest,
    UpdateAdminFraudReportRequest,
)
from productensure.schemas.catalog import UnitDetailResponse, UnitResponse
from productensure.schemas.common import CategoryResponse, PageResponse
from productensure.schemas.custody import ResolveMissingResponse
from productensure.services.admin import (
    clear_rejected_partner_link_admin,
    create_category_admin,
    create_company_admin,
    get_company_detail_admin,
    get_company_unit_admin,
    invite_company_member_admin,
    invite_or_promote_staff_admin,
    list_audit_logs_admin,
    list_categories_admin,
    list_companies_admin,
    list_staff_admin,
    resolve_missing_found_admin,
    revoke_company_unit_admin,
    set_company_status_admin,
    update_category_admin,
    update_staff_admin,
)
from productensure.services.fraud_admin import (
    get_alert_admin,
    list_alert_scans_admin,
    list_alerts_admin,
    list_device_blocklist_admin,
    list_fraud_reports_admin,
    resolve_fraud_report_admin,
    unblock_device_admin,
    update_alert_admin,
)
from productensure.services.idempotency import execute_idempotent
from productensure.services.notifications import EmailProvider, get_email_provider

router = APIRouter(prefix="/admin", tags=["admin"])

ReadAdmin = Annotated[
    AuthenticatedActor,
    Depends(
        require_platform_admin(
            PlatformRole.SUPER_ADMIN,
            PlatformRole.PLATFORM_OPS,
            PlatformRole.FRAUD_ANALYST,
            PlatformRole.SUPPORT,
        )
    ),
]
OpsAdmin = Annotated[
    AuthenticatedActor,
    Depends(require_platform_admin(PlatformRole.SUPER_ADMIN, PlatformRole.PLATFORM_OPS)),
]
SuperAdmin = Annotated[
    AuthenticatedActor,
    Depends(require_platform_admin(PlatformRole.SUPER_ADMIN)),
]
AuditAdmin = Annotated[
    AuthenticatedActor,
    Depends(require_platform_admin(PlatformRole.SUPER_ADMIN, PlatformRole.PLATFORM_OPS)),
]
FraudAdmin = Annotated[
    AuthenticatedActor,
    Depends(require_platform_admin(PlatformRole.SUPER_ADMIN, PlatformRole.FRAUD_ANALYST)),
]


@router.get("/companies", response_model=PageResponse[AdminCompanyItem])
def admin_list_companies(
    actor: ReadAdmin,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    company_type: Annotated[CompanyType | None, Query(alias="type")] = None,
    status: CompanyStatus | None = None,
    q: str | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[AdminCompanyItem]:
    """List platform companies (§9.1)."""
    items, next_cursor = list_companies_admin(
        db,
        actor,
        settings=settings,
        company_type=company_type,
        status=status,
        q=q,
        limit=limit,
        cursor=cursor,
    )
    return PageResponse(
        items=[AdminCompanyItem.model_validate(c) for c in items],
        next_cursor=next_cursor,
    )


@router.post("/companies", response_model=AdminCompanyItem, status_code=201)
async def admin_create_company(
    body: CreateCompanyAdminRequest,
    request: Request,
    actor: OpsAdmin,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    email_provider: Annotated[EmailProvider, Depends(get_email_provider)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Create ACTIVE company and invite first COMPANY_ADMIN [I] (§9.2)."""

    def _action() -> tuple[int, dict[str, object]]:
        company, dev_invite_url = create_company_admin(
            db,
            actor,
            settings=settings,
            email_provider=email_provider,
            name=body.name,
            company_type=body.type,
            gstin=body.gstin,
            primary_category_id=body.primary_category_id,
            city=body.city,
            state=body.state,
            country=body.country,
            admin_email=body.admin_email,
            admin_phone=body.admin_phone,
            reason=body.reason,
        )
        payload = AdminCompanyItem.model_validate(company).model_dump(mode="json")
        if dev_invite_url is not None:
            payload["dev_invite_url"] = dev_invite_url
        return 201, payload

    return await execute_idempotent(
        request,
        db,
        user_id=actor.user_id,
        company_id=None,
        idempotency_key_header=idempotency_key,
        action=_action,
        location_builder=lambda b: f"/api/v1/admin/companies/{b['id']}",
    )


@router.get("/companies/{company_id}", response_model=AdminCompanyDetail)
def admin_get_company(
    company_id: uuid.UUID,
    actor: ReadAdmin,
    db: Annotated[Session, Depends(get_db)],
) -> AdminCompanyDetail:
    """Get company detail with member & brand link summary (§9.3)."""
    company, members, links = get_company_detail_admin(db, actor, company_id=company_id)
    base = AdminCompanyItem.model_validate(company)
    return AdminCompanyDetail(
        **base.model_dump(),
        member_count=members,
        partner_link_count=links,
    )


@router.post("/companies/{company_id}/suspend", response_model=AdminCompanyItem)
async def admin_suspend_company(
    company_id: uuid.UUID,
    body: AdminReasonRequest,
    request: Request,
    actor: OpsAdmin,
    db: Annotated[Session, Depends(get_db)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Global platform kill-switch suspending a company across all workspaces [I] (§9.4)."""

    def _action() -> tuple[int, dict[str, object]]:
        co = set_company_status_admin(
            db,
            actor,
            cache=cache,
            company_id=company_id,
            target_status=CompanyStatus.SUSPENDED,
            reason=body.reason,
        )
        return 200, AdminCompanyItem.model_validate(co).model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=actor.user_id,
        company_id=None,
        idempotency_key_header=idempotency_key,
        action=_action,
    )


@router.post("/companies/{company_id}/reactivate", response_model=AdminCompanyItem)
async def admin_reactivate_company(
    company_id: uuid.UUID,
    body: AdminReasonRequest,
    request: Request,
    actor: OpsAdmin,
    db: Annotated[Session, Depends(get_db)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Reactivate globally suspended company [I] (§9.5)."""

    def _action() -> tuple[int, dict[str, object]]:
        co = set_company_status_admin(
            db,
            actor,
            cache=cache,
            company_id=company_id,
            target_status=CompanyStatus.ACTIVE,
            reason=body.reason,
        )
        return 200, AdminCompanyItem.model_validate(co).model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=actor.user_id,
        company_id=None,
        idempotency_key_header=idempotency_key,
        action=_action,
    )


@router.post("/companies/{company_id}/members", status_code=202)
async def admin_invite_company_member(
    company_id: uuid.UUID,
    body: AdminInviteMemberRequest,
    request: Request,
    actor: OpsAdmin,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    email_provider: Annotated[EmailProvider, Depends(get_email_provider)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Admin invites/adds a member to a specific company [I] (§9.6)."""

    def _action() -> tuple[int, dict[str, object]]:
        dev_invite_url = invite_company_member_admin(
            db,
            actor,
            settings=settings,
            email_provider=email_provider,
            company_id=company_id,
            email=body.email,
            role=body.role,
            reason=body.reason,
        )
        out: dict[str, object] = {"email": body.email.strip().lower(), "role": body.role.value}
        if dev_invite_url is not None:
            out["dev_invite_url"] = dev_invite_url
        return 202, out

    return await execute_idempotent(
        request,
        db,
        user_id=actor.user_id,
        company_id=None,
        idempotency_key_header=idempotency_key,
        action=_action,
    )


@router.post(
    "/companies/{company_id}/partners/{partner_company_id}/clear-rejected",
    status_code=200,
)
async def admin_clear_rejected_partner_link(
    company_id: uuid.UUID,
    partner_company_id: uuid.UUID,
    body: AdminReasonRequest,
    request: Request,
    actor: OpsAdmin,
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Clear a terminally REJECTED brand link so the partner can be re-invited [I] (§9.25)."""

    def _action() -> tuple[int, dict[str, object]]:
        clear_rejected_partner_link_admin(
            db,
            actor,
            company_id=company_id,
            partner_company_id=partner_company_id,
            reason=body.reason,
        )
        return 200, {
            "cleared": True,
            "brand_company_id": str(company_id),
            "partner_company_id": str(partner_company_id),
        }

    return await execute_idempotent(
        request,
        db,
        user_id=actor.user_id,
        company_id=None,
        idempotency_key_header=idempotency_key,
        action=_action,
    )


@router.get("/staff", response_model=PageResponse[AdminStaffItem])
def admin_list_staff(
    actor: SuperAdmin,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[AdminStaffItem]:
    """List internal platform staff (SUPER_ADMIN only, §9.22)."""
    items, next_cursor = list_staff_admin(db, actor, settings=settings, limit=limit, cursor=cursor)
    return PageResponse(
        items=[AdminStaffItem.model_validate(u) for u in items],
        next_cursor=next_cursor,
    )


@router.post("/staff", response_model=AdminStaffItem, status_code=202)
async def admin_create_staff(
    body: CreateStaffRequest,
    request: Request,
    actor: SuperAdmin,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
    email_provider: Annotated[EmailProvider, Depends(get_email_provider)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Invite or promote internal platform staff (SUPER_ADMIN only) [I] (§9.23)."""

    def _action() -> tuple[int, dict[str, object]]:
        user, dev_invite_url = invite_or_promote_staff_admin(
            db,
            actor,
            settings=settings,
            cache=cache,
            email_provider=email_provider,
            email=body.email,
            phone=body.phone,
            platform_role=body.platform_role,
            reason=body.reason,
        )
        payload = AdminStaffItem.model_validate(user).model_dump(mode="json")
        if dev_invite_url is not None:
            payload["dev_invite_url"] = dev_invite_url
        return 202, payload

    return await execute_idempotent(
        request,
        db,
        user_id=actor.user_id,
        company_id=None,
        idempotency_key_header=idempotency_key,
        action=_action,
    )


@router.patch("/staff/{user_id}", response_model=AdminStaffItem)
def admin_update_staff(
    user_id: uuid.UUID,
    body: UpdateStaffRequest,
    actor: SuperAdmin,
    db: Annotated[Session, Depends(get_db)],
    cache: Annotated[CacheBackend, Depends(get_cache_backend)],
) -> AdminStaffItem:
    """Update platform staff role or status (SUPER_ADMIN only, §9.24)."""
    user = update_staff_admin(
        db,
        actor,
        cache=cache,
        target_user_id=user_id,
        platform_role=body.platform_role,
        status=body.status,
        reason=body.reason,
    )
    return AdminStaffItem.model_validate(user)


@router.get("/audit-logs", response_model=PageResponse[AuditLogItem])
def admin_list_audit_logs(
    actor: AuditAdmin,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    company_id: uuid.UUID | None = None,
    actor_user_id: uuid.UUID | None = None,
    entity_type: str | None = None,
    dt_from: Annotated[datetime | None, Query(alias="from")] = None,
    dt_to: Annotated[datetime | None, Query(alias="to")] = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[AuditLogItem]:
    """List immutable audit logs (§9.18)."""
    items, next_cursor = list_audit_logs_admin(
        db,
        actor,
        settings=settings,
        company_id=company_id,
        actor_user_id=actor_user_id,
        entity_type=entity_type,
        dt_from=dt_from,
        dt_to=dt_to,
        limit=limit,
        cursor=cursor,
    )
    return PageResponse(
        items=[AuditLogItem.model_validate(row) for row in items],
        next_cursor=next_cursor,
    )


@router.get("/categories", response_model=PageResponse[CategoryResponse])
def admin_list_categories(
    actor: ReadAdmin,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    is_active: bool | None = None,
    q: str | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[CategoryResponse]:
    """List platform industry categories (including inactive) (§9.19)."""
    items, next_cursor = list_categories_admin(
        db,
        actor,
        settings=settings,
        is_active=is_active,
        q=q,
        limit=limit,
        cursor=cursor,
    )
    return PageResponse(
        items=[CategoryResponse.model_validate(c) for c in items],
        next_cursor=next_cursor,
    )


@router.post("/categories", response_model=CategoryResponse, status_code=201)
async def admin_create_category(
    body: CreateCategoryAdminRequest,
    request: Request,
    actor: OpsAdmin,
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Create platform industry category (`Ops` only) [I] (§9.20)."""

    def _action() -> tuple[int, dict[str, object]]:
        cat = create_category_admin(
            db,
            actor,
            name=body.name,
            slug=body.slug,
            description=body.description,
            reason=body.reason,
        )
        return 201, CategoryResponse.model_validate(cat).model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=actor.user_id,
        company_id=None,
        idempotency_key_header=idempotency_key,
        action=_action,
        location_builder=lambda b: f"/api/v1/admin/categories/{b['id']}",
    )


@router.patch("/categories/{category_id}", response_model=CategoryResponse)
def admin_update_category(
    category_id: uuid.UUID,
    body: UpdateCategoryAdminRequest,
    actor: OpsAdmin,
    db: Annotated[Session, Depends(get_db)],
) -> CategoryResponse:
    """Update category name, description, or active state (`Ops` only) (§9.21)."""
    cat = update_category_admin(
        db,
        actor,
        category_id=category_id,
        fields_set=body.model_fields_set,
        name=body.name,
        description=body.description,
        is_active=body.is_active,
        reason=body.reason,
    )
    return CategoryResponse.model_validate(cat)


@router.get("/companies/{company_id}/units/{qr_unit_id}", response_model=UnitDetailResponse)
def admin_get_company_unit(
    company_id: uuid.UUID,
    qr_unit_id: uuid.UUID,
    actor: ReadAdmin,
    db: Annotated[Session, Depends(get_db)],
) -> UnitDetailResponse:
    """Inspect a unit owned or held by `company_id` with full lifecycle history (§9.7)."""
    return get_company_unit_admin(
        db, actor, company_id=company_id, unit_id=qr_unit_id
    )


@router.post(
    "/companies/{company_id}/units/{qr_unit_id}/revoke",
    response_model=UnitResponse,
)
async def admin_revoke_company_unit(
    company_id: uuid.UUID,
    qr_unit_id: uuid.UUID,
    body: AdminReasonRequest,
    request: Request,
    actor: OpsAdmin,
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Emergency unit revocation (`Ops` only) scoped cleanly to `company_id` [I] (§9.8)."""

    def _action() -> tuple[int, dict[str, object]]:
        unit = revoke_company_unit_admin(
            db,
            actor,
            company_id=company_id,
            unit_id=qr_unit_id,
            reason=body.reason,
        )
        return 200, unit.model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=actor.user_id,
        company_id=None,
        idempotency_key_header=idempotency_key,
        action=_action,
    )


@router.post(
    "/companies/{company_id}/shipments/{shipment_id}/items/{qr_unit_id}/resolve-found",
    response_model=ResolveMissingResponse,
)
async def admin_resolve_missing_found(
    company_id: uuid.UUID,
    shipment_id: uuid.UUID,
    qr_unit_id: uuid.UUID,
    body: AdminReasonRequest,
    request: Request,
    actor: OpsAdmin,
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Resolve a `MISSING` shipment unit as found at receiver (`Ops` only) [I] (§9.9)."""

    def _action() -> tuple[int, dict[str, object]]:
        res = resolve_missing_found_admin(
            db,
            actor,
            company_id=company_id,
            shipment_id=shipment_id,
            unit_id=qr_unit_id,
            reason=body.reason,
        )
        return 200, res.model_dump(mode="json")

    return await execute_idempotent(
        request,
        db,
        user_id=actor.user_id,
        company_id=None,
        idempotency_key_header=idempotency_key,
        action=_action,
    )


@router.get("/alerts", response_model=PageResponse[AdminAlertResponse])
def admin_list_alerts(
    actor: ReadAdmin,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    company_id: uuid.UUID | None = None,
    status: AlertStatus | None = None,
    alert_type: AlertType | None = None,
    severity: Severity | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[AdminAlertResponse]:
    """List fraud investigation alerts across brands (`ReadAdmin`, §9.10)."""
    items, next_cursor = list_alerts_admin(
        db,
        actor,
        settings=settings,
        company_id=company_id,
        status=status,
        alert_type=alert_type,
        severity=severity,
        limit=limit,
        cursor=cursor,
    )
    return PageResponse(items=items, next_cursor=next_cursor)


@router.get("/alerts/{alert_id}", response_model=AdminAlertResponse)
def admin_get_alert(
    alert_id: uuid.UUID,
    actor: ReadAdmin,
    db: Annotated[Session, Depends(get_db)],
) -> AdminAlertResponse:
    """Get a single fraud investigation alert (`ReadAdmin`, §9.11)."""
    return get_alert_admin(db, actor, alert_id=alert_id)


@router.get("/alerts/{alert_id}/scans", response_model=list[AdminAlertScanResponse])
def admin_list_alert_scans(
    alert_id: uuid.UUID,
    actor: FraudAdmin,
    db: Annotated[Session, Depends(get_db)],
) -> list[AdminAlertScanResponse]:
    """Inspect scan events & hashed device/IP telemetry for an alert (`FraudAdmin`, §9.12)."""
    return list_alert_scans_admin(db, actor, alert_id=alert_id)


@router.patch("/alerts/{alert_id}", response_model=AdminAlertResponse)
def admin_update_alert(
    alert_id: uuid.UUID,
    body: UpdateAdminAlertRequest,
    actor: FraudAdmin,
    db: Annotated[Session, Depends(get_db)],
) -> AdminAlertResponse:
    """Investigate, assign, resolve, or block attack devices for an alert (`FraudAdmin`, §9.13)."""
    return update_alert_admin(
        db,
        actor,
        alert_id=alert_id,
        target_status=body.status,
        assigned_to=body.assigned_to,
        reason=body.reason,
        disposition=body.disposition,
        resolution_reason=body.resolution_reason,
        block_device_hashes=body.block_device_hashes,
    )


@router.get("/device-blocklist", response_model=PageResponse[DeviceBlocklistItemResponse])
def admin_list_device_blocklist(
    actor: FraudAdmin,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[DeviceBlocklistItemResponse]:
    """List synthetic/attack device hashes on the fraud blocklist (`FraudAdmin`, §9.14)."""
    items, next_cursor = list_device_blocklist_admin(
        db, actor, settings=settings, limit=limit, cursor=cursor
    )
    return PageResponse(items=items, next_cursor=next_cursor)


@router.post("/device-blocklist/{device_id_hash}/unblock", status_code=204)
async def admin_unblock_device(
    device_id_hash: str,
    body: AdminReasonRequest,
    request: Request,
    actor: FraudAdmin,
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> Response:
    """Remove a blocked device hash from `device_blocklist` (`FraudAdmin`) [I] (§9.15)."""

    def _action() -> tuple[int, None]:
        unblock_device_admin(db, actor, device_id_hash=device_id_hash, reason=body.reason)
        return 204, None

    return await execute_idempotent(
        request,
        db,
        user_id=actor.user_id,
        company_id=None,
        idempotency_key_header=idempotency_key,
        action=_action,
    )


@router.get("/fraud-reports", response_model=PageResponse[AdminFraudReportItemResponse])
def admin_list_fraud_reports(
    actor: ReadAdmin,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    status: ReportStatus | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
) -> PageResponse[AdminFraudReportItemResponse]:
    """List public consumer OTP fraud reports without secret/phone hashes (`ReadAdmin`, §9.16)."""
    items, next_cursor = list_fraud_reports_admin(
        db, actor, settings=settings, status=status, limit=limit, cursor=cursor
    )
    return PageResponse(items=items, next_cursor=next_cursor)


@router.patch("/fraud-reports/{report_id}", response_model=AdminFraudReportItemResponse)
def admin_resolve_fraud_report(
    report_id: uuid.UUID,
    body: UpdateAdminFraudReportRequest,
    actor: FraudAdmin,
    db: Annotated[Session, Depends(get_db)],
) -> AdminFraudReportItemResponse:
    """Mark an `OPEN` public fraud report as `RESOLVED` (`FraudAdmin`, §9.17)."""
    return resolve_fraud_report_admin(db, actor, report_id=report_id, reason=body.reason)
