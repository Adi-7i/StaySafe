"""Booking reporting, search and operational overview queries."""

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import Select, String, cast, func, literal, or_, select
from sqlalchemy.orm import Session

from stayeasy.core.pagination import PageResponse
from stayeasy.core.time import to_hotel_date, utc_now
from stayeasy.modules.banquet.allocation_models import AllocationCategory, BanquetAllocation
from stayeasy.modules.banquet.booking_models import BanquetBooking as Booking
from stayeasy.modules.banquet.booking_models import BookingState
from stayeasy.modules.banquet.booking_schemas import BookingQuery, BookingSummary
from stayeasy.modules.banquet.models import BanquetHall as Hall
from stayeasy.modules.banquet.models import EventType, HallCondition
from stayeasy.modules.banquet.occupancy import physical_overlap
from stayeasy.modules.banquet.operating_hours import hall_open_for_window
from stayeasy.modules.banquet.reporting.finance import current_balances
from stayeasy.modules.banquet.reporting.periods import page_snapshot, paged_rows
from stayeasy.modules.banquet.reporting.schemas import (
    BanquetOverview,
    BookingGroup,
    BookingReport,
    BookingReportQuery,
    ReportingPeriod,
    SearchRequest,
    SearchResult,
)
from stayeasy.modules.banquet.scheduling import Schedule, build_schedule
from stayeasy.modules.dashboard.service import hotel_day_bounds_utc
from stayeasy.modules.hotel.models import Hotel


def booking_filters(criteria: BookingQuery, customer_id: uuid.UUID | None = None) -> list[Any]:
    filters = [
        column == value
        for column, value in (
            (Booking.reference, criteria.reference.upper() if criteria.reference else None),
            (Booking.customer_id, customer_id),
            (Booking.hall_id, criteria.hall_id),
            (Booking.event_type_id, criteria.event_type_id),
            (Booking.status, criteria.status),
            (Booking.source, criteria.source),
        )
        if value is not None
    ]
    if criteria.event_name is not None:
        filters.append(Booking.event_name.icontains(criteria.event_name, autoescape=True))
    contact = Booking.contact_snapshot
    if criteria.customer_name is not None:
        filters.append(
            or_(
                contact["primary"]["name"]
                .as_string()
                .icontains(criteria.customer_name, autoescape=True),
                contact["organization_name"]
                .as_string()
                .icontains(criteria.customer_name, autoescape=True),
            )
        )
    for field, value in (("phone", criteria.phone), ("email", criteria.email)):
        if value is not None:
            filters.append(
                or_(
                    contact["primary"][field].as_string() == value,
                    contact["alternate"][field].as_string() == value,
                )
            )
    if criteria.start_at is not None and criteria.end_at is not None:
        filters.extend((Booking.start_at < criteria.end_at, Booking.end_at > criteria.start_at))
    if criteria.upcoming:
        filters.extend(
            (
                Booking.start_at >= utc_now(),
                Booking.status.in_((BookingState.PROVISIONAL, BookingState.CONFIRMED)),
            )
        )
    return filters


def booking_search(db: Session, hotel: Hotel, query: SearchRequest) -> PageResponse[SearchResult]:
    stmt = (
        select(
            *(getattr(Booking, name) for name in BookingSummary.model_fields),
            Hall.name.label("hall_name"),
            EventType.name.label("event_type_name"),
        )
        .join(Hall, Hall.id == Booking.hall_id)
        .join(EventType, EventType.id == Booking.event_type_id)
    )
    stmt = stmt.where(Booking.hotel_id == hotel.id, *booking_filters(query))
    if query.reference_contains is not None:
        stmt = stmt.where(Booking.reference.icontains(query.reference_contains, autoescape=True))
    if query.hall_name is not None:
        stmt = stmt.where(Hall.name.icontains(query.hall_name, autoescape=True))
    if query.organization_name is not None:
        stmt = stmt.where(
            Booking.contact_snapshot["organization_name"]
            .as_string()
            .icontains(
                query.organization_name,
                autoescape=True,
            )
        )
    candidates = stmt.cte()
    if query.settlement is not None:
        balances = current_balances(candidates, hotel.currency_code)
        candidates = select(balances).where(balances.c.settlement == query.settlement).cte()
    rows, count = paged_rows(
        db, candidates, ("start_at", "id"), limit=query.limit, offset=query.offset
    )
    return PageResponse(
        items=[SearchResult.model_validate(row) for row in rows],
        total=count,
        limit=query.limit,
        offset=query.offset,
    )


def _allocation_overlap(window: Schedule, *, maintenance_only: bool = False) -> Any:
    conditions = [
        BanquetAllocation.hall_id == Hall.id,
        BanquetAllocation.released_at.is_(None),
        BanquetAllocation.effective_range.overlaps(window.effective_range),
    ]
    if maintenance_only:
        conditions.append(BanquetAllocation.category == AllocationCategory.MAINTENANCE)
    return select(BanquetAllocation.id).where(*conditions).exists()


def overview(
    db: Session,
    hotel: Hotel,
    period: ReportingPeriod,
    hall_id: uuid.UUID | None = None,
) -> BanquetOverview:
    now = period.as_of
    day = to_hotel_date(now, hotel.timezone)
    today_start, today_end = hotel_day_bounds_utc(day, hotel.timezone)
    point = build_schedule(now, now + timedelta(microseconds=1))
    selected = build_schedule(period.start_at, period.end_at)
    hosting = (
        select(Booking.id)
        .where(
            Booking.hall_id == Hall.id,
            Booking.status == BookingState.IN_PROGRESS,
        )
        .exists()
    )
    ready = Hall.is_active.is_(True) & (Hall.operational_condition == HallCondition.READY)
    no_conflict = ready & ~_allocation_overlap(selected) & ~physical_overlap(Hall.id, selected, now)
    bookable = no_conflict & hall_open_for_window(selected, hotel.timezone)
    hall_rows = (
        db.execute(
            select(
                func.count().label("configured_halls"),
                func.count().filter(Hall.is_active.is_(True)).label("active_halls"),
                func.count().filter(Hall.is_active.is_(False)).label("inactive_halls"),
                func.count()
                .filter(
                    or_(
                        Hall.operational_condition == HallCondition.MAINTENANCE,
                        _allocation_overlap(point, maintenance_only=True),
                    )
                )
                .label("maintenance_halls_now"),
                func.count().filter(hosting).label("hosting_halls_now"),
                func.count()
                .filter(
                    or_(
                        _allocation_overlap(point),
                        hosting,
                        physical_overlap(Hall.id, point, now),
                    )
                )
                .label("blocked_halls_now"),
                func.count().filter(no_conflict).label("unblocked_ready_halls_in_period"),
                func.count().filter(bookable).label("bookable_halls_in_period"),
            ).where(Hall.hotel_id == hotel.id, Hall.id == hall_id if hall_id else literal(True))
        )
        .mappings()
        .one()
    )
    booking_rows = (
        db.execute(
            select(
                func.count()
                .filter(
                    Booking.status == BookingState.CONFIRMED,
                    Booking.start_at >= today_start,
                    Booking.start_at < today_end,
                )
                .label("confirmed_starts_today"),
                func.count()
                .filter(Booking.status == BookingState.PROVISIONAL)
                .label("provisional_bookings"),
                func.count()
                .filter(
                    Booking.status == BookingState.CONFIRMED,
                    Booking.start_at >= max(now, period.start_at),
                    Booking.start_at < period.end_at,
                )
                .label("upcoming_events"),
                func.count()
                .filter(Booking.status == BookingState.IN_PROGRESS)
                .label("in_progress_events"),
                func.count()
                .filter(
                    Booking.actual_end_at >= today_start,
                    Booking.actual_end_at < today_end,
                )
                .label("completed_today"),
                func.count()
                .filter(
                    Booking.cancelled_at >= period.start_at,
                    Booking.cancelled_at < period.end_at,
                )
                .label("cancelled_in_period"),
            ).where(
                Booking.hotel_id == hotel.id,
                Booking.hall_id == hall_id if hall_id else literal(True),
            )
        )
        .mappings()
        .one()
    )
    return BanquetOverview.model_validate(
        dict(hall_rows) | dict(booking_rows) | {"period": period, "hotel_date": day}
    )


def booking_report(
    db: Session,
    hotel: Hotel,
    period: ReportingPeriod,
    query: BookingReportQuery,
) -> BookingReport:
    clock = {
        "created": Booking.created_at,
        "scheduled": Booking.start_at,
        "confirmed": Booking.confirmed_at,
        "started": Booking.actual_start_at,
        "completed": Booking.actual_end_at,
        "cancelled": Booking.cancelled_at,
    }[query.date_axis]
    key, label = {
        "hall": (cast(Booking.hall_id, String), Hall.name),
        "event_type": (cast(Booking.event_type_id, String), EventType.name),
        "source": (Booking.source, Booking.source),
        "status": (cast(Booking.status, String), cast(Booking.status, String)),
    }[query.group_by]
    stmt: Select[Any, Any, int] = select(
        key.label("key"), label.label("label"), func.count().label("count")
    )
    stmt = stmt.select_from(Booking)
    if query.group_by == "hall":
        stmt = stmt.join(Hall, Hall.id == Booking.hall_id)
    if query.group_by == "event_type":
        stmt = stmt.join(EventType, EventType.id == Booking.event_type_id)
    stmt = stmt.where(
        Booking.hotel_id == hotel.id,
        clock >= period.start_at,
        clock < period.end_at,
    )
    for column, value in (
        (Booking.hall_id, query.hall_id),
        (Booking.event_type_id, query.event_type_id),
        (Booking.status, query.status),
        (Booking.source, query.source),
        (Booking.customer_id, query.customer_id),
    ):
        if value is not None:
            stmt = stmt.where(column == value)
    candidates = stmt.group_by(key, label).cte()
    rows, metadata = page_snapshot(
        db,
        candidates,
        ("label", "key"),
        limit=query.limit,
        offset=query.offset,
        metadata=(func.coalesce(func.sum(candidates.c.count), 0).label("bookings_count"),),
    )
    return BookingReport(
        period=period,
        date_axis=query.date_axis,
        group_by=query.group_by,
        bookings_count=metadata["bookings_count"],
        items=[BookingGroup.model_validate(row) for row in rows],
        total=metadata["page_total"],
        limit=query.limit,
        offset=query.offset,
    )
