"""Transactional stay lifecycle, walk-in check-in, transfer, checkout, and operations.

All critical state changes execute atomically in a single PostgreSQL transaction
using deterministic room-row lock ordering, partial unique active-occupancy indexes,
Phase 07 GiST allocation overlap protection, and shared idempotency records.
"""

import secrets
import uuid
from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from stayeasy.core.config import Settings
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
from stayeasy.core.logging import correlation_id_var
from stayeasy.core.money import quantize_money, stored_money
from stayeasy.core.time import nights_between, to_hotel_date, utc_now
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
from stayeasy.modules.bookings.schemas import AllocationResponse, OccupantResponse
from stayeasy.modules.guests.models import Guest
from stayeasy.modules.guests.rules import (
    OccupantParticipant,
    mask_document_reference,
    normalize_email_address,
    normalize_guest_name,
    normalize_phone_number,
    validate_booking_occupants,
)
from stayeasy.modules.hotel.models import Hotel, Room, RoomOperationalConditionHistory
from stayeasy.modules.payments.idempotency import compute_request_hash, find_operation_replay
from stayeasy.modules.payments.models import IdempotencyRecord
from stayeasy.modules.stays.payment_port import (
    BalanceLookupResult,
    PaymentBalanceProvider,
    SqlAlchemyPaymentBalanceProvider,
    evaluate_checkout_balance_policy,
)
from stayeasy.modules.stays.schemas import (
    ActualDepartureItem,
    InHouseGuestItem,
    OperationsArrivalsResponse,
    OperationsDeparturesResponse,
    OperationsOccupancyResponse,
    PlannedArrivalItem,
    ReservationCheckInRequest,
    RoomOccupancyItem,
    StayCheckOutRequest,
    StayCheckOutResponse,
    StayDetailResponse,
    StayExtensionRequest,
    StayGuestSummary,
    StayHistoryEntry,
    StayRoomAssignmentResponse,
    StayRoomTransferRequest,
    WalkInCheckInRequest,
)

_SCOPE_CHECK_IN = "stay:check_in"
_SCOPE_WALK_IN = "stay:walk_in"
_SCOPE_EXTEND = "stay:extend"
_SCOPE_TRANSFER = "stay:transfer_room"
_SCOPE_CHECK_OUT = "stay:check_out"

_DEFAULT_BALANCE_PROVIDER = SqlAlchemyPaymentBalanceProvider()


def generate_booking_reference(check_in_date: date) -> str:
    """Generate unique human-readable booking reference backed by DB UNIQUE constraint."""
    return f"SE-{check_in_date.strftime('%Y%m%d')}-{secrets.token_hex(4).upper()}"


def _clean_idempotency_key(raw_key: str | None) -> str | None:
    if raw_key is None:
        return None
    cleaned = raw_key.strip()
    if not cleaned:
        return None
    if len(cleaned) > 128:
        raise BadRequestError("Idempotency-Key must be at most 128 characters.")
    return cleaned


def _store_idempotency(
    db: Session,
    *,
    scope: str,
    key: str | None,
    request_hash: str | None,
    status_code: int,
    response_body: dict[str, object],
    actor_id: uuid.UUID,
    created_at: datetime,
) -> None:
    if key is None or request_hash is None:
        return
    db.add(
        IdempotencyRecord(
            scope=scope,
            key=key,
            request_hash=request_hash,
            response_status=status_code,
            response_body=response_body,
            created_by_id=actor_id,
            created_at=created_at,
        )
    )
    db.flush()


def _execute_idempotent[T](
    db: Session,
    *,
    scope: str,
    idempotency_key: str | None,
    hash_payload: dict[str, object],
    replay_factory: Callable[[dict[str, Any]], T],
    action: Callable[[str | None, str | None], T],
) -> tuple[T, bool]:
    key = _clean_idempotency_key(idempotency_key)
    req_hash = compute_request_hash(hash_payload)
    if key is not None:
        existing = find_operation_replay(db, scope=scope, key=key, request_hash=req_hash)
        if existing is not None:
            return replay_factory(existing.response_body), True
    try:
        result = action(key, req_hash)
    except ConflictError as exc:
        db.rollback()
        if key is not None and exc.code in (
            "room_allocation_conflict",
            "room_currently_occupied",
            "stay_already_active",
            "invalid_booking_transition",
            "invalid_stay_status",
        ):
            replay = find_operation_replay(db, scope=scope, key=key, request_hash=req_hash)
            if replay is not None:
                return replay_factory(replay.response_body), True
        raise
    except IntegrityError as exc:
        db.rollback()
        sqlstate = getattr(getattr(exc, "orig", None), "sqlstate", None)
        if key is not None and sqlstate == "23505":
            replay = find_operation_replay(db, scope=scope, key=key, request_hash=req_hash)
            if replay is not None:
                return replay_factory(replay.response_body), True
        raise
    return result, False


def _resolve_hotel_timezone(db: Session, settings: Settings) -> tuple[uuid.UUID | None, str]:
    row = db.execute(select(Hotel.id, Hotel.timezone).limit(1)).first()
    if row is None:
        return None, settings.hotel_timezone
    return row[0], str(row[1])


def _hotel_day_bounds_utc(target_date: date, tz_name: str) -> tuple[datetime, datetime]:
    tz = ZoneInfo(tz_name)
    start_local = datetime(target_date.year, target_date.month, target_date.day, tzinfo=tz)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(ZoneInfo("UTC")), end_local.astimezone(ZoneInfo("UTC"))


def _lock_room(db: Session, room_id: uuid.UUID) -> Room:
    room = db.scalar(
        select(Room)
        .options(selectinload(Room.floor), selectinload(Room.room_type))
        .where(Room.id == room_id)
        .with_for_update()
    )
    if room is None:
        raise NotFoundError("Room not found.")
    return room


def _lock_rooms_ordered(db: Session, room_ids: set[uuid.UUID]) -> dict[uuid.UUID, Room]:
    """Lock rooms in deterministic sorted UUID order to prevent AB/BA deadlocks."""
    locked: dict[uuid.UUID, Room] = {}
    for rid in sorted(room_ids):
        locked[rid] = _lock_room(db, rid)
    return locked


def _load_booking_for_update(db: Session, booking_id: uuid.UUID) -> Booking:
    stmt = (
        select(Booking)
        .options(
            selectinload(Booking.occupants),
            selectinload(Booking.allocations),
            selectinload(Booking.stay).selectinload(Stay.room_assignments),
        )
        .where(Booking.id == booking_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    booking = db.scalar(stmt)
    if booking is None:
        raise NotFoundError("Reservation not found.")
    return booking


def _load_stay_for_update(db: Session, stay_id: uuid.UUID) -> Stay:
    stmt = (
        select(Stay)
        .options(
            selectinload(Stay.room_assignments),
            selectinload(Stay.booking).selectinload(Booking.occupants),
            selectinload(Stay.booking).selectinload(Booking.allocations),
        )
        .where(Stay.id == stay_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    stay = db.scalar(stmt)
    if stay is None:
        raise NotFoundError("Stay not found.")
    return stay


def _load_stay(db: Session, stay_id: uuid.UUID) -> Stay:
    stmt = (
        select(Stay)
        .options(
            selectinload(Stay.room_assignments),
            selectinload(Stay.booking).selectinload(Booking.occupants),
            selectinload(Stay.booking).selectinload(Booking.allocations),
        )
        .where(Stay.id == stay_id)
        .execution_options(populate_existing=True)
    )
    stay = db.scalar(stmt)
    if stay is None:
        raise NotFoundError("Stay not found.")
    return stay


def _active_allocation(booking: Booking) -> RoomAllocation | None:
    for alloc in booking.allocations:
        if alloc.status in ACTIVE_ALLOCATION_STATUSES:
            return alloc
    return None


def _active_assignment(stay: Stay) -> StayRoomAssignment | None:
    for assignment in stay.room_assignments:
        if assignment.status == StayAssignmentStatus.ACTIVE:
            return assignment
    return None


def _assert_room_not_occupied(
    db: Session,
    *,
    room_id: uuid.UUID,
    exclude_stay_id: uuid.UUID | None = None,
) -> None:
    stmt = select(StayRoomAssignment.id).where(
        StayRoomAssignment.room_id == room_id,
        StayRoomAssignment.status == StayAssignmentStatus.ACTIVE,
    )
    if exclude_stay_id is not None:
        stmt = stmt.where(StayRoomAssignment.stay_id != exclude_stay_id)
    if db.scalar(stmt.limit(1)) is not None:
        raise ConflictError(
            "The selected room is already occupied by an active stay.",
            code="room_currently_occupied",
        )


def _check_room_allocation_conflict(
    db: Session,
    *,
    room_id: uuid.UUID,
    start_date: date,
    end_date: date,
    exclude_allocation_id: uuid.UUID | None = None,
) -> None:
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


def _resolve_nightly_rate(
    *,
    room: Room,
    override_rate: Decimal | None,
    actor: AuthenticatedActor,
    fallback_rate: Decimal | None = None,
) -> Decimal:
    if override_rate is None:
        base = fallback_rate if fallback_rate is not None else room.effective_base_rate
        return quantize_money(base)
    if not actor.has_permission(Permission.BOOKINGS_OVERRIDE_RATE):
        raise ForbiddenError(
            "Permission 'bookings.override_rate' is required to override room rates.",
            code="rate_override_forbidden",
        )
    return quantize_money(override_rate)


def _move_room_to_cleaning(
    db: Session,
    *,
    room: Room,
    actor_id: uuid.UUID,
    reason: str,
    now: datetime,
) -> None:
    old_state = room.operational_state
    if old_state == OperationalState.CLEANING:
        return
    room.operational_state = OperationalState.CLEANING
    db.add(
        RoomOperationalConditionHistory(
            room_id=room.id,
            from_condition=old_state,
            to_condition=OperationalState.CLEANING,
            reason=reason,
            changed_by_id=actor_id,
            correlation_id=correlation_id_var.get(),
            occurred_at=now,
        )
    )


def _fetch_room_numbers(db: Session, room_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not room_ids:
        return {}
    rows = db.execute(select(Room.id, Room.room_number).where(Room.id.in_(room_ids))).all()
    return {row[0]: str(row[1]) for row in rows}


def _fetch_guest_summaries(
    db: Session, guest_ids: set[uuid.UUID]
) -> dict[uuid.UUID, StayGuestSummary]:
    if not guest_ids:
        return {}
    rows = db.execute(
        select(Guest.id, Guest.full_name, Guest.phone).where(Guest.id.in_(guest_ids))
    ).all()
    return {
        row[0]: StayGuestSummary(id=row[0], full_name=str(row[1]), phone=row[2]) for row in rows
    }


def build_stay_detail_response(
    db: Session,
    stay: Stay,
    *,
    hotel_date: date,
    room_numbers: dict[uuid.UUID, str] | None = None,
    guest_summaries: dict[uuid.UUID, StayGuestSummary] | None = None,
) -> StayDetailResponse:
    booking = stay.booking
    r_ids = {a.room_id for a in stay.room_assignments} | {a.room_id for a in booking.allocations}
    r_map = room_numbers if room_numbers is not None else _fetch_room_numbers(db, r_ids)
    g_map = (
        guest_summaries
        if guest_summaries is not None
        else _fetch_guest_summaries(db, {booking.primary_guest_id})
    )
    guest_summary = g_map.get(booking.primary_guest_id) or StayGuestSummary(
        id=booking.primary_guest_id, full_name="Unknown Guest", phone=None
    )
    active_assign = _active_assignment(stay)
    current_room_id = active_assign.room_id if active_assign is not None else None
    is_overdue = stay.status == StayStatus.ACTIVE and booking.check_out_date < hotel_date

    return StayDetailResponse(
        id=stay.id,
        hotel_id=stay.hotel_id,
        booking_id=booking.id,
        booking_reference=booking.booking_reference,
        source=booking.source,
        booking_status=booking.status,
        status=stay.status,
        primary_guest=guest_summary,
        check_in_date=booking.check_in_date,
        check_out_date=booking.check_out_date,
        guest_count=booking.guest_count,
        agreed_nightly_rate=booking.agreed_nightly_rate,
        currency_code=booking.currency_code,
        expected_amount=booking.expected_amount,
        actual_check_in_at=stay.actual_check_in_at,
        actual_check_out_at=stay.actual_check_out_at,
        checked_in_by_id=stay.checked_in_by_id,
        checked_out_by_id=stay.checked_out_by_id,
        current_room_id=current_room_id,
        current_room_number=r_map.get(current_room_id) if current_room_id is not None else None,
        is_overdue=is_overdue,
        notes=stay.notes,
        created_at=stay.created_at,
        updated_at=stay.updated_at,
        occupants=[OccupantResponse.model_validate(o) for o in booking.occupants],
        allocations=[AllocationResponse.model_validate(a) for a in booking.allocations],
        room_assignments=[
            StayRoomAssignmentResponse(
                id=a.id,
                room_id=a.room_id,
                room_number=r_map.get(a.room_id),
                allocation_id=a.allocation_id,
                status=a.status,
                assigned_at=a.assigned_at,
                ended_at=a.ended_at,
                assigned_by_id=a.assigned_by_id,
                ended_by_id=a.ended_by_id,
                change_reason=a.change_reason,
            )
            for a in stay.room_assignments
        ],
    )


def execute_check_in_in_session(
    db: Session,
    *,
    booking_id: uuid.UUID,
    notes: str | None,
    actor: AuthenticatedActor,
    settings: Settings,
    require_confirmed: bool = True,
    idempotency_key: str | None = None,
    request_hash: str | None = None,
) -> tuple[Booking, Stay]:
    """Atomically check in an eligible reservation and create Stay + StayRoomAssignment."""
    booking = _load_booking_for_update(db, booking_id)
    if require_confirmed and booking.status != BookingStatus.CONFIRMED:
        raise ConflictError(
            f"Only confirmed reservations can be checked in (current status: "
            f"'{booking.status.value}').",
            code="invalid_booking_transition",
        )
    ensure_booking_transition(booking.status, BookingStatus.CHECKED_IN)
    if booking.stay is not None:
        raise ConflictError(
            "This reservation already has a stay record.",
            code="stay_already_active",
        )

    hotel_id, tz_name = _resolve_hotel_timezone(db, settings)
    if hotel_id is not None and booking.hotel_id != hotel_id:
        raise ConflictError("Reservation does not belong to the configured hotel property.")

    alloc = _active_allocation(booking)
    if alloc is None:
        raise ConflictError("No active room allocation found for this reservation.")

    room = _lock_room(db, alloc.room_id)
    if not room.is_active:
        raise ConflictError("Cannot check in to an inactive room.", code="room_inactive")
    if room.operational_state != OperationalState.READY:
        raise ConflictError(
            f"Room is currently '{room.operational_state.value}' and not ready for check-in.",
            code="room_not_ready",
        )
    _assert_room_not_occupied(db, room_id=room.id)

    guest = db.get(Guest, booking.primary_guest_id)
    if guest is None or guest.is_archived:
        raise ConflictError(
            "Primary guest profile is missing or archived.",
            code="guest_archived" if guest is not None else "guest_missing",
        )

    occ_participants = [
        OccupantParticipant(guest_id=o.guest_id, full_name=o.full_name, is_primary=o.is_primary)
        for o in booking.occupants
    ]
    validate_booking_occupants(
        primary_guest_id=booking.primary_guest_id,
        guest_count=booking.guest_count,
        room_capacity=room.effective_capacity,
        occupants=occ_participants,
    )

    now = utc_now()
    old_status = booking.status
    booking.status = BookingStatus.CHECKED_IN
    alloc.status = AllocationStatus.OCCUPIED
    stay = Stay(
        hotel_id=booking.hotel_id,
        booking_id=booking.id,
        status=StayStatus.ACTIVE,
        actual_check_in_at=now,
        checked_in_by_id=actor.user_id,
        notes=notes,
    )
    db.add(stay)
    db.flush()

    assignment = StayRoomAssignment(
        hotel_id=booking.hotel_id,
        stay_id=stay.id,
        room_id=room.id,
        allocation_id=alloc.id,
        status=StayAssignmentStatus.ACTIVE,
        assigned_at=now,
        assigned_by_id=actor.user_id,
        change_reason="check_in",
    )
    db.add(assignment)
    db.flush()

    record_audit(
        db,
        actor_id=actor.user_id,
        action="stay.checked_in",
        target_type="stay",
        target_id=stay.id,
        old_values={"booking_status": old_status},
        new_values={
            "booking_id": booking.id,
            "booking_reference": booking.booking_reference,
            "booking_status": booking.status,
            "stay_status": stay.status,
            "room_id": room.id,
            "allocation_id": alloc.id,
            "actual_check_in_at": now,
        },
    )
    record_audit(
        db,
        actor_id=actor.user_id,
        action="stay.checked_in",
        target_type="booking",
        target_id=booking.id,
        old_values={"status": old_status},
        new_values={
            "status": booking.status,
            "stay_id": stay.id,
            "room_id": room.id,
            "actual_check_in_at": now,
        },
    )

    reloaded_stay = _load_stay(db, stay.id)
    if idempotency_key is not None and request_hash is not None:
        resp = build_stay_detail_response(db, reloaded_stay, hotel_date=to_hotel_date(now, tz_name))
        _store_idempotency(
            db,
            scope=_SCOPE_CHECK_IN,
            key=idempotency_key,
            request_hash=request_hash,
            status_code=status.HTTP_201_CREATED,
            response_body=resp.model_dump(mode="json"),
            actor_id=actor.user_id,
            created_at=now,
        )
    db.commit()
    return reloaded_stay.booking, _load_stay(db, stay.id)


def check_in_reservation_idempotent(
    db: Session,
    *,
    booking_id: uuid.UUID,
    payload: ReservationCheckInRequest,
    actor: AuthenticatedActor,
    settings: Settings,
    idempotency_key: str | None = None,
) -> tuple[StayDetailResponse, bool]:
    _, tz_name = _resolve_hotel_timezone(db, settings)
    hash_payload = {"booking_id": str(booking_id), **payload.model_dump(mode="json")}

    def _run(key: str | None, req_hash: str | None) -> StayDetailResponse:
        _, stay = execute_check_in_in_session(
            db,
            booking_id=booking_id,
            notes=payload.notes,
            actor=actor,
            settings=settings,
            require_confirmed=True,
            idempotency_key=key,
            request_hash=req_hash,
        )
        return build_stay_detail_response(db, stay, hotel_date=to_hotel_date(utc_now(), tz_name))

    return _execute_idempotent(
        db,
        scope=_SCOPE_CHECK_IN,
        idempotency_key=idempotency_key,
        hash_payload=hash_payload,
        replay_factory=StayDetailResponse.model_validate,
        action=_run,
    )


def walk_in_check_in_idempotent(
    db: Session,
    *,
    payload: WalkInCheckInRequest,
    actor: AuthenticatedActor,
    settings: Settings,
    idempotency_key: str | None = None,
) -> tuple[StayDetailResponse, bool]:
    """Atomically create guest (optional), walk-in booking, allocation, stay, and assignment."""
    _, tz_name = _resolve_hotel_timezone(db, settings)
    hash_payload = payload.model_dump(mode="json")

    def _run(key: str | None, req_hash: str | None) -> StayDetailResponse:
        room = _lock_room(db, payload.room_id)
        if not room.is_active:
            raise ConflictError("Cannot check in to an inactive room.", code="room_inactive")
        if room.operational_state != OperationalState.READY:
            raise ConflictError(
                f"Room is currently '{room.operational_state.value}' and not ready for check-in.",
                code="room_not_ready",
            )
        _assert_room_not_occupied(db, room_id=room.id)
        _check_room_allocation_conflict(
            db,
            room_id=room.id,
            start_date=payload.check_in_date,
            end_date=payload.check_out_date,
        )

        hotel = db.get(Hotel, room.hotel_id)
        currency_code = hotel.currency_code if hotel is not None else settings.default_currency

        if payload.primary_guest_id is not None:
            guest = db.get(Guest, payload.primary_guest_id)
            if guest is None:
                raise NotFoundError("Primary guest not found.")
            if guest.is_archived:
                raise ConflictError(
                    "Cannot check in an archived guest profile.",
                    code="guest_archived",
                )
        else:
            if payload.new_guest is None:
                raise BadRequestError("Provide a primary guest or a new guest profile.")
            g_in = payload.new_guest
            full_name = g_in.full_name.strip()
            masked_ref = mask_document_reference(g_in.id_reference) if g_in.id_reference else None
            guest = Guest(
                hotel_id=room.hotel_id,
                full_name=full_name,
                normalized_name=normalize_guest_name(full_name),
                phone=g_in.phone.strip() if g_in.phone and g_in.phone.strip() else None,
                phone_normalized=normalize_phone_number(g_in.phone),
                email=normalize_email_address(g_in.email),
                nationality=g_in.nationality.strip() if g_in.nationality else None,
                id_type=g_in.id_type,
                id_reference=masked_ref,
                address=g_in.address,
                notes=g_in.notes,
                is_archived=False,
            )
            db.add(guest)
            db.flush()
            record_audit(
                db,
                actor_id=actor.user_id,
                action="guest.created",
                target_type="guest",
                target_id=guest.id,
                new_values={"full_name": guest.full_name, "source": "walk_in_check_in"},
            )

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

        nightly_rate = _resolve_nightly_rate(
            room=room,
            override_rate=payload.nightly_rate_override,
            actor=actor,
        )
        expected_amount = compute_expected_stay_amount(
            nightly_rate=nightly_rate,
            check_in_date=payload.check_in_date,
            check_out_date=payload.check_out_date,
        )
        now = utc_now()
        booking = Booking(
            hotel_id=room.hotel_id,
            booking_reference=generate_booking_reference(payload.check_in_date),
            primary_guest_id=guest.id,
            source=BookingSource.WALK_IN,
            status=BookingStatus.CHECKED_IN,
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
            status=AllocationStatus.OCCUPIED,
            created_by_id=actor.user_id,
        )
        db.add(allocation)
        db.flush()

        stay = Stay(
            hotel_id=room.hotel_id,
            booking_id=booking.id,
            status=StayStatus.ACTIVE,
            actual_check_in_at=now,
            checked_in_by_id=actor.user_id,
            notes=payload.notes,
        )
        db.add(stay)
        db.flush()

        db.add(
            StayRoomAssignment(
                hotel_id=room.hotel_id,
                stay_id=stay.id,
                room_id=room.id,
                allocation_id=allocation.id,
                status=StayAssignmentStatus.ACTIVE,
                assigned_at=now,
                assigned_by_id=actor.user_id,
                change_reason="walk_in_check_in",
            )
        )
        db.flush()

        record_audit(
            db,
            actor_id=actor.user_id,
            action="stay.walk_in_checked_in",
            target_type="stay",
            target_id=stay.id,
            new_values={
                "booking_id": booking.id,
                "booking_reference": booking.booking_reference,
                "source": booking.source,
                "room_id": room.id,
                "allocation_id": allocation.id,
                "agreed_nightly_rate": booking.agreed_nightly_rate,
                "currency_code": booking.currency_code,
                "expected_amount": booking.expected_amount,
                "actual_check_in_at": now,
            },
        )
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
                "stay_id": stay.id,
                "check_in_date": booking.check_in_date,
                "check_out_date": booking.check_out_date,
                "agreed_nightly_rate": booking.agreed_nightly_rate,
                "currency_code": booking.currency_code,
                "expected_amount": booking.expected_amount,
            },
        )

        reloaded = _load_stay(db, stay.id)
        resp = build_stay_detail_response(db, reloaded, hotel_date=to_hotel_date(now, tz_name))
        _store_idempotency(
            db,
            scope=_SCOPE_WALK_IN,
            key=key,
            request_hash=req_hash,
            status_code=status.HTTP_201_CREATED,
            response_body=resp.model_dump(mode="json"),
            actor_id=actor.user_id,
            created_at=now,
        )
        db.commit()
        return resp

    return _execute_idempotent(
        db,
        scope=_SCOPE_WALK_IN,
        idempotency_key=idempotency_key,
        hash_payload=hash_payload,
        replay_factory=StayDetailResponse.model_validate,
        action=_run,
    )


def execute_extend_stay_in_session(
    db: Session,
    *,
    booking_id: uuid.UUID,
    new_check_out_date: date,
    nightly_rate_override: Decimal | None,
    reason: str,
    notes: str | None,
    actor: AuthenticatedActor,
    settings: Settings,
    require_active_stay: bool = True,
    idempotency_key: str | None = None,
    request_hash: str | None = None,
) -> tuple[Booking, Stay | None]:
    booking = _load_booking_for_update(db, booking_id)
    if require_active_stay:
        if booking.stay is None or booking.stay.status != StayStatus.ACTIVE:
            raise ConflictError(
                "Only active checked-in stays can be extended via this endpoint.",
                code="invalid_stay_status",
            )
    elif booking.status not in (BookingStatus.CONFIRMED, BookingStatus.CHECKED_IN):
        raise ConflictError(
            f"Cannot extend booking in status '{booking.status.value}'.",
            code="invalid_booking_status",
        )

    if new_check_out_date <= booking.check_out_date:
        raise BadRequestError(
            "new_check_out_date must be strictly after the current check_out_date.",
            code="invalid_extension_date",
        )

    alloc = _active_allocation(booking)
    if alloc is None:
        raise ConflictError("No active room allocation found to extend.")

    room = _lock_room(db, alloc.room_id)
    _check_room_allocation_conflict(
        db,
        room_id=room.id,
        start_date=booking.check_out_date,
        end_date=new_check_out_date,
        exclude_allocation_id=alloc.id,
    )

    if nightly_rate_override is not None and not actor.has_permission(
        Permission.BOOKINGS_OVERRIDE_RATE
    ):
        raise ForbiddenError(
            "Permission 'bookings.override_rate' is required to override extension rate.",
            code="rate_override_forbidden",
        )
    extra_rate = (
        quantize_money(nightly_rate_override)
        if nightly_rate_override is not None
        else quantize_money(booking.agreed_nightly_rate)
    )
    extra_nights = nights_between(booking.check_out_date, new_check_out_date)
    old_values = {
        "check_out_date": booking.check_out_date,
        "allocation_end_date": alloc.end_date,
        "expected_amount": booking.expected_amount,
        "original_nightly_rate": booking.agreed_nightly_rate,
    }
    booking.check_out_date = new_check_out_date
    alloc.end_date = new_check_out_date
    booking.expected_amount = stored_money(
        booking.expected_amount + (extra_rate * Decimal(extra_nights))
    )
    if notes:
        booking.notes = notes
        if booking.stay is not None:
            booking.stay.notes = notes
    db.flush()

    now = utc_now()
    new_vals = {
        "check_out_date": booking.check_out_date,
        "allocation_end_date": alloc.end_date,
        "expected_amount": booking.expected_amount,
        "original_nightly_rate": booking.agreed_nightly_rate,
        "extension_rate": extra_rate,
        "extra_nights": extra_nights,
        "reason": reason.strip(),
    }
    record_audit(
        db,
        actor_id=actor.user_id,
        action="stay.extended",
        target_type="booking",
        target_id=booking.id,
        old_values=old_values,
        new_values=new_vals,
    )
    stay_obj: Stay | None = None
    if booking.stay is not None:
        record_audit(
            db,
            actor_id=actor.user_id,
            action="stay.extended",
            target_type="stay",
            target_id=booking.stay.id,
            old_values=old_values,
            new_values={**new_vals, "room_id": room.id, "allocation_id": alloc.id},
        )
        stay_obj = _load_stay(db, booking.stay.id)
        if idempotency_key is not None and request_hash is not None:
            _, tz_name = _resolve_hotel_timezone(db, settings)
            resp = build_stay_detail_response(db, stay_obj, hotel_date=to_hotel_date(now, tz_name))
            _store_idempotency(
                db,
                scope=_SCOPE_EXTEND,
                key=idempotency_key,
                request_hash=request_hash,
                status_code=status.HTTP_200_OK,
                response_body=resp.model_dump(mode="json"),
                actor_id=actor.user_id,
                created_at=now,
            )

    db.commit()
    reloaded_booking = _load_booking_for_update(db, booking.id)
    return reloaded_booking, (_load_stay(db, stay_obj.id) if stay_obj is not None else None)


def extend_stay_idempotent(
    db: Session,
    *,
    stay_id: uuid.UUID,
    payload: StayExtensionRequest,
    actor: AuthenticatedActor,
    settings: Settings,
    idempotency_key: str | None = None,
) -> tuple[StayDetailResponse, bool]:
    _, tz_name = _resolve_hotel_timezone(db, settings)
    hash_payload = {"stay_id": str(stay_id), **payload.model_dump(mode="json")}

    def _run(key: str | None, req_hash: str | None) -> StayDetailResponse:
        stay = _load_stay(db, stay_id)
        _, updated_stay = execute_extend_stay_in_session(
            db,
            booking_id=stay.booking_id,
            new_check_out_date=payload.new_check_out_date,
            nightly_rate_override=payload.nightly_rate_override,
            reason=payload.reason,
            notes=payload.notes,
            actor=actor,
            settings=settings,
            require_active_stay=True,
            idempotency_key=key,
            request_hash=req_hash,
        )
        if updated_stay is None:
            raise RuntimeError("Stay extension returned no stay.")
        return build_stay_detail_response(
            db, updated_stay, hotel_date=to_hotel_date(utc_now(), tz_name)
        )

    return _execute_idempotent(
        db,
        scope=_SCOPE_EXTEND,
        idempotency_key=idempotency_key,
        hash_payload=hash_payload,
        replay_factory=StayDetailResponse.model_validate,
        action=_run,
    )


def execute_room_transfer_in_session(
    db: Session,
    *,
    booking_id: uuid.UUID,
    new_room_id: uuid.UUID,
    effective_date: date | None,
    nightly_rate_override: Decimal | None,
    reason: str,
    actor: AuthenticatedActor,
    settings: Settings,
    require_active_stay: bool = True,
    idempotency_key: str | None = None,
    request_hash: str | None = None,
) -> tuple[Booking, Stay | None]:
    """Atomically transfer a booking/stay to a new room preserving all history."""
    booking = _load_booking_for_update(db, booking_id)
    if require_active_stay:
        if booking.stay is None or booking.stay.status != StayStatus.ACTIVE:
            raise ConflictError(
                "Only active checked-in stays can be transferred.",
                code="invalid_stay_status",
            )
    elif booking.status not in (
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
        raise ConflictError("No active room allocation found to transfer.")
    if alloc.room_id == new_room_id:
        raise BadRequestError("Destination room must be different from the current room.")

    if booking.status == BookingStatus.CHECKED_IN and nightly_rate_override is not None:
        raise BadRequestError(
            "Active room transfers preserve the agreed rate. "
            "Record approved adjustments separately.",
            code="transfer_rate_override_not_allowed",
        )

    _, tz_name = _resolve_hotel_timezone(db, settings)
    now = utc_now()
    hotel_today = to_hotel_date(now, tz_name)
    if effective_date is not None:
        eff_date = effective_date
    elif booking.status == BookingStatus.CHECKED_IN:
        eff_date = max(alloc.start_date, hotel_today)
    else:
        eff_date = alloc.start_date
    if eff_date < alloc.start_date or eff_date >= alloc.end_date:
        raise BadRequestError(
            "effective_date must fall within the current allocation [start_date, end_date). "
            "Extend the stay before transferring past planned departure.",
            code="invalid_transfer_date",
        )

    if booking.status != BookingStatus.CHECKED_IN and eff_date != alloc.start_date:
        raise BadRequestError(
            "A room change before check-in applies to the whole reservation. "
            "Use the arrival date as effective_date.",
            code="invalid_transfer_date",
        )

    # Lock old and destination rooms in deterministic sorted UUID order (prevents deadlocks).
    locked_rooms = _lock_rooms_ordered(db, {alloc.room_id, new_room_id})
    old_room = locked_rooms[alloc.room_id]
    new_room = locked_rooms[new_room_id]

    if not new_room.is_active:
        raise ConflictError("Destination room is inactive.", code="room_inactive")
    if booking.guest_count > new_room.effective_capacity:
        raise BadRequestError(
            f"Guest count ({booking.guest_count}) exceeds destination room capacity "
            f"({new_room.effective_capacity}).",
            code="capacity_exceeded",
        )
    if booking.status == BookingStatus.CHECKED_IN:
        if new_room.operational_state != OperationalState.READY:
            raise ConflictError(
                f"Destination room is '{new_room.operational_state.value}' and not ready.",
                code="room_not_ready",
            )
        _assert_room_not_occupied(
            db,
            room_id=new_room.id,
            exclude_stay_id=booking.stay.id if booking.stay is not None else None,
        )

    _check_room_allocation_conflict(
        db,
        room_id=new_room.id,
        start_date=eff_date,
        end_date=alloc.end_date,
    )

    new_rate = (
        booking.agreed_nightly_rate
        if booking.status == BookingStatus.CHECKED_IN
        else _resolve_nightly_rate(
            room=new_room,
            override_rate=nightly_rate_override,
            actor=actor,
            fallback_rate=alloc.agreed_nightly_rate,
        )
    )

    old_room_id = alloc.room_id
    end_date = alloc.end_date
    old_pricing = {
        "agreed_nightly_rate": booking.agreed_nightly_rate,
        "expected_amount": booking.expected_amount,
    }
    if nightly_rate_override is not None:
        # Only a reservation before check-in reaches this point with an override.
        booking.agreed_nightly_rate = new_rate
        booking.expected_amount = compute_expected_stay_amount(
            nightly_rate=new_rate,
            check_in_date=booking.check_in_date,
            check_out_date=booking.check_out_date,
        )
    clean_reason = reason.strip()

    # Release previous allocation preserving history; split date when mid-stay transfer.
    alloc.status = AllocationStatus.RELEASED
    alloc.released_at = now
    alloc.release_reason = clean_reason[:200]
    if eff_date > alloc.start_date:
        alloc.end_date = eff_date
    db.flush()

    new_alloc = RoomAllocation(
        booking_id=booking.id,
        room_id=new_room.id,
        start_date=eff_date,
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
    db.flush()

    stay_obj: Stay | None = None
    if booking.status == BookingStatus.CHECKED_IN and booking.stay is not None:
        current_assignment = _active_assignment(booking.stay)
        if current_assignment is not None:
            current_assignment.status = StayAssignmentStatus.TRANSFERRED
            current_assignment.ended_at = now
            current_assignment.ended_by_id = actor.user_id
            current_assignment.change_reason = clean_reason[:200]
            db.flush()
        db.add(
            StayRoomAssignment(
                hotel_id=booking.hotel_id,
                stay_id=booking.stay.id,
                room_id=new_room.id,
                allocation_id=new_alloc.id,
                status=StayAssignmentStatus.ACTIVE,
                assigned_at=now,
                assigned_by_id=actor.user_id,
                change_reason=clean_reason[:200],
            )
        )
        _move_room_to_cleaning(
            db,
            room=old_room,
            actor_id=actor.user_id,
            reason=f"room_transfer: {clean_reason}"[:200],
            now=now,
        )
        db.flush()
        record_audit(
            db,
            actor_id=actor.user_id,
            action="stay.room_transferred",
            target_type="stay",
            target_id=booking.stay.id,
            old_values={
                "room_id": old_room_id,
                "allocation_id": alloc.id,
                "agreed_nightly_rate": alloc.agreed_nightly_rate,
            },
            new_values={
                "room_id": new_room.id,
                "allocation_id": new_alloc.id,
                "effective_date": eff_date,
                "agreed_nightly_rate": new_rate,
                "old_room_state": OperationalState.CLEANING,
                "reason": clean_reason,
            },
        )
        stay_obj = booking.stay

    record_audit(
        db,
        actor_id=actor.user_id,
        action="stay.room_changed",
        target_type="booking",
        target_id=booking.id,
        old_values={"room_id": old_room_id, **old_pricing},
        new_values={
            "room_id": new_room.id,
            "effective_date": eff_date,
            "reason": clean_reason,
            "new_allocation_id": new_alloc.id,
            "agreed_nightly_rate": new_rate,
            "expected_amount": booking.expected_amount,
        },
    )

    if stay_obj is not None and idempotency_key is not None and request_hash is not None:
        reloaded_stay = _load_stay(db, stay_obj.id)
        resp = build_stay_detail_response(db, reloaded_stay, hotel_date=hotel_today)
        _store_idempotency(
            db,
            scope=_SCOPE_TRANSFER,
            key=idempotency_key,
            request_hash=request_hash,
            status_code=status.HTTP_200_OK,
            response_body=resp.model_dump(mode="json"),
            actor_id=actor.user_id,
            created_at=now,
        )

    db.commit()
    reloaded_booking = _load_booking_for_update(db, booking.id)
    return reloaded_booking, (_load_stay(db, stay_obj.id) if stay_obj is not None else None)


def transfer_stay_room_idempotent(
    db: Session,
    *,
    stay_id: uuid.UUID,
    payload: StayRoomTransferRequest,
    actor: AuthenticatedActor,
    settings: Settings,
    idempotency_key: str | None = None,
) -> tuple[StayDetailResponse, bool]:
    _, tz_name = _resolve_hotel_timezone(db, settings)
    hash_payload = {"stay_id": str(stay_id), **payload.model_dump(mode="json")}

    def _run(key: str | None, req_hash: str | None) -> StayDetailResponse:
        stay = _load_stay(db, stay_id)
        _, updated_stay = execute_room_transfer_in_session(
            db,
            booking_id=stay.booking_id,
            new_room_id=payload.new_room_id,
            effective_date=payload.effective_date,
            nightly_rate_override=payload.nightly_rate_override,
            reason=payload.reason,
            actor=actor,
            settings=settings,
            require_active_stay=True,
            idempotency_key=key,
            request_hash=req_hash,
        )
        if updated_stay is None:
            raise RuntimeError("Room transfer returned no stay.")
        return build_stay_detail_response(
            db, updated_stay, hotel_date=to_hotel_date(utc_now(), tz_name)
        )

    return _execute_idempotent(
        db,
        scope=_SCOPE_TRANSFER,
        idempotency_key=idempotency_key,
        hash_payload=hash_payload,
        replay_factory=StayDetailResponse.model_validate,
        action=_run,
    )


def execute_check_out_in_session(
    db: Session,
    *,
    booking_id: uuid.UUID,
    notes: str | None,
    override_balance_check: bool,
    override_reason: str | None = None,
    actor: AuthenticatedActor,
    settings: Settings,
    balance_provider: PaymentBalanceProvider | None = None,
    idempotency_key: str | None = None,
    request_hash: str | None = None,
) -> tuple[Booking, Stay | None, BalanceLookupResult, list[uuid.UUID]]:
    """Atomically check out an active stay, release occupancy, and mark room CLEANING."""
    booking = _load_booking_for_update(db, booking_id)
    if booking.stay is not None and booking.stay.status != StayStatus.ACTIVE:
        raise ConflictError(
            "This stay has already been checked out.",
            code="invalid_stay_status",
        )
    ensure_booking_transition(booking.status, BookingStatus.CHECKED_OUT)

    provider = balance_provider if balance_provider is not None else _DEFAULT_BALANCE_PROVIDER
    balance_result = provider.get_booking_balance(
        db,
        booking_id=booking.id,
        expected_amount=booking.expected_amount,
    )
    approval_reason = evaluate_checkout_balance_policy(
        balance_result,
        actor=actor,
        override_balance_check=override_balance_check,
        override_reason=override_reason,
    )

    rooms_to_lock = {
        a.room_id for a in booking.allocations if a.status in ACTIVE_ALLOCATION_STATUSES
    }
    if booking.stay is not None:
        rooms_to_lock.update(
            a.room_id
            for a in booking.stay.room_assignments
            if a.status == StayAssignmentStatus.ACTIVE
        )
    locked_rooms = _lock_rooms_ordered(db, rooms_to_lock)

    now = utc_now()
    booking.status = BookingStatus.CHECKED_OUT
    stay_obj = booking.stay
    if stay_obj is not None:
        stay_obj.status = StayStatus.COMPLETED
        stay_obj.actual_check_out_at = now
        stay_obj.checked_out_by_id = actor.user_id
        if notes:
            stay_obj.notes = notes
        for assignment in stay_obj.room_assignments:
            if assignment.status == StayAssignmentStatus.ACTIVE:
                assignment.status = StayAssignmentStatus.ENDED
                assignment.ended_at = now
                assignment.ended_by_id = actor.user_id
                assignment.change_reason = "checkout"

    rooms_moved_to_cleaning: list[uuid.UUID] = []
    for alloc in booking.allocations:
        if alloc.status in ACTIVE_ALLOCATION_STATUSES:
            alloc.status = AllocationStatus.RELEASED
            alloc.released_at = now
            alloc.release_reason = "checkout"
    for rid in sorted(locked_rooms):
        _move_room_to_cleaning(
            db,
            room=locked_rooms[rid],
            actor_id=actor.user_id,
            reason="checkout",
            now=now,
        )
        rooms_moved_to_cleaning.append(rid)

    db.flush()
    audit_new = {
        "booking_status": booking.status,
        "actual_check_out_at": now,
        "balance_status": balance_result.status,
        "outstanding_balance": balance_result.outstanding_balance,
        "rooms_moved_to_cleaning": rooms_moved_to_cleaning,
    }
    if approval_reason is not None:
        audit_new["settlement_exception"] = {
            "outstanding_amount": balance_result.outstanding_balance,
            "responsible_staff_id": actor.user_id,
            "approving_manager_id": actor.user_id,
            "reason": approval_reason,
            "approved_at": now,
        }
    record_audit(
        db,
        actor_id=actor.user_id,
        action="stay.checked_out",
        target_type="booking",
        target_id=booking.id,
        old_values={"status": BookingStatus.CHECKED_IN},
        new_values=audit_new,
    )
    if stay_obj is not None:
        record_audit(
            db,
            actor_id=actor.user_id,
            action="stay.checked_out",
            target_type="stay",
            target_id=stay_obj.id,
            old_values={"stay_status": StayStatus.ACTIVE},
            new_values={**audit_new, "stay_status": StayStatus.COMPLETED},
        )
        if idempotency_key is not None and request_hash is not None:
            _, tz_name = _resolve_hotel_timezone(db, settings)
            reloaded_stay = _load_stay(db, stay_obj.id)
            checkout_resp = StayCheckOutResponse(
                stay=build_stay_detail_response(
                    db, reloaded_stay, hotel_date=to_hotel_date(now, tz_name)
                ),
                balance_status=balance_result.status,
                outstanding_balance=balance_result.outstanding_balance,
                rooms_moved_to_cleaning=rooms_moved_to_cleaning,
            )
            _store_idempotency(
                db,
                scope=_SCOPE_CHECK_OUT,
                key=idempotency_key,
                request_hash=request_hash,
                status_code=status.HTTP_200_OK,
                response_body=checkout_resp.model_dump(mode="json"),
                actor_id=actor.user_id,
                created_at=now,
            )

    db.commit()
    reloaded_booking = _load_booking_for_update(db, booking.id)
    return (
        reloaded_booking,
        (_load_stay(db, stay_obj.id) if stay_obj is not None else None),
        balance_result,
        rooms_moved_to_cleaning,
    )


def check_out_stay_idempotent(
    db: Session,
    *,
    stay_id: uuid.UUID,
    payload: StayCheckOutRequest,
    actor: AuthenticatedActor,
    settings: Settings,
    balance_provider: PaymentBalanceProvider | None = None,
    idempotency_key: str | None = None,
) -> tuple[StayCheckOutResponse, bool]:
    _, tz_name = _resolve_hotel_timezone(db, settings)
    payload_data = payload.model_dump(mode="json")
    if payload.override_reason is None:
        payload_data.pop("override_reason")
    hash_payload = {"stay_id": str(stay_id), **payload_data}

    def _run(key: str | None, req_hash: str | None) -> StayCheckOutResponse:
        stay = _load_stay(db, stay_id)
        _, updated_stay, bal, cleaned = execute_check_out_in_session(
            db,
            booking_id=stay.booking_id,
            notes=payload.notes,
            override_balance_check=payload.override_balance_check,
            override_reason=payload.override_reason,
            actor=actor,
            settings=settings,
            balance_provider=balance_provider,
            idempotency_key=key,
            request_hash=req_hash,
        )
        if updated_stay is None:
            raise RuntimeError("Checkout returned no stay.")
        return StayCheckOutResponse(
            stay=build_stay_detail_response(
                db, updated_stay, hotel_date=to_hotel_date(utc_now(), tz_name)
            ),
            balance_status=bal.status,
            outstanding_balance=bal.outstanding_balance,
            rooms_moved_to_cleaning=cleaned,
        )

    return _execute_idempotent(
        db,
        scope=_SCOPE_CHECK_OUT,
        idempotency_key=idempotency_key,
        hash_payload=hash_payload,
        replay_factory=StayCheckOutResponse.model_validate,
        action=_run,
    )


def list_stays(
    db: Session,
    *,
    settings: Settings,
    status_filter: StayStatus | None = None,
    booking_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[StayDetailResponse], int]:
    _, tz_name = _resolve_hotel_timezone(db, settings)
    hotel_date = to_hotel_date(utc_now(), tz_name)

    stmt = select(Stay).options(
        selectinload(Stay.room_assignments),
        selectinload(Stay.booking).selectinload(Booking.occupants),
        selectinload(Stay.booking).selectinload(Booking.allocations),
    )
    count_stmt = select(func.count(Stay.id))
    preds = []
    if status_filter is not None:
        preds.append(Stay.status == status_filter)
    if booking_id is not None:
        preds.append(Stay.booking_id == booking_id)
    if room_id is not None:
        sub = select(StayRoomAssignment.stay_id).where(StayRoomAssignment.room_id == room_id)
        preds.append(Stay.id.in_(sub))
    if preds:
        pred = and_(*preds)
        stmt = stmt.where(pred)
        count_stmt = count_stmt.where(pred)

    total = db.scalar(count_stmt) or 0
    stays = list(
        db.scalars(stmt.order_by(Stay.actual_check_in_at.desc()).offset(offset).limit(limit)).all()
    )
    r_ids = {a.room_id for s in stays for a in s.room_assignments} | {
        a.room_id for s in stays for a in s.booking.allocations
    }
    g_ids = {s.booking.primary_guest_id for s in stays}
    r_map = _fetch_room_numbers(db, r_ids)
    g_map = _fetch_guest_summaries(db, g_ids)
    items = [
        build_stay_detail_response(
            db, s, hotel_date=hotel_date, room_numbers=r_map, guest_summaries=g_map
        )
        for s in stays
    ]
    return items, total


def get_stay_detail(
    db: Session,
    *,
    stay_id: uuid.UUID,
    settings: Settings,
) -> StayDetailResponse:
    _, tz_name = _resolve_hotel_timezone(db, settings)
    stay = _load_stay(db, stay_id)
    return build_stay_detail_response(db, stay, hotel_date=to_hotel_date(utc_now(), tz_name))


def get_stay_history(db: Session, *, stay_id: uuid.UUID) -> list[StayHistoryEntry]:
    stay = _load_stay(db, stay_id)
    r_map = _fetch_room_numbers(db, {a.room_id for a in stay.room_assignments})
    audits = list(
        db.scalars(
            select(AuditLog)
            .where(AuditLog.target_type == "stay", AuditLog.target_id == str(stay.id))
            .order_by(AuditLog.occurred_at.desc())
        ).all()
    )
    entries: list[StayHistoryEntry] = [
        StayHistoryEntry(
            id=row.id,
            entry_type="lifecycle_audit",
            action=row.action,
            actor_id=row.actor_id,
            old_values=row.old_values,
            new_values=row.new_values,
            correlation_id=row.correlation_id,
            occurred_at=row.occurred_at,
        )
        for row in audits
    ]
    for assign in stay.room_assignments:
        entries.append(
            StayHistoryEntry(
                id=assign.id,
                entry_type="room_assignment",
                action=f"room_assignment.{assign.status.value}",
                actor_id=assign.ended_by_id or assign.assigned_by_id,
                old_values=None,
                new_values={
                    "room_id": str(assign.room_id),
                    "room_number": r_map.get(assign.room_id),
                    "allocation_id": str(assign.allocation_id),
                    "status": assign.status.value,
                    "assigned_at": assign.assigned_at.isoformat(),
                    "ended_at": assign.ended_at.isoformat() if assign.ended_at else None,
                    "change_reason": assign.change_reason,
                },
                correlation_id=None,
                occurred_at=assign.ended_at or assign.assigned_at,
            )
        )
    entries.sort(key=lambda e: e.occurred_at, reverse=True)
    return entries


def _build_in_house_item(
    stay: Stay,
    *,
    hotel_date: date,
    room_map: dict[uuid.UUID, str],
    guest_map: dict[uuid.UUID, StayGuestSummary],
) -> InHouseGuestItem:
    b = stay.booking
    active = _active_assignment(stay)
    rid = active.room_id if active is not None else None
    g = guest_map.get(b.primary_guest_id) or StayGuestSummary(
        id=b.primary_guest_id, full_name="Unknown Guest", phone=None
    )
    return InHouseGuestItem(
        stay_id=stay.id,
        booking_id=b.id,
        booking_reference=b.booking_reference,
        source=b.source,
        primary_guest=g,
        room_id=rid,
        room_number=room_map.get(rid) if rid is not None else None,
        check_in_date=b.check_in_date,
        check_out_date=b.check_out_date,
        guest_count=b.guest_count,
        actual_check_in_at=stay.actual_check_in_at,
        is_overdue=stay.status == StayStatus.ACTIVE and b.check_out_date < hotel_date,
    )


def get_operations_arrivals(
    db: Session,
    *,
    settings: Settings,
    target_date: date | None = None,
) -> OperationsArrivalsResponse:
    _, tz_name = _resolve_hotel_timezone(db, settings)
    day = target_date or to_hotel_date(utc_now(), tz_name)
    start_utc, end_utc = _hotel_day_bounds_utc(day, tz_name)

    planned = list(
        db.scalars(
            select(Booking)
            .options(selectinload(Booking.allocations))
            .where(
                Booking.check_in_date == day,
                Booking.status.in_((BookingStatus.PENDING, BookingStatus.CONFIRMED)),
            )
            .order_by(Booking.booking_reference.asc())
        ).all()
    )
    actual_stays = list(
        db.scalars(
            select(Stay)
            .options(selectinload(Stay.room_assignments), selectinload(Stay.booking))
            .where(
                Stay.actual_check_in_at >= start_utc,
                Stay.actual_check_in_at < end_utc,
            )
            .order_by(Stay.actual_check_in_at.asc())
        ).all()
    )

    r_ids = {
        a.room_id for b in planned for a in b.allocations if a.status in ACTIVE_ALLOCATION_STATUSES
    }
    r_ids.update(a.room_id for s in actual_stays for a in s.room_assignments)
    g_ids = {b.primary_guest_id for b in planned} | {
        s.booking.primary_guest_id for s in actual_stays
    }
    r_map = _fetch_room_numbers(db, r_ids)
    g_map = _fetch_guest_summaries(db, g_ids)

    expected_items = []
    for b in planned:
        alloc = _active_allocation(b)
        rid = alloc.room_id if alloc is not None else None
        g = g_map.get(b.primary_guest_id) or StayGuestSummary(
            id=b.primary_guest_id, full_name="Unknown Guest", phone=None
        )
        expected_items.append(
            PlannedArrivalItem(
                booking_id=b.id,
                booking_reference=b.booking_reference,
                booking_status=b.status,
                source=b.source,
                primary_guest=g,
                check_in_date=b.check_in_date,
                check_out_date=b.check_out_date,
                guest_count=b.guest_count,
                assigned_room_id=rid,
                assigned_room_number=r_map.get(rid) if rid is not None else None,
            )
        )

    actual_items = [
        _build_in_house_item(s, hotel_date=day, room_map=r_map, guest_map=g_map)
        for s in actual_stays
    ]
    return OperationsArrivalsResponse(
        hotel_date=day,
        hotel_timezone=tz_name,
        expected_arrivals=expected_items,
        actual_arrivals=actual_items,
    )


def get_operations_departures(
    db: Session,
    *,
    settings: Settings,
    target_date: date | None = None,
) -> OperationsDeparturesResponse:
    _, tz_name = _resolve_hotel_timezone(db, settings)
    day = target_date or to_hotel_date(utc_now(), tz_name)
    start_utc, end_utc = _hotel_day_bounds_utc(day, tz_name)

    active_stays = list(
        db.scalars(
            select(Stay)
            .join(Booking, Stay.booking_id == Booking.id)
            .options(selectinload(Stay.room_assignments), selectinload(Stay.booking))
            .where(
                Stay.status == StayStatus.ACTIVE,
                or_(Booking.check_out_date == day, Booking.check_out_date < day),
            )
            .order_by(Booking.check_out_date.asc(), Booking.booking_reference.asc())
        ).all()
    )
    actual_deps = list(
        db.scalars(
            select(Stay)
            .options(selectinload(Stay.booking))
            .where(
                Stay.status == StayStatus.COMPLETED,
                Stay.actual_check_out_at.is_not(None),
                Stay.actual_check_out_at >= start_utc,
                Stay.actual_check_out_at < end_utc,
            )
            .order_by(Stay.actual_check_out_at.asc())
        ).all()
    )

    r_ids = {a.room_id for s in active_stays for a in s.room_assignments}
    g_ids = {s.booking.primary_guest_id for s in active_stays} | {
        s.booking.primary_guest_id for s in actual_deps
    }
    r_map = _fetch_room_numbers(db, r_ids)
    g_map = _fetch_guest_summaries(db, g_ids)

    expected = [
        _build_in_house_item(s, hotel_date=day, room_map=r_map, guest_map=g_map)
        for s in active_stays
        if s.booking.check_out_date == day
    ]
    overdue = [
        _build_in_house_item(s, hotel_date=day, room_map=r_map, guest_map=g_map)
        for s in active_stays
        if s.booking.check_out_date < day
    ]
    actual = [
        ActualDepartureItem(
            stay_id=s.id,
            booking_id=s.booking.id,
            booking_reference=s.booking.booking_reference,
            primary_guest=g_map.get(s.booking.primary_guest_id)
            or StayGuestSummary(
                id=s.booking.primary_guest_id, full_name="Unknown Guest", phone=None
            ),
            check_in_date=s.booking.check_in_date,
            check_out_date=s.booking.check_out_date,
            actual_check_in_at=s.actual_check_in_at,
            actual_check_out_at=s.actual_check_out_at,
            checked_out_by_id=s.checked_out_by_id,
        )
        for s in actual_deps
        if s.actual_check_out_at is not None
    ]
    return OperationsDeparturesResponse(
        hotel_date=day,
        hotel_timezone=tz_name,
        expected_departures=expected,
        actual_departures=actual,
        overdue_departures=overdue,
    )


def list_in_house_guests(
    db: Session,
    *,
    settings: Settings,
    only_overdue: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[InHouseGuestItem], int]:
    _, tz_name = _resolve_hotel_timezone(db, settings)
    day = to_hotel_date(utc_now(), tz_name)

    stmt = (
        select(Stay)
        .join(Booking, Stay.booking_id == Booking.id)
        .options(selectinload(Stay.room_assignments), selectinload(Stay.booking))
        .where(Stay.status == StayStatus.ACTIVE)
    )
    count_stmt = (
        select(func.count(Stay.id))
        .join(Booking, Stay.booking_id == Booking.id)
        .where(Stay.status == StayStatus.ACTIVE)
    )
    if only_overdue:
        stmt = stmt.where(Booking.check_out_date < day)
        count_stmt = count_stmt.where(Booking.check_out_date < day)

    total = db.scalar(count_stmt) or 0
    stays = list(
        db.scalars(
            stmt.order_by(Booking.check_out_date.asc(), Stay.actual_check_in_at.asc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    r_ids = {a.room_id for s in stays for a in s.room_assignments}
    g_ids = {s.booking.primary_guest_id for s in stays}
    r_map = _fetch_room_numbers(db, r_ids)
    g_map = _fetch_guest_summaries(db, g_ids)
    items = [
        _build_in_house_item(s, hotel_date=day, room_map=r_map, guest_map=g_map) for s in stays
    ]
    return items, total


def get_operations_occupancy(
    db: Session,
    *,
    settings: Settings,
    target_date: date | None = None,
) -> OperationsOccupancyResponse:
    """Return room matrix keeping activation, condition, reservation & occupancy distinct."""
    now = utc_now()
    _, tz_name = _resolve_hotel_timezone(db, settings)
    day = target_date or to_hotel_date(now, tz_name)
    tomorrow = day + timedelta(days=1)

    rooms = list(
        db.scalars(
            select(Room)
            .options(selectinload(Room.floor), selectinload(Room.room_type))
            .order_by(Room.room_number.asc())
        ).all()
    )
    active_assignments = list(
        db.scalars(
            select(StayRoomAssignment)
            .options(selectinload(StayRoomAssignment.stay).selectinload(Stay.booking))
            .where(StayRoomAssignment.status == StayAssignmentStatus.ACTIVE)
        ).all()
    )
    allocs_today = list(
        db.scalars(
            select(RoomAllocation).where(
                RoomAllocation.status.in_(ACTIVE_ALLOCATION_STATUSES),
                RoomAllocation.start_date < tomorrow,
                RoomAllocation.end_date > day,
            )
        ).all()
    )

    occ_by_room = {a.room_id: a for a in active_assignments}
    alloc_by_room = {a.room_id: a for a in allocs_today}

    items: list[RoomOccupancyItem] = []
    occupied_cnt = 0
    reserved_not_occ_cnt = 0
    ready_unocc_cnt = 0
    cleaning_cnt = 0
    maintenance_cnt = 0
    overdue_cnt = 0

    for room in rooms:
        assign = occ_by_room.get(room.id)
        alloc = alloc_by_room.get(room.id)
        is_occ = assign is not None
        is_overdue = False
        active_stay_id: uuid.UUID | None = None
        active_ref: str | None = None
        planned_out: date | None = None
        if assign is not None:
            occupied_cnt += 1
            active_stay_id = assign.stay_id
            active_ref = assign.stay.booking.booking_reference
            planned_out = assign.stay.booking.check_out_date
            is_overdue = planned_out < day
            if is_overdue:
                overdue_cnt += 1
        elif alloc is not None:
            reserved_not_occ_cnt += 1
        elif room.is_active and room.operational_state == OperationalState.READY:
            ready_unocc_cnt += 1

        if room.is_active:
            if room.operational_state == OperationalState.CLEANING:
                cleaning_cnt += 1
            elif room.operational_state == OperationalState.MAINTENANCE:
                maintenance_cnt += 1

        items.append(
            RoomOccupancyItem(
                room_id=room.id,
                room_number=room.room_number,
                floor_id=room.floor_id,
                floor_number=room.floor.floor_number,
                room_type_id=room.room_type_id,
                room_type_code=room.room_type.code,
                is_active=room.is_active,
                operational_state=room.operational_state,
                is_occupied=is_occ,
                active_stay_id=active_stay_id,
                active_booking_reference=active_ref,
                planned_check_out_date=planned_out,
                is_overdue=is_overdue,
                has_active_reservation_today=alloc is not None,
                reservation_allocation_status=alloc.status if alloc is not None else None,
            )
        )

    return OperationsOccupancyResponse(
        as_of=now,
        hotel_date=day,
        hotel_timezone=tz_name,
        total_rooms=len(rooms),
        active_rooms=sum(1 for r in rooms if r.is_active),
        occupied_rooms=occupied_cnt,
        reserved_not_occupied_rooms=reserved_not_occ_cnt,
        ready_unoccupied_rooms=ready_unocc_cnt,
        cleaning_rooms=cleaning_cnt,
        maintenance_rooms=maintenance_cnt,
        overdue_stays=overdue_cnt,
        rooms=items,
    )
