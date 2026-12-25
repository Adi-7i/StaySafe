"""PostgreSQL-backed bounded login throttling (no Redis or permanent lockouts)."""

import math
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from stayeasy.core.config import Settings
from stayeasy.core.exceptions import TooManyRequestsError
from stayeasy.core.security import hash_identifier
from stayeasy.core.time import utc_now
from stayeasy.modules.accounts.models import LoginAttempt


def _normalize_ip_key(client_ip: str | None) -> str:
    if not client_ip or not client_ip.strip():
        return "unknown"
    return client_ip.strip()[:64]


def compute_retry_after_seconds(*, now: datetime, throttled_until: datetime) -> int:
    """Return remaining throttle cooldown rounded up to whole seconds."""
    remaining = (throttled_until - now).total_seconds()
    return max(1, math.ceil(remaining))


def check_login_not_throttled(
    db: Session,
    *,
    email: str,
    client_ip: str | None,
) -> int | None:
    """Raise TooManyRequestsError if active cooldown exists; else return None."""
    id_hash = hash_identifier(email)
    ip_key = _normalize_ip_key(client_ip)
    now = utc_now()
    attempt = db.scalar(
        select(LoginAttempt).where(
            LoginAttempt.identifier_hash == id_hash,
            LoginAttempt.source_ip_key == ip_key,
        )
    )
    if (
        attempt is not None
        and attempt.throttled_until is not None
        and attempt.throttled_until > now
    ):
        retry_after = compute_retry_after_seconds(now=now, throttled_until=attempt.throttled_until)
        raise TooManyRequestsError(
            "Too many failed login attempts. Please wait before trying again.",
            retry_after_seconds=retry_after,
            code="login_throttled",
            details={"retry_after_seconds": retry_after},
        )
    return None


def record_failed_login_attempt(
    db: Session,
    *,
    email: str,
    client_ip: str | None,
    settings: Settings,
) -> tuple[int, datetime | None]:
    """Increment failed login counter inside sliding window; set bounded cooldown."""
    id_hash = hash_identifier(email)
    ip_key = _normalize_ip_key(client_ip)
    now = utc_now()
    window_cutoff = now - timedelta(minutes=settings.login_window_minutes)

    attempt = db.scalar(
        select(LoginAttempt)
        .where(
            LoginAttempt.identifier_hash == id_hash,
            LoginAttempt.source_ip_key == ip_key,
        )
        .with_for_update()
    )
    if attempt is None:
        attempt = LoginAttempt(
            identifier_hash=id_hash,
            source_ip_key=ip_key,
            failed_count=1,
            window_started_at=now,
            last_failed_at=now,
            throttled_until=None,
            updated_at=now,
        )
        db.add(attempt)
    else:
        if attempt.window_started_at < window_cutoff or (
            attempt.throttled_until is not None and attempt.throttled_until <= now
        ):
            attempt.failed_count = 1
            attempt.window_started_at = now
            attempt.throttled_until = None
        else:
            attempt.failed_count += 1
        attempt.last_failed_at = now
        attempt.updated_at = now

    if attempt.failed_count >= settings.login_max_attempts:
        attempt.throttled_until = now + timedelta(minutes=settings.login_throttle_minutes)

    db.flush()
    return attempt.failed_count, attempt.throttled_until


def clear_login_attempts(
    db: Session,
    *,
    email: str,
    client_ip: str | None,
) -> None:
    """Clear throttling state after a successful login."""
    id_hash = hash_identifier(email)
    ip_key = _normalize_ip_key(client_ip)
    attempt = db.scalar(
        select(LoginAttempt).where(
            LoginAttempt.identifier_hash == id_hash,
            LoginAttempt.source_ip_key == ip_key,
        )
    )
    if attempt is not None:
        db.delete(attempt)
        db.flush()
