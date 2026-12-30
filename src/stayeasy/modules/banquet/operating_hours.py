"""Daily local hall opening intervals used by scheduling and reporting."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, Date, DateTime, and_, cast, func, literal, or_

from stayeasy.modules.banquet.models import BanquetHall
from stayeasy.modules.banquet.scheduling import Schedule

MINUTES_PER_DAY = 24 * 60


def _local_boundary_utc(value: datetime, zone: ZoneInfo) -> datetime:
    # PostgreSQL uses the pre-gap offset and the post-fold offset.
    return max(value.replace(tzinfo=zone, fold=fold).astimezone(UTC) for fold in (0, 1))


def opening_windows(
    start_at: datetime,
    end_at: datetime,
    timezone: str,
    opening_minute: int,
    duration_minutes: int,
) -> list[tuple[datetime, datetime]]:
    if start_at >= end_at:
        return []
    if duration_minutes == MINUTES_PER_DAY:
        return [(start_at, end_at)]
    zone = ZoneInfo(timezone)
    day = start_at.astimezone(zone).date()
    if day > date.min:
        day -= timedelta(days=1)
    last = end_at.astimezone(zone).date()
    windows: list[tuple[datetime, datetime]] = []
    while day <= last:
        midnight = datetime.combine(day, time.min)
        opened = _local_boundary_utc(midnight + timedelta(minutes=opening_minute), zone)
        closed = _local_boundary_utc(
            midnight + timedelta(minutes=opening_minute + duration_minutes),
            zone,
        )
        left, right = max(start_at, opened), min(end_at, closed)
        if left < right:
            windows.append((left, right))
        if day == last:
            break
        day += timedelta(days=1)
    return windows


def hall_open_for_window(
    window: Schedule, timezone: str | ColumnElement[str]
) -> ColumnElement[bool]:
    """SQL eligibility for a whole effective range, including buffers."""
    local_day = cast(
        cast(
            func.timezone(timezone, literal(window.effective_start, type_=DateTime(timezone=True))),
            Date,
        ),
        DateTime,
    )

    def fits(day: Any) -> ColumnElement[bool]:
        opening = day + BanquetHall.operating_open_minute * timedelta(minutes=1)
        closing = opening + BanquetHall.operating_duration_minutes * timedelta(minutes=1)
        return and_(
            func.timezone(timezone, opening) <= window.effective_start,
            func.timezone(timezone, closing) >= window.effective_end,
        )

    return or_(
        BanquetHall.operating_duration_minutes == MINUTES_PER_DAY,
        fits(local_day),
        fits(local_day - timedelta(days=1)),
    )
