"""Timezone-aware interval validation shared by searches and allocation writes."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated

from pydantic import AwareDatetime, BeforeValidator, Field
from sqlalchemy.dialects.postgresql import Range

MAX_BUFFER_MINUTES = 10_080
MAX_QUERY_WINDOW = timedelta(days=31)
# Room for local-time conversion and the neighbouring hall opening windows.
_CALENDAR_MARGIN = timedelta(days=3)

_OFFSET_TIMESTAMP = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:\d{2})",
    re.ASCII,
)


def require_offset_timestamp(value: object) -> object:
    if isinstance(value, datetime):
        return value
    if (
        not isinstance(value, str)
        or _OFFSET_TIMESTAMP.fullmatch(value) is None
        or value.endswith("-00:00")
    ):
        raise ValueError("Use an ISO 8601 datetime with an explicit UTC offset.")
    return value


OffsetTimestamp = Annotated[AwareDatetime, BeforeValidator(require_offset_timestamp)]
BufferMinutes = Annotated[int, Field(ge=0, le=MAX_BUFFER_MINUTES)]


@dataclass(frozen=True, slots=True)
class Schedule:
    start_at: datetime
    end_at: datetime
    setup_minutes: int
    cleanup_minutes: int
    effective_start: datetime
    effective_end: datetime

    @property
    def effective_range(self) -> Range[datetime]:
        return Range(self.effective_start, self.effective_end, bounds="[)")


def build_schedule(
    start_at: datetime, end_at: datetime, setup_minutes: int = 0, cleanup_minutes: int = 0
) -> Schedule:
    if start_at.utcoffset() is None or end_at.utcoffset() is None:
        raise ValueError("Start and end timestamps must have a UTC offset.")
    if any(not 0 <= value <= MAX_BUFFER_MINUTES for value in (setup_minutes, cleanup_minutes)):
        raise ValueError("Buffers must be between 0 and 10080 minutes.")
    try:
        start = start_at.astimezone(UTC)
        end = end_at.astimezone(UTC)
        effective_start = start - timedelta(minutes=setup_minutes)
        effective_end = end + timedelta(minutes=cleanup_minutes)
        # Raise here when later calendar arithmetic could overflow.
        _ = (effective_start - _CALENDAR_MARGIN, effective_end + _CALENDAR_MARGIN)
    except OverflowError as exc:
        raise ValueError(
            "The effective interval is outside the supported timestamp range."
        ) from exc
    if end <= start:
        raise ValueError("End must be strictly after start.")
    return Schedule(start, end, setup_minutes, cleanup_minutes, effective_start, effective_end)


def validate_query_window(schedule: Schedule) -> None:
    if schedule.effective_end - schedule.effective_start > MAX_QUERY_WINDOW:
        raise ValueError("The effective query window must be at most 31 elapsed days.")
