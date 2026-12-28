"""Service logic keeping operational state distinct from reservation availability."""

import uuid
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from stayeasy.core.config import Settings
from stayeasy.core.constants import (
    ACTIVE_ALLOCATION_STATUSES,
    BookingStatus,
    ClimateType,
    OperationalState,
    StayAssignmentStatus,
)
from stayeasy.core.exceptions import BadRequestError
from stayeasy.core.time import to_hotel_date, utc_now
from stayeasy.modules.availability.schemas import (
    AvailabilityResponse,
    AvailabilitySummaryResponse,
    AvailabilityTypeSummary,
    AvailableRoomItem,
    DashboardSummaryResponse,
)
from stayeasy.modules.bookings.models import Booking, RoomAllocation, StayRoomAssignment
from stayeasy.modules.hotel.models import Hotel, Room, RoomType


def check_availability(
    db: Session,
    *,
    check_in_date: date,
    check_out_date: date,
    floor_id: uuid.UUID | None = None,
    room_type_id: uuid.UUID | None = None,
    climate_type: ClimateType | None = None,
    min_capacity: int | None = None,
    only_ready: bool = False,
) -> AvailabilityResponse:
    """Return active rooms with date-based availability separate from operational state."""
    if check_out_date <= check_in_date:
        raise BadRequestError("check_out_date must be strictly after check_in_date.")

    room_stmt = (
        select(Room)
        .join(RoomType, Room.room_type_id == RoomType.id)
        .options(selectinload(Room.floor), selectinload(Room.room_type))
        .where(Room.is_active.is_(True), RoomType.is_active.is_(True))
    )
    if floor_id is not None:
        room_stmt = room_stmt.where(Room.floor_id == floor_id)
    if room_type_id is not None:
        room_stmt = room_stmt.where(Room.room_type_id == room_type_id)
    if climate_type is not None:
        room_stmt = room_stmt.where(RoomType.climate_type == climate_type)
    rooms = list(db.scalars(room_stmt.order_by(Room.room_number.asc())).all())

    if min_capacity is not None:
        rooms = [r for r in rooms if r.effective_capacity >= min_capacity]

    occupied_room_ids = set(
        db.scalars(
            select(RoomAllocation.room_id).where(
                RoomAllocation.status.in_(ACTIVE_ALLOCATION_STATUSES),
                RoomAllocation.start_date < check_out_date,
                RoomAllocation.end_date > check_in_date,
            )
        ).all()
    )

    items: list[AvailableRoomItem] = []
    available_count = 0
    for room in rooms:
        is_free = room.id not in occupied_room_ids
        if only_ready and room.operational_state != OperationalState.READY:
            continue
        if is_free:
            available_count += 1
        items.append(
            AvailableRoomItem(
                room_id=room.id,
                room_number=room.room_number,
                floor_id=room.floor_id,
                floor_number=room.floor.floor_number,
                room_type_id=room.room_type_id,
                room_type_code=room.room_type.code,
                room_type_name=room.room_type.name,
                climate_type=room.climate_type,
                effective_capacity=room.effective_capacity,
                effective_base_rate=room.effective_base_rate,
                operational_state=room.operational_state,
                is_date_available=is_free,
            )
        )

    return AvailabilityResponse(
        check_in_date=check_in_date,
        check_out_date=check_out_date,
        total_active_rooms=len(rooms),
        available_count=available_count,
        rooms=items,
    )


def get_availability_summary(
    db: Session,
    *,
    check_in_date: date,
    check_out_date: date,
) -> AvailabilitySummaryResponse:
    """Summarize date-window availability counts grouped by room type."""
    avail = check_availability(db, check_in_date=check_in_date, check_out_date=check_out_date)
    by_type: dict[str, tuple[str, ClimateType, int, int]] = defaultdict(
        lambda: ("", ClimateType.NON_AC, 0, 0)
    )
    ready_available = 0
    for room in avail.rooms:
        _, _, tot, free = by_type[room.room_type_code]
        by_type[room.room_type_code] = (
            room.room_type_name,
            room.climate_type,
            tot + 1,
            free + (1 if room.is_date_available else 0),
        )
        if room.is_date_available and room.operational_state == OperationalState.READY:
            ready_available += 1

    type_items = [
        AvailabilityTypeSummary(
            room_type_code=code,
            room_type_name=name,
            climate_type=climate,
            total_active=tot,
            available=free,
            blocked=tot - free,
        )
        for code, (name, climate, tot, free) in sorted(by_type.items())
    ]

    return AvailabilitySummaryResponse(
        check_in_date=check_in_date,
        check_out_date=check_out_date,
        total_active_rooms=avail.total_active_rooms,
        available_rooms=avail.available_count,
        blocked_rooms=avail.total_active_rooms - avail.available_count,
        ready_available_rooms=ready_available,
        by_room_type=type_items,
    )


def get_dashboard_summary(
    db: Session,
    *,
    settings: Settings,
    target_date: date | None = None,
) -> DashboardSummaryResponse:
    """Compute polling-friendly room operational & occupancy overview."""
    now = utc_now()
    timezone = db.scalar(select(Hotel.timezone)) or settings.hotel_timezone
    hotel_date = target_date or to_hotel_date(now, timezone)
    tomorrow = hotel_date + timedelta(days=1)

    rooms = list(db.scalars(select(Room)).all())
    active_rooms = [r for r in rooms if r.is_active]
    inactive_count = len(rooms) - len(active_rooms)

    ready_ids = {r.id for r in active_rooms if r.operational_state == OperationalState.READY}
    cleaning_count = sum(
        1 for r in active_rooms if r.operational_state == OperationalState.CLEANING
    )
    maintenance_count = sum(
        1 for r in active_rooms if r.operational_state == OperationalState.MAINTENANCE
    )

    allocated_tonight_ids = set(
        db.scalars(
            select(RoomAllocation.room_id).where(
                RoomAllocation.status.in_(ACTIVE_ALLOCATION_STATUSES),
                RoomAllocation.start_date < tomorrow,
                RoomAllocation.end_date > hotel_date,
            )
        ).all()
    )
    occupied_ids = set(
        db.scalars(
            select(StayRoomAssignment.room_id)
            .join(Room, Room.id == StayRoomAssignment.room_id)
            .where(StayRoomAssignment.status == StayAssignmentStatus.ACTIVE, Room.is_active)
        )
    )
    arrivals_today = (
        db.scalar(
            select(func.count(Booking.id)).where(
                Booking.check_in_date == hotel_date,
                Booking.status.in_((BookingStatus.PENDING, BookingStatus.CONFIRMED)),
            )
        )
        or 0
    )
    departures_today = (
        db.scalar(
            select(func.count(Booking.id)).where(
                Booking.check_out_date == hotel_date,
                Booking.status == BookingStatus.CHECKED_IN,
            )
        )
        or 0
    )

    return DashboardSummaryResponse(
        as_of=now,
        hotel_date=hotel_date,
        total_rooms=len(rooms),
        active_rooms=len(active_rooms),
        inactive_rooms=inactive_count,
        operational_ready=len(ready_ids),
        operational_cleaning=cleaning_count,
        operational_maintenance=maintenance_count,
        occupied_tonight=len(occupied_ids),
        reserved_arrivals_today=arrivals_today,
        expected_departures_today=departures_today,
        unallocated_ready_rooms=len(ready_ids - allocated_tonight_ids - occupied_ids),
    )
