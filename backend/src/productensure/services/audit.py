"""Immutable append-only audit log writer."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from productensure.models.audit import AuditLog
from productensure.models.enums import ActorType


def record_audit_log(
    db: Session,
    *,
    actor_user_id: uuid.UUID | None,
    actor_type: ActorType,
    company_id: uuid.UUID | None,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID | None = None,
    previous_value: dict[str, Any] | list[Any] | None = None,
    new_value: dict[str, Any] | list[Any] | None = None,
    reason: str | None = None,
) -> AuditLog:
    """Append an immutable entry to `audit_logs`."""
    entry = AuditLog(
        id=uuid.uuid4(),
        actor_user_id=actor_user_id,
        actor_type=actor_type,
        company_id=company_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        previous_value=previous_value,
        new_value=new_value,
        reason=reason,
        created_at=datetime.now(UTC),
    )
    db.add(entry)
    db.flush()
    return entry
