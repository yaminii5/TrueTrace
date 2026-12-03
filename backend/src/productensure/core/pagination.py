"""Signed filter-bound keyset cursor pagination helpers (api-spec §0.7)."""

import base64
import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass
from datetime import datetime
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
