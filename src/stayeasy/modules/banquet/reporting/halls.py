"""Hall schedule windows and utilisation based on clipped, unioned intervals."""

import uuid
from collections import defaultdict
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import (
    DateTime,
    String,
    and_,
    case,
    func,
    literal,
    or_,
    select,
    type_coerce,
    union_all,
)
from sqlalchemy.dialects.postgresql import TSTZMULTIRANGE, TSTZRANGE
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session

from stayeasy.modules.audit.models import AuditLog
from stayeasy.modules.banquet.allocation_models import AllocationCategory
from stayeasy.modules.banquet.allocation_models import BanquetAllocation as Allocation
from stayeasy.modules.banquet.booking_models import BanquetBooking as Booking
from stayeasy.modules.banquet.booking_models import BookingState
from stayeasy.modules.banquet.models import HALL_AUDIT_TARGET
from stayeasy.modules.banquet.models import BanquetHall as Hall
from stayeasy.modules.banquet.operating_hours import opening_windows
from stayeasy.modules.banquet.reporting.calendar import hall_event_pages
from stayeasy.modules.banquet.reporting.periods import paged_rows
from stayeasy.modules.banquet.reporting.schemas import (
    HallSchedule,
    HallScheduleQuery,
    HallScheduleResponse,
    Interval,
    ReportingPeriod,
    UtilisationItem,
    UtilisationReport,
)
from stayeasy.modules.banquet.scheduling import build_schedule
from stayeasy.modules.hotel.models import Hotel

type Bounds = tuple[datetime, datetime]
_ENTRY_CAP = 20
_INTERVAL_CAP = 40
_HOURS_SCALE = Decimal("0.0001")


def _merge(intervals: list[Bounds]) -> list[Bounds]:
    merged: list[Bounds] = []
    for left, right in sorted(intervals):
        if merged and left <= merged[-1][1]:
            previous, end = merged[-1]
            merged[-1] = (previous, max(end, right))
        elif left < right:
            merged.append((left, right))
    return merged


def _subtract(openings: list[Bounds], blocked: list[Bounds]) -> list[Bounds]:
    gaps = []
    closed = iter(blocked)
    current = next(closed, None)
    for left, right in openings:
        cursor = left
        while current is not None and current[0] < right:
            start, end = current
            if cursor < start:
                gaps.append((cursor, start))
            cursor = max(cursor, end)
            if cursor >= right:
                break
            current = next(closed, None)
        if cursor < right:
            gaps.append((cursor, right))
    return gaps


def _seconds(bounds: list[Bounds]) -> Decimal:
    return sum(
        (
            Decimal(delta.days * 86400 + delta.seconds) + Decimal(delta.microseconds).scaleb(-6)
            for delta in (right - left for left, right in bounds)
        ),
        start=Decimal(0),
    )


def _hours(bounds: list[Bounds]) -> Decimal:
    return (_seconds(bounds) / 3600).quantize(_HOURS_SCALE, rounding=ROUND_HALF_UP)


def _pct(intervals: list[Bounds], eligible: list[Bounds], denominator: Decimal) -> Decimal | None:
    if denominator == 0:
        return None
    total = _seconds(intervals)
    intersected = total - _seconds(_subtract(intervals, eligible))
    return (intersected * 100 / denominator).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _hall_page(db: Session, hotel: Hotel, query: HallScheduleQuery) -> tuple[list[RowMapping], int]:
    choices = select(
        Hall.id.label("hall_id"),
        Hall.code,
        Hall.name,
        Hall.location,
        Hall.max_capacity.label("capacity"),
        Hall.is_active,
        Hall.operational_condition,
        Hall.operating_open_minute,
        Hall.operating_duration_minutes,
        Hall.operating_hours_since,
        Hall.created_at,
    ).where(Hall.hotel_id == hotel.id)
    if query.hall_ids:
        choices = choices.where(Hall.id.in_(query.hall_ids))
    return paged_rows(
        db, choices.cte(), ("name", "hall_id"), limit=query.limit, offset=query.offset
    )


def _interval_groups(
    db: Session,
    hotel: Hotel,
    period: ReportingPeriod,
    hall_ids: list[uuid.UUID],
) -> dict[uuid.UUID, dict[str, list[Bounds]]]:
    if not hall_ids:
        return {}
    window = build_schedule(period.start_at, period.end_at)
    now = period.as_of

    def span(start: Any, end: Any) -> Any:
        return func.tstzrange(start, end, "[)", type_=TSTZRANGE)

    selected = literal(window.effective_range, type_=TSTZRANGE)
    active = Booking.status == BookingState.IN_PROGRESS
    allocations = select(
        Allocation.hall_id,
        case(
            (Allocation.category == AllocationCategory.MAINTENANCE, "maintenance"),
            else_="effective",
        ).label("kind"),
        Allocation.effective_range.intersection(selected).label("times"),
    ).where(
        Allocation.hotel_id == hotel.id,
        Allocation.hall_id.in_(hall_ids),
        Allocation.released_at.is_(None),
        Allocation.effective_range.overlaps(selected),
    )
    scheduled = select(
        Booking.hall_id,
        literal("scheduled").label("kind"),
        span(Booking.start_at, Booking.end_at).intersection(selected).label("times"),
    ).where(
        Booking.hotel_id == hotel.id,
        Booking.hall_id.in_(hall_ids),
        Booking.status.in_(
            (BookingState.CONFIRMED, BookingState.IN_PROGRESS, BookingState.COMPLETED)
        ),
        Booking.start_at < period.end_at,
        Booking.end_at > period.start_at,
    )
    actual = select(
        Booking.hall_id,
        literal("actual").label("kind"),
        span(Booking.actual_start_at, Booking.actual_end_at).intersection(selected).label("times"),
    ).where(
        Booking.hotel_id == hotel.id,
        Booking.hall_id.in_(hall_ids),
        Booking.status == BookingState.COMPLETED,
        Booking.actual_start_at < period.end_at,
        Booking.actual_end_at > period.start_at,
    )
    occupied_through = case(
        (and_(active, Booking.end_at <= now), literal(period.end_at, DateTime(timezone=True))),
        (active, literal(now, DateTime(timezone=True))),
        else_=Booking.cleanup_until,
    )
    occupancy = select(
        Booking.hall_id,
        literal("physical").label("kind"),
        span(Booking.actual_start_at, func.greatest(occupied_through, Booking.actual_start_at))
        .intersection(selected)
        .label("times"),
    ).where(
        Booking.hotel_id == hotel.id,
        Booking.hall_id.in_(hall_ids),
        Booking.actual_start_at < period.end_at,
        occupied_through > period.start_at,
    )
    state = AuditLog.new_values["configuration"]
    hall_lookup = (
        select(Hall.id, Hall.hotel_id)
        .where(
            Hall.hotel_id == hotel.id,
            Hall.id.in_(hall_ids),
        )
        .cte()
    )
    # Hall management records activation and condition snapshots in the protected audit.
    audit = (
        select(
            hall_lookup.c.id.label("hall_id"),
            AuditLog.occurred_at.label("start_at"),
            func.lead(AuditLog.occurred_at, 1, period.end_at)
            .over(
                partition_by=AuditLog.target_id,
                order_by=(AuditLog.occurred_at, AuditLog.id),
            )
            .label("end_at"),
            state["is_active"].as_boolean().label("active"),
            state["operational_condition"].as_string().label("condition"),
        )
        .join(hall_lookup, AuditLog.target_id == func.cast(hall_lookup.c.id, String))
        .where(
            AuditLog.target_type == HALL_AUDIT_TARGET,
            AuditLog.occurred_at < period.end_at,
            AuditLog.action.in_(
                (
                    "banquet.hall.created",
                    "banquet.hall.activated",
                    "banquet.hall.deactivated",
                    "banquet.hall.condition_changed",
                )
            ),
        )
        .cte()
    )
    closures = select(
        audit.c.hall_id,
        literal("closure").label("kind"),
        span(audit.c.start_at, audit.c.end_at).intersection(selected).label("times"),
    ).where(
        audit.c.end_at > period.start_at,
        audit.c.end_at > audit.c.start_at,
        or_(audit.c.active.is_(False), audit.c.condition == "maintenance"),
    )
    # Current restrictions still apply prospectively to imports without hall audit rows.
    current_closures = select(
        Hall.id.label("hall_id"),
        literal("closure").label("kind"),
        span(max(now, period.start_at), max(now, period.end_at))
        .intersection(selected)
        .label("times"),
    ).where(
        Hall.hotel_id == hotel.id,
        Hall.id.in_(hall_ids),
        or_(Hall.is_active.is_(False), Hall.operational_condition == "maintenance"),
    )
    all_ranges = union_all(
        allocations, scheduled, actual, occupancy, closures, current_closures
    ).cte()
    by_hall: dict[uuid.UUID, dict[str, list[Bounds]]] = defaultdict(dict)
    for hall_id, kind, ranges in db.execute(
        select(
            all_ranges.c.hall_id,
            all_ranges.c.kind,
            type_coerce(func.range_agg(all_ranges.c.times), TSTZMULTIRANGE),
        ).group_by(all_ranges.c.hall_id, all_ranges.c.kind)
    ):
        by_hall[hall_id][kind] = [
            (r.lower, r.upper) for r in ranges if r.lower is not None and r.upper is not None
        ]
    return by_hall


def _windows(
    period: ReportingPeriod, hall: RowMapping, groups: dict[str, list[Bounds]]
) -> list[Bounds]:
    earliest = max(period.start_at, hall["operating_hours_since"])
    opens = opening_windows(
        earliest,
        period.end_at,
        period.timezone,
        hall["operating_open_minute"],
        hall["operating_duration_minutes"],
    )
    return _subtract(
        _merge(opens), _merge(groups.get("maintenance", []) + groups.get("closure", []))
    )


def hall_schedules(
    db: Session,
    hotel: Hotel,
    period: ReportingPeriod,
    query: HallScheduleQuery,
) -> HallScheduleResponse:
    halls, count = _hall_page(db, hotel, query)
    ids = [hall["hall_id"] for hall in halls]
    periods = _interval_groups(db, hotel, period, ids)
    events = hall_event_pages(db, hotel, period, ids, _ENTRY_CAP)
    items = []
    for hall in halls:
        groups = periods.get(hall["hall_id"], {})
        occupied = _merge(groups.get("effective", []) + groups.get("physical", []))
        blocked = _merge(occupied + groups.get("maintenance", []) + groups.get("closure", []))
        unblocked = _subtract([(period.start_at, period.end_at)], blocked)
        available = _subtract(_windows(period, hall, groups), occupied)
        basis = "configured"
        if hall["operating_hours_since"] > period.start_at:
            basis = "historical_schedule_unknown"
        if not hall["is_active"] or hall["operational_condition"] == "maintenance":
            basis = "hall_not_ready"
        entries = events[hall["hall_id"]]
        items.append(
            HallSchedule.model_validate(
                dict(hall)
                | {
                    "blocked_hours": _hours(blocked),
                    "blocked_intervals": [
                        Interval(start_at=a, end_at=b) for a, b in blocked[:_INTERVAL_CAP]
                    ],
                    "unblocked_intervals": [
                        Interval(start_at=a, end_at=b) for a, b in unblocked[:_INTERVAL_CAP]
                    ],
                    "available_intervals": [
                        Interval(start_at=a, end_at=b) for a, b in available[:_INTERVAL_CAP]
                    ],
                    "intervals_truncated": max(len(blocked), len(unblocked), len(available))
                    > _INTERVAL_CAP,
                    "availability_basis": basis,
                    "scheduled_entries": entries[:_ENTRY_CAP],
                    "entries_truncated": len(entries) > _ENTRY_CAP,
                }
            )
        )
    return HallScheduleResponse(
        period=period, items=items, total=count, limit=query.limit, offset=query.offset
    )


def utilisation(
    db: Session,
    hotel: Hotel,
    period: ReportingPeriod,
    query: HallScheduleQuery,
) -> UtilisationReport:
    halls, count = _hall_page(db, hotel, query)
    ids = [hall["hall_id"] for hall in halls]
    ranges = _interval_groups(db, hotel, period, ids)
    counts = (
        {
            hall_id: (n, incomplete, elapsed)
            for hall_id, n, incomplete, elapsed in db.execute(
                select(
                    Booking.hall_id,
                    func.count().filter(
                        Booking.status.in_(
                            (
                                BookingState.CONFIRMED,
                                BookingState.IN_PROGRESS,
                                BookingState.COMPLETED,
                            )
                        ),
                        Booking.start_at < period.end_at,
                        Booking.end_at > period.start_at,
                    ),
                    func.count().filter(
                        Booking.status == BookingState.IN_PROGRESS,
                        Booking.actual_start_at < period.end_at,
                        or_(
                            Booking.end_at <= period.as_of, literal(period.as_of > period.start_at)
                        ),
                    ),
                    func.sum(
                        func.extract(
                            "epoch",
                            func.least(Booking.end_at, period.end_at)
                            - func.greatest(Booking.start_at, period.start_at),
                        )
                    ).filter(
                        Booking.status.in_(
                            (
                                BookingState.CONFIRMED,
                                BookingState.IN_PROGRESS,
                                BookingState.COMPLETED,
                            )
                        ),
                        Booking.start_at < period.end_at,
                        Booking.end_at > period.start_at,
                    ),
                )
                .where(Booking.hotel_id == hotel.id, Booking.hall_id.in_(ids))
                .group_by(Booking.hall_id)
            )
        }
        if ids
        else {}
    )
    items = []
    for hall in halls:
        hall_id = hall["hall_id"]
        sets = ranges.get(hall_id, {})
        eligible = _windows(period, hall, sets)
        known = hall["operating_hours_since"] <= period.start_at
        denominator = _seconds(eligible) if known else Decimal(0)
        scheduled, effective, actual = (
            sets.get(name, []) for name in ("scheduled", "effective", "actual")
        )
        n, incomplete, elapsed = counts.get(hall_id, (0, 0, None))
        items.append(
            UtilisationItem.model_validate(
                dict(hall)
                | {
                    "scheduled_event_hours": _hours(scheduled),
                    "effective_event_hours": _hours(effective),
                    "actual_completed_hours": _hours(actual),
                    "maintenance_hours": _hours(sets.get("maintenance", [])),
                    "scheduled_booking_count": n,
                    "incomplete_actual_events": incomplete,
                    "average_clipped_event_hours": (
                        (Decimal(str(elapsed)) / n / 3600).quantize(
                            _HOURS_SCALE, rounding=ROUND_HALF_UP
                        )
                        if elapsed is not None
                        else None
                    ),
                    "eligible_operating_hours": _hours(eligible) if known else None,
                    "scheduled_utilisation_pct": _pct(scheduled, eligible, denominator),
                    "effective_utilisation_pct": _pct(effective, eligible, denominator),
                    "actual_utilisation_pct": _pct(actual, eligible, denominator)
                    if not incomplete
                    else None,
                }
            )
        )
    return UtilisationReport(
        period=period, items=items, total=count, limit=query.limit, offset=query.offset
    )
