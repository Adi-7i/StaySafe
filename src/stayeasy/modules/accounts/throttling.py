"""PostgreSQL-backed bounded login throttling (no Redis or permanent lockouts)."""

import math
from datetime import datetime, timedelta

from sqlalchemy import case, or_, select
from sqlalchemy.dialects.postgresql import insert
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

    cooldown = now + timedelta(minutes=settings.login_throttle_minutes)
    reset_window = or_(
        LoginAttempt.window_started_at < window_cutoff,
        LoginAttempt.throttled_until <= now,
    )
    failed_count = case((reset_window, 1), else_=LoginAttempt.failed_count + 1)
    statement = (
        insert(LoginAttempt)
        .values(
            identifier_hash=id_hash,
            source_ip_key=ip_key,
            failed_count=1,
            window_started_at=now,
            last_failed_at=now,
            throttled_until=cooldown if settings.login_max_attempts == 1 else None,
            updated_at=now,
        )
        .on_conflict_do_update(
            index_elements=[LoginAttempt.identifier_hash, LoginAttempt.source_ip_key],
            set_={
                "failed_count": failed_count,
                "window_started_at": case(
                    (reset_window, now), else_=LoginAttempt.window_started_at
                ),
                "last_failed_at": now,
                "updated_at": now,
                "throttled_until": case(
                    (failed_count >= settings.login_max_attempts, cooldown),
                    (reset_window, None),
                    else_=LoginAttempt.throttled_until,
                ),
            },
        )
        .returning(LoginAttempt.failed_count, LoginAttempt.throttled_until)
    )
    failed, blocked_until = db.execute(statement).one()
    return failed, blocked_until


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
