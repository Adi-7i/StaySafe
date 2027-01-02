"""HTTP routes for Phase 08 stays, walk-ins, transfers, checkout, and operations."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Response, status

from stayeasy.api.deps import DbSession, require_permissions
from stayeasy.core.config import Settings, get_settings
from stayeasy.core.constants import StayStatus
from stayeasy.core.pagination import PageResponse
from stayeasy.core.time import BusinessDate
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.stays.schemas import (
    InHouseGuestItem,
    OperationsArrivalsResponse,
    OperationsDeparturesResponse,
    OperationsOccupancyResponse,
    ReservationCheckInRequest,
    StayCheckOutRequest,
    StayCheckOutResponse,
    StayDetailResponse,
    StayExtensionRequest,
    StayHistoryEntry,
    StayRoomTransferRequest,
    WalkInCheckInRequest,
)
from stayeasy.modules.stays.service import (
    check_in_reservation_idempotent,
    check_out_stay_idempotent,
    extend_stay_idempotent,
    get_operations_arrivals,
    get_operations_departures,
    get_operations_occupancy,
    get_stay_detail,
    get_stay_history,
    list_in_house_guests,
    list_stays,
    transfer_stay_room_idempotent,
    walk_in_check_in_idempotent,
)

router = APIRouter(tags=["Stays & Operations"])


@router.post(
    "/reservations/{booking_id}/check-in",
    response_model=StayDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Check in a confirmed reservation (retry-safe with Idempotency-Key)",
)
def check_in_reservation_route(
    booking_id: uuid.UUID,
    payload: ReservationCheckInRequest,
    response: Response,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.STAYS_CHECK_IN))],
    settings: Annotated[Settings, Depends(get_settings)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> StayDetailResponse:
    stay_resp, replayed = check_in_reservation_idempotent(
        db,
        booking_id=booking_id,
        payload=payload,
        actor=actor,
        settings=settings,
        idempotency_key=idempotency_key,
    )
    if replayed:
        response.status_code = status.HTTP_200_OK
        response.headers["X-Idempotency-Replayed"] = "true"
    return stay_resp


@router.post(
    "/stays/walk-in",
    response_model=StayDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Atomic walk-in reservation and check-in (retry-safe with Idempotency-Key)",
)
def walk_in_check_in_route(
    payload: WalkInCheckInRequest,
    response: Response,
    db: DbSession,
    actor: Annotated[
        AuthenticatedActor,
        Depends(require_permissions(Permission.STAYS_CHECK_IN, Permission.BOOKINGS_CREATE)),
    ],
    settings: Annotated[Settings, Depends(get_settings)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> StayDetailResponse:
    stay_resp, replayed = walk_in_check_in_idempotent(
        db,
        payload=payload,
        actor=actor,
        settings=settings,
        idempotency_key=idempotency_key,
    )
    if replayed:
        response.status_code = status.HTTP_200_OK
        response.headers["X-Idempotency-Replayed"] = "true"
    return stay_resp


@router.get(
    "/stays",
    response_model=PageResponse[StayDetailResponse],
    summary="List stays with filters",
)
def read_stays(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.STAYS_READ))],
    settings: Annotated[Settings, Depends(get_settings)],
    status_filter: StayStatus | None = Query(default=None, alias="status"),
    booking_id: uuid.UUID | None = Query(default=None),
    room_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> PageResponse[StayDetailResponse]:
    items, total = list_stays(
        db,
        settings=settings,
        status_filter=status_filter,
        booking_id=booking_id,
        room_id=room_id,
        limit=limit,
        offset=offset,
    )
    return PageResponse(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/stays/{stay_id}",
    response_model=StayDetailResponse,
    summary="Get stay details with room assignment history",
)
def read_stay(
    stay_id: uuid.UUID,
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.STAYS_READ))],
    settings: Annotated[Settings, Depends(get_settings)],
) -> StayDetailResponse:
    return get_stay_detail(db, stay_id=stay_id, settings=settings)


@router.post(
    "/stays/{stay_id}/extend",
    response_model=StayDetailResponse,
    summary="Extend an active stay (retry-safe with Idempotency-Key)",
)
def extend_stay_route(
    stay_id: uuid.UUID,
    payload: StayExtensionRequest,
    response: Response,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.STAYS_EXTEND))],
    settings: Annotated[Settings, Depends(get_settings)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> StayDetailResponse:
    stay_resp, replayed = extend_stay_idempotent(
        db,
        stay_id=stay_id,
        payload=payload,
        actor=actor,
        settings=settings,
        idempotency_key=idempotency_key,
    )
    if replayed:
        response.headers["X-Idempotency-Replayed"] = "true"
    return stay_resp


@router.post(
    "/stays/{stay_id}/transfer-room",
    response_model=StayDetailResponse,
    summary="Transfer active stay to another room atomically (retry-safe with Idempotency-Key)",
)
def transfer_room_route(
    stay_id: uuid.UUID,
    payload: StayRoomTransferRequest,
    response: Response,
    db: DbSession,
    actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.STAYS_ROOM_CHANGE))
    ],
    settings: Annotated[Settings, Depends(get_settings)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> StayDetailResponse:
    stay_resp, replayed = transfer_stay_room_idempotent(
        db,
        stay_id=stay_id,
        payload=payload,
        actor=actor,
        settings=settings,
        idempotency_key=idempotency_key,
    )
    if replayed:
        response.headers["X-Idempotency-Replayed"] = "true"
    return stay_resp


@router.post(
    "/stays/{stay_id}/check-out",
    response_model=StayCheckOutResponse,
    summary="Check out active stay and move room to cleaning (retry-safe with Idempotency-Key)",
)
def check_out_stay_route(
    stay_id: uuid.UUID,
    payload: StayCheckOutRequest,
    response: Response,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.STAYS_CHECK_OUT))],
    settings: Annotated[Settings, Depends(get_settings)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> StayCheckOutResponse:
    checkout_resp, replayed = check_out_stay_idempotent(
        db,
        stay_id=stay_id,
        payload=payload,
        actor=actor,
        settings=settings,
        idempotency_key=idempotency_key,
    )
    if replayed:
        response.headers["X-Idempotency-Replayed"] = "true"
    return checkout_resp


@router.get(
    "/stays/{stay_id}/history",
    response_model=list[StayHistoryEntry],
    summary="Get stay lifecycle audit and room assignment history",
)
def read_stay_history(
    stay_id: uuid.UUID,
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.STAYS_HISTORY_READ))
    ],
) -> list[StayHistoryEntry]:
    return get_stay_history(db, stay_id=stay_id)


@router.get(
    "/operations/arrivals",
    response_model=OperationsArrivalsResponse,
    summary="Expected vs actual arrivals for a hotel-local date",
)
def read_operations_arrivals(
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.STAYS_OCCUPANCY_READ))
    ],
    settings: Annotated[Settings, Depends(get_settings)],
    target_date: BusinessDate | None = Query(default=None, alias="date"),
) -> OperationsArrivalsResponse:
    return get_operations_arrivals(db, settings=settings, target_date=target_date)


@router.get(
    "/operations/departures",
    response_model=OperationsDeparturesResponse,
    summary="Expected, actual, and overdue departures for a hotel-local date",
)
def read_operations_departures(
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.STAYS_OCCUPANCY_READ))
    ],
    settings: Annotated[Settings, Depends(get_settings)],
    target_date: BusinessDate | None = Query(default=None, alias="date"),
) -> OperationsDeparturesResponse:
    return get_operations_departures(db, settings=settings, target_date=target_date)


@router.get(
    "/operations/in-house",
    response_model=PageResponse[InHouseGuestItem],
    summary="Paginated list of currently in-house guests",
)
def read_operations_in_house(
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.STAYS_OCCUPANCY_READ))
    ],
    settings: Annotated[Settings, Depends(get_settings)],
    only_overdue: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> PageResponse[InHouseGuestItem]:
    items, total = list_in_house_guests(
        db,
        settings=settings,
        only_overdue=only_overdue,
        limit=limit,
        offset=offset,
    )
    return PageResponse(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/operations/occupancy",
    response_model=OperationsOccupancyResponse,
    summary="Live room occupancy matrix separate from reservation and condition states",
)
def read_operations_occupancy(
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.STAYS_OCCUPANCY_READ))
    ],
    settings: Annotated[Settings, Depends(get_settings)],
    target_date: BusinessDate | None = Query(default=None, alias="date"),
) -> OperationsOccupancyResponse:
    return get_operations_occupancy(db, settings=settings, target_date=target_date)
