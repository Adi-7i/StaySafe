"""Caller-transaction allocation writes and append-only scheduling audit."""

import uuid
from datetime import UTC
from typing import Any

from psycopg.errors import ExclusionViolation, UniqueViolation
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from stayeasy.core.exceptions import BadRequestError, ConflictError, NotFoundError
from stayeasy.core.time import utc_now
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.audit.service import record_audit
from stayeasy.modules.banquet.allocation_models import (
    ALLOCATION_EXCLUSION,
    MAINTENANCE_AUDIT_TARGET,
    RESERVATION_AUDIT_TARGET,
    RESERVATION_BLOCK_UNIQUE,
    AllocationCategory,
    BanquetAllocation,
    BanquetReservation,
)
from stayeasy.modules.banquet.allocation_schemas import (
    AllocationSummary,
    MaintenanceCreate,
    MaintenancePatch,
    MaintenanceResponse,
    ReservationSchedule,
)
from stayeasy.modules.banquet.booking_models import BanquetBooking, BookingState
from stayeasy.modules.banquet.models import BanquetHall, BanquetHallLayout, HallCondition
from stayeasy.modules.banquet.occupancy import ensure_physical_window
from stayeasy.modules.banquet.operating_hours import MINUTES_PER_DAY, hall_open_for_window
from stayeasy.modules.banquet.scheduling import Schedule, build_schedule
from stayeasy.modules.hotel.models import Hotel

_HOTEL_ID = select(Hotel.id).scalar_subquery()


def lock_halls(db: Session, *hall_ids: uuid.UUID) -> dict[uuid.UUID, BanquetHall]:
    """Lock hall records in UUID order after locking any existing allocation being edited."""
    db.flush()
    rows = db.scalars(
        select(BanquetHall)
        .where(BanquetHall.id.in_(hall_ids), BanquetHall.hotel_id == _HOTEL_ID)
        .order_by(BanquetHall.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    halls = {hall.id: hall for hall in rows}
    if halls.keys() != set(hall_ids):
        raise NotFoundError("Banquet hall was not found.", code="banquet_hall_not_found")
    return halls


def get_allocation(
    db: Session,
    allocation_id: uuid.UUID,
    *,
    category: AllocationCategory | None = None,
    lock: bool = False,
) -> BanquetAllocation:
    query = select(BanquetAllocation).where(
        BanquetAllocation.id == allocation_id,
        BanquetAllocation.hotel_id == _HOTEL_ID,
    )
    if category is not None:
        query = query.where(BanquetAllocation.category == category)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    allocation = db.scalar(query)
    if allocation is None:
        raise NotFoundError(
            "Banquet allocation was not found.", code="banquet_allocation_not_found"
        )
    return allocation


def _ensure_blocking(allocation: BanquetAllocation) -> None:
    if not allocation.is_blocking:
        raise ConflictError(
            "This allocation has already been released.", code="banquet_allocation_released"
        )


def validate_reservation_eligibility(
    db: Session, hall: BanquetHall, payload: ReservationSchedule
) -> None:
    if not hall.is_active:
        raise ConflictError("The banquet hall is inactive.", code="banquet_hall_inactive")
    if hall.operational_condition == HallCondition.MAINTENANCE:
        raise ConflictError(
            "The end of the hall's current maintenance is unknown.",
            code="banquet_maintenance_end_unknown",
        )
    if hall.operating_duration_minutes < MINUTES_PER_DAY:
        window = build_schedule(
            payload.start_at,
            payload.end_at,
            payload.setup_minutes,
            payload.cleanup_minutes,
        )
        if not db.scalar(
            select(hall_open_for_window(window, select(Hotel.timezone).scalar_subquery())).where(
                BanquetHall.id == hall.id
            )
        ):
            raise ConflictError(
                "The reservation and its buffers must fit the hall's operating hours.",
                code="banquet_outside_operating_hours",
            )
    maximum = hall.max_capacity
    if payload.layout_id is not None:
        capacity = db.scalar(
            select(BanquetHallLayout.max_capacity).where(
                BanquetHallLayout.id == payload.layout_id, BanquetHallLayout.hall_id == hall.id
            )
        )
        if capacity is None:
            raise NotFoundError(
                "Layout was not found for the selected hall.", code="banquet_layout_not_found"
            )
        maximum = min(maximum, capacity)
    if payload.guest_count > maximum:
        raise ConflictError(
            "The selected hall or layout cannot accommodate the requested guest count.",
            code="banquet_capacity_conflict",
        )


def reservation_blocks_future(
    db: Session,
    hall_id: uuid.UUID,
    *,
    smaller_capacity: int | None = None,
    layout_id: uuid.UUID | None = None,
) -> bool:
    """Configuration guard used while holding the same hall lock as scheduling writers."""
    query = select(BanquetAllocation.id).where(
        BanquetAllocation.hall_id == hall_id,
        BanquetAllocation.category == AllocationCategory.RESERVATION,
        BanquetAllocation.released_at.is_(None),
        BanquetAllocation.effective_range.overlaps(Range(utc_now(), None, bounds="[)")),
    )
    actual = select(BanquetBooking.id).where(BanquetBooking.hall_id == hall_id)
    if smaller_capacity is None:
        actual = actual.where(
            or_(
                BanquetBooking.status == BookingState.IN_PROGRESS,
                (BanquetBooking.status == BookingState.COMPLETED)
                & (BanquetBooking.cleanup_until > utc_now()),
            )
        )
    else:
        query = query.where(BanquetAllocation.guest_count > smaller_capacity)
        actual = actual.where(
            BanquetBooking.status == BookingState.IN_PROGRESS,
            BanquetBooking.guest_count > smaller_capacity,
        )
    if layout_id is not None:
        query = query.where(BanquetAllocation.layout_id == layout_id)
        actual = actual.where(BanquetBooking.layout_id == layout_id)
    return bool(db.scalar(select(or_(query.exists(), actual.exists()))))


def allocation_summary(allocation: BanquetAllocation) -> AllocationSummary:
    start, end = allocation.effective_range.lower, allocation.effective_range.upper
    if start is None or end is None:
        raise RuntimeError("The stored banquet allocation must have finite bounds.")
    return AllocationSummary(
        id=allocation.id,
        hall_id=allocation.hall_id,
        category=allocation.category,
        start_at=allocation.start_at.astimezone(UTC),
        end_at=allocation.end_at.astimezone(UTC),
        setup_minutes=allocation.setup_minutes,
        cleanup_minutes=allocation.cleanup_minutes,
        effective_start=start.astimezone(UTC),
        effective_end=end.astimezone(UTC),
        is_blocking=allocation.is_blocking,
    )


def maintenance_response(allocation: BanquetAllocation) -> MaintenanceResponse:
    if allocation.maintenance_reason is None:
        raise RuntimeError("A maintenance block must have a reason.")
    return MaintenanceResponse(
        **allocation_summary(allocation).model_dump(),
        reason=allocation.maintenance_reason,
        note=allocation.maintenance_note,
        created_at=allocation.created_at,
        updated_at=allocation.updated_at,
        created_by_id=allocation.created_by_id,
        updated_by_id=allocation.updated_by_id,
        released_at=allocation.released_at,
        released_by_id=allocation.released_by_id,
        release_reason=allocation.release_reason,
    )


def audit_target(category: AllocationCategory) -> str:
    return (
        MAINTENANCE_AUDIT_TARGET
        if category == AllocationCategory.MAINTENANCE
        else RESERVATION_AUDIT_TARGET
    )


def _snapshot(allocation: BanquetAllocation) -> dict[str, Any]:
    return allocation_summary(allocation).model_dump(mode="json") | {
        "hotel_id": allocation.hotel_id,
        "reservation_id": allocation.reservation_id,
        "layout_id": allocation.layout_id,
        "guest_count": allocation.guest_count,
        "maintenance_reason": allocation.maintenance_reason,
        "maintenance_note": allocation.maintenance_note,
        "released_at": allocation.released_at,
        "released_by_id": allocation.released_by_id,
        "release_reason": allocation.release_reason,
    }


def _persist(
    db: Session,
    allocation: BanquetAllocation,
    actor: AuthenticatedActor,
    *,
    action: str,
    before: dict[str, Any] | None,
    reason: str | None,
) -> BanquetAllocation:
    try:
        db.flush()
    except IntegrityError as exc:
        if isinstance(exc.orig, ExclusionViolation) and (
            exc.orig.diag.constraint_name == ALLOCATION_EXCLUSION
        ):
            raise ConflictError(
                "The hall already has a blocking allocation in that effective interval.",
                code="banquet_allocation_conflict",
            ) from exc
        if isinstance(exc.orig, UniqueViolation) and (
            exc.orig.diag.constraint_name == RESERVATION_BLOCK_UNIQUE
        ):
            raise ConflictError(
                "The reservation already has a blocking allocation.",
                code="banquet_reservation_already_allocated",
            ) from exc
        raise
    record_audit(
        db,
        actor_id=actor.user_id,
        action=action,
        target_type=audit_target(allocation.category),
        target_id=allocation.id,
        old_values=before,
        new_values={"reason": reason, "allocation": _snapshot(allocation)},
    )
    return allocation


def create_reservation_allocation(
    db: Session,
    reservation_id: uuid.UUID,
    payload: ReservationSchedule,
    actor: AuthenticatedActor,
) -> BanquetAllocation:
    """Add a validated blocking allocation to the caller's booking transaction."""
    # B04 supplies an owner created within its transaction or acquired before this call.
    hall = lock_halls(db, payload.hall_id)[payload.hall_id]
    if (
        db.scalar(
            select(BanquetReservation.id).where(
                BanquetReservation.id == reservation_id,
                BanquetReservation.hotel_id == hall.hotel_id,
            )
        )
        is None
    ):
        raise NotFoundError(
            "Banquet reservation owner was not found.", code="banquet_reservation_not_found"
        )
    validate_reservation_eligibility(db, hall, payload)
    ensure_physical_window(
        db,
        hall.id,
        build_schedule(
            payload.start_at, payload.end_at, payload.setup_minutes, payload.cleanup_minutes
        ),
        exclude_booking_id=reservation_id,
    )
    allocation = BanquetAllocation(
        **payload.model_dump(),
        hotel_id=hall.hotel_id,
        reservation_id=reservation_id,
        category=AllocationCategory.RESERVATION,
        created_by_id=actor.user_id,
        updated_by_id=actor.user_id,
    )
    db.add(allocation)
    return _persist(
        db, allocation, actor, action="banquet.allocation.created", before=None, reason=None
    )


def modify_reservation_allocation(
    db: Session,
    allocation_id: uuid.UUID,
    payload: ReservationSchedule,
    actor: AuthenticatedActor,
    *,
    reason: str,
) -> BanquetAllocation:
    """Update the original row in place. A failed flush requires caller rollback."""
    allocation = get_allocation(
        db, allocation_id, category=AllocationCategory.RESERVATION, lock=True
    )
    _ensure_blocking(allocation)
    hall = lock_halls(db, allocation.hall_id, payload.hall_id)[payload.hall_id]
    validate_reservation_eligibility(db, hall, payload)
    ensure_physical_window(
        db,
        hall.id,
        build_schedule(
            payload.start_at, payload.end_at, payload.setup_minutes, payload.cleanup_minutes
        ),
        exclude_booking_id=allocation.reservation_id,
    )
    return _modify(
        db,
        allocation,
        actor,
        payload.model_dump(),
        action="banquet.allocation.updated",
        reason=reason,
    )


def create_maintenance(
    db: Session,
    hall_id: uuid.UUID,
    payload: MaintenanceCreate,
    actor: AuthenticatedActor,
) -> BanquetAllocation:
    hall = lock_halls(db, hall_id)[hall_id]
    ensure_physical_window(db, hall.id, build_schedule(payload.start_at, payload.end_at))
    allocation = BanquetAllocation(
        hall_id=hall.id,
        hotel_id=hall.hotel_id,
        category=AllocationCategory.MAINTENANCE,
        start_at=payload.start_at,
        end_at=payload.end_at,
        maintenance_reason=payload.reason,
        maintenance_note=payload.note,
        created_by_id=actor.user_id,
        updated_by_id=actor.user_id,
    )
    db.add(allocation)
    return _persist(
        db,
        allocation,
        actor,
        action="banquet.maintenance.created",
        before=None,
        reason=payload.reason,
    )


def _schedule_for_patch(allocation: BanquetAllocation, payload: MaintenancePatch) -> Schedule:
    try:
        return build_schedule(
            payload.start_at or allocation.start_at, payload.end_at or allocation.end_at
        )
    except ValueError as exc:
        raise BadRequestError(str(exc), code="banquet_invalid_interval") from exc


def modify_maintenance(
    db: Session,
    allocation_id: uuid.UUID,
    payload: MaintenancePatch,
    actor: AuthenticatedActor,
) -> BanquetAllocation:
    allocation = get_allocation(
        db, allocation_id, category=AllocationCategory.MAINTENANCE, lock=True
    )
    _ensure_blocking(allocation)
    lock_halls(db, allocation.hall_id)
    window = _schedule_for_patch(allocation, payload)
    if (window.start_at, window.end_at) != (allocation.start_at, allocation.end_at):
        ensure_physical_window(db, allocation.hall_id, window)
    fields: dict[str, Any] = {"start_at": window.start_at, "end_at": window.end_at}
    if payload.maintenance_reason is not None:
        fields["maintenance_reason"] = payload.maintenance_reason
    if "note" in payload.model_fields_set:
        fields["maintenance_note"] = payload.note
    return _modify(
        db, allocation, actor, fields, action="banquet.maintenance.updated", reason=payload.reason
    )


def _modify(
    db: Session,
    allocation: BanquetAllocation,
    actor: AuthenticatedActor,
    fields: dict[str, Any],
    *,
    action: str,
    reason: str,
) -> BanquetAllocation:
    changes = {key: value for key, value in fields.items() if getattr(allocation, key) != value}
    if not changes:
        return allocation
    before = _snapshot(allocation)
    for key, value in changes.items():
        setattr(allocation, key, value)
    allocation.updated_by_id = actor.user_id
    return _persist(db, allocation, actor, action=action, before=before, reason=reason)


def release_allocation(
    db: Session,
    allocation_id: uuid.UUID,
    actor: AuthenticatedActor,
    *,
    reason: str,
    category: AllocationCategory | None = None,
) -> BanquetAllocation:
    clean_reason = reason.strip()
    if not clean_reason or len(clean_reason) > 500 or "\x00" in clean_reason:
        raise BadRequestError("A release reason of 1 to 500 characters is required.")
    allocation = get_allocation(db, allocation_id, category=category, lock=True)
    _ensure_blocking(allocation)
    lock_halls(db, allocation.hall_id)
    before = _snapshot(allocation)
    allocation.released_at = utc_now()
    allocation.released_by_id = actor.user_id
    allocation.release_reason = clean_reason
    allocation.updated_by_id = actor.user_id
    action = (
        "banquet.maintenance.released"
        if allocation.category == AllocationCategory.MAINTENANCE
        else "banquet.allocation.released"
    )
    return _persist(db, allocation, actor, action=action, before=before, reason=clean_reason)
