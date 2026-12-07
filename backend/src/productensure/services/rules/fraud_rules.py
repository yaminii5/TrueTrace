"""Automated Fraud Rules Engine evaluating counted non-blocked scan events (PRD §6.2)."""

import math
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from productensure.core.config import Settings
from productensure.models.audit import DeviceBlocklist
from productensure.models.catalog import QrUnit
from productensure.models.enums import AlertStatus, AlertType, Confidence, Severity, UnitStatus
from productensure.models.verification import FraudAlert, ScanEvent


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    earth_radius_km = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * (math.sin(d_lam / 2) ** 2)
    )
    return 2 * earth_radius_km * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _upsert_unit_alert(
    db: Session,
    *,
    company_id: uuid.UUID,
    unit_id: uuid.UUID,
    alert_type: AlertType,
    severity: Severity,
    confidence: Confidence,
    evidence: str,
    now: datetime,
) -> FraudAlert:
    """Create or append structured evidence to the single open alert for `(unit_id, alert_type)`."""
    existing = db.execute(
        select(FraudAlert)
        .where(
            FraudAlert.qr_unit_id == unit_id,
            FraudAlert.alert_type == alert_type,
            FraudAlert.status != AlertStatus.RESOLVED,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if existing is not None:
        if evidence not in existing.reason:
            existing.reason = f"{existing.reason}\n{evidence}"
        existing.updated_at = now
        db.flush()
        return existing

    alert = FraudAlert(
        id=uuid.uuid4(),
        company_id=company_id,
        qr_unit_id=unit_id,
        shipment_id=None,
        alert_type=alert_type,
        severity=severity,
        confidence=confidence,
        reason=evidence,
        status=AlertStatus.DETECTED,
        detected_at=now,
        updated_at=now,
    )
    sp = db.begin_nested()
    try:
        db.add(alert)
        db.flush()
        sp.commit()
        return alert
    except IntegrityError:
        sp.rollback()
        raced = db.execute(
            select(FraudAlert)
            .where(
                FraudAlert.qr_unit_id == unit_id,
                FraudAlert.alert_type == alert_type,
                FraudAlert.status != AlertStatus.RESOLVED,
            )
            .with_for_update()
        ).scalar_one()
        if evidence not in raced.reason:
            raced.reason = f"{raced.reason}\n{evidence}"
        raced.updated_at = now
        db.flush()
        return raced


def evaluate_fraud_rules_for_unit(
    db: Session,
    *,
    settings: Settings,
    unit_id: uuid.UUID,
    trigger_event: ScanEvent,
    now: datetime,
) -> list[FraudAlert]:
    """Evaluate all scan-triggered PRD §6.2 rules using non-blocked counted scans only."""
    if not trigger_event.counted or not trigger_event.device_id_hash:
        return []

    is_trigger_blocked = (
        db.scalar(
            select(DeviceBlocklist.device_id_hash).where(
                DeviceBlocklist.device_id_hash == trigger_event.device_id_hash
            )
        )
        is not None
    )
    if is_trigger_blocked:
        return []

    unit = db.get(QrUnit, unit_id)
    if unit is None or unit.status == UnitStatus.REVOKED:
        return []

    blocked_subq = select(DeviceBlocklist.device_id_hash)
    counted_scans = list(
        db.scalars(
            select(ScanEvent)
            .where(
                ScanEvent.qr_unit_id == unit.id,
                ScanEvent.counted.is_(True),
                ScanEvent.device_id_hash.is_not(None),
                ~ScanEvent.device_id_hash.in_(blocked_subq),
            )
            .order_by(ScanEvent.created_at.asc(), ScanEvent.id.asc())
        ).all()
    )

    raised: list[FraudAlert] = []

    # Rule 1: MULTI_DEVICE on SOLD unit within 24 hours
    if unit.status == UnitStatus.SOLD:
        window_start = now - timedelta(hours=24)
        recent = [ev for ev in counted_scans if ev.created_at >= window_start]
        distinct_devices = {ev.device_id_hash for ev in recent if ev.device_id_hash}
        distinct_prefixes = {ev.ip_prefix_hash for ev in recent if ev.ip_prefix_hash}
        if (
            len(distinct_devices) >= settings.fraud_multi_device_threshold
            and len(distinct_prefixes) >= settings.fraud_multi_prefix_threshold
        ):
            raised.append(
                _upsert_unit_alert(
                    db,
                    company_id=unit.company_id,
                    unit_id=unit.id,
                    alert_type=AlertType.MULTI_DEVICE,
                    severity=Severity.HIGH,
                    confidence=Confidence.HIGH,
                    evidence=(
                        f"[{now.isoformat()}] {len(distinct_devices)} distinct devices across "
                        f"{len(distinct_prefixes)} IP prefixes in 24h on SOLD unit."
                    ),
                    now=now,
                )
            )

    # Rule 2: IMPOSSIBLE_TRAVEL (>= threshold km in < threshold hours; always LOW confidence)
    geo_scans = [
        ev
        for ev in counted_scans
        if ev.region_code is not None
        and ev.region_lat is not None
        and ev.region_long is not None
    ]
    max_delta = timedelta(hours=settings.fraud_impossible_travel_hours)
    travel_evidence: str | None = None
    for idx in range(len(geo_scans)):
        a = geo_scans[idx]
        for b in geo_scans[idx + 1 :]:
            dt_diff = abs(b.created_at - a.created_at)
            if dt_diff >= max_delta:
                continue
            dist_km = _haversine_km(
                float(a.region_lat),  # type: ignore[arg-type]
                float(a.region_long),  # type: ignore[arg-type]
                float(b.region_lat),  # type: ignore[arg-type]
                float(b.region_long),  # type: ignore[arg-type]
            )
            if dist_km >= settings.fraud_impossible_travel_km:
                minutes = int(dt_diff.total_seconds() // 60)
                travel_evidence = (
                    f"[{now.isoformat()}] IP region jump {a.region_code} -> {b.region_code} "
                    f"(~{dist_km:.0f} km in {minutes}m)."
                )
                break
        if travel_evidence is not None:
            break

    if travel_evidence is not None:
        raised.append(
            _upsert_unit_alert(
                db,
                company_id=unit.company_id,
                unit_id=unit.id,
                alert_type=AlertType.IMPOSSIBLE_TRAVEL,
                severity=Severity.MEDIUM,
                confidence=Confidence.LOW,
                evidence=travel_evidence,
                now=now,
            )
        )

    # Rule 3: SCANNED_MISSING_UNIT
    if unit.status == UnitStatus.MISSING:
        raised.append(
            _upsert_unit_alert(
                db,
                company_id=unit.company_id,
                unit_id=unit.id,
                alert_type=AlertType.SCANNED_MISSING_UNIT,
                severity=Severity.HIGH,
                confidence=Confidence.HIGH,
                evidence=(
                    f"[{now.isoformat()}] Counted public scan ({trigger_event.source.value}) "
                    f"on MISSING unit."
                ),
                now=now,
            )
        )

    # Rule 4: SCANNED_PRE_RETAIL_UNIT
    if unit.status in (
        UnitStatus.MANUFACTURED,
        UnitStatus.IN_TRANSIT,
        UnitStatus.IN_CUSTODY,
    ):
        raised.append(
            _upsert_unit_alert(
                db,
                company_id=unit.company_id,
                unit_id=unit.id,
                alert_type=AlertType.SCANNED_PRE_RETAIL_UNIT,
                severity=Severity.MEDIUM,
                confidence=Confidence.HIGH,
                evidence=(
                    f"[{now.isoformat()}] Counted public scan ({trigger_event.source.value}) "
                    f"while unit status is {unit.status.value}."
                ),
                now=now,
            )
        )

    return raised
