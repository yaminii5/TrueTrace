"""Shared Pydantic v2 schemas matching api-spec.md §0.10."""

import uuid
from datetime import datetime
from typing import Annotated

from email_validator import EmailNotValidError, validate_email
from pydantic import AfterValidator, BaseModel, ConfigDict

from productensure.core.config import get_settings


def validate_email_address(value: str) -> str:
    """Validate and normalize emails, permitting `.local` demo domains in dev/test."""
    raw = value.strip()
    allow_local = get_settings().environment in ("dev", "test") and raw.lower().endswith(".local")
    candidate = f"{raw[:-6]}.example" if allow_local else raw
    try:
        info = validate_email(candidate, check_deliverability=False)
    except EmailNotValidError as exc:
        raise ValueError(str(exc)) from exc
    normalized = info.normalized.lower()
    if allow_local:
        normalized = f"{normalized[:-8]}.local"
    return normalized


NormalizedEmail = Annotated[str, AfterValidator(validate_email_address)]


class PageResponse[T](BaseModel):
    """Cursor-paginated list envelope (`Page<T>`)."""

    items: list[T]
    next_cursor: str | None


class CategoryResponse(BaseModel):
    """Shared industry category schema (`Category`)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    description: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime
