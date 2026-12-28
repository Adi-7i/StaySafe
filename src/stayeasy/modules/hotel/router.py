"""HTTP routes for single-hotel property, floors, room types, rooms, and overview."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status

from stayeasy.api.deps import DbSession, require_permissions
from stayeasy.core.constants import ClimateType, OperationalState
from stayeasy.core.pagination import PageResponse
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.hotel.schemas import (
    FloorCreate,
    FloorResponse,
    FloorUpdate,
    FloorWiseRoomOverviewResponse,
    HotelResponse,
    HotelUpsert,
    PropertyUpdate,
    RoomCreate,
    RoomHistoryEntry,
    RoomLifecycleRequest,
    RoomResponse,
    RoomStateUpdate,
    RoomTypeCreate,
    RoomTypeResponse,
    RoomTypeUpdate,
    RoomUpdate,
)
from stayeasy.modules.hotel.service import (
    activate_room,
    create_floor,
    create_room,
    create_room_type,
    deactivate_room,
    get_floor,
    get_floor_wise_room_overview,
    get_hotel,
    get_room,
    get_room_history,
    get_room_type,
    list_floors,
    list_room_types,
    list_rooms_paginated,
    to_room_response,
    update_floor,
    update_property,
    update_room,
    update_room_operational_state,
    update_room_type,
    upsert_hotel,
)

router = APIRouter(tags=["Property & Rooms"])


# --- Property (canonical /property + backward-compatible /hotel aliases) ---
@router.get("/property", response_model=HotelResponse, summary="Get hotel property configuration")
@router.get("/hotel", response_model=HotelResponse, summary="Get hotel configuration (alias)")
def read_hotel(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_READ))],
) -> HotelResponse:
    return HotelResponse.model_validate(get_hotel(db))


@router.patch(
    "/property",
    response_model=HotelResponse,
    summary="Update hotel property configuration",
)
def patch_property(
    payload: PropertyUpdate,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.HOTEL_MANAGE))],
) -> HotelResponse:
    return HotelResponse.model_validate(update_property(db, payload=payload, actor=actor))


@router.put("/hotel", response_model=HotelResponse, summary="Create or update hotel property")
def put_hotel(
    payload: HotelUpsert,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.HOTEL_MANAGE))],
) -> HotelResponse:
    return HotelResponse.model_validate(upsert_hotel(db, payload=payload, actor=actor))


# --- Floors ---
@router.get("/floors", response_model=list[FloorResponse], summary="List floors")
def read_floors(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_READ))],
    include_inactive: bool = Query(default=False),
) -> list[FloorResponse]:
    return [
        FloorResponse.model_validate(f) for f in list_floors(db, include_inactive=include_inactive)
    ]


@router.post(
    "/floors",
    response_model=FloorResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create floor",
)
def add_floor(
    payload: FloorCreate,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_MANAGE))],
) -> FloorResponse:
    return FloorResponse.model_validate(create_floor(db, payload=payload, actor=actor))


@router.get("/floors/{floor_id}", response_model=FloorResponse, summary="Get floor details")
def read_floor(
    floor_id: uuid.UUID,
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_READ))],
) -> FloorResponse:
    return FloorResponse.model_validate(get_floor(db, floor_id))


@router.patch("/floors/{floor_id}", response_model=FloorResponse, summary="Update floor")
def patch_floor(
    floor_id: uuid.UUID,
    payload: FloorUpdate,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_MANAGE))],
) -> FloorResponse:
    return FloorResponse.model_validate(
        update_floor(db, floor_id=floor_id, payload=payload, actor=actor)
    )


# --- Room Types ---
@router.get("/room-types", response_model=list[RoomTypeResponse], summary="List room types")
def read_room_types(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_READ))],
    include_inactive: bool = Query(default=False),
    climate_type: ClimateType | None = Query(default=None),
) -> list[RoomTypeResponse]:
    return [
        RoomTypeResponse.model_validate(rt)
        for rt in list_room_types(db, include_inactive=include_inactive, climate_type=climate_type)
    ]


@router.post(
    "/room-types",
    response_model=RoomTypeResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create room type",
)
def add_room_type(
    payload: RoomTypeCreate,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_MANAGE))],
) -> RoomTypeResponse:
    return RoomTypeResponse.model_validate(create_room_type(db, payload=payload, actor=actor))


@router.get(
    "/room-types/{room_type_id}",
    response_model=RoomTypeResponse,
    summary="Get room type details",
)
def read_room_type(
    room_type_id: uuid.UUID,
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_READ))],
) -> RoomTypeResponse:
    return RoomTypeResponse.model_validate(get_room_type(db, room_type_id))


@router.patch(
    "/room-types/{room_type_id}",
    response_model=RoomTypeResponse,
    summary="Update room type",
)
def patch_room_type(
    room_type_id: uuid.UUID,
    payload: RoomTypeUpdate,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_MANAGE))],
) -> RoomTypeResponse:
    return RoomTypeResponse.model_validate(
        update_room_type(db, room_type_id=room_type_id, payload=payload, actor=actor)
    )


# --- Rooms & Floor-wise Overview ---
@router.get(
    "/rooms/overview/by-floor",
    response_model=FloorWiseRoomOverviewResponse,
    summary="Floor-wise room inventory and operational condition overview",
)
def read_floor_overview(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_READ))],
    include_inactive_floors: bool = Query(default=True),
) -> FloorWiseRoomOverviewResponse:
    return get_floor_wise_room_overview(db, include_inactive_floors=include_inactive_floors)


@router.get(
    "/rooms",
    response_model=PageResponse[RoomResponse],
    summary="List rooms with filtering, sorting, and pagination",
)
def read_rooms(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_READ))],
    floor_id: uuid.UUID | None = Query(default=None),
    room_type_id: uuid.UUID | None = Query(default=None),
    climate_type: ClimateType | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    operational_state: OperationalState | None = Query(default=None),
    q: str | None = Query(default=None, max_length=32),
    sort_by: Literal["room_number", "floor_number", "created_at"] = Query(default="room_number"),
    sort_dir: Literal["asc", "desc"] = Query(default="asc"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> PageResponse[RoomResponse]:
    rooms, total = list_rooms_paginated(
        db,
        floor_id=floor_id,
        room_type_id=room_type_id,
        climate_type=climate_type,
        is_active=is_active,
        operational_state=operational_state,
        query=q,
        sort_by=sort_by,
        sort_dir=sort_dir,
        limit=limit,
        offset=offset,
    )
    return PageResponse(
        items=[to_room_response(room) for room in rooms],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/rooms/{room_id}", response_model=RoomResponse, summary="Get room details")
def read_room(
    room_id: uuid.UUID,
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_READ))],
) -> RoomResponse:
    return to_room_response(get_room(db, room_id))


@router.post(
    "/rooms",
    response_model=RoomResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create room",
)
def add_room(
    payload: RoomCreate,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_MANAGE))],
) -> RoomResponse:
    return to_room_response(create_room(db, payload=payload, actor=actor))


@router.patch("/rooms/{room_id}", response_model=RoomResponse, summary="Update room configuration")
def patch_room(
    room_id: uuid.UUID,
    payload: RoomUpdate,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_MANAGE))],
) -> RoomResponse:
    return to_room_response(update_room(db, room_id=room_id, payload=payload, actor=actor))


@router.post(
    "/rooms/{room_id}/activate",
    response_model=RoomResponse,
    summary="Activate room in hotel inventory",
)
def activate_room_route(
    room_id: uuid.UUID,
    payload: RoomLifecycleRequest,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_MANAGE))],
) -> RoomResponse:
    return to_room_response(activate_room(db, room_id=room_id, reason=payload.reason, actor=actor))


@router.post(
    "/rooms/{room_id}/deactivate",
    response_model=RoomResponse,
    summary="Deactivate room without deleting historical records",
)
def deactivate_room_route(
    room_id: uuid.UUID,
    payload: RoomLifecycleRequest,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_MANAGE))],
) -> RoomResponse:
    return to_room_response(
        deactivate_room(db, room_id=room_id, reason=payload.reason, actor=actor)
    )


@router.patch(
    "/rooms/{room_id}/operational-condition",
    response_model=RoomResponse,
    summary="Transition room operational condition (READY/CLEANING/MAINTENANCE)",
)
@router.patch(
    "/rooms/{room_id}/state",
    response_model=RoomResponse,
    summary="Update room operational condition (alias)",
)
def patch_room_state(
    room_id: uuid.UUID,
    payload: RoomStateUpdate,
    db: DbSession,
    actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_STATE_UPDATE))
    ],
) -> RoomResponse:
    return to_room_response(
        update_room_operational_state(db, room_id=room_id, payload=payload, actor=actor)
    )


@router.get(
    "/rooms/{room_id}/history",
    response_model=list[RoomHistoryEntry],
    summary="Get read-only room configuration and operational condition history",
)
def read_room_history(
    room_id: uuid.UUID,
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_HISTORY_READ))
    ],
) -> list[RoomHistoryEntry]:
    return get_room_history(db, room_id=room_id)
