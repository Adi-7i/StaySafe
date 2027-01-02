"""HTTP routes for reservations, walk-ins, bookings, amendments, and stays."""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Response, status

from stayeasy.api.deps import DbSession, require_permissions
from stayeasy.core.config import Settings, get_settings
from stayeasy.core.constants import BookingSource, BookingStatus
from stayeasy.core.pagination import PageResponse
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.bookings.schemas import (
    BookingCancelRequest,
    BookingCreate,
    BookingResponse,
    CheckInRequest,
    CheckOutRequest,
    ReservationAmendRequest,
    ReservationHistoryEntry,
    RoomChangeRequest,
    StayExtendRequest,
)
from stayeasy.modules.bookings.service import (
    amend_reservation,
    cancel_booking,
    change_room,
    check_in_booking,
    check_out_booking,
    confirm_booking,
    create_reservation_idempotent,
    current_hotel_date,
    extend_stay,
    get_booking,
    get_reservation_history,
    list_arrivals,
    list_bookings,
    list_departures,
)
from stayeasy.modules.guests.service import get_guest

router = APIRouter(tags=["Reservations & Bookings"])


@router.get(
    "/reservations",
    response_model=PageResponse[BookingResponse],
    summary="List reservations",
)
@router.get(
    "/bookings",
    response_model=PageResponse[BookingResponse],
    summary="List bookings (alias)",
)
def read_bookings(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.BOOKINGS_READ))],
    status_filter: BookingStatus | None = Query(default=None, alias="status"),
    source_filter: BookingSource | None = Query(default=None, alias="source"),
    guest_id: uuid.UUID | None = Query(default=None),
    reference: str | None = Query(default=None, max_length=32),
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> PageResponse[BookingResponse]:
    items, total = list_bookings(
        db,
        status_filter=status_filter,
        source_filter=source_filter,
        guest_id=guest_id,
        reference=reference,
        from_date=from_date,
        to_date=to_date,
        limit=limit,
        offset=offset,
    )
    return PageResponse(
        items=[BookingResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/reservations",
    response_model=BookingResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create reservation or walk-in (retry-safe with Idempotency-Key)",
)
@router.post(
    "/bookings",
    response_model=BookingResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create reservation or walk-in booking (alias)",
)
def add_booking(
    payload: BookingCreate,
    response: Response,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.BOOKINGS_CREATE))],
    settings: Annotated[Settings, Depends(get_settings)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> BookingResponse:
    booking_resp, replayed = create_reservation_idempotent(
        db,
        payload=payload,
        actor=actor,
        settings=settings,
        idempotency_key=idempotency_key,
    )
    if replayed:
        response.status_code = status.HTTP_200_OK
        response.headers["X-Idempotency-Replayed"] = "true"
    return booking_resp


@router.get(
    "/reservations/{booking_id}",
    response_model=BookingResponse,
    summary="Get reservation details with allocations and stay",
)
@router.get(
    "/bookings/{booking_id}",
    response_model=BookingResponse,
    summary="Get booking details (alias)",
)
def read_booking(
    booking_id: uuid.UUID,
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.BOOKINGS_READ))],
) -> BookingResponse:
    return BookingResponse.model_validate(get_booking(db, booking_id))


@router.patch(
    "/reservations/{booking_id}",
    response_model=BookingResponse,
    summary="Amend pre-check-in reservation atomically",
)
def amend_reservation_route(
    booking_id: uuid.UUID,
    payload: ReservationAmendRequest,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.BOOKINGS_MANAGE))],
) -> BookingResponse:
    return BookingResponse.model_validate(
        amend_reservation(db, booking_id=booking_id, payload=payload, actor=actor)
    )


@router.post(
    "/reservations/{booking_id}/confirm",
    response_model=BookingResponse,
    summary="Confirm pending reservation",
)
@router.post(
    "/bookings/{booking_id}/confirm",
    response_model=BookingResponse,
    summary="Confirm pending reservation (alias)",
)
def confirm_booking_route(
    booking_id: uuid.UUID,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.BOOKINGS_MANAGE))],
) -> BookingResponse:
    return BookingResponse.model_validate(confirm_booking(db, booking_id=booking_id, actor=actor))


@router.post(
    "/reservations/{booking_id}/cancel",
    response_model=BookingResponse,
    summary="Cancel reservation and release blocking allocation",
)
@router.post(
    "/bookings/{booking_id}/cancel",
    response_model=BookingResponse,
    summary="Cancel reservation preserving history (alias)",
)
def cancel_booking_route(
    booking_id: uuid.UUID,
    payload: BookingCancelRequest,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.BOOKINGS_CANCEL))],
) -> BookingResponse:
    return BookingResponse.model_validate(
        cancel_booking(db, booking_id=booking_id, payload=payload, actor=actor)
    )


@router.get(
    "/reservations/{booking_id}/history",
    response_model=list[ReservationHistoryEntry],
    summary="Get reservation audit history",
)
def read_reservation_history(
    booking_id: uuid.UUID,
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.BOOKINGS_READ))],
) -> list[ReservationHistoryEntry]:
    return get_reservation_history(db, booking_id=booking_id)


@router.post(
    "/bookings/{booking_id}/check-in",
    response_model=BookingResponse,
    summary="Check in guest",
)
def check_in_route(
    booking_id: uuid.UUID,
    payload: CheckInRequest,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.STAYS_CHECK_IN))],
) -> BookingResponse:
    return BookingResponse.model_validate(
        check_in_booking(db, booking_id=booking_id, payload=payload, actor=actor)
    )


@router.post(
    "/bookings/{booking_id}/check-out",
    response_model=BookingResponse,
    summary="Check out guest and move room to cleaning",
)
def check_out_route(
    booking_id: uuid.UUID,
    payload: CheckOutRequest,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.STAYS_CHECK_OUT))],
    settings: Annotated[Settings, Depends(get_settings)],
) -> BookingResponse:
    return BookingResponse.model_validate(
        check_out_booking(
            db, booking_id=booking_id, payload=payload, actor=actor, settings=settings
        )
    )


@router.post(
    "/bookings/{booking_id}/extend",
    response_model=BookingResponse,
    summary="Extend stay with availability check",
)
def extend_stay_route(
    booking_id: uuid.UUID,
    payload: StayExtendRequest,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.STAYS_EXTEND))],
) -> BookingResponse:
    return BookingResponse.model_validate(
        extend_stay(db, booking_id=booking_id, payload=payload, actor=actor)
    )


@router.post(
    "/bookings/{booking_id}/change-room",
    response_model=BookingResponse,
    summary="Change room atomically preserving allocation history",
)
def change_room_route(
    booking_id: uuid.UUID,
    payload: RoomChangeRequest,
    db: DbSession,
    actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.STAYS_ROOM_CHANGE))
    ],
) -> BookingResponse:
    return BookingResponse.model_validate(
        change_room(db, booking_id=booking_id, payload=payload, actor=actor)
    )


@router.get(
    "/stays/arrivals",
    response_model=list[BookingResponse],
    summary="List planned arrivals for a date",
)
def read_arrivals(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.BOOKINGS_READ))],
    settings: Annotated[Settings, Depends(get_settings)],
    target_date: date | None = Query(default=None, alias="date"),
) -> list[BookingResponse]:
    day = target_date or current_hotel_date(db, settings)
    return [BookingResponse.model_validate(b) for b in list_arrivals(db, target_date=day)]


@router.get(
    "/stays/departures",
    response_model=list[BookingResponse],
    summary="List active departures for a date",
)
def read_departures(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.BOOKINGS_READ))],
    settings: Annotated[Settings, Depends(get_settings)],
    target_date: date | None = Query(default=None, alias="date"),
) -> list[BookingResponse]:
    day = target_date or current_hotel_date(db, settings)
    return [BookingResponse.model_validate(b) for b in list_departures(db, target_date=day)]


@router.get(
    "/guests/{guest_id}/bookings",
    response_model=PageResponse[BookingResponse],
    summary="Get booking history for a guest",
)
def read_guest_bookings(
    guest_id: uuid.UUID,
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor,
        Depends(require_permissions(Permission.BOOKINGS_READ, Permission.GUESTS_HISTORY_READ)),
    ],
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> PageResponse[BookingResponse]:
    get_guest(db, guest_id)
    items, total = list_bookings(
        db, guest_id=guest_id, include_additional_occupant=True, limit=limit, offset=offset
    )
    return PageResponse(
        items=[BookingResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )
