"""Canonical payload hashing and replay evaluation for idempotent payment mutations."""

import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from stayeasy.core.exceptions import IdempotencyConflictError
from stayeasy.modules.payments.models import IdempotencyRecord


def compute_request_hash(payload: dict[str, Any]) -> str:
    """Return deterministic SHA-256 hash of a normalized JSON payload."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def verify_idempotency_match(*, stored_hash: str, incoming_hash: str, key: str) -> None:
    """Raise IdempotencyConflictError if a key is reused with a different payload."""
    if stored_hash != incoming_hash:
        raise IdempotencyConflictError(
            "Idempotency-Key was already used with a different request payload.",
            details={"idempotency_key": key},
        )


def find_operation_replay(
    db: Session, *, scope: str, key: str, request_hash: str
) -> IdempotencyRecord | None:
    record = db.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.scope == scope,
            IdempotencyRecord.key == key,
        )
    )
    if record is not None:
        verify_idempotency_match(
            stored_hash=record.request_hash, incoming_hash=request_hash, key=key
        )
    return record
