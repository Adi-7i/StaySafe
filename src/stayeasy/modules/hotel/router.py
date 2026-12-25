"""HTTP routes for single-hotel configuration, floors, room types, and rooms."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from stayeasy.api.deps import DbSession, require_permissions
from stayeasy.core.constants import OperationalState
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.hotel.schemas import (
    FloorCreate,
    FloorResponse,
    FloorUpdate,
    HotelResponse,
    HotelUpsert,
    RoomCreate,
    RoomResponse,
    RoomStateUpdate,
    RoomTypeCreate,
    RoomTypeResponse,
    RoomTypeUpdate,
    RoomUpdate,
)
from stayeasy.modules.hotel.service import (
    create_floor,
    create_room,
    create_room_type,
    get_hotel,
    get_room,
    list_floors,
    list_room_types,
    list_rooms,
    to_room_response,
    update_floor,
    update_room,
    update_room_operational_state,
    update_room_type,
    upsert_hotel,
)

router = APIRouter(tags=["Hotel & Rooms"])


@router.get("/hotel", response_model=HotelResponse, summary="Get hotel configuration")
def read_hotel(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_READ))],
) -> HotelResponse:
    return HotelResponse.model_validate(get_hotel(db))


@router.put("/hotel", response_model=HotelResponse, summary="Create or update hotel profile")
def put_hotel(
    payload: HotelUpsert,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.HOTEL_MANAGE))],
) -> HotelResponse:
    return HotelResponse.model_validate(upsert_hotel(db, payload=payload, actor=actor))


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


@router.get("/room-types", response_model=list[RoomTypeResponse], summary="List room types")
def read_room_types(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_READ))],
    include_inactive: bool = Query(default=False),
) -> list[RoomTypeResponse]:
    return [
        RoomTypeResponse.model_validate(rt)
        for rt in list_room_types(db, include_inactive=include_inactive)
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


@router.get("/rooms", response_model=list[RoomResponse], summary="List rooms")
def read_rooms(
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.ROOMS_READ))],
    floor_id: uuid.UUID | None = Query(default=None),
    room_type_id: uuid.UUID | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    operational_state: OperationalState | None = Query(default=None),
) -> list[RoomResponse]:
    rooms = list_rooms(
        db,
        floor_id=floor_id,
        room_type_id=room_type_id,
        is_active=is_active,
        operational_state=operational_state,
    )
    return [to_room_response(room) for room in rooms]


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


@router.patch(
    "/rooms/{room_id}/state",
    response_model=RoomResponse,
    summary="Update room cleaning/maintenance state",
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
