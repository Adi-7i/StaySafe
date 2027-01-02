"""Atomic reservation, allocation, amendment, idempotency, and stay operations."""

import secrets
import uuid
from datetime import date
from decimal import Decimal

from fastapi import status
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from stayeasy.core.config import Settings, get_settings
from stayeasy.core.constants import (
    ACTIVE_ALLOCATION_STATUSES,
    AllocationStatus,
    BookingSource,
    BookingStatus,
    OperationalState,
    StayAssignmentStatus,
    StayStatus,
)
from stayeasy.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from stayeasy.core.money import quantize_money
from stayeasy.core.time import to_hotel_date, utc_now
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.audit.models import AuditLog
from stayeasy.modules.audit.service import record_audit
from stayeasy.modules.bookings.models import (
    Booking,
    BookingOccupant,
    RoomAllocation,
    Stay,
    StayRoomAssignment,
)
from stayeasy.modules.bookings.rules import (
    compute_expected_stay_amount,
    ensure_booking_transition,
)
from stayeasy.modules.bookings.schemas import (
    BookingCancelRequest,
    BookingCreate,
    BookingResponse,
    CheckInRequest,
    CheckOutRequest,
    OccupantInput,
    ReservationAmendRequest,
    ReservationHistoryEntry,
    RoomChangeRequest,
    StayExtendRequest,
)
from stayeasy.modules.guests.models import Guest
from stayeasy.modules.guests.rules import OccupantParticipant, validate_booking_occupants
from stayeasy.modules.hotel.models import Hotel, Room
from stayeasy.modules.payments.idempotency import compute_request_hash, verify_idempotency_match
from stayeasy.modules.payments.models import IdempotencyRecord
from stayeasy.modules.stays.service import (
    execute_check_in_in_session,
    execute_check_out_in_session,
    execute_extend_stay_in_session,
    execute_room_transfer_in_session,
)

_RESERVATION_IDEM_SCOPE = "reservation:create"


def _generate_booking_reference(check_in_date: date) -> str:
    # 32-bit random hex suffix backed by PostgreSQL UNIQUE constraint (no MAX()+1 races).
    suffix = secrets.token_hex(4).upper()
    return f"SE-{check_in_date.strftime('%Y%m%d')}-{suffix}"


def _clean_idempotency_key(raw_key: str | None) -> str | None:
    if raw_key is None:
        return None
    cleaned = raw_key.strip()
    if not cleaned:
        return None
    if len(cleaned) > 128:
        raise BadRequestError("Idempotency-Key must be at most 128 characters.")
    return cleaned


def _lookup_idempotency(
    db: Session,
    *,
    key: str,
    request_hash: str,
) -> IdempotencyRecord | None:
    existing = db.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.scope == _RESERVATION_IDEM_SCOPE,
            IdempotencyRecord.key == key,
        )
    )
    if existing is None:
        return None
    verify_idempotency_match(
        stored_hash=existing.request_hash,
        incoming_hash=request_hash,
        key=key,
    )
    return existing


def _load_booking(db: Session, booking_id: uuid.UUID, *, for_update: bool = False) -> Booking:
    stmt = (
        select(Booking)
        .options(
            selectinload(Booking.occupants),
            selectinload(Booking.allocations),
            selectinload(Booking.stay),
        )
        .where(Booking.id == booking_id)
        .execution_options(populate_existing=True)
    )
    booking = db.scalar(stmt.with_for_update() if for_update else stmt)
    if booking is None:
        raise NotFoundError("Reservation not found.")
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
    """Application-level overlap guard complementing PostgreSQL GiST exclusion constraint."""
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
            "Permission 'bookings.override_rate' is required to override room rates.",
            code="rate_override_forbidden",
        )
    return quantize_money(override_rate)


def create_reservation_idempotent(
    db: Session,
    *,
    payload: BookingCreate,
    actor: AuthenticatedActor,
    settings: Settings,
    idempotency_key: str | None = None,
) -> tuple[BookingResponse, bool]:
    """Atomically create an advance/direct/phone/walk-in reservation with idempotency.

    Handles concurrent duplicate ``Idempotency-Key`` submissions safely via the
    PostgreSQL unique constraint ``uq_idempotency_scope_key``.
    """
    key = _clean_idempotency_key(idempotency_key)
    req_hash = compute_request_hash(payload.model_dump(mode="json"))

    if key is not None:
        replay = _lookup_idempotency(db, key=key, request_hash=req_hash)
        if replay is not None:
            return BookingResponse.model_validate(replay.response_body), True

    try:
        booking = _create_booking_tx(
            db,
            payload=payload,
            actor=actor,
            settings=settings,
            idempotency_key=key,
            request_hash=req_hash,
        )
    except ConflictError as exc:
        db.rollback()
        if key is not None and exc.code == "room_allocation_conflict":
            replay = _lookup_idempotency(db, key=key, request_hash=req_hash)
            if replay is not None:
                return BookingResponse.model_validate(replay.response_body), True
        raise
    except IntegrityError as exc:
        db.rollback()
        sqlstate = getattr(getattr(exc, "orig", None), "sqlstate", None)
        if key is not None and sqlstate == "23505":
            replay = _lookup_idempotency(db, key=key, request_hash=req_hash)
            if replay is not None:
                return BookingResponse.model_validate(replay.response_body), True
        raise
    return BookingResponse.model_validate(booking), False


def create_booking(
    db: Session,
    *,
    payload: BookingCreate,
    actor: AuthenticatedActor,
    settings: Settings,
) -> Booking:
    """Backward-compatible wrapper returning ORM Booking instance."""
    return _create_booking_tx(
        db,
        payload=payload,
        actor=actor,
        settings=settings,
        idempotency_key=None,
        request_hash=None,
    )


def _create_booking_tx(
    db: Session,
    *,
    payload: BookingCreate,
    actor: AuthenticatedActor,
    settings: Settings,
    idempotency_key: str | None,
    request_hash: str | None,
) -> Booking:
    if payload.auto_check_in and not actor.has_permission(Permission.STAYS_CHECK_IN):
        raise ForbiddenError(
            "Permission 'stays.check_in' is required for automatic check-in.",
            code="insufficient_permissions",
        )
    guest = db.get(Guest, payload.primary_guest_id)
    if guest is None:
        raise NotFoundError("Primary guest not found.")
    if guest.is_archived:
        raise ConflictError(
            "Cannot create a reservation for an archived guest profile.",
            code="guest_archived",
        )

    room = _load_room_for_update(db, payload.room_id)
    if not room.is_active:
        raise ConflictError("Cannot book an inactive room.", code="room_inactive")
    hotel = db.get(Hotel, room.hotel_id)
    currency_code = hotel.currency_code if hotel is not None else settings.default_currency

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
    else:
        initial_status = BookingStatus.CONFIRMED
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
        currency_code=currency_code,
        expected_amount=expected_amount,
        external_reference=payload.external_reference.strip()
        if payload.external_reference
        else None,
        notes=payload.notes,
        confirmed_at=now if initial_status == BookingStatus.CONFIRMED else None,
        confirmed_by_id=actor.user_id if initial_status == BookingStatus.CONFIRMED else None,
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
        db.flush()
        stay_row = Stay(
            hotel_id=room.hotel_id,
            booking_id=booking.id,
            status=StayStatus.ACTIVE,
            actual_check_in_at=now,
            checked_in_by_id=actor.user_id,
            notes=payload.notes,
        )
        db.add(stay_row)
        db.flush()
        db.add(
            StayRoomAssignment(
                hotel_id=room.hotel_id,
                stay_id=stay_row.id,
                room_id=room.id,
                allocation_id=allocation.id,
                status=StayAssignmentStatus.ACTIVE,
                assigned_at=now,
                assigned_by_id=actor.user_id,
                change_reason="walk_in_auto_check_in",
            )
        )

    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="reservation.created",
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
            "currency_code": booking.currency_code,
            "expected_amount": booking.expected_amount,
            "auto_check_in": payload.auto_check_in,
            "multi_room_enabled": settings.allow_multi_room_bookings,
        },
    )

    loaded = _load_booking(db, booking.id)
    if idempotency_key is not None and request_hash is not None:
        resp_body = BookingResponse.model_validate(loaded).model_dump(mode="json")
        db.add(
            IdempotencyRecord(
                scope=_RESERVATION_IDEM_SCOPE,
                key=idempotency_key,
                request_hash=request_hash,
                response_status=status.HTTP_201_CREATED,
                response_body=resp_body,
                created_by_id=actor.user_id,
                created_at=now,
            )
        )
        db.flush()

    db.commit()
    return _load_booking(db, booking.id)


def amend_reservation(
    db: Session,
    *,
    booking_id: uuid.UUID,
    payload: ReservationAmendRequest,
    actor: AuthenticatedActor,
) -> Booking:
    """Atomically amend a pre-check-in reservation preserving allocation history."""
    booking = _load_booking(db, booking_id, for_update=True)
    if booking.status not in (BookingStatus.PENDING, BookingStatus.CONFIRMED):
        raise ConflictError(
            f"Only pre-check-in reservations can be amended (current status: "
            f"'{booking.status.value}').",
            code="invalid_booking_status",
        )
    alloc = _active_allocation(booking)
    if alloc is None:
        raise ConflictError("No active room allocation found to amend.")

    new_check_in = payload.check_in_date or booking.check_in_date
    new_check_out = payload.check_out_date or booking.check_out_date
    if new_check_out <= new_check_in:
        raise BadRequestError(
            "check_out_date must be strictly after check_in_date.",
            code="invalid_date_interval",
        )

    target_room_id = payload.room_id or alloc.room_id
    # Lock rooms in deterministic UUID order to prevent deadlocks during concurrent swaps.
    for rid in sorted({alloc.room_id, target_room_id}):
        _load_room_for_update(db, rid)
    target_room = _load_room_for_update(db, target_room_id)
    if not target_room.is_active:
        raise ConflictError("Target room is inactive.", code="room_inactive")

    new_guest_count = (
        payload.guest_count if payload.guest_count is not None else booking.guest_count
    )
    # Existing occupants must still fit when only the guest count or room changes.
    occupants: list[OccupantInput] | list[BookingOccupant] = (
        payload.occupants if payload.occupants is not None else booking.occupants
    )
    occ_inputs = [
        OccupantParticipant(
            guest_id=o.guest_id,
            full_name=o.full_name,
            is_primary=o.is_primary,
        )
        for o in occupants
    ]
    validate_booking_occupants(
        primary_guest_id=booking.primary_guest_id,
        guest_count=new_guest_count,
        room_capacity=target_room.effective_capacity,
        occupants=occ_inputs,
    )

    if payload.nightly_rate_override is not None:
        new_rate = _resolve_nightly_rate(
            room=target_room,
            override_rate=payload.nightly_rate_override,
            actor=actor,
        )
    else:
        new_rate = quantize_money(booking.agreed_nightly_rate)

    _check_room_conflict(
        db,
        room_id=target_room.id,
        start_date=new_check_in,
        end_date=new_check_out,
        exclude_allocation_id=alloc.id,
    )

    old_values = {
        "room_id": alloc.room_id,
        "check_in_date": booking.check_in_date,
        "check_out_date": booking.check_out_date,
        "guest_count": booking.guest_count,
        "agreed_nightly_rate": booking.agreed_nightly_rate,
        "expected_amount": booking.expected_amount,
    }

    now = utc_now()
    if target_room.id != alloc.room_id:
        alloc.status = AllocationStatus.RELEASED
        alloc.released_at = now
        alloc.release_reason = f"amended: {payload.reason.strip()}"[:200]
        db.flush()
        db.add(
            RoomAllocation(
                booking_id=booking.id,
                room_id=target_room.id,
                start_date=new_check_in,
                end_date=new_check_out,
                agreed_nightly_rate=new_rate,
                status=AllocationStatus.RESERVED,
                created_by_id=actor.user_id,
            )
        )
    else:
        alloc.start_date = new_check_in
        alloc.end_date = new_check_out
        alloc.agreed_nightly_rate = new_rate

    booking.check_in_date = new_check_in
    booking.check_out_date = new_check_out
    booking.guest_count = new_guest_count
    booking.agreed_nightly_rate = new_rate
    booking.expected_amount = compute_expected_stay_amount(
        nightly_rate=new_rate,
        check_in_date=new_check_in,
        check_out_date=new_check_out,
    )
    if "notes" in payload.model_fields_set:
        booking.notes = payload.notes
    if payload.occupants is not None:
        db.execute(delete(BookingOccupant).where(BookingOccupant.booking_id == booking.id))
        for occ in payload.occupants:
            db.add(
                BookingOccupant(
                    booking_id=booking.id,
                    guest_id=occ.guest_id,
                    full_name=occ.full_name.strip(),
                    is_primary=occ.is_primary,
                )
            )
        if not payload.occupants:
            # Match creation, where an empty list still names the primary guest.
            primary = db.get(Guest, booking.primary_guest_id)
            if primary is not None:
                db.add(
                    BookingOccupant(
                        booking_id=booking.id,
                        guest_id=primary.id,
                        full_name=primary.full_name,
                        is_primary=True,
                    )
                )

    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="reservation.amended",
        target_type="booking",
        target_id=booking.id,
        old_values=old_values,
        new_values={
            "room_id": target_room.id,
            "check_in_date": booking.check_in_date,
            "check_out_date": booking.check_out_date,
            "guest_count": booking.guest_count,
            "agreed_nightly_rate": booking.agreed_nightly_rate,
            "expected_amount": booking.expected_amount,
            "reason": payload.reason.strip(),
        },
    )
    db.commit()
    return _load_booking(db, booking.id)


def get_reservation_history(db: Session, *, booking_id: uuid.UUID) -> list[ReservationHistoryEntry]:
    _load_booking(db, booking_id)
    rows = list(
        db.scalars(
            select(AuditLog)
            .where(AuditLog.target_type == "booking", AuditLog.target_id == str(booking_id))
            .order_by(AuditLog.occurred_at.desc())
        ).all()
    )
    return [
        ReservationHistoryEntry(
            id=row.id,
            action=row.action,
            actor_id=row.actor_id,
            old_values=row.old_values,
            new_values=row.new_values,
            correlation_id=row.correlation_id,
            occurred_at=row.occurred_at,
        )
        for row in rows
    ]


def get_booking(db: Session, booking_id: uuid.UUID) -> Booking:
    return _load_booking(db, booking_id)


def list_bookings(
    db: Session,
    *,
    status_filter: BookingStatus | None = None,
    source_filter: BookingSource | None = None,
    guest_id: uuid.UUID | None = None,
    include_additional_occupant: bool = False,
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
    if source_filter is not None:
        conditions.append(Booking.source == source_filter)
    if guest_id is not None:
        primary_guest = Booking.primary_guest_id == guest_id
        conditions.append(
            or_(primary_guest, Booking.occupants.any(BookingOccupant.guest_id == guest_id))
            if include_additional_occupant
            else primary_guest
        )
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
        db.scalars(
            stmt.order_by(Booking.created_at.desc(), Booking.id).offset(offset).limit(limit)
        ).all()
    )
    return items, total


def confirm_booking(db: Session, *, booking_id: uuid.UUID, actor: AuthenticatedActor) -> Booking:
    booking = _load_booking(db, booking_id, for_update=True)
    ensure_booking_transition(booking.status, BookingStatus.CONFIRMED)
    now = utc_now()
    old_status = booking.status
    booking.status = BookingStatus.CONFIRMED
    booking.confirmed_at = now
    booking.confirmed_by_id = actor.user_id
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="reservation.confirmed",
        target_type="booking",
        target_id=booking.id,
        old_values={"status": old_status},
        new_values={"status": booking.status, "confirmed_at": now},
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
    booking = _load_booking(db, booking_id, for_update=True)
    ensure_booking_transition(booking.status, BookingStatus.CANCELLED)
    now = utc_now()
    old_status = booking.status
    booking.status = BookingStatus.CANCELLED
    booking.cancelled_reason = payload.reason.strip()
    booking.cancelled_at = now
    booking.cancelled_by_id = actor.user_id
    released_alloc_ids: list[str] = []
    for alloc in booking.allocations:
        if alloc.status in ACTIVE_ALLOCATION_STATUSES:
            alloc.status = AllocationStatus.CANCELLED
            alloc.released_at = now
            alloc.release_reason = "reservation_cancelled"
            released_alloc_ids.append(str(alloc.id))
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="reservation.cancelled",
        target_type="booking",
        target_id=booking.id,
        old_values={"status": old_status},
        new_values={
            "status": booking.status,
            "cancelled_reason": booking.cancelled_reason,
            "released_allocations": released_alloc_ids,
        },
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
    booking, _ = execute_check_in_in_session(
        db,
        booking_id=booking_id,
        notes=payload.notes,
        actor=actor,
        settings=get_settings(),
        require_confirmed=False,
    )
    return _load_booking(db, booking.id)


def check_out_booking(
    db: Session,
    *,
    booking_id: uuid.UUID,
    payload: CheckOutRequest,
    actor: AuthenticatedActor,
    settings: Settings,
) -> Booking:
    booking, _, _, _ = execute_check_out_in_session(
        db,
        booking_id=booking_id,
        notes=payload.notes,
        override_balance_check=payload.override_balance_check,
        override_reason=payload.override_reason,
        actor=actor,
        settings=settings,
    )
    return _load_booking(db, booking.id)


def extend_stay(
    db: Session,
    *,
    booking_id: uuid.UUID,
    payload: StayExtendRequest,
    actor: AuthenticatedActor,
) -> Booking:
    booking, _ = execute_extend_stay_in_session(
        db,
        booking_id=booking_id,
        new_check_out_date=payload.new_check_out_date,
        nightly_rate_override=payload.nightly_rate_override,
        reason="Booking extension",
        notes=payload.notes,
        actor=actor,
        settings=get_settings(),
        require_active_stay=False,
    )
    return _load_booking(db, booking.id)


def change_room(
    db: Session,
    *,
    booking_id: uuid.UUID,
    payload: RoomChangeRequest,
    actor: AuthenticatedActor,
) -> Booking:
    """Atomically release current room allocation and create new room allocation."""
    booking, _ = execute_room_transfer_in_session(
        db,
        booking_id=booking_id,
        new_room_id=payload.new_room_id,
        effective_date=payload.effective_date,
        nightly_rate_override=payload.nightly_rate_override,
        reason=payload.reason,
        actor=actor,
        settings=get_settings(),
        require_active_stay=False,
    )
    return _load_booking(db, booking.id)


def current_hotel_date(db: Session, settings: Settings) -> date:
    """Return today in the property's timezone, which settings only supply before setup."""
    timezone = db.scalar(select(Hotel.timezone).limit(1)) or settings.hotel_timezone
    return to_hotel_date(utc_now(), timezone)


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
