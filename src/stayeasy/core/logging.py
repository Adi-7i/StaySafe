"""Structured logging, correlation ID propagation, and sensitive-data redaction."""

import json
import logging
import re
import sys
from collections.abc import Iterable
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

correlation_id_var: ContextVar[str | None] = ContextVar("correlation_id", default=None)

REDACTED = "[REDACTED]"

_STANDARD_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)

_SENSITIVE_KEY_FRAGMENTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "database_url",
    "dsn",
    "id_reference",
    "document_number",
    "card_number",
    "cvv",
)

# Inline secret patterns redacted inside log message strings and extra string fields.
_INLINE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"(postgres(?:ql)?(?:\+[a-z0-9_]+)?://)([^\s'\"/]+)", re.IGNORECASE),
        r"\1[REDACTED]",
    ),
    (re.compile(r"(Bearer\s+)[^\s,;\"']+", re.IGNORECASE), r"\1[REDACTED]"),
    (
        re.compile(
            r"((?:password|passwd|secret|token|api_key)\s*[=:]\s*)([^\s,;\"']+)",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
)

_registered_secrets: set[str] = set()


def register_sensitive_values(values: Iterable[str | None]) -> None:
    """Register literal secret strings (e.g., DB URL) for proactive log redaction."""
    for val in values:
        if val and len(val.strip()) >= 6:
            _registered_secrets.add(val.strip())


def clear_sensitive_values() -> None:
    """Clear registered literal secrets (primarily for test isolation)."""
    _registered_secrets.clear()


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(fragment in lowered for fragment in _SENSITIVE_KEY_FRAGMENTS)


def redact_text(value: str) -> str:
    """Redact known URL/token/password patterns and registered literal secrets."""
    redacted = value
    for secret in _registered_secrets:
        if secret in redacted:
            redacted = redacted.replace(secret, REDACTED)
    for pattern, replacement in _INLINE_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def redact_value(value: Any) -> Any:
    """Recursively redact sensitive keys and string patterns inside log extras."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            str_key = str(key)
            if _is_sensitive_key(str_key):
                result[str_key] = REDACTED
            else:
                result[str_key] = redact_value(item)
        return result
    if isinstance(value, list | tuple | set | frozenset):
        return [redact_value(item) for item in value]
    return value


class CorrelationIdFilter(logging.Filter):
    """Attach the active request correlation ID to every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.correlation_id = correlation_id_var.get() or "-"
        return True


class JsonLogFormatter(logging.Formatter):
    """Machine-readable JSON formatter with built-in sensitive-data redaction."""

    def format(self, record: logging.LogRecord) -> str:
        raw_message = record.getMessage()
        event_name = getattr(record, "event", raw_message)
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": redact_text(str(event_name)),
            "message": redact_text(raw_message),
            "correlation_id": getattr(record, "correlation_id", "-"),
        }
        for key, value in record.__dict__.items():
            if key not in _STANDARD_ATTRS and key not in ("correlation_id", "event"):
                payload[key] = REDACTED if _is_sensitive_key(key) else redact_value(value)
        if record.exc_info:
            payload["exception"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


class RedactingTextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact_text(super().format(record))


def configure_logging(level: str = "INFO", use_json: bool = True) -> None:
    """Configure root logging cleanly without duplicating handlers."""
    root = logging.getLogger()
    root.setLevel(level.upper())

    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(CorrelationIdFilter())
    if use_json:
        handler.setFormatter(JsonLogFormatter())
    else:
        handler.setFormatter(
            RedactingTextFormatter(
                "%(asctime)s | %(levelname)s | %(name)s | cid=%(correlation_id)s | %(message)s"
            )
        )

    root.handlers.clear()
    root.addHandler(handler)
