"""Canonical payload hashing and replay evaluation for idempotent payment mutations."""

import hashlib
import json
from typing import Any

from stayeasy.core.exceptions import IdempotencyConflictError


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
