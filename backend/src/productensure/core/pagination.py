"""Signed filter-bound keyset cursor pagination helpers (api-spec §0.7)."""

import base64
import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from typing import Any

from productensure.core.config import Settings
from productensure.core.errors import AppError

DEFAULT_PAGE_LIMIT = 20
MAX_PAGE_LIMIT = 100


@dataclass(frozen=True, slots=True)
class DecodedCursor:
    """Validated keyset cursor tuple `(primary_sort_value, id)`."""

    sort_value: datetime
    row_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class DecodedStringCursor:
    """Validated keyset cursor tuple `(primary_sort_value, key_str)` for text-PK tables."""

    sort_value: datetime
    key_str: str


def _filter_digest(filters: dict[str, Any]) -> str:
    canonical = json.dumps(filters, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def encode_cursor(
    settings: Settings,
    *,
    sort_value: datetime,
    row_id: uuid.UUID,
    filters: dict[str, Any] | None = None,
) -> str:
    """Encode an opaque HMAC-protected cursor bound to current query filters."""
    payload = {
        "ts": sort_value.isoformat(),
        "id": str(row_id),
        "f": _filter_digest(filters or {}),
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    sig = hmac.new(settings.jwt_secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()[:16]
    envelope = json.dumps({"p": base64.urlsafe_b64encode(raw).decode("ascii"), "s": sig})
    return base64.urlsafe_b64encode(envelope.encode("utf-8")).decode("ascii")


def decode_cursor(
    settings: Settings,
    *,
    cursor: str,
    filters: dict[str, Any] | None = None,
) -> DecodedCursor:
    """Validate signature & filter binding of opaque pagination cursor."""
    try:
        envelope = json.loads(base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8"))
        raw = base64.urlsafe_b64decode(str(envelope["p"]).encode("ascii"))
        expected_sig = hmac.new(
            settings.jwt_secret.encode("utf-8"), raw, hashlib.sha256
        ).hexdigest()[:16]
        if not hmac.compare_digest(str(envelope["s"]), expected_sig):
            raise ValueError("signature mismatch")
        payload = json.loads(raw.decode("utf-8"))
        if payload.get("f") != _filter_digest(filters or {}):
            raise ValueError("filter mismatch")
        return DecodedCursor(
            sort_value=datetime.fromisoformat(str(payload["ts"])),
            row_id=uuid.UUID(str(payload["id"])),
        )
    except Exception as exc:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Invalid or filter-mismatched pagination cursor.",
            errors=[{"field": "cursor", "message": "Invalid cursor."}],
        ) from exc


def parse_date_bound(
    raw: str | datetime | date | None,
    *,
    field: str,
    end_of_day: bool,
) -> datetime | None:
    """Normalize a YYYY-MM-DD date or ISO-8601 timestamp bound into UTC `datetime`."""
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=UTC) if raw.tzinfo is None else raw
    if isinstance(raw, date):
        return datetime.combine(raw, time.max if end_of_day else time.min, tzinfo=UTC)
    cleaned = raw.strip()
    if not cleaned:
        return None
    try:
        parsed_date = date.fromisoformat(cleaned)
        return datetime.combine(parsed_date, time.max if end_of_day else time.min, tzinfo=UTC)
    except ValueError:
        pass
    try:
        parsed_dt = datetime.fromisoformat(cleaned)
        return parsed_dt.replace(tzinfo=UTC) if parsed_dt.tzinfo is None else parsed_dt
    except ValueError as exc:
        raise AppError(
            "VALIDATION_FAILED",
            detail=f"Invalid date or timestamp for `{field}`.",
            errors=[{"field": field, "message": "Use YYYY-MM-DD or ISO-8601 timestamp."}],
        ) from exc


def encode_string_cursor(
    settings: Settings,
    *,
    sort_value: datetime,
    key_str: str,
    filters: dict[str, Any] | None = None,
) -> str:
    """Encode an opaque HMAC-protected cursor for `(datetime, str)` keyset ordering."""
    payload = {
        "ts": sort_value.isoformat(),
        "k": key_str,
        "f": _filter_digest(filters or {}),
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    sig = hmac.new(settings.jwt_secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()[:16]
    envelope = json.dumps({"p": base64.urlsafe_b64encode(raw).decode("ascii"), "s": sig})
    return base64.urlsafe_b64encode(envelope.encode("utf-8")).decode("ascii")


def decode_string_cursor(
    settings: Settings,
    *,
    cursor: str,
    filters: dict[str, Any] | None = None,
) -> DecodedStringCursor:
    """Validate signature & filter binding of opaque `(datetime, str)` cursor."""
    try:
        envelope = json.loads(base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8"))
        raw = base64.urlsafe_b64decode(str(envelope["p"]).encode("ascii"))
        expected_sig = hmac.new(
            settings.jwt_secret.encode("utf-8"), raw, hashlib.sha256
        ).hexdigest()[:16]
        if not hmac.compare_digest(str(envelope["s"]), expected_sig):
            raise ValueError("signature mismatch")
        payload = json.loads(raw.decode("utf-8"))
        if payload.get("f") != _filter_digest(filters or {}):
            raise ValueError("filter mismatch")
        key_val = str(payload["k"])
        if not key_val:
            raise ValueError("empty key")
        return DecodedStringCursor(
            sort_value=datetime.fromisoformat(str(payload["ts"])),
            key_str=key_val,
        )
    except Exception as exc:
        raise AppError(
            "VALIDATION_FAILED",
            detail="Invalid or filter-mismatched pagination cursor.",
            errors=[{"field": "cursor", "message": "Invalid cursor."}],
        ) from exc
