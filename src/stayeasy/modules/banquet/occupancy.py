"""Actual hall occupancy and cleanup shared by booking and availability operations."""

import uuid
from datetime import datetime

from sqlalchemy import and_, false, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.sql.expression import SQLColumnExpression

from stayeasy.core.exceptions import ConflictError
from stayeasy.core.time import utc_now
from stayeasy.modules.banquet.booking_models import BanquetBooking, BookingState
from stayeasy.modules.banquet.scheduling import Schedule


def physical_overlap(
    hall_id: uuid.UUID | SQLColumnExpression[uuid.UUID],
    window: Schedule,
    now: datetime,
    *,
    exclude_booking_id: uuid.UUID | None = None,
) -> ColumnElement[bool]:
    """Block prospective use during overruns and actual cleanup."""
    if window.effective_end <= now:
        return false()
    query = select(BanquetBooking.id).where(
        BanquetBooking.hall_id == hall_id,
        or_(
            and_(BanquetBooking.status == BookingState.IN_PROGRESS, BanquetBooking.end_at <= now),
            and_(
                BanquetBooking.status == BookingState.COMPLETED,
                BanquetBooking.actual_end_at < window.effective_end,
                BanquetBooking.cleanup_until > max(now, window.effective_start),
            ),
        ),
    )
    if exclude_booking_id is not None:
        query = query.where(BanquetBooking.id != exclude_booking_id)
    return query.exists()


def ensure_physical_window(
    db: Session,
    hall_id: uuid.UUID,
    window: Schedule,
    *,
    exclude_booking_id: uuid.UUID | None = None,
) -> None:
    if db.scalar(
        select(physical_overlap(hall_id, window, utc_now(), exclude_booking_id=exclude_booking_id))
    ):
        raise ConflictError(
            "An event overrun or cleanup still affects this hall.",
            code="banquet_hall_physically_busy",
        )


def ensure_hall_clear_for_start(
    db: Session, hall_id: uuid.UUID, now: datetime, end_with_cleanup: datetime
) -> None:
    # Also exclude cleanup that intersects this event's required interval.
    occupied = select(BanquetBooking.id).where(
        BanquetBooking.hall_id == hall_id,
        or_(
            BanquetBooking.status == BookingState.IN_PROGRESS,
            and_(
                BanquetBooking.status == BookingState.COMPLETED,
                BanquetBooking.actual_end_at < end_with_cleanup,
                BanquetBooking.cleanup_until > now,
            ),
        ),
    )
    if db.scalar(select(occupied.exists())):
        raise ConflictError(
            "The hall is occupied by an active event or cleanup.",
            code="banquet_hall_physically_busy",
        )
