"""Calendar projection of booking, effective allocation and actual occupancy intervals."""

from datetime import timedelta
from typing import Any

from sqlalchemy import (
    DateTime,
    String,
    Uuid,
    and_,
    case,
    func,
    literal,
    or_,
    select,
    union_all,
)
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session
from sqlalchemy.sql.selectable import CTE

from stayeasy.core.time import to_hotel_date
from stayeasy.modules.banquet.allocation_models import AllocationCategory
from stayeasy.modules.banquet.allocation_models import BanquetAllocation as Allocation
from stayeasy.modules.banquet.booking_models import BanquetBooking as Booking
from stayeasy.modules.banquet.booking_models import BookingState
from stayeasy.modules.banquet.models import BanquetHall as Hall
from stayeasy.modules.banquet.models import EventType
from stayeasy.modules.banquet.reporting.finance import customer_display_name
from stayeasy.modules.banquet.reporting.periods import paged_rows, resolve_period
from stayeasy.modules.banquet.reporting.schemas import (
    CalendarEntry,
    CalendarQuery,
    CalendarResponse,
    CustomerDisplay,
    Interval,
    PeriodQuery,
    ReportingPeriod,
    UpcomingQuery,
)
from stayeasy.modules.banquet.scheduling import build_schedule
from stayeasy.modules.hotel.models import Hotel


def calendar_rows(hotel: Hotel, period: ReportingPeriod, query: CalendarQuery) -> CTE:
    window = build_schedule(period.start_at, period.end_at)
    now = period.as_of
    proposed_start = Booking.start_at - Booking.setup_minutes * timedelta(minutes=1)
    proposed_end = Booking.end_at + Booking.cleanup_minutes * timedelta(minutes=1)
    buffered_start = func.coalesce(func.lower(Allocation.effective_range), proposed_start)
    buffered_end = func.coalesce(func.upper(Allocation.effective_range), proposed_end)
    live = Booking.status == BookingState.IN_PROGRESS
    overrun = and_(live, Booking.end_at <= now)
    states = list(
        query.status or (BookingState.PROVISIONAL, BookingState.CONFIRMED, BookingState.IN_PROGRESS)
    )
    if query.include_completed:
        states.append(BookingState.COMPLETED)
    if query.include_cancelled:
        states.append(BookingState.CANCELLED)
    active_allocation = Allocation.released_at.is_(None)
    events = (
        select(
            Booking.id.label("id"),
            literal("event").label("kind"),
            Booking.id.label("booking_id"),
            Booking.allocation_id,
            Booking.hall_id,
            Hall.name.label("hall_name"),
            Booking.event_name,
            Booking.event_type_id,
            EventType.name.label("event_type_name"),
            Booking.status,
            Booking.start_at,
            Booking.end_at,
            buffered_start.label("buffered_start"),
            buffered_end.label("buffered_end"),
            case((active_allocation, func.lower(Allocation.effective_range))).label(
                "blocked_start"
            ),
            case((active_allocation, func.upper(Allocation.effective_range))).label("blocked_end"),
            Booking.setup_minutes,
            Booking.cleanup_minutes,
            Booking.actual_start_at,
            Booking.actual_end_at,
            Booking.cleanup_until,
            overrun.label("overrunning"),
            Booking.guest_count,
            (Booking.customer_id if query.include_customer else literal(None, Uuid())).label(
                "customer_id"
            ),
            (customer_display_name() if query.include_customer else literal(None, String())).label(
                "customer_name"
            ),
        )
        .join(Hall, Hall.id == Booking.hall_id)
        .join(EventType, EventType.id == Booking.event_type_id)
        .outerjoin(Allocation, Allocation.id == Booking.allocation_id)
        .where(
            Booking.hotel_id == hotel.id,
            Booking.status.in_(states),
            or_(
                Allocation.effective_range.overlaps(window.effective_range),
                and_(
                    Allocation.id.is_(None),
                    proposed_start < period.end_at,
                    proposed_end > period.start_at,
                ),
                and_(
                    Booking.actual_start_at < period.end_at,
                    or_(
                        Booking.cleanup_until > period.start_at,
                        and_(live, or_(literal(now > period.start_at), overrun)),
                    ),
                ),
            ),
        )
    )
    # The reservation branch supports B03 allocation owners created before B04.
    unlinked = (
        select(
            Allocation.id.label("id"),
            case(
                (Allocation.category == AllocationCategory.MAINTENANCE, "maintenance"),
                else_="reservation",
            ).label("kind"),
            literal(None, Uuid()).label("booking_id"),
            Allocation.id.label("allocation_id"),
            Allocation.hall_id,
            Hall.name.label("hall_name"),
            literal(None, String()).label("event_name"),
            literal(None, Uuid()).label("event_type_id"),
            literal(None, String()).label("event_type_name"),
            literal(None, String()).label("status"),
            Allocation.start_at,
            Allocation.end_at,
            func.lower(Allocation.effective_range).label("buffered_start"),
            func.upper(Allocation.effective_range).label("buffered_end"),
            func.lower(Allocation.effective_range).label("blocked_start"),
            func.upper(Allocation.effective_range).label("blocked_end"),
            Allocation.setup_minutes,
            Allocation.cleanup_minutes,
            literal(None, DateTime(timezone=True)).label("actual_start_at"),
            literal(None, DateTime(timezone=True)).label("actual_end_at"),
            literal(None, DateTime(timezone=True)).label("cleanup_until"),
            literal(False).label("overrunning"),
            Allocation.guest_count,
            literal(None, Uuid()).label("customer_id"),
            literal(None, String()).label("customer_name"),
        )
        .join(Hall, Hall.id == Allocation.hall_id)
        .where(
            Allocation.hotel_id == hotel.id,
            Allocation.released_at.is_(None),
            Allocation.effective_range.overlaps(window.effective_range),
            ~select(Booking.id).where(Booking.id == Allocation.reservation_id).exists(),
        )
    )
    if query.hall_ids:
        events = events.where(Booking.hall_id.in_(query.hall_ids))
        unlinked = unlinked.where(Allocation.hall_id.in_(query.hall_ids))
    if query.status:
        unlinked = unlinked.where(literal(False))
    return union_all(events, unlinked).cte()


def calendar_entry(row: RowMapping) -> CalendarEntry:
    return CalendarEntry.model_validate(
        dict(row)
        | {
            "planned": Interval(start_at=row["start_at"], end_at=row["end_at"]),
            "setup": (
                Interval(start_at=row["buffered_start"], end_at=row["start_at"])
                if row["setup_minutes"]
                else None
            ),
            "cleanup": (
                Interval(start_at=row["end_at"], end_at=row["buffered_end"])
                if row["cleanup_minutes"]
                else None
            ),
            "effective_blocked": (
                Interval(start_at=row["blocked_start"], end_at=row["blocked_end"])
                if row["blocked_start"] is not None
                else None
            ),
            "actual_cleanup_until": row["cleanup_until"],
            "customer": (
                CustomerDisplay(id=row["customer_id"], display_name=row["customer_name"])
                if row["customer_id"] is not None
                else None
            ),
        }
    )


def calendar_page(
    db: Session, period: ReportingPeriod, query: CalendarQuery, rows: CTE
) -> CalendarResponse:
    items, count = paged_rows(
        db, rows, ("buffered_start", "id"), limit=query.limit, offset=query.offset
    )
    return CalendarResponse(
        period=period,
        items=[calendar_entry(row) for row in items],
        total=count,
        limit=query.limit,
        offset=query.offset,
    )


def upcoming_events(
    db: Session, hotel: Hotel, period: ReportingPeriod, query: UpcomingQuery
) -> CalendarResponse:
    now = period.as_of
    if query.view == "tomorrow":
        tomorrow = to_hotel_date(now, hotel.timezone) + timedelta(days=1)
        period = resolve_period(PeriodQuery(date=tomorrow), hotel.timezone, now)
    elif query.minutes is not None:
        period = ReportingPeriod(
            start_at=now,
            end_at=now + timedelta(minutes=query.minutes),
            timezone=period.timezone,
            as_of=now,
        )
    candidates = calendar_rows(hotel, period, query)
    stmt = select(candidates)
    if query.view == "maintenance":
        stmt = stmt.where(candidates.c.kind == "maintenance", candidates.c.end_at > now)
    elif query.view == "in_progress":
        stmt = stmt.where(candidates.c.status == BookingState.IN_PROGRESS)
    elif query.view == "ending_soon":
        stmt = stmt.where(
            candidates.c.status == BookingState.IN_PROGRESS,
            candidates.c.end_at >= period.start_at,
            candidates.c.end_at < period.end_at,
        )
    elif query.view == "overrunning":
        stmt = stmt.where(candidates.c.overrunning)
    elif query.view == "awaiting_confirmation":
        stmt = stmt.where(
            candidates.c.status == BookingState.PROVISIONAL,
            candidates.c.end_at > now,
        )
    else:
        stmt = stmt.where(
            candidates.c.status == BookingState.CONFIRMED,
            candidates.c.start_at >= max(period.start_at, now),
            candidates.c.start_at < period.end_at,
        )
    return calendar_page(db, period, query, stmt.cte())


def hall_event_pages(
    db: Session,
    hotel: Hotel,
    period: ReportingPeriod,
    hall_ids: list[Any],
    cap: int,
) -> dict[Any, list[CalendarEntry]]:
    if not hall_ids:
        return {}
    source = calendar_rows(hotel, period, CalendarQuery(hall_ids=hall_ids, include_completed=True))
    ranked = select(
        *source.c,
        func.row_number()
        .over(
            partition_by=source.c.hall_id,
            order_by=(source.c.buffered_start, source.c.id),
        )
        .label("row_number"),
    ).subquery()
    by_hall: dict[Any, list[CalendarEntry]] = {key: [] for key in hall_ids}
    for row in db.execute(
        select(ranked)
        .where(ranked.c.row_number <= cap + 1)
        .order_by(ranked.c.hall_id, ranked.c.row_number)
    ).mappings():
        by_hall[row["hall_id"]].append(calendar_entry(row))
    return by_hall
