"""Platform Admin fraud investigation, blocklist & public report services (api-spec §9.10–9.17)."""

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from productensure.core.config import Settings
from productensure.core.errors import AppError
from productensure.core.pagination import (
    decode_cursor,
    decode_string_cursor,
    encode_cursor,
    encode_string_cursor,
)
from productensure.core.tenancy import AuthenticatedActor
from productensure.models.audit import DeviceBlocklist
from productensure.models.enums import (
    ActorType,
    AlertDisposition,
    AlertStatus,
    AlertType,
    PlatformRole,
    ReportStatus,
    Severity,
    UserStatus,
)
from productensure.models.verification import FraudAlert, FraudReport
from productensure.repositories.fraud_repo import FraudAdminRepository
from productensure.schemas.alerts import (
    AdminAlertResponse,
    AdminAlertScanResponse,
    AdminFraudReportItemResponse,
    DeviceBlocklistItemResponse,
)
from productensure.services.audit import record_audit_log


def _require_non_empty(val: str | None, *, field: str, message: str) -> str:
    clean = (val or "").strip()
    if not clean:
        raise AppError(
            "VALIDATION_FAILED",
            detail=message,
            errors=[{"field": field, "message": message}],
        )
    return clean


def _serialize_admin_alert(alert: FraudAlert, company_name: str) -> AdminAlertResponse:
    return AdminAlertResponse(
        id=alert.id,
        company_id=alert.company_id,
        company_name=company_name,
        qr_unit_id=alert.qr_unit_id,
        shipment_id=alert.shipment_id,
        alert_type=alert.alert_type,
        severity=alert.severity,
        confidence=alert.confidence,
        reason=alert.reason,
        status=alert.status,
        disposition=alert.disposition,
        assigned_to=alert.assigned_to,
        resolution_reason=alert.resolution_reason,
        detected_at=alert.detected_at,
        resolved_at=alert.resolved_at,
        updated_at=alert.updated_at,
    )


def _serialize_report(report: FraudReport) -> AdminFraudReportItemResponse:
    return AdminFraudReportItemResponse(
        id=report.id,
        qr_unit_id=report.qr_unit_id,
        reported_code_present=report.reported_code_hash is not None,
        description=report.description,
        status=report.status,
        created_at=report.created_at,
        updated_at=report.updated_at,
    )


def list_alerts_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    settings: Settings,
    company_id: uuid.UUID | None,
    status: AlertStatus | None,
    alert_type: AlertType | None,
    severity: Severity | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[AdminAlertResponse], str | None]:
    """List paginated fraud investigation alerts across brands (`ReadAdmin`, §9.10)."""
    filters = {
        "cid": str(company_id) if company_id else "",
        "status": status.value if status else "",
        "type": alert_type.value if alert_type else "",
        "sev": severity.value if severity else "",
    }
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = FraudAdminRepository.list_alerts(
        db,
        company_id=company_id,
        status=status,
        alert_type=alert_type,
        severity=severity,
        limit=limit,
        cursor=decoded,
    )
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=company_id,
        action="ADMIN_READ",
        entity_type="fraud_alerts",
    )
    db.commit()

    has_more = len(rows) > limit
    page = rows[:limit]
    items = [_serialize_admin_alert(al, cname) for al, cname in page]
    next_cursor = (
        encode_cursor(
            settings,
            sort_value=page[-1][0].detected_at,
            row_id=page[-1][0].id,
            filters=filters,
        )
        if has_more and page
        else None
    )
    return items, next_cursor


def get_alert_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    alert_id: uuid.UUID,
) -> AdminAlertResponse:
    """Inspect single fraud alert (`ReadAdmin`, §9.11)."""
    row = FraudAdminRepository.get_alert_with_company(db, alert_id=alert_id)
    if row is None:
        raise AppError("NOT_FOUND")
    alert, cname = row
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=alert.company_id,
        action="ADMIN_READ",
        entity_type="fraud_alert",
        entity_id=alert.id,
    )
    db.commit()
    return _serialize_admin_alert(alert, cname)


def list_alert_scans_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    alert_id: uuid.UUID,
) -> list[AdminAlertScanResponse]:
    """List window scan events with device/IP hashes for Fraud Analysts (`FraudAdmin`, §9.12)."""
    row = FraudAdminRepository.get_alert_with_company(db, alert_id=alert_id)
    if row is None:
        raise AppError("NOT_FOUND")
    alert, _cname = row
    scans = FraudAdminRepository.list_scans_for_alert(db, alert=alert)
    hashes = {sc.device_id_hash for sc in scans if sc.device_id_hash}
    blocked_set = FraudAdminRepository.get_blocked_hashes_in(db, hashes=hashes)

    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=alert.company_id,
        action="ADMIN_READ",
        entity_type="fraud_alert_scans",
        entity_id=alert.id,
    )
    db.commit()

    return [
        AdminAlertScanResponse(
            id=sc.id,
            qr_unit_id=sc.qr_unit_id,
            source=sc.source,
            scan_result=sc.scan_result,
            device_id_hash=sc.device_id_hash,
            ip_prefix_hash=sc.ip_prefix_hash,
            region_code=sc.region_code,
            location_source=sc.location_source,
            counted=sc.counted,
            exclusion_reason=sc.exclusion_reason,
            is_blocked=bool(sc.device_id_hash and sc.device_id_hash in blocked_set),
            created_at=sc.created_at,
        )
        for sc in scans
    ]


def update_alert_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    alert_id: uuid.UUID,
    target_status: AlertStatus,
    assigned_to: uuid.UUID | None,
    reason: str | None,
    disposition: AlertDisposition | None,
    resolution_reason: str | None,
    block_device_hashes: list[str] | None,
) -> AdminAlertResponse:
    """Transition `DETECTED -> INVESTIGATING -> RESOLVED` & enforce device blocking (§9.13)."""
    row = FraudAdminRepository.get_alert_with_company(db, alert_id=alert_id, for_update=True)
    if row is None:
        raise AppError("NOT_FOUND")
    alert, cname = row

    if alert.status == AlertStatus.RESOLVED or target_status == AlertStatus.DETECTED:
        raise AppError("ALERT_TRANSITION_INVALID")

    now = datetime.now(UTC)

    if target_status == AlertStatus.INVESTIGATING:
        clean_reason = _require_non_empty(
            reason, field="reason", message="Investigation assignment requires a reason."
        )
        if assigned_to is None:
            raise AppError(
                "VALIDATION_FAILED",
                detail="assigned_to is required when moving alert to INVESTIGATING.",
                errors=[{"field": "assigned_to", "message": "Assignee user ID is required."}],
            )
        assignee = FraudAdminRepository.get_user(db, user_id=assigned_to)
        if (
            assignee is None
            or assignee.status != UserStatus.ACTIVE
            or assignee.platform_role == PlatformRole.NONE
        ):
            raise AppError(
                "VALIDATION_FAILED",
                detail="assigned_to must refer to an ACTIVE internal platform staff user.",
                errors=[{"field": "assigned_to", "message": "Invalid platform assignee."}],
            )
        prev = {"status": alert.status.value, "assigned_to": str(alert.assigned_to)}
        alert.status = AlertStatus.INVESTIGATING
        alert.assigned_to = assigned_to
        alert.updated_at = now
        record_audit_log(
            db,
            actor_user_id=actor.user_id,
            actor_type=ActorType.ADMIN,
            company_id=alert.company_id,
            action="ALERT_INVESTIGATING",
            entity_type="fraud_alert",
            entity_id=alert.id,
            previous_value=prev,
            new_value={"status": AlertStatus.INVESTIGATING.value, "assigned_to": str(assigned_to)},
            reason=clean_reason,
        )
        db.commit()
        return _serialize_admin_alert(alert, cname)

    # Resolve transition (`DETECTED` or `INVESTIGATING` -> `RESOLVED`)
    clean_res_reason = _require_non_empty(
        resolution_reason,
        field="resolution_reason",
        message="Resolution requires a resolution_reason.",
    )
    if disposition is None:
        raise AppError(
            "VALIDATION_FAILED",
            detail="disposition is required when resolving an alert.",
            errors=[{"field": "disposition", "message": "Disposition is required."}],
        )

    cleaned_hashes = [h.strip() for h in (block_device_hashes or []) if h and h.strip()]
    unique_hashes = list(dict.fromkeys(cleaned_hashes))

    if disposition == AlertDisposition.ATTACK_MANUFACTURED:
        if not unique_hashes:
            raise AppError(
                "VALIDATION_FAILED",
                detail="At least one device_id_hash must be blocked for ATTACK_MANUFACTURED.",
                errors=[
                    {
                        "field": "block_device_hashes",
                        "message": "Provide at least one device_id_hash.",
                    }
                ],
            )
        scans = FraudAdminRepository.list_scans_for_alert(db, alert=alert)
        alert_device_hashes = {sc.device_id_hash for sc in scans if sc.device_id_hash}
        invalid_hashes = [h for h in unique_hashes if h not in alert_device_hashes]
        if invalid_hashes:
            raise AppError(
                "DEVICE_NOT_IN_ALERT",
                detail="One or more block_device_hashes do not belong to this alert's scan window.",
            )
        already_blocked = FraudAdminRepository.get_blocked_hashes_in(
            db, hashes=set(unique_hashes)
        )
        for dhash in unique_hashes:
            if dhash not in already_blocked:
                db.add(
                    DeviceBlocklist(
                        device_id_hash=dhash,
                        reason=clean_res_reason,
                        alert_id=alert.id,
                        created_by=actor.user_id,
                        created_at=now,
                    )
                )
        record_audit_log(
            db,
            actor_user_id=actor.user_id,
            actor_type=ActorType.ADMIN,
            company_id=alert.company_id,
            action="DEVICE_BLOCKED",
            entity_type="device_blocklist",
            entity_id=alert.id,
            new_value={"blocked_device_hashes": unique_hashes},
            reason=clean_res_reason,
        )
    elif unique_hashes:
        raise AppError(
            "VALIDATION_FAILED",
            detail="block_device_hashes is only permitted with disposition ATTACK_MANUFACTURED.",
            errors=[
                {"field": "block_device_hashes", "message": "Only valid for ATTACK_MANUFACTURED."}
            ],
        )

    prev_val = {"status": alert.status.value}
    alert.status = AlertStatus.RESOLVED
    alert.disposition = disposition
    alert.resolution_reason = clean_res_reason
    alert.resolved_at = now
    alert.updated_at = now
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=alert.company_id,
        action="ALERT_RESOLVED",
        entity_type="fraud_alert",
        entity_id=alert.id,
        previous_value=prev_val,
        new_value={
            "status": AlertStatus.RESOLVED.value,
            "disposition": disposition.value,
        },
        reason=clean_res_reason,
    )
    db.commit()
    return _serialize_admin_alert(alert, cname)


def list_device_blocklist_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    settings: Settings,
    limit: int,
    cursor: str | None,
) -> tuple[list[DeviceBlocklistItemResponse], str | None]:
    """List blocked device hashes (`FraudAdmin`, §9.14)."""
    filters = {"scope": "device_blocklist"}
    decoded = decode_string_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = FraudAdminRepository.list_device_blocklist(db, limit=limit, cursor=decoded)
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=None,
        action="ADMIN_READ",
        entity_type="device_blocklist",
    )
    db.commit()

    has_more = len(rows) > limit
    page = rows[:limit]
    items = [
        DeviceBlocklistItemResponse(
            device_id_hash=r.device_id_hash,
            reason=r.reason,
            alert_id=r.alert_id,
            created_by=r.created_by,
            created_at=r.created_at,
        )
        for r in page
    ]
    next_cursor = (
        encode_string_cursor(
            settings,
            sort_value=page[-1].created_at,
            key_str=page[-1].device_id_hash,
            filters=filters,
        )
        if has_more and page
        else None
    )
    return items, next_cursor


def unblock_device_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    device_id_hash: str,
    reason: str,
) -> None:
    """Remove a blocked device hash from `device_blocklist` (`FraudAdmin`, §9.15)."""
    clean_reason = _require_non_empty(
        reason, field="reason", message="Unblocking a device requires an audit reason."
    )
    clean_hash = device_id_hash.strip()
    row = FraudAdminRepository.get_blocked_device(
        db, device_id_hash=clean_hash, for_update=True
    )
    if row is None:
        raise AppError("NOT_FOUND")
    prev = {"device_id_hash": row.device_id_hash, "alert_id": str(row.alert_id)}
    db.delete(row)
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=None,
        action="DEVICE_UNBLOCKED",
        entity_type="device_blocklist",
        entity_id=None,
        previous_value=prev,
        reason=clean_reason,
    )
    db.flush()


def list_fraud_reports_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    settings: Settings,
    status: ReportStatus | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[AdminFraudReportItemResponse], str | None]:
    """List redacted public OTP fraud reports (`ReadAdmin`, §9.16)."""
    filters = {"status": status.value if status else ""}
    decoded = decode_cursor(settings, cursor=cursor, filters=filters) if cursor else None
    rows = FraudAdminRepository.list_fraud_reports(
        db, status=status, limit=limit, cursor=decoded
    )
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=None,
        action="ADMIN_READ",
        entity_type="fraud_reports",
    )
    db.commit()

    has_more = len(rows) > limit
    page = rows[:limit]
    items = [_serialize_report(r) for r in page]
    next_cursor = (
        encode_cursor(
            settings,
            sort_value=page[-1].created_at,
            row_id=page[-1].id,
            filters=filters,
        )
        if has_more and page
        else None
    )
    return items, next_cursor


def resolve_fraud_report_admin(
    db: Session,
    actor: AuthenticatedActor,
    *,
    report_id: uuid.UUID,
    reason: str,
) -> AdminFraudReportItemResponse:
    """Mark an `OPEN` public fraud report as `RESOLVED` (`FraudAdmin`, §9.17)."""
    clean_reason = _require_non_empty(
        reason, field="reason", message="Resolving a fraud report requires an audit reason."
    )
    report = FraudAdminRepository.lock_fraud_report(db, report_id=report_id)
    if report is None:
        raise AppError("NOT_FOUND")
    if report.status == ReportStatus.RESOLVED:
        raise AppError("ALERT_TRANSITION_INVALID")

    now = datetime.now(UTC)
    report.status = ReportStatus.RESOLVED
    report.updated_at = now
    record_audit_log(
        db,
        actor_user_id=actor.user_id,
        actor_type=ActorType.ADMIN,
        company_id=None,
        action="FRAUD_REPORT_RESOLVED",
        entity_type="fraud_report",
        entity_id=report.id,
        previous_value={"status": ReportStatus.OPEN.value},
        new_value={"status": ReportStatus.RESOLVED.value},
        reason=clean_reason,
    )
    db.commit()
    return _serialize_report(report)
