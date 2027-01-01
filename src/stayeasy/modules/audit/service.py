"""Transactional audit recording with automatic secret & PII redaction."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from stayeasy.core.logging import correlation_id_var
from stayeasy.core.time import utc_now
from stayeasy.modules.audit.models import AuditLog

_SENSITIVE_KEY_FRAGMENTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "cookie",
    "credential",
    "database_url",
    "dsn",
    "api_key",
    "apikey",
    "id_reference",
    "document_number",
    "card_number",
    "cvv",
)


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(fragment in lowered for fragment in _SENSITIVE_KEY_FRAGMENTS)


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, Decimal | uuid.UUID):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return sanitize_audit_payload(value)
    if isinstance(value, list | tuple | set | frozenset):
        return [_json_safe(item) for item in value]
    return str(value)


def sanitize_audit_payload(payload: dict[str, Any] | None) -> dict[str, Any] | None:
    """Recursively redact secrets and unnecessary sensitive guest fields."""
    if payload is None:
        return None
    sanitized: dict[str, Any] = {}
    for key, value in payload.items():
        if _is_sensitive_key(key):
            sanitized[key] = "[REDACTED]"
        else:
            sanitized[key] = _json_safe(value)
    return sanitized


def record_audit(
    db: Session,
    *,
    actor_id: uuid.UUID | None,
    action: str,
    target_type: str,
    target_id: str | uuid.UUID,
    old_values: dict[str, Any] | None = None,
    new_values: dict[str, Any] | None = None,
) -> AuditLog:
    """Add an audit record to the current SQLAlchemy transaction.

    Intentionally does NOT call ``db.commit()`` so audit rows commit or roll
    back atomically alongside the business mutation.
    """
    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        old_values=sanitize_audit_payload(old_values),
        new_values=sanitize_audit_payload(new_values),
        correlation_id=correlation_id_var.get(),
        occurred_at=utc_now(),
    )
    db.add(entry)
    db.flush()
    return entry


def list_audit_logs(
    db: Session,
    *,
    target_type: str | None = None,
    target_id: str | None = None,
    target_types: tuple[str, ...] = (),
    excluded_target_types: tuple[str, ...] = (),
    action: str | None = None,
    actor_id: uuid.UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[AuditLog], int]:
    """Query audit records with optional filters."""
    stmt = select(AuditLog)
    count_stmt = select(func.count(AuditLog.id))
    if target_type is not None:
        stmt = stmt.where(AuditLog.target_type == target_type)
        count_stmt = count_stmt.where(AuditLog.target_type == target_type)
    if target_types:
        stmt = stmt.where(AuditLog.target_type.in_(target_types))
        count_stmt = count_stmt.where(AuditLog.target_type.in_(target_types))
    if excluded_target_types:
        stmt = stmt.where(AuditLog.target_type.not_in(excluded_target_types))
        count_stmt = count_stmt.where(AuditLog.target_type.not_in(excluded_target_types))
    if target_id is not None:
        stmt = stmt.where(AuditLog.target_id == target_id)
        count_stmt = count_stmt.where(AuditLog.target_id == target_id)
    if action is not None:
        stmt = stmt.where(AuditLog.action == action)
        count_stmt = count_stmt.where(AuditLog.action == action)
    if actor_id is not None:
        stmt = stmt.where(AuditLog.actor_id == actor_id)
        count_stmt = count_stmt.where(AuditLog.actor_id == actor_id)

    total = db.scalar(count_stmt) or 0
    items = list(
        db.scalars(
            stmt.order_by(AuditLog.occurred_at.desc(), AuditLog.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return items, total
