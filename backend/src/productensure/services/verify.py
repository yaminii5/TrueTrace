"""Customer verification, classification, beacon ingestion & OTP fraud report service."""

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from fastapi import Request
from sqlalchemy.orm import Session

from productensure.core.cache import CacheBackend
from productensure.core.config import Settings
from productensure.core.errors import AppError
from productensure.core.security import constant_time_equals, hash_ip_prefix, hmac_sha256_hex
from productensure.models.catalog import Batch, Product, QrUnit
from productensure.models.enums import (
    ExclusionReason,
    OtpPurpose,
    ReportStatus,
    ScanResult,
    ScanSource,
    UnitStatus,
)
from productensure.models.tenancy import Category, Company
from productensure.models.verification import FraudReport, ScanEvent
from productensure.repositories.verify_repo import VerifyRepository
from productensure.schemas.verify import (
    FraudReportCreatedResponse,
    PublicVerifyBatchInfo,
    PublicVerifyProductInfo,
    PublicVerifyResponse,
)
from productensure.services.notifications import SMSProvider
from productensure.services.otp import (
    OTP_MAX_ATTEMPTS,
    OtpDispatchResult,
    _hash_otp_code,
    issue_otp_challenge,
)
from productensure.services.public_security import (
    BEACON_REPLAY_ALARM_PER_MIN,
    VERIFY_BEACON_REPLAY_ALARM_TOTAL,
    VERIFY_INVALID_ALARM_TOTAL,
    enforce_verify_origin,
    extract_client_ip,
    is_bot_user_agent,
    is_datacenter_ip,
    issue_scan_nonce,
    lookup_coarse_region,
    mint_device_cookie_value,
    parse_and_hash_device_cookie,
    verify_scan_nonce,
)
from productensure.services.qr_crypto import (
    VerifiedQrCode,
    extract_qr_compact_payload,
    parse_and_verify_package_qr_code,
    parse_and_verify_qr_code,
)
from productensure.services.rules.fraud_rules import evaluate_fraud_rules_for_unit

REPORT_DAILY_PHONE_LIMIT = 5


@dataclass(frozen=True, slots=True)
class EvaluatedVerification:
    """Internal verification result pairing safe customer output with unit IDs for DB logging."""

    unit_id: uuid.UUID | None
    company_id: uuid.UUID | None
    token_hash: str | None
    scan_result: ScanResult
    tone: Literal["ok", "warn", "bad"]
    message: str
    label: Literal["SOLD", "IN_STOCK"] | None
    expired: bool
    expires_on: date | None
    product: PublicVerifyProductInfo | None
    batch: PublicVerifyBatchInfo | None
    embedding_profile: str = "A0"
    printer_profile_id: str | None = None


@dataclass(frozen=True, slots=True)
class VerifyPageRenderContext:
    """Zero-DB-write state rendered onto the server-side HTML page `GET /v/{path}`."""

    outcome: EvaluatedVerification
    nonce: str | None
    new_device_cookie: str | None
    prefill_code: str | None


def _hash_single_ip(settings: Settings, client_ip: str | None) -> str:
    cleaned = (client_ip or "0.0.0.0").strip()
    return hmac_sha256_hex(settings, "ip_prefix", f"single_ip:{cleaned}")


def _resolve_public_qr_input(
    settings: Settings,
    raw_code: str,
) -> tuple[str, VerifiedQrCode | None]:
    """Parse compact code or full verify URL matching PUBLIC_VERIFY_BASE_URL or VERIFY_ORIGIN."""
    cleaned = raw_code.strip()
    if not cleaned or len(cleaned) > 200:
        return cleaned, None

    lowered = cleaned.lower()
    if "://" in cleaned or lowered.startswith(("http:", "https:")):
        allowed_bases = (
            settings.public_verify_base_url.strip().rstrip("/").lower(),
            settings.verify_origin.strip().rstrip("/").lower(),
            "https://verify.productensure.com",
        )
        matched_prefix: str | None = None
        for base in allowed_bases:
            if base and lowered.startswith(f"{base}/v/"):
                matched_prefix = f"{base}/v/"
                break
        if matched_prefix is None:
            return cleaned, None
        compact = cleaned[len(matched_prefix) :].split("?", 1)[0].split("#", 1)[0].strip()
        verified = parse_and_verify_qr_code(settings, compact)
        return (compact if verified is not None else cleaned), verified

    verified = parse_and_verify_qr_code(settings, cleaned)
    if verified is not None:
        extracted = extract_qr_compact_payload(cleaned)
        return (extracted if extracted is not None else cleaned), verified
    return cleaned, None


def evaluate_unit_outcome(
    db: Session,
    *,
    row: tuple[QrUnit, Batch, Product, Category, Company] | None,
    today: date | None = None,
) -> EvaluatedVerification:
    """Compute PRD §5.1 priority result and exact §5.2 wording cleanly."""
    if row is None:
        return EvaluatedVerification(
            unit_id=None,
            company_id=None,
            token_hash=None,
            scan_result=ScanResult.INVALID,
            tone="bad",
            message="🔴 INVALID QR. This code does not exist in our records.",
            label=None,
            expired=False,
            expires_on=None,
            product=None,
            batch=None,
        )

    unit, batch, product, category, brand = row
    current_date = today or datetime.now(UTC).date()
    is_expired = batch.exp_date < current_date

    product_info = PublicVerifyProductInfo(
        brand_name=brand.name,
        name=product.name,
        category=category.name,
        pack_size=product.pack_size,
        mrp=f"{product.mrp:.2f}",
        consumer_helpline=product.consumer_helpline,
    )
    batch_info = PublicVerifyBatchInfo(
        batch_number=batch.batch_number,
        mfg_date=batch.mfg_date,
        exp_date=batch.exp_date,
    )

    # Priority 2: REVOKED unit or batch
    if unit.status == UnitStatus.REVOKED or batch.revoked_at is not None:
        return EvaluatedVerification(
            unit_id=unit.id,
            company_id=unit.company_id,
            token_hash=unit.public_token_hash,
            scan_result=ScanResult.REVOKED,
            tone="bad",
            message=(
                "🛑 REVOKED. This product has been recalled or invalidated by the manufacturer."
            ),
            label=None,
            expired=is_expired,
            expires_on=batch.exp_date,
            product=product_info,
            batch=batch_info,
        )

    # Priority 3: Pre-retail, MISSING, or active/genuine fraud alert -> VERIFIED_WARNING
    is_pre_retail = unit.status in (
        UnitStatus.MANUFACTURED,
        UnitStatus.IN_TRANSIT,
        UnitStatus.IN_CUSTODY,
    )
    has_alert = VerifyRepository.has_active_warning_alert(db, unit_id=unit.id)
    if is_pre_retail or unit.status == UnitStatus.MISSING or has_alert:
        if is_pre_retail:
            msg = (
                "🟡 QR VERIFIED. Registered product. Warning: this product has not been "
                "delivered to an authorized retailer yet. Please check with the manufacturer."
            )
        else:
            msg = (
                "🟡 QR VERIFIED. Registered product. Warning: unusual activity detected for "
                "this product. Please check with the manufacturer."
            )
        if is_expired:
            msg = (
                f"{msg} ⚠ Expired on {batch.exp_date.isoformat()}. Do not consume or use."
            )
        return EvaluatedVerification(
            unit_id=unit.id,
            company_id=unit.company_id,
            token_hash=unit.public_token_hash,
            scan_result=ScanResult.VERIFIED_WARNING,
            tone="warn",
            message=msg,
            label=None,
            expired=is_expired,
            expires_on=batch.exp_date,
            product=product_info,
            batch=batch_info,
        )

    lifecycle_label: Literal["SOLD", "IN_STOCK"] | None = (
        "SOLD"
        if unit.status == UnitStatus.SOLD
        else ("IN_STOCK" if unit.status == UnitStatus.AT_RETAILER else None)
    )

    # Priority 4: EXPIRED batch (on AT_RETAILER / SOLD)
    if is_expired:
        return EvaluatedVerification(
            unit_id=unit.id,
            company_id=unit.company_id,
            token_hash=unit.public_token_hash,
            scan_result=ScanResult.EXPIRED,
            tone="warn",
            message=(
                f"🟡 QR VERIFIED. Genuine registered product. "
                f"⚠ Expired on {batch.exp_date.isoformat()}. Do not consume or use."
            ),
            label=lifecycle_label,
            expired=True,
            expires_on=batch.exp_date,
            product=product_info,
            batch=batch_info,
        )

    # Priority 5: Genuine AT_RETAILER or SOLD
    emb_profile = "A0"
    printer_prof: str | None = None
    if unit.template_hash is not None:
        emb_profile, printer_prof = VerifyRepository.get_batch_embedding_profile(
            db,
            company_id=unit.company_id,
            batch_id=unit.batch_id,
        )
    msg = (
        "✅ QR VERIFIED. Genuine registered product. Sold by an authorized retailer."
        if unit.status == UnitStatus.SOLD
        else "✅ QR VERIFIED. Genuine registered product. In stock at an authorized retailer."
    )
    return EvaluatedVerification(
        unit_id=unit.id,
        company_id=unit.company_id,
        token_hash=unit.public_token_hash,
        scan_result=ScanResult.VERIFIED,
        tone="ok",
        message=msg,
        label=lifecycle_label,
        expired=False,
        expires_on=batch.exp_date,
        product=product_info,
        batch=batch_info,
        embedding_profile=emb_profile,
        printer_profile_id=printer_prof,
    )


def _record_invalid_attempt_metric(
    settings: Settings,
    cache: CacheBackend,
    *,
    single_ip_hash: str,
) -> None:
    count, _ = cache.incr_with_ttl(f"verify:invalid_ip:{single_ip_hash}", ttl_seconds=60)
    if count > settings.verify_invalid_alarm_ip_per_min:
        VERIFY_INVALID_ALARM_TOTAL.inc()


def prepare_verify_page(
    db: Session,
    *,
    settings: Settings,
    cache: CacheBackend,
    raw_path: str,
    client_ip: str | None,
    raw_device_cookie: str | None,
) -> VerifyPageRenderContext:
    """Evaluate unit without DB writes, enforce GET limits, and embed nonce if under limits."""
    cleaned_path = raw_path.strip()
    verified_qr = (
        parse_and_verify_qr_code(settings, cleaned_path)
        if 0 < len(cleaned_path) <= 128
        else None
    )
    row = (
        VerifyRepository.get_unit_details_by_token_hash(
            db,
            key_version=verified_qr.key_version,
            token_hash=verified_qr.token_hash,
        )
        if verified_qr is not None
        else None
    )
    outcome = evaluate_unit_outcome(db, row=row)

    single_ip_hash = _hash_single_ip(settings, client_ip)
    ip_pfx_hash = hash_ip_prefix(settings, client_ip)

    get_ip_count, _ = cache.incr_with_ttl(f"verify:get_ip:{single_ip_hash}", ttl_seconds=60)
    get_pfx_count, _ = cache.incr_with_ttl(f"verify:get_pfx:{ip_pfx_hash}", ttl_seconds=60)
    if outcome.scan_result == ScanResult.INVALID:
        _record_invalid_attempt_metric(settings, cache, single_ip_hash=single_ip_hash)

    over_limits = (
        get_ip_count > settings.verify_get_ip_per_min
        or get_pfx_count > settings.verify_get_prefix_per_min
    )
    prefill = cleaned_path if 0 < len(cleaned_path) <= 200 else None
    if over_limits:
        return VerifyPageRenderContext(
            outcome=outcome,
            nonce=None,
            new_device_cookie=None,
            prefill_code=prefill,
        )

    subject = outcome.token_hash if outcome.token_hash else "INVALID"
    nonce = issue_scan_nonce(settings, subject=subject, result_shown=outcome.scan_result)

    new_cookie_val: str | None = None
    existing_device_hash = parse_and_hash_device_cookie(settings, raw_device_cookie)
    if existing_device_hash is None:
        cookie_pfx_count, _ = cache.incr_with_ttl(
            f"verify:new_cookie:{ip_pfx_hash}", ttl_seconds=60
        )
        if cookie_pfx_count <= settings.verify_new_cookie_prefix_per_min:
            new_cookie_val, _ = mint_device_cookie_value(settings)

    return VerifyPageRenderContext(
        outcome=outcome,
        nonce=nonce,
        new_device_cookie=new_cookie_val,
        prefill_code=prefill,
    )


def _classify_scan(
    db: Session,
    *,
    settings: Settings,
    request: Request,
    unit_id: uuid.UUID | None,
    raw_device_cookie: str | None,
    over_rate_limit: bool,
    now: datetime,
) -> tuple[bool, ExclusionReason | None, str | None, str]:
    device_hash = parse_and_hash_device_cookie(settings, raw_device_cookie)
    ip_pfx_hash = hash_ip_prefix(settings, extract_client_ip(request))
    client_ip = extract_client_ip(request)
    user_agent = request.headers.get("user-agent")

    if over_rate_limit:
        return False, ExclusionReason.OVER_RATE_LIMIT, device_hash, ip_pfx_hash
    if device_hash is None:
        return False, ExclusionReason.NO_DEVICE, None, ip_pfx_hash
    if is_bot_user_agent(settings, user_agent):
        return False, ExclusionReason.BOT_USER_AGENT, device_hash, ip_pfx_hash
    if is_datacenter_ip(settings, client_ip):
        return False, ExclusionReason.DATACENTER_IP, device_hash, ip_pfx_hash
    if unit_id is not None:
        cutoff = now - timedelta(minutes=settings.scan_dedup_window_minutes)
        if VerifyRepository.has_recent_counted_scan(
            db, device_id_hash=device_hash, unit_id=unit_id, cutoff=cutoff
        ):
            return False, ExclusionReason.DUPLICATE_WINDOW, device_hash, ip_pfx_hash
    return True, None, device_hash, ip_pfx_hash


def record_beacon_scan(
    db: Session,
    *,
    settings: Settings,
    cache: CacheBackend,
    request: Request,
    nonce: str,
    raw_device_cookie: str | None,
) -> None:
    """Ingest visibility-gated beacon nonce, recompute live result & persist scan_events (§10.3)."""
    enforce_verify_origin(request, settings)
    verified_nonce = verify_scan_nonce(settings, nonce)

    row = (
        VerifyRepository.get_unit_details_by_token_hash(db, token_hash=verified_nonce.subject)
        if verified_nonce.subject != "INVALID"
        else None
    )
    outcome = evaluate_unit_outcome(db, row=row)

    client_ip = extract_client_ip(request)
    single_ip_hash = _hash_single_ip(settings, client_ip)
    beacon_count, _ = cache.incr_with_ttl(f"verify:beacon_ip:{single_ip_hash}", ttl_seconds=60)
    over_limit = beacon_count > settings.verify_inapp_ip_per_min

    now = datetime.now(UTC)
    counted, exclusion_reason, device_hash, ip_pfx_hash = _classify_scan(
        db,
        settings=settings,
        request=request,
        unit_id=outcome.unit_id,
        raw_device_cookie=raw_device_cookie,
        over_rate_limit=over_limit,
        now=now,
    )
    geo = lookup_coarse_region(db, settings=settings, client_ip=client_ip)

    event = ScanEvent(
        id=uuid.uuid4(),
        qr_unit_id=outcome.unit_id,
        company_id=outcome.company_id,
        source=ScanSource.WEB_BEACON,
        scan_nonce=nonce.strip(),
        counted=counted,
        exclusion_reason=exclusion_reason,
        result_shown=verified_nonce.result_shown,
        scan_result=outcome.scan_result,
        device_id_hash=device_hash,
        ip_prefix_hash=ip_pfx_hash,
        location_source=geo.location_source,
        region_code=geo.region_code,
        region_lat=geo.region_lat,
        region_long=geo.region_long,
        created_at=now,
    )
    inserted = VerifyRepository.insert_scan_event_atomic(db, event=event)
    if not inserted:
        db.rollback()
        replay_count, _ = cache.incr_with_ttl(
            f"verify:beacon_replay:{single_ip_hash}", ttl_seconds=60
        )
        if replay_count > BEACON_REPLAY_ALARM_PER_MIN:
            VERIFY_BEACON_REPLAY_ALARM_TOTAL.inc()
        return

    if event.counted and outcome.unit_id is not None:
        evaluate_fraud_rules_for_unit(
            db,
            settings=settings,
            unit_id=outcome.unit_id,
            trigger_event=event,
            now=now,
        )
    db.commit()


def verify_in_app(
    db: Session,
    *,
    settings: Settings,
    cache: CacheBackend,
    request: Request,
    qr_code: str,
    raw_device_cookie: str | None,
) -> PublicVerifyResponse:
    """Verify QR code for Customer PWA in-app scanner and log `IN_APP` scan_event (§10.4)."""
    enforce_verify_origin(request, settings)

    client_ip = extract_client_ip(request)
    single_ip_hash = _hash_single_ip(settings, client_ip)
    inapp_count, _ = cache.incr_with_ttl(f"verify:inapp_ip:{single_ip_hash}", ttl_seconds=60)
    over_limit = inapp_count > settings.verify_inapp_ip_per_min

    _, verified_qr = _resolve_public_qr_input(settings, qr_code)
    if verified_qr is None and parse_and_verify_package_qr_code(settings, qr_code) is not None:
        return PublicVerifyResponse(
            scan_result=ScanResult.INVALID,
            tone="warn",
            message=(
                "🟡 PACKAGING QR. This is a supply-chain packaging QR for authorized partners, "
                "not an individual consumer unit."
            ),
            label=None,
            expired=False,
            expires_on=None,
            product=None,
            batch=None,
        )
    row = (
        VerifyRepository.get_unit_details_by_token_hash(
            db,
            key_version=verified_qr.key_version,
            token_hash=verified_qr.token_hash,
        )
        if verified_qr is not None
        else None
    )
    outcome = evaluate_unit_outcome(db, row=row)
    if outcome.scan_result == ScanResult.INVALID:
        _record_invalid_attempt_metric(settings, cache, single_ip_hash=single_ip_hash)

    now = datetime.now(UTC)
    counted, exclusion_reason, device_hash, ip_pfx_hash = _classify_scan(
        db,
        settings=settings,
        request=request,
        unit_id=outcome.unit_id,
        raw_device_cookie=raw_device_cookie,
        over_rate_limit=over_limit,
        now=now,
    )
    geo = lookup_coarse_region(db, settings=settings, client_ip=client_ip)

    event = ScanEvent(
        id=uuid.uuid4(),
        qr_unit_id=outcome.unit_id,
        company_id=outcome.company_id,
        source=ScanSource.IN_APP,
        scan_nonce=None,
        counted=counted,
        exclusion_reason=exclusion_reason,
        result_shown=outcome.scan_result,
        scan_result=outcome.scan_result,
        device_id_hash=device_hash,
        ip_prefix_hash=ip_pfx_hash,
        location_source=geo.location_source,
        region_code=geo.region_code,
        region_lat=geo.region_lat,
        region_long=geo.region_long,
        created_at=now,
    )
    inserted = VerifyRepository.insert_scan_event_atomic(db, event=event)
    if inserted and event.counted and outcome.unit_id is not None:
        evaluate_fraud_rules_for_unit(
            db,
            settings=settings,
            unit_id=outcome.unit_id,
            trigger_event=event,
            now=now,
        )
    db.commit()

    return PublicVerifyResponse(
        scan_result=outcome.scan_result,
        message=outcome.message,
        label=outcome.label,
        expired=outcome.expired,
        expires_on=outcome.expires_on,
        product=outcome.product,
        batch=outcome.batch,
    )


def request_fraud_report_otp(
    db: Session,
    *,
    settings: Settings,
    cache: CacheBackend,
    sms_provider: SMSProvider,
    request: Request,
    raw_phone: str,
) -> OtpDispatchResult:
    """Enforce Verify Origin + rate caps and dispatch 6-digit `FRAUD_REPORT` OTP (§10.5)."""
    enforce_verify_origin(request, settings)
    res = issue_otp_challenge(
        db,
        settings=settings,
        cache=cache,
        sms_provider=sms_provider,
        raw_phone=raw_phone,
        purpose=OtpPurpose.FRAUD_REPORT,
        client_ip=extract_client_ip(request),
        send_sms=True,
    )
    db.commit()
    return res


def submit_fraud_report(
    db: Session,
    *,
    settings: Settings,
    request: Request,
    otp_request_id: uuid.UUID,
    otp: str,
    qr_code: str | None,
    description: str,
) -> FraudReportCreatedResponse:
    """Verify OTP and submit fraud report with same-payload idempotency & no 404 (§10.6)."""
    enforce_verify_origin(request, settings)

    clean_desc = description.strip()
    if not clean_desc:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Description is required.",
            errors=[{"field": "description", "message": "Must not be blank."}],
        )

    clean_qr = qr_code.strip() if qr_code else None
    if clean_qr == "":
        clean_qr = None

    canonical_req = json.dumps(
        {
            "otp_request_id": str(otp_request_id),
            "otp": otp.strip(),
            "qr_code": clean_qr or "",
            "description": clean_desc,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    payload_fp = hmac_sha256_hex(settings, "report_fingerprint", canonical_req)

    challenge = VerifyRepository.lock_fraud_otp_challenge(db, challenge_id=otp_request_id)
    if challenge is None:
        raise AppError("OTP_INVALID")

    if challenge.consumed_at is not None:
        if (
            challenge.consumed_payload_hash is not None
            and constant_time_equals(challenge.consumed_payload_hash, payload_fp)
            and challenge.consumed_report_id is not None
        ):
            existing = VerifyRepository.get_fraud_report_by_id(
                db, report_id=challenge.consumed_report_id
            )
            if existing is not None:
                return FraudReportCreatedResponse(id=existing.id, status=existing.status)
        raise AppError("OTP_ALREADY_USED")

    now = datetime.now(UTC)
    if challenge.expires_at <= now:
        raise AppError("OTP_EXPIRED")
    if challenge.attempts >= OTP_MAX_ATTEMPTS:
        raise AppError("OTP_ATTEMPTS_EXCEEDED")

    expected_hash = _hash_otp_code(settings, phone_hash=challenge.phone_hash, code=otp.strip())
    if not constant_time_equals(challenge.code_hash, expected_hash):
        challenge.attempts += 1
        db.commit()
        if challenge.attempts >= OTP_MAX_ATTEMPTS:
            raise AppError("OTP_ATTEMPTS_EXCEEDED")
        raise AppError("OTP_INVALID")

    recent_reports = VerifyRepository.count_daily_reports_by_phone(
        db,
        phone_hash=challenge.phone_hash,
        since=now - timedelta(days=1),
    )
    if recent_reports >= REPORT_DAILY_PHONE_LIMIT:
        raise AppError("REPORT_LIMIT_REACHED")

    resolved_unit_id: uuid.UUID | None = None
    reported_code_hash: str | None = None
    if clean_qr is not None:
        normalized_str, verified_qr = _resolve_public_qr_input(settings, clean_qr)
        row = (
            VerifyRepository.get_unit_details_by_token_hash(
                db,
                key_version=verified_qr.key_version,
                token_hash=verified_qr.token_hash,
            )
            if verified_qr is not None
            else None
        )
        if row is not None:
            resolved_unit_id = row[0].id
        else:
            compact_or_raw = extract_qr_compact_payload(clean_qr) or normalized_str or clean_qr
            reported_code_hash = hmac_sha256_hex(settings, "unresolved_code", compact_or_raw)

    report = FraudReport(
        id=uuid.uuid4(),
        qr_unit_id=resolved_unit_id,
        reported_code_hash=reported_code_hash,
        reporter_phone_hash=challenge.phone_hash,
        description=clean_desc,
        status=ReportStatus.OPEN,
        created_at=now,
        updated_at=now,
    )
    VerifyRepository.insert_fraud_report(db, report=report)

    challenge.consumed_at = now
    challenge.consumed_report_id = report.id
    challenge.consumed_payload_hash = payload_fp
    db.commit()

    return FraudReportCreatedResponse(id=report.id, status=report.status)
