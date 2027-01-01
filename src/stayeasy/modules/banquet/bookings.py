"""Transactional banquet agreements, schedule amendments and event execution."""

import uuid
from datetime import datetime, timedelta

from psycopg.errors import UniqueViolation
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from stayeasy.core.exceptions import BadRequestError, ConflictError, NotFoundError
from stayeasy.core.time import utc_now
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.audit.service import record_audit
from stayeasy.modules.banquet import allocations, customers, financials
from stayeasy.modules.banquet.allocation_models import (
    AllocationCategory,
    BanquetAllocation,
    BanquetReservation,
)
from stayeasy.modules.banquet.allocation_schemas import ReservationSchedule
from stayeasy.modules.banquet.booking_models import (
    BOOKING_AUDIT_TARGET,
    OCCUPANCY_UNIQUE,
    BanquetBooking,
    BookingState,
)
from stayeasy.modules.banquet.booking_schemas import (
    BookingCreate,
    BookingDetail,
    BookingPatch,
    ChangeHallRequest,
    ExtendRequest,
    RescheduleRequest,
)
from stayeasy.modules.banquet.models import BanquetHallRate, EventType, HallCondition
from stayeasy.modules.banquet.occupancy import ensure_hall_clear_for_start
from stayeasy.modules.hotel.models import Hotel
from stayeasy.modules.hotel.service import get_hotel

_PRE_EVENT = (BookingState.PROVISIONAL, BookingState.CONFIRMED)
_PROPERTY = select(Hotel.id).scalar_subquery()
_SNAPSHOT_EXCLUDE = {
    "event_name",
    "description",
    "operational_notes",
    "external_reference",
    "financial_settlement",
    "created_at",
    "updated_at",
    "created_by_id",
    "updated_by_id",
}


def get_booking(db: Session, booking_id: uuid.UUID, *, lock: bool = False) -> BanquetBooking:
    query = select(BanquetBooking).where(
        BanquetBooking.id == booking_id, BanquetBooking.hotel_id == _PROPERTY
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    booking = db.scalar(query)
    if booking is None:
        raise NotFoundError("Banquet booking was not found.", code="banquet_booking_not_found")
    return booking


def _require_state(booking: BanquetBooking, *allowed: BookingState) -> None:
    if booking.status not in allowed:
        raise ConflictError(
            "The booking's current state does not allow this operation.",
            code="banquet_invalid_booking_state",
            details={"status": booking.status},
        )


def _event_type(db: Session, event_type_id: uuid.UUID, hotel_id: uuid.UUID) -> None:
    event_type = db.scalar(
        select(EventType)
        .where(EventType.id == event_type_id, EventType.hotel_id == hotel_id)
        .with_for_update(read=True)
    )
    if event_type is None:
        raise NotFoundError("Event type was not found.", code="banquet_event_type_not_found")
    if not event_type.is_active:
        raise ConflictError("The event type is inactive.", code="banquet_event_type_inactive")


def _rate(
    db: Session, rate_id: uuid.UUID, hall_id: uuid.UUID, hotel_id: uuid.UUID
) -> BanquetHallRate:
    rate = db.scalar(
        select(BanquetHallRate).where(
            BanquetHallRate.id == rate_id,
            BanquetHallRate.hall_id == hall_id,
            BanquetHallRate.hotel_id == hotel_id,
        )
    )
    if rate is None:
        raise NotFoundError("The rate was not found for this hall.", code="banquet_rate_not_found")
    if not rate.is_active:
        raise ConflictError("Select an active rate for this hall.", code="banquet_rate_inactive")
    return rate


def _snapshot(booking: BanquetBooking) -> dict[str, object]:
    return BookingDetail.model_validate(booking).model_dump(mode="json", exclude=_SNAPSHOT_EXCLUDE)


def _save(
    db: Session,
    booking: BanquetBooking,
    actor: AuthenticatedActor,
    action: str,
    before: dict[str, object] | None = None,
    *,
    reason: str | None = None,
    changed_fields: list[str] | None = None,
) -> BanquetBooking:
    booking.updated_by_id = actor.user_id
    try:
        db.flush()
    except IntegrityError as exc:
        if (
            isinstance(exc.orig, UniqueViolation)
            and exc.orig.diag.constraint_name == OCCUPANCY_UNIQUE
        ):
            raise ConflictError(
                "An event is already in progress in this hall.", code="banquet_hall_physically_busy"
            ) from exc
        raise
    record_audit(
        db,
        actor_id=actor.user_id,
        target_type=BOOKING_AUDIT_TARGET,
        target_id=booking.id,
        action=f"banquet.booking.{action}",
        old_values=before,
        new_values=_snapshot(booking) | {"reason": reason, "changed_fields": changed_fields},
    )
    return booking


def _schedule(booking: BanquetBooking, **changes: object) -> ReservationSchedule:
    fields = {name: getattr(booking, name) for name in ReservationSchedule.model_fields}
    try:
        return ReservationSchedule.model_validate(fields | changes)
    except ValidationError as exc:
        raise BadRequestError(
            "The amended schedule or guest count is invalid.", code="banquet_invalid_schedule"
        ) from exc


def _live_end(schedule: ReservationSchedule) -> None:
    if schedule.end_at <= utc_now():
        raise ConflictError(
            "The planned event end must still be in the future.", code="banquet_event_window_ended"
        )


def _draft_schedule(db: Session, schedule: ReservationSchedule) -> None:
    hall = allocations.lock_halls(db, schedule.hall_id)[schedule.hall_id]
    allocations.validate_reservation_eligibility(db, hall, schedule)


def _agree(booking: BanquetBooking, rate: BanquetHallRate, actor: AuthenticatedActor) -> None:
    booking.rate_id = rate.id
    booking.agreed_basis = rate.charging_basis
    booking.agreed_rate = rate.amount
    booking.currency_code = rate.currency_code
    booking.rate_effective_from = rate.effective_from
    booking.agreed_at = utc_now()
    booking.agreed_by_id = actor.user_id


def _confirm(
    db: Session, booking: BanquetBooking, actor: AuthenticatedActor, rate_id: uuid.UUID | None
) -> None:
    selected = rate_id or booking.rate_id
    if selected is None:
        raise BadRequestError(
            "Select a hall rate before confirmation.", code="banquet_rate_required"
        )
    schedule = _schedule(booking)
    _live_end(schedule)
    allocation = allocations.create_reservation_allocation(db, booking.id, schedule, actor)
    _agree(booking, _rate(db, selected, booking.hall_id, booking.hotel_id), actor)
    booking.allocation_id = allocation.id
    booking.confirmed_at = utc_now()
    booking.confirmed_by_id = actor.user_id
    booking.status = BookingState.CONFIRMED


def create_booking(
    db: Session, payload: BookingCreate, actor: AuthenticatedActor
) -> BanquetBooking:
    hotel = get_hotel(db)
    identity = uuid.uuid4()
    contact = customers.booking_contact(db, payload.customer_id)
    _event_type(db, payload.event_type_id, hotel.id)
    db.add(
        BanquetReservation(
            id=identity,
            hotel_id=hotel.id,
            created_by_id=actor.user_id,
            updated_by_id=actor.user_id,
        )
    )
    booking = BanquetBooking(
        **payload.model_dump(exclude={"status"}),
        id=identity,
        hotel_id=hotel.id,
        reference=f"BQT-{utc_now().year:04d}-{identity.hex.upper()}",
        contact_snapshot=contact.model_dump(mode="json"),
        status=BookingState.PROVISIONAL,
        created_by_id=actor.user_id,
        updated_by_id=actor.user_id,
    )
    if payload.status == BookingState.CONFIRMED:
        _confirm(db, booking, actor, payload.rate_id)
    else:
        schedule = _schedule(booking)
        _live_end(schedule)
        _draft_schedule(db, schedule)
        if booking.rate_id is not None:
            _rate(db, booking.rate_id, booking.hall_id, booking.hotel_id)
    db.add(booking)
    action = "created_confirmed" if payload.status == BookingState.CONFIRMED else "created"
    return _save(db, booking, actor, action)


def confirm_booking(
    db: Session, booking_id: uuid.UUID, rate_id: uuid.UUID | None, actor: AuthenticatedActor
) -> BanquetBooking:
    booking = get_booking(db, booking_id, lock=True)
    _require_state(booking, BookingState.PROVISIONAL)
    before = _snapshot(booking)
    customers.booking_contact(db, booking.customer_id)
    _event_type(db, booking.event_type_id, booking.hotel_id)
    _confirm(db, booking, actor, rate_id)
    return _save(db, booking, actor, "confirmed", before)


def _amend_schedule(
    db: Session,
    booking: BanquetBooking,
    schedule: ReservationSchedule,
    actor: AuthenticatedActor,
    *,
    reason: str,
) -> None:
    _live_end(schedule)
    if booking.allocation_id is None:
        _draft_schedule(db, schedule)
    else:
        allocations.modify_reservation_allocation(
            db, booking.allocation_id, schedule, actor, reason=reason
        )
    for name, value in schedule.model_dump().items():
        setattr(booking, name, value)


def update_booking(
    db: Session, booking_id: uuid.UUID, payload: BookingPatch, actor: AuthenticatedActor
) -> BanquetBooking:
    booking = get_booking(db, booking_id, lock=True)
    _require_state(booking, *_PRE_EVENT)
    before = _snapshot(booking)
    fields = payload.model_dump(exclude_unset=True, exclude={"reason"})
    changes = {key: value for key, value in fields.items() if getattr(booking, key) != value}
    if not changes:
        return booking
    if changes.keys() & {"customer_id", "event_type_id", "rate_id"}:
        _require_state(booking, BookingState.PROVISIONAL)
    if payload.customer_id is not None and "customer_id" in changes:
        if financials.find_account(db, booking.id) is not None:
            raise ConflictError(
                "A booking with financial history retains its original customer.",
                code="banquet_financial_customer_locked",
            )
        booking.contact_snapshot = customers.booking_contact(db, payload.customer_id).model_dump(
            mode="json"
        )
    if payload.event_type_id is not None and "event_type_id" in changes:
        _event_type(db, payload.event_type_id, booking.hotel_id)
    if payload.rate_id is not None and "rate_id" in changes:
        allocations.lock_halls(db, booking.hall_id)
        _rate(db, payload.rate_id, booking.hall_id, booking.hotel_id)
    scheduling = {key: val for key, val in changes.items() if key in {"guest_count", "layout_id"}}
    if scheduling:
        _amend_schedule(db, booking, _schedule(booking, **scheduling), actor, reason=payload.reason)
    for key, value in changes.items():
        setattr(booking, key, value)
    return _save(
        db, booking, actor, "updated", before, reason=payload.reason, changed_fields=sorted(changes)
    )


def reschedule(
    db: Session, booking_id: uuid.UUID, payload: RescheduleRequest, actor: AuthenticatedActor
) -> BanquetBooking:
    booking = get_booking(db, booking_id, lock=True)
    _require_state(booking, *_PRE_EVENT)
    fields = payload.model_dump(exclude_none=True, exclude={"reason", "financial_change"})
    new_schedule = _schedule(booking, **fields)
    if new_schedule == _schedule(booking):
        if payload.financial_change is not None:
            raise BadRequestError("Change the schedule or post the financial entry separately.")
        return booking
    before = _snapshot(booking)
    _amend_schedule(db, booking, new_schedule, actor, reason=payload.reason)
    _save(db, booking, actor, "rescheduled", before, reason=payload.reason)
    financials.apply_amendment(db, booking, payload.financial_change, actor)
    return booking


def change_hall(
    db: Session, booking_id: uuid.UUID, payload: ChangeHallRequest, actor: AuthenticatedActor
) -> BanquetBooking:
    booking = get_booking(db, booking_id, lock=True)
    _require_state(booking, *_PRE_EVENT)
    if payload.hall_id == booking.hall_id:
        raise BadRequestError("Choose a different destination hall.", code="banquet_same_hall")
    if (
        booking.status == BookingState.CONFIRMED
        and payload.rate_id is None
        and not payload.retain_agreed_rate
    ):
        raise BadRequestError(
            "Select a destination rate or explicitly retain the agreed rate.",
            code="banquet_rate_decision_required",
        )
    if booking.status == BookingState.PROVISIONAL and payload.retain_agreed_rate:
        raise BadRequestError("A provisional booking has no agreed rate to retain.")
    before = _snapshot(booking)
    _amend_schedule(
        db,
        booking,
        _schedule(booking, hall_id=payload.hall_id, layout_id=payload.layout_id),
        actor,
        reason=payload.reason,
    )
    rate = (
        _rate(db, payload.rate_id, payload.hall_id, booking.hotel_id)
        if payload.rate_id is not None
        else None
    )
    if booking.status == BookingState.PROVISIONAL:
        booking.rate_id = payload.rate_id
    elif rate is not None:
        _agree(booking, rate, actor)
    _save(db, booking, actor, "hall_changed", before, reason=payload.reason)
    financials.apply_amendment(db, booking, payload.financial_change, actor)
    return booking


def extend(
    db: Session, booking_id: uuid.UUID, payload: ExtendRequest, actor: AuthenticatedActor
) -> BanquetBooking:
    booking = get_booking(db, booking_id, lock=True)
    _require_state(booking, *_PRE_EVENT, BookingState.IN_PROGRESS)
    if payload.end_at <= booking.end_at:
        raise BadRequestError(
            "The new end must be later than the current planned end.",
            code="banquet_invalid_extension",
        )
    before = _snapshot(booking)
    _amend_schedule(
        db, booking, _schedule(booking, end_at=payload.end_at), actor, reason=payload.reason
    )
    _save(db, booking, actor, "extended", before, reason=payload.reason)
    financials.apply_amendment(db, booking, payload.financial_change, actor)
    return booking


def _allocation_for_execution(db: Session, booking: BanquetBooking) -> BanquetAllocation:
    if booking.allocation_id is None:
        raise ConflictError(
            "The booking has no blocking allocation.", code="banquet_allocation_required"
        )
    row = allocations.get_allocation(
        db, booking.allocation_id, category=AllocationCategory.RESERVATION, lock=True
    )
    if row.reservation_id != booking.id or row.hall_id != booking.hall_id or not row.is_blocking:
        raise ConflictError(
            "The booking has no valid blocking allocation.", code="banquet_allocation_required"
        )
    return row


def start_event(
    db: Session, booking_id: uuid.UUID, actor: AuthenticatedActor, *, reason: str
) -> BanquetBooking:
    booking = get_booking(db, booking_id, lock=True)
    _require_state(booking, BookingState.CONFIRMED)
    allocation = _allocation_for_execution(db, booking)
    hall = allocations.lock_halls(db, booking.hall_id)[booking.hall_id]
    now = utc_now()
    if not hall.is_active or hall.operational_condition != HallCondition.READY:
        raise ConflictError(
            "The hall is not ready for commencement.", code="banquet_hall_not_ready"
        )
    if not booking.start_at <= now < booking.end_at or now not in allocation.effective_range:
        raise ConflictError(
            "Commencement must be within the planned event window.",
            code="banquet_start_outside_window",
        )
    end = allocation.effective_range.upper
    if end is None:
        raise RuntimeError("A booking allocation must have a planned end.")
    ensure_hall_clear_for_start(db, hall.id, now, end)
    before = _snapshot(booking)
    booking.status = BookingState.IN_PROGRESS
    booking.actual_start_at = now
    booking.started_by_id = actor.user_id
    return _save(db, booking, actor, "started", before, reason=reason)


def _cleanup_conflicts(
    db: Session, booking: BanquetBooking, actual_end: datetime, cleanup_until: datetime
) -> int:
    if cleanup_until <= actual_end:
        return 0
    return (
        db.scalar(
            select(func.count())
            .select_from(BanquetAllocation)
            .where(
                BanquetAllocation.hall_id == booking.hall_id,
                BanquetAllocation.id != booking.allocation_id,
                BanquetAllocation.released_at.is_(None),
                BanquetAllocation.effective_range.overlaps(
                    Range(actual_end, cleanup_until, bounds="[)")
                ),
            )
        )
        or 0
    )


def complete_event(
    db: Session, booking_id: uuid.UUID, actor: AuthenticatedActor, *, reason: str
) -> BanquetBooking:
    booking = get_booking(db, booking_id, lock=True)
    _require_state(booking, BookingState.IN_PROGRESS)
    allocation = _allocation_for_execution(db, booking)
    allocations.lock_halls(db, booking.hall_id)
    now = utc_now()
    planned_release = allocation.effective_range.upper
    if planned_release is None:
        raise RuntimeError("A booking allocation must have a planned end.")
    before = _snapshot(booking)
    booking.status = BookingState.COMPLETED
    booking.actual_end_at = now
    booking.completed_by_id = actor.user_id
    booking.cleanup_until = max(planned_release, now + timedelta(minutes=booking.cleanup_minutes))
    booking.cleanup_conflicts = _cleanup_conflicts(db, booking, now, booking.cleanup_until)
    _save(db, booking, actor, "completed", before, reason=reason)
    financials.audit_lifecycle(db, booking, actor, reason)
    return booking


def cancel_booking(
    db: Session, booking_id: uuid.UUID, actor: AuthenticatedActor, *, reason: str
) -> BanquetBooking:
    booking = get_booking(db, booking_id, lock=True)
    _require_state(booking, *_PRE_EVENT)
    before = _snapshot(booking)
    if booking.allocation_id is not None:
        allocations.release_allocation(
            db, booking.allocation_id, actor, reason=reason, category=AllocationCategory.RESERVATION
        )
    booking.status = BookingState.CANCELLED
    booking.cancelled_at = utc_now()
    booking.cancelled_by_id = actor.user_id
    booking.cancellation_reason = reason
    _save(db, booking, actor, "cancelled", before, reason=reason)
    financials.audit_lifecycle(db, booking, actor, reason)
    return booking
