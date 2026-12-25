"""Atomic booking, allocation, and stay lifecycle service operations."""

import secrets
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session, selectinload

from stayeasy.core.config import Settings
from stayeasy.core.constants import (
    ACTIVE_ALLOCATION_STATUSES,
    AllocationStatus,
    BookingSource,
    BookingStatus,
    OperationalState,
    StayStatus,
)
from stayeasy.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from stayeasy.core.money import quantize_money
from stayeasy.core.time import nights_between, utc_now
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.audit.service import record_audit
from stayeasy.modules.bookings.models import Booking, BookingOccupant, RoomAllocation, Stay
from stayeasy.modules.bookings.rules import (
    compute_expected_stay_amount,
    ensure_booking_transition,
)
from stayeasy.modules.bookings.schemas import (
    BookingCancelRequest,
    BookingCreate,
    CheckInRequest,
    CheckOutRequest,
    RoomChangeRequest,
    StayExtendRequest,
)
from stayeasy.modules.guests.models import Guest
from stayeasy.modules.guests.rules import OccupantParticipant, validate_booking_occupants
from stayeasy.modules.hotel.models import Room
from stayeasy.modules.payments.balance import LedgerEntrySummary, calculate_balance
from stayeasy.modules.payments.models import Payment


def _generate_booking_reference(check_in_date: date) -> str:
    suffix = secrets.token_hex(3).upper()
    return f"SE-{check_in_date.strftime('%Y%m%d')}-{suffix}"


def _load_booking(db: Session, booking_id: uuid.UUID) -> Booking:
    stmt = (
        select(Booking)
        .options(
            selectinload(Booking.occupants),
            selectinload(Booking.allocations),
            selectinload(Booking.stay),
        )
        .where(Booking.id == booking_id)
    )
    booking = db.scalar(stmt)
    if booking is None:
        raise NotFoundError("Booking not found.")
    return booking


def _load_room_for_update(db: Session, room_id: uuid.UUID) -> Room:
    room = db.scalar(
        select(Room)
        .options(selectinload(Room.room_type), selectinload(Room.floor))
        .where(Room.id == room_id)
        .with_for_update()
    )
    if room is None:
        raise NotFoundError("Room not found.")
    return room


def _check_room_conflict(
    db: Session,
    *,
    room_id: uuid.UUID,
    start_date: date,
    end_date: date,
    exclude_allocation_id: uuid.UUID | None = None,
) -> None:
    """Application-level overlap guard complementing PostgreSQL exclusion constraint."""
    stmt = select(RoomAllocation.id).where(
        RoomAllocation.room_id == room_id,
        RoomAllocation.status.in_(ACTIVE_ALLOCATION_STATUSES),
        RoomAllocation.start_date < end_date,
        RoomAllocation.end_date > start_date,
    )
    if exclude_allocation_id is not None:
        stmt = stmt.where(RoomAllocation.id != exclude_allocation_id)
    if db.scalar(stmt.limit(1)) is not None:
        raise ConflictError(
            "The selected room is already allocated for overlapping dates.",
            code="room_allocation_conflict",
        )


def _active_allocation(booking: Booking) -> RoomAllocation | None:
    for alloc in booking.allocations:
        if alloc.status in ACTIVE_ALLOCATION_STATUSES:
            return alloc
    return None


def _get_booking_balance(db: Session, booking: Booking) -> Decimal:
    rows = db.execute(
        select(Payment.payment_type, Payment.amount).where(Payment.booking_id == booking.id)
    ).all()
    summaries = [LedgerEntrySummary(payment_type=row[0], amount=row[1]) for row in rows]
    return calculate_balance(booking.expected_amount, summaries).outstanding_balance


def _resolve_nightly_rate(
    *,
    room: Room,
    override_rate: Decimal | None,
    actor: AuthenticatedActor,
) -> Decimal:
    if override_rate is None:
        return quantize_money(room.effective_base_rate)
    if not actor.has_permission(Permission.BOOKINGS_OVERRIDE_RATE):
        raise ForbiddenError(
            "Permission 'bookings:override_rate' is required to override room rates.",
            code="rate_override_forbidden",
        )
    return quantize_money(override_rate)


def create_booking(
    db: Session,
    *,
    payload: BookingCreate,
    actor: AuthenticatedActor,
    settings: Settings,
) -> Booking:
    """Atomically create a reservation or walk-in with initial room allocation."""
    guest = db.get(Guest, payload.primary_guest_id)
    if guest is None:
        raise NotFoundError("Primary guest not found.")

    room = _load_room_for_update(db, payload.room_id)
    if not room.is_active:
        raise ConflictError("Cannot book an inactive room.", code="room_inactive")
    validate_booking_occupants(
        primary_guest_id=guest.id,
        guest_count=payload.guest_count,
        room_capacity=room.effective_capacity,
        occupants=[
            OccupantParticipant(
                guest_id=occ.guest_id,
                full_name=occ.full_name,
                is_primary=occ.is_primary,
            )
            for occ in payload.occupants
        ],
    )
    if payload.auto_check_in and room.operational_state != OperationalState.READY:
        raise ConflictError(
            f"Room is currently '{room.operational_state.value}' and not ready for check-in.",
            code="room_not_ready",
        )

    nightly_rate = _resolve_nightly_rate(
        room=room,
        override_rate=payload.nightly_rate_override,
        actor=actor,
    )
    _check_room_conflict(
        db,
        room_id=room.id,
        start_date=payload.check_in_date,
        end_date=payload.check_out_date,
    )

    expected_amount = compute_expected_stay_amount(
        nightly_rate=nightly_rate,
        check_in_date=payload.check_in_date,
        check_out_date=payload.check_out_date,
    )
    now = utc_now()
    if payload.auto_check_in:
        initial_status = BookingStatus.CHECKED_IN
        alloc_status = AllocationStatus.OCCUPIED
    elif payload.source == BookingSource.WALK_IN:
        initial_status = BookingStatus.CONFIRMED
        alloc_status = AllocationStatus.RESERVED
    else:
        initial_status = BookingStatus.PENDING
        alloc_status = AllocationStatus.RESERVED

    booking = Booking(
        hotel_id=room.hotel_id,
        booking_reference=_generate_booking_reference(payload.check_in_date),
        primary_guest_id=guest.id,
        source=payload.source,
        status=initial_status,
        check_in_date=payload.check_in_date,
        check_out_date=payload.check_out_date,
        guest_count=payload.guest_count,
        agreed_nightly_rate=nightly_rate,
        expected_amount=expected_amount,
        notes=payload.notes,
        created_by_id=actor.user_id,
    )
    db.add(booking)
    db.flush()

    if payload.occupants:
        for occ in payload.occupants:
            db.add(
                BookingOccupant(
                    booking_id=booking.id,
                    guest_id=occ.guest_id,
                    full_name=occ.full_name.strip(),
                    is_primary=occ.is_primary,
                )
            )
    else:
        db.add(
            BookingOccupant(
                booking_id=booking.id,
                guest_id=guest.id,
                full_name=guest.full_name,
                is_primary=True,
            )
        )

    allocation = RoomAllocation(
        booking_id=booking.id,
        room_id=room.id,
        start_date=payload.check_in_date,
        end_date=payload.check_out_date,
        agreed_nightly_rate=nightly_rate,
        status=alloc_status,
        created_by_id=actor.user_id,
    )
    db.add(allocation)

    if payload.auto_check_in:
        db.add(
            Stay(
                booking_id=booking.id,
                status=StayStatus.ACTIVE,
                actual_check_in_at=now,
                checked_in_by_id=actor.user_id,
                notes=payload.notes,
            )
        )

    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="booking.created",
        target_type="booking",
        target_id=booking.id,
        new_values={
            "booking_reference": booking.booking_reference,
            "source": booking.source,
            "status": booking.status,
            "room_id": room.id,
            "check_in_date": booking.check_in_date,
            "check_out_date": booking.check_out_date,
            "agreed_nightly_rate": booking.agreed_nightly_rate,
            "expected_amount": booking.expected_amount,
            "auto_check_in": payload.auto_check_in,
            "multi_room_enabled": settings.allow_multi_room_bookings,
        },
    )
    db.commit()
    return _load_booking(db, booking.id)


def get_booking(db: Session, booking_id: uuid.UUID) -> Booking:
    return _load_booking(db, booking_id)


def list_bookings(
    db: Session,
    *,
    status_filter: BookingStatus | None = None,
    guest_id: uuid.UUID | None = None,
    reference: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Booking], int]:
    stmt = select(Booking).options(
        selectinload(Booking.occupants),
        selectinload(Booking.allocations),
        selectinload(Booking.stay),
    )
    count_stmt = select(func.count(Booking.id))
    conditions = []
    if status_filter is not None:
        conditions.append(Booking.status == status_filter)
    if guest_id is not None:
        conditions.append(Booking.primary_guest_id == guest_id)
    if reference and reference.strip():
        conditions.append(Booking.booking_reference.ilike(f"%{reference.strip()}%"))
    if from_date is not None:
        conditions.append(Booking.check_out_date > from_date)
    if to_date is not None:
        conditions.append(Booking.check_in_date < to_date)
    if conditions:
        predicate = and_(*conditions)
        stmt = stmt.where(predicate)
        count_stmt = count_stmt.where(predicate)
    total = db.scalar(count_stmt) or 0
    items = list(
        db.scalars(stmt.order_by(Booking.created_at.desc()).offset(offset).limit(limit)).all()
    )
    return items, total


def confirm_booking(db: Session, *, booking_id: uuid.UUID, actor: AuthenticatedActor) -> Booking:
    booking = _load_booking(db, booking_id)
    ensure_booking_transition(booking.status, BookingStatus.CONFIRMED)
    old_status = booking.status
    booking.status = BookingStatus.CONFIRMED
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="booking.confirmed",
        target_type="booking",
        target_id=booking.id,
        old_values={"status": old_status},
        new_values={"status": booking.status},
    )
    db.commit()
    return _load_booking(db, booking.id)


def cancel_booking(
    db: Session,
    *,
    booking_id: uuid.UUID,
    payload: BookingCancelRequest,
    actor: AuthenticatedActor,
) -> Booking:
    booking = _load_booking(db, booking_id)
    ensure_booking_transition(booking.status, BookingStatus.CANCELLED)
    now = utc_now()
    old_status = booking.status
    booking.status = BookingStatus.CANCELLED
    booking.cancelled_reason = payload.reason.strip()
    booking.cancelled_at = now
    for alloc in booking.allocations:
        if alloc.status in ACTIVE_ALLOCATION_STATUSES:
            alloc.status = AllocationStatus.CANCELLED
            alloc.released_at = now
            alloc.release_reason = "booking_cancelled"
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="booking.cancelled",
        target_type="booking",
        target_id=booking.id,
        old_values={"status": old_status},
        new_values={"status": booking.status, "cancelled_reason": booking.cancelled_reason},
    )
    db.commit()
    return _load_booking(db, booking.id)


def check_in_booking(
    db: Session,
    *,
    booking_id: uuid.UUID,
    payload: CheckInRequest,
    actor: AuthenticatedActor,
) -> Booking:
    booking = _load_booking(db, booking_id)
    ensure_booking_transition(booking.status, BookingStatus.CHECKED_IN)
    alloc = _active_allocation(booking)
    if alloc is None:
        raise ConflictError("No active room allocation found for this booking.")
    room = _load_room_for_update(db, alloc.room_id)
    if not room.is_active:
        raise ConflictError("Cannot check in to an inactive room.", code="room_inactive")
    if room.operational_state != OperationalState.READY:
        raise ConflictError(
            f"Room is currently '{room.operational_state.value}' and not ready for check-in.",
            code="room_not_ready",
        )

    now = utc_now()
    old_status = booking.status
    booking.status = BookingStatus.CHECKED_IN
    alloc.status = AllocationStatus.OCCUPIED
    stay = Stay(
        booking_id=booking.id,
        status=StayStatus.ACTIVE,
        actual_check_in_at=now,
        checked_in_by_id=actor.user_id,
        notes=payload.notes,
    )
    db.add(stay)
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="stay.checked_in",
        target_type="booking",
        target_id=booking.id,
        old_values={"status": old_status},
        new_values={
            "status": booking.status,
            "room_id": room.id,
            "actual_check_in_at": now,
        },
    )
    db.commit()
    return _load_booking(db, booking.id)


def check_out_booking(
    db: Session,
    *,
    booking_id: uuid.UUID,
    payload: CheckOutRequest,
    actor: AuthenticatedActor,
    settings: Settings,
) -> Booking:
    booking = _load_booking(db, booking_id)
    ensure_booking_transition(booking.status, BookingStatus.CHECKED_OUT)
    outstanding = _get_booking_balance(db, booking)
    if outstanding > Decimal("0.00") and not settings.allow_checkout_with_balance:
        if not payload.override_balance_check:
            raise ConflictError(
                f"Cannot check out with outstanding balance of {outstanding}.",
                code="outstanding_balance",
                details={"outstanding_balance": str(outstanding)},
            )
        if not actor.has_permission(Permission.STAYS_FORCE_CHECK_OUT):
            raise ForbiddenError(
                "Permission 'stays:force_check_out' is required to override balance check.",
                code="force_checkout_forbidden",
            )

    now = utc_now()
    booking.status = BookingStatus.CHECKED_OUT
    if booking.stay is not None:
        booking.stay.status = StayStatus.COMPLETED
        booking.stay.actual_check_out_at = now
        booking.stay.checked_out_by_id = actor.user_id
        if payload.notes:
            booking.stay.notes = payload.notes

    rooms_moved_to_cleaning: list[str] = []
    for alloc in booking.allocations:
        if alloc.status in ACTIVE_ALLOCATION_STATUSES:
            alloc.status = AllocationStatus.RELEASED
            alloc.released_at = now
            alloc.release_reason = "checkout"
            room = _load_room_for_update(db, alloc.room_id)
            room.operational_state = OperationalState.CLEANING
            rooms_moved_to_cleaning.append(str(room.id))

    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="stay.checked_out",
        target_type="booking",
        target_id=booking.id,
        old_values={"status": BookingStatus.CHECKED_IN},
        new_values={
            "status": booking.status,
            "actual_check_out_at": now,
            "outstanding_balance": outstanding,
            "rooms_moved_to_cleaning": rooms_moved_to_cleaning,
        },
    )
    db.commit()
    return _load_booking(db, booking.id)


def extend_stay(
    db: Session,
    *,
    booking_id: uuid.UUID,
    payload: StayExtendRequest,
    actor: AuthenticatedActor,
) -> Booking:
    booking = _load_booking(db, booking_id)
    if booking.status not in (BookingStatus.CONFIRMED, BookingStatus.CHECKED_IN):
        raise ConflictError(
            f"Cannot extend booking in status '{booking.status.value}'.",
            code="invalid_booking_status",
        )
    if payload.new_check_out_date <= booking.check_out_date:
        raise BadRequestError(
            "new_check_out_date must be strictly after the current check_out_date.",
            code="invalid_extension_date",
        )
    alloc = _active_allocation(booking)
    if alloc is None:
        raise ConflictError("No active room allocation found to extend.")

    room = _load_room_for_update(db, alloc.room_id)
    _check_room_conflict(
        db,
        room_id=room.id,
        start_date=booking.check_out_date,
        end_date=payload.new_check_out_date,
        exclude_allocation_id=alloc.id,
    )

    extra_rate = (
        payload.nightly_rate_override
        if payload.nightly_rate_override is not None
        else booking.agreed_nightly_rate
    )
    if payload.nightly_rate_override is not None and not actor.has_permission(
        Permission.BOOKINGS_OVERRIDE_RATE
    ):
        raise ForbiddenError(
            "Permission 'bookings:override_rate' is required to override extension rate.",
            code="rate_override_forbidden",
        )

    extra_nights = nights_between(booking.check_out_date, payload.new_check_out_date)
    old_values = {
        "check_out_date": booking.check_out_date,
        "expected_amount": booking.expected_amount,
    }
    booking.check_out_date = payload.new_check_out_date
    alloc.end_date = payload.new_check_out_date
    booking.expected_amount = quantize_money(
        booking.expected_amount + (quantize_money(extra_rate) * Decimal(extra_nights))
    )
    if payload.notes:
        booking.notes = payload.notes
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="stay.extended",
        target_type="booking",
        target_id=booking.id,
        old_values=old_values,
        new_values={
            "check_out_date": booking.check_out_date,
            "expected_amount": booking.expected_amount,
            "extension_rate": extra_rate,
        },
    )
    db.commit()
    return _load_booking(db, booking.id)


def change_room(
    db: Session,
    *,
    booking_id: uuid.UUID,
    payload: RoomChangeRequest,
    actor: AuthenticatedActor,
) -> Booking:
    """Atomically release current room allocation and create new room allocation."""
    booking = _load_booking(db, booking_id)
    if booking.status not in (
        BookingStatus.PENDING,
        BookingStatus.CONFIRMED,
        BookingStatus.CHECKED_IN,
    ):
        raise ConflictError(
            f"Cannot change room for booking in status '{booking.status.value}'.",
            code="invalid_booking_status",
        )
    alloc = _active_allocation(booking)
    if alloc is None:
        raise ConflictError("No active room allocation found to change.")
    if alloc.room_id == payload.new_room_id:
        raise BadRequestError("New room must be different from the current room.")
    if not (alloc.start_date <= payload.effective_date < alloc.end_date):
        raise BadRequestError(
            "effective_date must fall within the current allocation [start_date, end_date)."
        )

    new_room = _load_room_for_update(db, payload.new_room_id)
    if not new_room.is_active:
        raise ConflictError("Target room is inactive.", code="room_inactive")
    if booking.guest_count > new_room.effective_capacity:
        raise BadRequestError(
            f"Guest count ({booking.guest_count}) exceeds target room capacity "
            f"({new_room.effective_capacity}).",
            code="capacity_exceeded",
        )
    if (
        booking.status == BookingStatus.CHECKED_IN
        and new_room.operational_state != OperationalState.READY
    ):
        raise ConflictError(
            f"Target room is '{new_room.operational_state.value}' and not ready.",
            code="room_not_ready",
        )

    _check_room_conflict(
        db,
        room_id=new_room.id,
        start_date=payload.effective_date,
        end_date=alloc.end_date,
    )

    new_rate = _resolve_nightly_rate(
        room=new_room,
        override_rate=payload.nightly_rate_override,
        actor=actor,
    )
    if payload.nightly_rate_override is None:
        # Preserve original agreed rate unless explicitly overridden with permission.
        new_rate = quantize_money(alloc.agreed_nightly_rate)

    now = utc_now()
    old_room_id = alloc.room_id
    end_date = alloc.end_date
    alloc.status = AllocationStatus.RELEASED
    alloc.released_at = now
    alloc.release_reason = payload.reason.strip()
    if payload.effective_date > alloc.start_date:
        alloc.end_date = payload.effective_date

    new_alloc = RoomAllocation(
        booking_id=booking.id,
        room_id=new_room.id,
        start_date=payload.effective_date,
        end_date=end_date,
        agreed_nightly_rate=new_rate,
        status=(
            AllocationStatus.OCCUPIED
            if booking.status == BookingStatus.CHECKED_IN
            else AllocationStatus.RESERVED
        ),
        created_by_id=actor.user_id,
    )
    db.add(new_alloc)

    if booking.status == BookingStatus.CHECKED_IN:
        old_room = _load_room_for_update(db, old_room_id)
        old_room.operational_state = OperationalState.CLEANING

    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="stay.room_changed",
        target_type="booking",
        target_id=booking.id,
        old_values={"room_id": old_room_id},
        new_values={
            "room_id": new_room.id,
            "effective_date": payload.effective_date,
            "reason": payload.reason.strip(),
            "new_allocation_id": new_alloc.id,
        },
    )
    db.commit()
    return _load_booking(db, booking.id)


def list_arrivals(db: Session, *, target_date: date) -> list[Booking]:
    stmt = (
        select(Booking)
        .options(
            selectinload(Booking.occupants),
            selectinload(Booking.allocations),
            selectinload(Booking.stay),
        )
        .where(
            Booking.check_in_date == target_date,
            Booking.status.in_((BookingStatus.PENDING, BookingStatus.CONFIRMED)),
        )
        .order_by(Booking.booking_reference.asc())
    )
    return list(db.scalars(stmt).all())


def list_departures(db: Session, *, target_date: date) -> list[Booking]:
    stmt = (
        select(Booking)
        .options(
            selectinload(Booking.occupants),
            selectinload(Booking.allocations),
            selectinload(Booking.stay),
        )
        .where(
            Booking.check_out_date == target_date,
            Booking.status == BookingStatus.CHECKED_IN,
        )
        .order_by(Booking.booking_reference.asc())
    )
    return list(db.scalars(stmt).all())
