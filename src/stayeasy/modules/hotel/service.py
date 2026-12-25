"""Service layer for single-hotel config, floors, room types, and rooms."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from stayeasy.core.constants import OperationalState
from stayeasy.core.exceptions import ConflictError, NotFoundError
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.audit.service import record_audit
from stayeasy.modules.hotel.models import Floor, Hotel, Room, RoomType
from stayeasy.modules.hotel.schemas import (
    FloorCreate,
    FloorUpdate,
    HotelUpsert,
    RoomCreate,
    RoomResponse,
    RoomStateUpdate,
    RoomTypeCreate,
    RoomTypeUpdate,
    RoomUpdate,
)


def to_room_response(room: Room) -> RoomResponse:
    return RoomResponse(
        id=room.id,
        room_number=room.room_number,
        floor_id=room.floor_id,
        floor_number=room.floor.floor_number,
        floor_name=room.floor.name,
        room_type_id=room.room_type_id,
        room_type_code=room.room_type.code,
        room_type_name=room.room_type.name,
        effective_capacity=room.effective_capacity,
        effective_base_rate=room.effective_base_rate,
        is_active=room.is_active,
        operational_state=room.operational_state,
        notes=room.notes,
        created_at=room.created_at,
        updated_at=room.updated_at,
    )


def get_hotel(db: Session) -> Hotel:
    hotel = db.scalar(select(Hotel).limit(1))
    if hotel is None:
        raise NotFoundError("Hotel profile has not been configured yet.")
    return hotel


def upsert_hotel(db: Session, *, payload: HotelUpsert, actor: AuthenticatedActor) -> Hotel:
    hotel = db.scalar(select(Hotel).limit(1))
    if hotel is None:
        hotel = Hotel(
            singleton_key=True,
            name=payload.name.strip(),
            code=payload.code.strip().upper(),
            timezone=payload.timezone,
            currency_code=payload.currency_code,
            address=payload.address,
            contact_phone=payload.contact_phone,
            contact_email=payload.contact_email,
            default_check_in_time=payload.default_check_in_time,
            default_check_out_time=payload.default_check_out_time,
        )
        db.add(hotel)
        db.flush()
        record_audit(
            db,
            actor_id=actor.user_id,
            action="hotel.created",
            target_type="hotel",
            target_id=hotel.id,
            new_values={"name": hotel.name, "code": hotel.code, "timezone": hotel.timezone},
        )
    else:
        old_values = {
            "name": hotel.name,
            "code": hotel.code,
            "timezone": hotel.timezone,
            "default_check_in_time": hotel.default_check_in_time,
            "default_check_out_time": hotel.default_check_out_time,
        }
        hotel.name = payload.name.strip()
        hotel.code = payload.code.strip().upper()
        hotel.timezone = payload.timezone
        hotel.currency_code = payload.currency_code
        hotel.address = payload.address
        hotel.contact_phone = payload.contact_phone
        hotel.contact_email = payload.contact_email
        hotel.default_check_in_time = payload.default_check_in_time
        hotel.default_check_out_time = payload.default_check_out_time
        db.flush()
        record_audit(
            db,
            actor_id=actor.user_id,
            action="hotel.updated",
            target_type="hotel",
            target_id=hotel.id,
            old_values=old_values,
            new_values={
                "name": hotel.name,
                "code": hotel.code,
                "timezone": hotel.timezone,
                "default_check_in_time": hotel.default_check_in_time,
                "default_check_out_time": hotel.default_check_out_time,
            },
        )
    db.commit()
    db.refresh(hotel)
    return hotel


def list_floors(db: Session, *, include_inactive: bool = False) -> list[Floor]:
    stmt = select(Floor)
    if not include_inactive:
        stmt = stmt.where(Floor.is_active.is_(True))
    return list(db.scalars(stmt.order_by(Floor.floor_number.asc())))


def create_floor(db: Session, *, payload: FloorCreate, actor: AuthenticatedActor) -> Floor:
    existing = db.scalar(select(Floor.id).where(Floor.floor_number == payload.floor_number))
    if existing is not None:
        raise ConflictError(f"Floor {payload.floor_number} already exists.")
    hotel = get_hotel(db)
    floor = Floor(
        hotel_id=hotel.id,
        floor_number=payload.floor_number,
        name=payload.name.strip(),
    )
    db.add(floor)
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="floor.created",
        target_type="floor",
        target_id=floor.id,
        new_values={"floor_number": floor.floor_number, "name": floor.name},
    )
    db.commit()
    db.refresh(floor)
    return floor


def update_floor(
    db: Session,
    *,
    floor_id: uuid.UUID,
    payload: FloorUpdate,
    actor: AuthenticatedActor,
) -> Floor:
    floor = db.get(Floor, floor_id)
    if floor is None:
        raise NotFoundError("Floor not found.")
    old_values = {"name": floor.name, "is_active": floor.is_active}
    if payload.name is not None:
        floor.name = payload.name.strip()
    if payload.is_active is not None:
        floor.is_active = payload.is_active
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="floor.updated",
        target_type="floor",
        target_id=floor.id,
        old_values=old_values,
        new_values={"name": floor.name, "is_active": floor.is_active},
    )
    db.commit()
    db.refresh(floor)
    return floor


def list_room_types(db: Session, *, include_inactive: bool = False) -> list[RoomType]:
    stmt = select(RoomType)
    if not include_inactive:
        stmt = stmt.where(RoomType.is_active.is_(True))
    return list(db.scalars(stmt.order_by(RoomType.name.asc())))


def create_room_type(
    db: Session, *, payload: RoomTypeCreate, actor: AuthenticatedActor
) -> RoomType:
    code = payload.code.strip().upper()
    existing = db.scalar(select(RoomType.id).where(RoomType.code == code))
    if existing is not None:
        raise ConflictError(f"Room type code {code!r} already exists.")
    hotel = get_hotel(db)
    room_type = RoomType(
        hotel_id=hotel.id,
        code=code,
        name=payload.name.strip(),
        description=payload.description,
        max_occupancy=payload.max_occupancy,
        base_rate=payload.base_rate,
    )
    db.add(room_type)
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="room_type.created",
        target_type="room_type",
        target_id=room_type.id,
        new_values={
            "code": room_type.code,
            "name": room_type.name,
            "max_occupancy": room_type.max_occupancy,
            "base_rate": room_type.base_rate,
        },
    )
    db.commit()
    db.refresh(room_type)
    return room_type


def update_room_type(
    db: Session,
    *,
    room_type_id: uuid.UUID,
    payload: RoomTypeUpdate,
    actor: AuthenticatedActor,
) -> RoomType:
    room_type = db.get(RoomType, room_type_id)
    if room_type is None:
        raise NotFoundError("Room type not found.")
    old_values = {
        "name": room_type.name,
        "max_occupancy": room_type.max_occupancy,
        "base_rate": room_type.base_rate,
        "is_active": room_type.is_active,
    }
    if payload.name is not None:
        room_type.name = payload.name.strip()
    if payload.description is not None:
        room_type.description = payload.description
    if payload.max_occupancy is not None:
        room_type.max_occupancy = payload.max_occupancy
    if payload.base_rate is not None:
        room_type.base_rate = payload.base_rate
    if payload.is_active is not None:
        room_type.is_active = payload.is_active
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="room_type.updated",
        target_type="room_type",
        target_id=room_type.id,
        old_values=old_values,
        new_values={
            "name": room_type.name,
            "max_occupancy": room_type.max_occupancy,
            "base_rate": room_type.base_rate,
            "is_active": room_type.is_active,
        },
    )
    db.commit()
    db.refresh(room_type)
    return room_type


def get_room(db: Session, room_id: uuid.UUID) -> Room:
    room = db.scalar(
        select(Room)
        .options(selectinload(Room.floor), selectinload(Room.room_type))
        .where(Room.id == room_id)
    )
    if room is None:
        raise NotFoundError("Room not found.")
    return room


def list_rooms(
    db: Session,
    *,
    floor_id: uuid.UUID | None = None,
    room_type_id: uuid.UUID | None = None,
    is_active: bool | None = None,
    operational_state: OperationalState | None = None,
) -> list[Room]:
    stmt = select(Room).options(selectinload(Room.floor), selectinload(Room.room_type))
    if floor_id is not None:
        stmt = stmt.where(Room.floor_id == floor_id)
    if room_type_id is not None:
        stmt = stmt.where(Room.room_type_id == room_type_id)
    if is_active is not None:
        stmt = stmt.where(Room.is_active.is_(is_active))
    if operational_state is not None:
        stmt = stmt.where(Room.operational_state == operational_state)
    return list(db.scalars(stmt.order_by(Room.room_number.asc())))


def create_room(db: Session, *, payload: RoomCreate, actor: AuthenticatedActor) -> Room:
    room_number = payload.room_number.strip().upper()
    if db.scalar(select(Room.id).where(Room.room_number == room_number)) is not None:
        raise ConflictError(f"Room {room_number!r} already exists.")
    if db.get(Floor, payload.floor_id) is None:
        raise NotFoundError("Floor not found.")
    if db.get(RoomType, payload.room_type_id) is None:
        raise NotFoundError("Room type not found.")
    hotel = get_hotel(db)
    room = Room(
        hotel_id=hotel.id,
        room_number=room_number,
        floor_id=payload.floor_id,
        room_type_id=payload.room_type_id,
        capacity_override=payload.capacity_override,
        base_rate_override=payload.base_rate_override,
        operational_state=payload.operational_state,
        notes=payload.notes,
        is_active=True,
    )
    db.add(room)
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="room.created",
        target_type="room",
        target_id=room.id,
        new_values={
            "room_number": room.room_number,
            "floor_id": room.floor_id,
            "room_type_id": room.room_type_id,
            "operational_state": room.operational_state,
        },
    )
    db.commit()
    return get_room(db, room.id)


def update_room(
    db: Session,
    *,
    room_id: uuid.UUID,
    payload: RoomUpdate,
    actor: AuthenticatedActor,
) -> Room:
    room = get_room(db, room_id)
    old_values = {
        "floor_id": room.floor_id,
        "room_type_id": room.room_type_id,
        "capacity_override": room.capacity_override,
        "base_rate_override": room.base_rate_override,
        "is_active": room.is_active,
    }
    if payload.floor_id is not None:
        if db.get(Floor, payload.floor_id) is None:
            raise NotFoundError("Floor not found.")
        room.floor_id = payload.floor_id
    if payload.room_type_id is not None:
        if db.get(RoomType, payload.room_type_id) is None:
            raise NotFoundError("Room type not found.")
        room.room_type_id = payload.room_type_id
    if "capacity_override" in payload.model_fields_set:
        room.capacity_override = payload.capacity_override
    if "base_rate_override" in payload.model_fields_set:
        room.base_rate_override = payload.base_rate_override
    if payload.is_active is not None:
        room.is_active = payload.is_active
    if "notes" in payload.model_fields_set:
        room.notes = payload.notes
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="room.updated",
        target_type="room",
        target_id=room.id,
        old_values=old_values,
        new_values={
            "floor_id": room.floor_id,
            "room_type_id": room.room_type_id,
            "capacity_override": room.capacity_override,
            "base_rate_override": room.base_rate_override,
            "is_active": room.is_active,
        },
    )
    db.commit()
    return get_room(db, room.id)


def update_room_operational_state(
    db: Session,
    *,
    room_id: uuid.UUID,
    payload: RoomStateUpdate,
    actor: AuthenticatedActor,
) -> Room:
    room = get_room(db, room_id)
    old_state = room.operational_state
    room.operational_state = payload.operational_state
    if "notes" in payload.model_fields_set:
        room.notes = payload.notes
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="room.operational_state_changed",
        target_type="room",
        target_id=room.id,
        old_values={"operational_state": old_state},
        new_values={"operational_state": room.operational_state},
    )
    db.commit()
    return get_room(db, room.id)
