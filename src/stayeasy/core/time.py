"""Time, timezone, and half-open date interval helpers.

All booking date intervals use half-open semantics ``[start_date, end_date)``:
a checkout on 2026-12-28 frees the room for a check-in on 2026-12-28.
Timezone and check-in/checkout cutoff hours remain provisional pending confirmation.
"""

from datetime import UTC, date, datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from pydantic import AfterValidator

_FIRST_BUSINESS_DATE = date(1900, 1, 1)
_LAST_BUSINESS_DATE = date(9998, 12, 31)


def _require_business_date(value: date) -> date:
    """Leave room for next-day and timezone arithmetic on a requested date."""
    if not _FIRST_BUSINESS_DATE <= value <= _LAST_BUSINESS_DATE:
        raise ValueError("Date must be between 1900-01-01 and 9998-12-31.")
    return value


BusinessDate = Annotated[date, AfterValidator(_require_business_date)]


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def to_hotel_date(timestamp: datetime, tz_name: str = "UTC") -> date:
    """Convert an aware timestamp to a calendar date in the hotel's timezone."""
    aware = timestamp if timestamp.tzinfo is not None else timestamp.replace(tzinfo=UTC)
    return aware.astimezone(ZoneInfo(tz_name)).date()


def validate_date_range(start_date: date, end_date: date) -> None:
    """Ensure a half-open stay interval contains at least one night."""
    if end_date <= start_date:
        raise ValueError("end_date must be strictly after start_date")


def dates_overlap(
    start_a: date,
    end_a: date,
    start_b: date,
    end_b: date,
) -> bool:
    """Return True if half-open intervals [start_a, end_a) and [start_b, end_b) overlap."""
    validate_date_range(start_a, end_a)
    validate_date_range(start_b, end_b)
    return start_a < end_b and start_b < end_a


def nights_between(start_date: date, end_date: date) -> int:
    """Return the number of nights in half-open interval [start_date, end_date)."""
    validate_date_range(start_date, end_date)
    return (end_date - start_date).days
