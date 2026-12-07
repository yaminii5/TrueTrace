"""Atomic RFC 8785 idempotency service matching PRD §8 and api-spec §0.5."""

import hashlib
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import rfc8785
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import CursorResult, delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from productensure.core.errors import AppError
from productensure.models.auth import IdempotencyRecord
from productensure.models.enums import IdempotencyStatus

IDEMPOTENCY_TTL_HOURS = 24
STALE_PROCESSING_SECONDS = 60


@dataclass(frozen=True, slots=True)
class IdempotencyReplay:
    """Stored completed response ready to replay safely."""

    status_code: int
    body: dict[str, Any] | list[Any] | None


@dataclass(frozen=True, slots=True)
class ClaimResult:
    """Outcome of claiming an idempotency key for the active scope."""

    record_id: uuid.UUID | None
    replay: IdempotencyReplay | None


def parse_idempotency_key(raw_header: str | None) -> uuid.UUID:
    """Validate required UUID v4 Idempotency-Key header."""
    if raw_header is None or not raw_header.strip():
        raise AppError("IDEMPOTENCY_KEY_MISSING")
    try:
        parsed = uuid.UUID(raw_header.strip())
    except ValueError as exc:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Idempotency-Key must be a valid UUID v4.",
            errors=[{"field": "Idempotency-Key", "message": "Must be a valid UUID v4."}],
        ) from exc
    if parsed.version != 4:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Idempotency-Key must be a UUID v4.",
            errors=[{"field": "Idempotency-Key", "message": "Must be UUID version 4."}],
        )
    return parsed


def compute_request_hash(
    *,
    method: str,
    route_template: str,
    path_params: dict[str, Any],
    query_items: list[tuple[str, str]],
    body_bytes: bytes,
) -> str:
    """Compute SHA-256 fingerprint using RFC 8785 JCS body canonicalization."""
    norm_path = {k: str(v) for k, v in sorted(path_params.items())}

    grouped_query: dict[str, list[str]] = {}
    for key, val in query_items:
        grouped_query.setdefault(key, []).append(val)
    sorted_query = [[key, grouped_query[key]] for key in sorted(grouped_query)]

    canonical_body: bytes
    if not body_bytes.strip():
        canonical_body = b""
    else:
        try:
            parsed_json = json.loads(body_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AppError(
                "VALIDATION_FAILED",
                detail="Request body must be valid UTF-8 JSON.",
                errors=[{"field": "body", "message": "Malformed JSON payload."}],
            ) from exc
        canonical_body = rfc8785.dumps(parsed_json)

    envelope = rfc8785.dumps(
        {
            "method": method.upper(),
            "route_template": route_template,
            "path_params": norm_path,
            "query": sorted_query,
        }
    )
    hasher = hashlib.sha256()
    hasher.update(envelope)
    hasher.update(b"\n")
    hasher.update(canonical_body)
    return hasher.hexdigest()


async def build_request_fingerprint(request: Request) -> str:
    """Extract canonical components from a FastAPI Request and hash them."""
    route = request.scope.get("route")
    route_template = getattr(route, "path", request.url.path)
    body_bytes = await request.body()
    return compute_request_hash(
        method=request.method,
        route_template=route_template,
        path_params=dict(request.path_params),
        query_items=list(request.query_params.multi_items()),
        body_bytes=body_bytes,
    )


def claim_idempotency_key(
    db: Session,
    *,
    user_id: uuid.UUID,
    company_id: uuid.UUID | None,
    endpoint: str,
    idempotency_key: uuid.UUID,
    request_hash: str,
) -> ClaimResult:
    """Atomically claim or resolve an existing idempotency record.

    Must only be invoked AFTER authentication, membership, and authorization checks.
    """
    now = datetime.now(UTC)
    new_id = uuid.uuid4()
    expires_at = now + timedelta(hours=IDEMPOTENCY_TTL_HOURS)

    savepoint = db.begin_nested()
    try:
        rec = IdempotencyRecord(
            id=new_id,
            user_id=user_id,
            company_id=company_id,
            endpoint=endpoint,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            status=IdempotencyStatus.PROCESSING,
            created_at=now,
            expires_at=expires_at,
        )
        db.add(rec)
        db.flush()
        savepoint.commit()
        return ClaimResult(record_id=rec.id, replay=None)
    except IntegrityError:
        savepoint.rollback()

    stmt = (
        select(IdempotencyRecord)
        .where(
            IdempotencyRecord.user_id == user_id,
            IdempotencyRecord.company_id.is_not_distinct_from(company_id),
            IdempotencyRecord.endpoint == endpoint,
            IdempotencyRecord.idempotency_key == idempotency_key,
        )
        .with_for_update()
    )
    existing = db.execute(stmt).scalar_one_or_none()
    if existing is None:
        # Rare race where another transaction deleted its 5xx row between INSERT and SELECT.
        return claim_idempotency_key(
            db,
            user_id=user_id,
            company_id=company_id,
            endpoint=endpoint,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
        )

    if existing.request_hash != request_hash:
        raise AppError("IDEMPOTENCY_KEY_REUSED")

    if existing.status == IdempotencyStatus.COMPLETED:
        assert existing.response_status is not None
        return ClaimResult(
            record_id=None,
            replay=IdempotencyReplay(
                status_code=existing.response_status,
                body=existing.response_body,
            ),
        )

    # Reclaim PROCESSING rows stuck longer than 60 seconds (PRD §8)
    if (now - existing.created_at) > timedelta(seconds=STALE_PROCESSING_SECONDS):
        existing.created_at = now
        existing.expires_at = expires_at
        db.flush()
        return ClaimResult(record_id=existing.id, replay=None)

    raise AppError("REQUEST_IN_PROGRESS")


def complete_idempotency_key(
    db: Session,
    *,
    record_id: uuid.UUID,
    status_code: int,
    response_body: dict[str, Any] | list[Any] | None,
) -> None:
    """Persist final 2xx/4xx response so future identical retries replay cleanly."""
    rec = db.get(IdempotencyRecord, record_id)
    if rec is None:
        return
    rec.status = IdempotencyStatus.COMPLETED
    rec.response_status = status_code
    rec.response_body = response_body
    db.flush()


def abandon_idempotency_key(db: Session, *, record_id: uuid.UUID) -> None:
    """Delete PROCESSING record after a 5xx failure so the client may safely retry."""
    db.execute(delete(IdempotencyRecord).where(IdempotencyRecord.id == record_id))
    db.flush()


def purge_expired_idempotency_records(db: Session) -> int:
    """Delete idempotency records older than their 24h expiry."""
    result = cast(
        CursorResult[Any],
        db.execute(
            delete(IdempotencyRecord).where(
                IdempotencyRecord.expires_at <= text("now()")
            )
        ),
    )
    return int(result.rowcount or 0)


def build_replay_response(
    replay: IdempotencyReplay,
    *,
    location_builder: Callable[[dict[str, Any]], str] | None = None,
) -> Response:
    """Reconstruct Response / JSONResponse + deterministic Location header for replayed 2xx/4xx."""
    headers: dict[str, str] = {}
    if (
        location_builder is not None
        and replay.status_code in (201, 202)
        and isinstance(replay.body, dict)
    ):
        headers["Location"] = location_builder(replay.body)
    if replay.status_code == 204:
        return Response(status_code=204, headers=headers)
    media_type = "application/problem+json" if replay.status_code >= 400 else "application/json"
    return JSONResponse(
        status_code=replay.status_code,
        content=replay.body,
        headers=headers,
        media_type=media_type,
    )


async def execute_idempotent(
    request: Request,
    db: Session,
    *,
    user_id: uuid.UUID,
    company_id: uuid.UUID | None,
    idempotency_key_header: str | None,
    action: Callable[[], tuple[int, dict[str, Any] | list[Any] | None]],
    location_builder: Callable[[dict[str, Any]], str] | None = None,
) -> Response:
    """Execute an [I] POST handler atomically inside one idempotency transaction.

    Must only be invoked AFTER authentication, active-company membership, and
    authorization checks have passed (api-spec §0.5).
    """
    idem_key = parse_idempotency_key(idempotency_key_header)
    route = request.scope.get("route")
    route_template = getattr(route, "path", request.url.path)
    endpoint = f"{request.method.upper()} {route_template}"
    req_hash = await build_request_fingerprint(request)

    claim = claim_idempotency_key(
        db,
        user_id=user_id,
        company_id=company_id,
        endpoint=endpoint,
        idempotency_key=idem_key,
        request_hash=req_hash,
    )
    if claim.replay is not None:
        db.rollback()
        return build_replay_response(claim.replay, location_builder=location_builder)

    assert claim.record_id is not None
    record_id = claim.record_id

    savepoint = db.begin_nested()
    try:
        status_code, body = action()
        if savepoint.is_active:
            savepoint.commit()
    except AppError as exc:
        if savepoint.is_active:
            savepoint.rollback()
        problem_body = exc.to_problem_dict(request.url.path)
        complete_idempotency_key(
            db,
            record_id=record_id,
            status_code=exc.spec.http_status,
            response_body=problem_body,
        )
        db.commit()
        return JSONResponse(
            status_code=exc.spec.http_status,
            content=problem_body,
            headers=exc.headers,
            media_type="application/problem+json",
        )
    except Exception:
        if savepoint.is_active:
            savepoint.rollback()
        db.rollback()
        abandon_idempotency_key(db, record_id=record_id)
        db.commit()
        raise

    complete_idempotency_key(
        db,
        record_id=record_id,
        status_code=status_code,
        response_body=body,
    )
    db.commit()

    headers: dict[str, str] = {}
    if location_builder is not None and status_code in (201, 202) and isinstance(body, dict):
        headers["Location"] = location_builder(body)
    if status_code == 204:
        return Response(status_code=204, headers=headers)
    return JSONResponse(status_code=status_code, content=body, headers=headers)
