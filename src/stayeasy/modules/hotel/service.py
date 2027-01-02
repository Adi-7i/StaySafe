"""Service layer for property, floors, room types, rooms, history, and overview."""

import uuid
from collections import defaultdict
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from stayeasy.core.constants import (
    ACTIVE_ALLOCATION_STATUSES,
    ClimateType,
    OperationalState,
    StayAssignmentStatus,
)
from stayeasy.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from stayeasy.core.logging import correlation_id_var
from stayeasy.core.time import utc_now
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.audit.models import AuditLog
from stayeasy.modules.audit.service import record_audit
from stayeasy.modules.bookings.models import RoomAllocation, StayRoomAssignment
from stayeasy.modules.hotel.models import (
    Floor,
    Hotel,
    Room,
    RoomOperationalConditionHistory,
    RoomType,
)
from stayeasy.modules.hotel.rules import ensure_operational_transition
from stayeasy.modules.hotel.schemas import (
    FloorCreate,
    FloorOverviewItem,
    FloorUpdate,
    FloorWiseRoomOverviewResponse,
    HotelUpsert,
    PropertyUpdate,
    RoomCreate,
    RoomHistoryEntry,
    RoomResponse,
    RoomStateUpdate,
    RoomTypeBreakdownItem,
    RoomTypeCreate,
    RoomTypeUpdate,
    RoomUpdate,
)


def to_room_response(room: Room) -> RoomResponse:
    return RoomResponse(
        id=room.id,
        hotel_id=room.hotel_id,
        room_number=room.room_number,
        floor_id=room.floor_id,
        floor_number=room.floor.floor_number,
        floor_name=room.floor.name,
        room_type_id=room.room_type_id,
        room_type_code=room.room_type.code,
        room_type_name=room.room_type.name,
        climate_type=room.climate_type,
        effective_capacity=room.effective_capacity,
        effective_base_rate=room.effective_base_rate,
        rate_source=room.rate_source,
        is_active=room.is_active,
        operational_state=room.operational_state,
        notes=room.notes,
        deactivated_at=room.deactivated_at,
        deactivation_reason=room.deactivation_reason,
        created_at=room.created_at,
        updated_at=room.updated_at,
    )


def _require_rates_permission(actor: AuthenticatedActor) -> None:
    if not actor.has_permission(Permission.ROOMS_RATES_MANAGE):
        raise ForbiddenError(
            "Permission 'rooms.rates_manage' is required to modify room rates.",
            code="insufficient_permissions",
            details={"missing_permissions": [Permission.ROOMS_RATES_MANAGE.value]},
        )


def _snapshot_hotel(hotel: Hotel) -> dict[str, object]:
    return {
        "name": hotel.name,
        "code": hotel.code,
        "timezone": hotel.timezone,
        "currency_code": hotel.currency_code,
        "address": hotel.address,
        "city": hotel.city,
        "state": hotel.state,
        "country": hotel.country,
        "postal_code": hotel.postal_code,
        "contact_phone": hotel.contact_phone,
        "contact_email": hotel.contact_email,
        "default_check_in_time": hotel.default_check_in_time,
        "default_check_out_time": hotel.default_check_out_time,
    }


def get_hotel(db: Session) -> Hotel:
    hotel = db.scalar(select(Hotel).limit(1))
    if hotel is None:
        raise NotFoundError("Hotel property has not been configured yet.")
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
            city=payload.city,
            state=payload.state,
            country=payload.country,
            postal_code=payload.postal_code,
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
            action="property.created",
            target_type="hotel",
            target_id=hotel.id,
            new_values=_snapshot_hotel(hotel),
        )
    else:
        old_values = _snapshot_hotel(hotel)
        hotel.name = payload.name.strip()
        hotel.code = payload.code.strip().upper()
        hotel.timezone = payload.timezone
        hotel.currency_code = payload.currency_code
        hotel.address = payload.address
        hotel.city = payload.city
        hotel.state = payload.state
        hotel.country = payload.country
        hotel.postal_code = payload.postal_code
        hotel.contact_phone = payload.contact_phone
        hotel.contact_email = payload.contact_email
        hotel.default_check_in_time = payload.default_check_in_time
        hotel.default_check_out_time = payload.default_check_out_time
        db.flush()
        record_audit(
            db,
            actor_id=actor.user_id,
            action="property.updated",
            target_type="hotel",
            target_id=hotel.id,
            old_values=old_values,
            new_values=_snapshot_hotel(hotel),
        )
    db.commit()
    db.refresh(hotel)
    return hotel


def update_property(db: Session, *, payload: PropertyUpdate, actor: AuthenticatedActor) -> Hotel:
    hotel = get_hotel(db)
    old_values = _snapshot_hotel(hotel)
    for field_name in payload.model_fields_set:
        value = getattr(payload, field_name)
        if field_name == "name" and value is not None:
            hotel.name = str(value).strip()
        elif field_name == "code" and value is not None:
            hotel.code = str(value).strip().upper()
        else:
            setattr(hotel, field_name, value)
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="property.updated",
        target_type="hotel",
        target_id=hotel.id,
        old_values=old_values,
        new_values=_snapshot_hotel(hotel),
    )
    db.commit()
    db.refresh(hotel)
    return hotel


def _lock_room(db: Session, room_id: uuid.UUID) -> Room:
    """Lock the room first. Floor and room type locks always follow in that order."""
    room = db.scalar(
        select(Room)
        .options(selectinload(Room.floor), selectinload(Room.room_type))
        .where(Room.id == room_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if room is None:
        raise NotFoundError("Room not found.")
    return room


def _share_lock_floor(db: Session, floor_id: uuid.UUID) -> Floor:
    """Hold the floor's activation state until the room change commits."""
    floor = db.get(Floor, floor_id, with_for_update={"read": True}, populate_existing=True)
    if floor is None:
        raise NotFoundError("Floor not found.")
    return floor


def _share_lock_room_type(db: Session, room_type_id: uuid.UUID) -> RoomType:
    """Hold the room type's activation state until the room change commits."""
    room_type = db.get(
        RoomType, room_type_id, with_for_update={"read": True}, populate_existing=True
    )
    if room_type is None:
        raise NotFoundError("Room type not found.")
    return room_type


def get_floor(db: Session, floor_id: uuid.UUID) -> Floor:
    floor = db.get(Floor, floor_id)
    if floor is None:
        raise NotFoundError("Floor not found.")
    return floor


def list_floors(db: Session, *, include_inactive: bool = False) -> list[Floor]:
    stmt = select(Floor)
    if not include_inactive:
        stmt = stmt.where(Floor.is_active.is_(True))
    return list(db.scalars(stmt.order_by(Floor.display_order.asc(), Floor.floor_number.asc())))


def create_floor(db: Session, *, payload: FloorCreate, actor: AuthenticatedActor) -> Floor:
    existing = db.scalar(select(Floor.id).where(Floor.floor_number == payload.floor_number))
    if existing is not None:
        raise ConflictError(f"Floor {payload.floor_number} already exists.")
    hotel = get_hotel(db)
    floor = Floor(
        hotel_id=hotel.id,
        floor_number=payload.floor_number,
        name=payload.name.strip(),
        display_order=payload.display_order,
        description=payload.description,
    )
    db.add(floor)
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="floor.created",
        target_type="floor",
        target_id=floor.id,
        new_values={
            "floor_number": floor.floor_number,
            "name": floor.name,
            "display_order": floor.display_order,
            "description": floor.description,
        },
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
    floor = db.get(Floor, floor_id, with_for_update=True, populate_existing=True)
    if floor is None:
        raise NotFoundError("Floor not found.")
    old_values = {
        "name": floor.name,
        "display_order": floor.display_order,
        "description": floor.description,
        "is_active": floor.is_active,
    }
    if payload.is_active is False and floor.is_active:
        active_rooms = (
            db.scalar(
                select(func.count(Room.id)).where(
                    Room.floor_id == floor.id,
                    Room.is_active.is_(True),
                )
            )
            or 0
        )
        if active_rooms > 0:
            raise ConflictError(
                f"Cannot deactivate floor with {active_rooms} active room(s). "
                "Deactivate or reassign rooms first.",
                code="floor_has_active_rooms",
                details={"active_rooms": active_rooms},
            )
    if payload.name is not None:
        floor.name = payload.name.strip()
    if payload.display_order is not None:
        floor.display_order = payload.display_order
    if "description" in payload.model_fields_set:
        floor.description = payload.description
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
        new_values={
            "name": floor.name,
            "display_order": floor.display_order,
            "description": floor.description,
            "is_active": floor.is_active,
        },
    )
    db.commit()
    db.refresh(floor)
    return floor


def get_room_type(db: Session, room_type_id: uuid.UUID) -> RoomType:
    room_type = db.get(RoomType, room_type_id)
    if room_type is None:
        raise NotFoundError("Room type not found.")
    return room_type


def list_room_types(
    db: Session,
    *,
    include_inactive: bool = False,
    climate_type: ClimateType | None = None,
) -> list[RoomType]:
    stmt = select(RoomType)
    if not include_inactive:
        stmt = stmt.where(RoomType.is_active.is_(True))
    if climate_type is not None:
        stmt = stmt.where(RoomType.climate_type == climate_type)
    return list(db.scalars(stmt.order_by(RoomType.name.asc())))


def create_room_type(
    db: Session, *, payload: RoomTypeCreate, actor: AuthenticatedActor
) -> RoomType:
    _require_rates_permission(actor)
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
        climate_type=payload.climate_type,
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
            "climate_type": room_type.climate_type,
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
    room_type = db.get(RoomType, room_type_id, with_for_update=True, populate_existing=True)
    if room_type is None:
        raise NotFoundError("Room type not found.")
    if payload.base_rate is not None and payload.base_rate != room_type.base_rate:
        _require_rates_permission(actor)
    if payload.is_active is False and room_type.is_active:
        active_rooms = (
            db.scalar(
                select(func.count(Room.id)).where(
                    Room.room_type_id == room_type.id,
                    Room.is_active.is_(True),
                )
            )
            or 0
        )
        if active_rooms > 0:
            raise ConflictError(
                f"Cannot deactivate room type with {active_rooms} active room(s). "
                "Deactivate or reassign rooms first.",
                code="room_type_has_active_rooms",
                details={"active_rooms": active_rooms},
            )
    old_values = {
        "name": room_type.name,
        "climate_type": room_type.climate_type,
        "max_occupancy": room_type.max_occupancy,
        "base_rate": room_type.base_rate,
        "is_active": room_type.is_active,
    }
    if payload.name is not None:
        room_type.name = payload.name.strip()
    if "description" in payload.model_fields_set:
        room_type.description = payload.description
    if payload.climate_type is not None:
        room_type.climate_type = payload.climate_type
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
            "climate_type": room_type.climate_type,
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


def list_rooms_paginated(
    db: Session,
    *,
    floor_id: uuid.UUID | None = None,
    room_type_id: uuid.UUID | None = None,
    climate_type: ClimateType | None = None,
    is_active: bool | None = None,
    operational_state: OperationalState | None = None,
    query: str | None = None,
    sort_by: Literal["room_number", "floor_number", "created_at"] = "room_number",
    sort_dir: Literal["asc", "desc"] = "asc",
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Room], int]:
    stmt = (
        select(Room)
        .join(Floor, Room.floor_id == Floor.id)
        .join(RoomType, Room.room_type_id == RoomType.id)
        .options(selectinload(Room.floor), selectinload(Room.room_type))
    )
    count_stmt = (
        select(func.count(Room.id))
        .join(Floor, Room.floor_id == Floor.id)
        .join(RoomType, Room.room_type_id == RoomType.id)
    )
    if floor_id is not None:
        stmt = stmt.where(Room.floor_id == floor_id)
        count_stmt = count_stmt.where(Room.floor_id == floor_id)
    if room_type_id is not None:
        stmt = stmt.where(Room.room_type_id == room_type_id)
        count_stmt = count_stmt.where(Room.room_type_id == room_type_id)
    if climate_type is not None:
        stmt = stmt.where(RoomType.climate_type == climate_type)
        count_stmt = count_stmt.where(RoomType.climate_type == climate_type)
    if is_active is not None:
        stmt = stmt.where(Room.is_active.is_(is_active))
        count_stmt = count_stmt.where(Room.is_active.is_(is_active))
    if operational_state is not None:
        stmt = stmt.where(Room.operational_state == operational_state)
        count_stmt = count_stmt.where(Room.operational_state == operational_state)
    if query and query.strip():
        pattern = f"%{query.strip()}%"
        stmt = stmt.where(Room.room_number.ilike(pattern))
        count_stmt = count_stmt.where(Room.room_number.ilike(pattern))

    order_col = {
        "room_number": Room.room_number,
        "floor_number": Floor.floor_number,
        "created_at": Room.created_at,
    }[sort_by]
    primary_order = order_col.asc() if sort_dir == "asc" else order_col.desc()
    total = db.scalar(count_stmt) or 0
    items = list(
        db.scalars(
            stmt.order_by(primary_order, Room.room_number.asc()).offset(offset).limit(limit)
        ).all()
    )
    return items, total


def create_room(db: Session, *, payload: RoomCreate, actor: AuthenticatedActor) -> Room:
    if payload.base_rate_override is not None:
        _require_rates_permission(actor)
    hotel = get_hotel(db)
    room_number = payload.room_number.strip().upper()
    if db.scalar(select(Room.id).where(Room.room_number == room_number)) is not None:
        raise ConflictError(f"Room {room_number!r} already exists.", code="duplicate_room_number")

    floor = _share_lock_floor(db, payload.floor_id)
    if floor.hotel_id != hotel.id:
        raise ConflictError("Floor does not belong to the configured hotel property.")
    if not floor.is_active:
        raise ConflictError("Cannot add a room to an inactive floor.", code="floor_inactive")

    room_type = _share_lock_room_type(db, payload.room_type_id)
    if room_type.hotel_id != hotel.id:
        raise ConflictError("Room type does not belong to the configured hotel property.")
    if not room_type.is_active:
        raise ConflictError(
            "Cannot assign a room to an inactive room type.", code="room_type_inactive"
        )

    room = Room(
        hotel_id=hotel.id,
        room_number=room_number,
        floor_id=floor.id,
        room_type_id=room_type.id,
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
            "capacity_override": room.capacity_override,
            "base_rate_override": room.base_rate_override,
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
    room = _lock_room(db, room_id)
    if (
        "base_rate_override" in payload.model_fields_set
        and payload.base_rate_override != room.base_rate_override
    ):
        _require_rates_permission(actor)

    old_values = {
        "room_number": room.room_number,
        "floor_id": room.floor_id,
        "room_type_id": room.room_type_id,
        "capacity_override": room.capacity_override,
        "base_rate_override": room.base_rate_override,
        "notes": room.notes,
    }
    if payload.room_number is not None:
        normalized_num = payload.room_number.strip().upper()
        if normalized_num != room.room_number:
            dup = db.scalar(select(Room.id).where(Room.room_number == normalized_num))
            if dup is not None:
                raise ConflictError(
                    f"Room {normalized_num!r} already exists.", code="duplicate_room_number"
                )
            room.room_number = normalized_num
    if payload.floor_id is not None:
        floor = _share_lock_floor(db, payload.floor_id)
        if floor.hotel_id != room.hotel_id:
            raise ConflictError("Floor does not belong to the configured hotel property.")
        if not floor.is_active:
            raise ConflictError("Cannot move room to an inactive floor.", code="floor_inactive")
        room.floor_id = floor.id
    if payload.room_type_id is not None:
        rt = _share_lock_room_type(db, payload.room_type_id)
        if rt.hotel_id != room.hotel_id:
            raise ConflictError("Room type does not belong to the configured hotel property.")
        if not rt.is_active:
            raise ConflictError(
                "Cannot assign room to an inactive room type.", code="room_type_inactive"
            )
        room.room_type_id = rt.id
    if "capacity_override" in payload.model_fields_set:
        room.capacity_override = payload.capacity_override
    if "base_rate_override" in payload.model_fields_set:
        room.base_rate_override = payload.base_rate_override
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
            "room_number": room.room_number,
            "floor_id": room.floor_id,
            "room_type_id": room.room_type_id,
            "capacity_override": room.capacity_override,
            "base_rate_override": room.base_rate_override,
            "notes": room.notes,
        },
    )
    db.commit()
    return get_room(db, room.id)


def activate_room(
    db: Session,
    *,
    room_id: uuid.UUID,
    reason: str,
    actor: AuthenticatedActor,
) -> Room:
    room = _lock_room(db, room_id)
    old_active = room.is_active
    if not old_active:
        if not _share_lock_floor(db, room.floor_id).is_active:
            raise ConflictError(
                "Cannot activate a room on an inactive floor.", code="floor_inactive"
            )
        if not _share_lock_room_type(db, room.room_type_id).is_active:
            raise ConflictError(
                "Cannot activate a room with an inactive room type.", code="room_type_inactive"
            )
    room.is_active = True
    room.deactivated_at = None
    room.deactivated_by_id = None
    room.deactivation_reason = None
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="room.activated",
        target_type="room",
        target_id=room.id,
        old_values={"is_active": old_active},
        new_values={"is_active": True, "reason": reason.strip()},
    )
    db.commit()
    return get_room(db, room.id)


def deactivate_room(
    db: Session,
    *,
    room_id: uuid.UUID,
    reason: str,
    actor: AuthenticatedActor,
) -> Room:
    room = db.scalar(
        select(Room)
        .options(selectinload(Room.floor), selectinload(Room.room_type))
        .where(Room.id == room_id)
        .with_for_update()
    )
    if room is None:
        raise NotFoundError("Room not found.")
    active_stay_assignment = db.scalar(
        select(StayRoomAssignment.id)
        .where(
            StayRoomAssignment.room_id == room.id,
            StayRoomAssignment.status == StayAssignmentStatus.ACTIVE,
        )
        .limit(1)
    )
    if active_stay_assignment is not None:
        raise ConflictError(
            "Cannot deactivate a room that is currently occupied by an active stay.",
            code="room_currently_occupied",
        )
    active_alloc = db.scalar(
        select(RoomAllocation.id)
        .where(
            RoomAllocation.room_id == room.id,
            RoomAllocation.status.in_(ACTIVE_ALLOCATION_STATUSES),
        )
        .limit(1)
    )
    if active_alloc is not None:
        raise ConflictError(
            "Cannot deactivate a room with active reservations or an ongoing stay.",
            code="room_has_active_allocations",
        )
    now = utc_now()
    old_active = room.is_active
    room.is_active = False
    room.deactivated_at = now
    room.deactivated_by_id = actor.user_id
    room.deactivation_reason = reason.strip()
    db.flush()
    record_audit(
        db,
        actor_id=actor.user_id,
        action="room.deactivated",
        target_type="room",
        target_id=room.id,
        old_values={"is_active": old_active},
        new_values={"is_active": False, "reason": reason.strip(), "deactivated_at": now},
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
    room = db.scalar(
        select(Room)
        .options(selectinload(Room.floor), selectinload(Room.room_type))
        .where(Room.id == room_id)
        .with_for_update()
    )
    if room is None:
        raise NotFoundError("Room not found.")
    if payload.operational_state != OperationalState.READY:
        active_stay_assignment = db.scalar(
            select(StayRoomAssignment.id)
            .where(
                StayRoomAssignment.room_id == room.id,
                StayRoomAssignment.status == StayAssignmentStatus.ACTIVE,
            )
            .limit(1)
        )
        if active_stay_assignment is not None:
            raise ConflictError(
                "Cannot move an actively occupied room into cleaning or maintenance. "
                "Transfer or check out the stay first.",
                code="room_currently_occupied",
            )
    old_state = room.operational_state
    ensure_operational_transition(old_state, payload.operational_state)

    now = utc_now()
    reason = payload.reason.strip() if payload.reason else None
    room.operational_state = payload.operational_state
    if "notes" in payload.model_fields_set:
        room.notes = payload.notes

    db.add(
        RoomOperationalConditionHistory(
            room_id=room.id,
            from_condition=old_state,
            to_condition=payload.operational_state,
            reason=reason,
            changed_by_id=actor.user_id,
            correlation_id=correlation_id_var.get(),
            occurred_at=now,
        )
    )
    record_audit(
        db,
        actor_id=actor.user_id,
        action="room.operational_condition_changed",
        target_type="room",
        target_id=room.id,
        old_values={"operational_state": old_state},
        new_values={"operational_state": payload.operational_state, "reason": reason},
    )
    db.commit()
    return get_room(db, room.id)


def get_room_history(db: Session, *, room_id: uuid.UUID) -> list[RoomHistoryEntry]:
    """Return read-only combined configuration & operational condition history."""
    get_room(db, room_id)
    cond_rows = list(
        db.scalars(
            select(RoomOperationalConditionHistory)
            .where(RoomOperationalConditionHistory.room_id == room_id)
            .order_by(RoomOperationalConditionHistory.occurred_at.desc())
        ).all()
    )
    audit_rows = list(
        db.scalars(
            select(AuditLog)
            .where(
                AuditLog.target_type == "room",
                AuditLog.target_id == str(room_id),
                AuditLog.action != "room.operational_condition_changed",
            )
            .order_by(AuditLog.occurred_at.desc())
        ).all()
    )

    entries: list[RoomHistoryEntry] = [
        RoomHistoryEntry(
            id=row.id,
            entry_type="operational_condition",
            action="room.operational_condition_changed",
            actor_id=row.changed_by_id,
            old_values={"operational_state": row.from_condition.value},
            new_values={"operational_state": row.to_condition.value},
            reason=row.reason,
            correlation_id=row.correlation_id,
            occurred_at=row.occurred_at,
        )
        for row in cond_rows
    ]
    for audit in audit_rows:
        reason_val = (
            str(audit.new_values["reason"])
            if audit.new_values and audit.new_values.get("reason")
            else None
        )
        entries.append(
            RoomHistoryEntry(
                id=audit.id,
                entry_type="configuration",
                action=audit.action,
                actor_id=audit.actor_id,
                old_values=audit.old_values,
                new_values=audit.new_values,
                reason=reason_val,
                correlation_id=audit.correlation_id,
                occurred_at=audit.occurred_at,
            )
        )
    entries.sort(key=lambda item: item.occurred_at, reverse=True)
    return entries


def get_floor_wise_room_overview(
    db: Session,
    *,
    include_inactive_floors: bool = True,
) -> FloorWiseRoomOverviewResponse:
    """Efficiently aggregate floor-wise inventory & operational condition counts.

    Uses two eager-loaded queries (no N+1) and intentionally excludes fabricated
    reservation/occupancy counts.
    """
    floor_stmt = select(Floor).order_by(Floor.display_order.asc(), Floor.floor_number.asc())
    if not include_inactive_floors:
        floor_stmt = floor_stmt.where(Floor.is_active.is_(True))
    floors = list(db.scalars(floor_stmt).all())

    rooms = list(
        db.scalars(
            select(Room)
            .options(selectinload(Room.floor), selectinload(Room.room_type))
            .order_by(Room.room_number.asc())
        ).all()
    )

    rooms_by_floor: dict[uuid.UUID, list[Room]] = defaultdict(list)
    rt_totals: dict[uuid.UUID, tuple[RoomType, int, int]] = {}
    for room in rooms:
        rooms_by_floor[room.floor_id].append(room)
        rt = room.room_type
        _, tot, act = rt_totals.get(rt.id, (rt, 0, 0))
        rt_totals[rt.id] = (rt, tot + 1, act + (1 if room.is_active else 0))

    total_rooms = len(rooms)
    active_rooms = sum(1 for r in rooms if r.is_active)
    inactive_rooms = total_rooms - active_rooms
    ready_count = sum(
        1 for r in rooms if r.is_active and r.operational_state == OperationalState.READY
    )
    cleaning_count = sum(
        1 for r in rooms if r.is_active and r.operational_state == OperationalState.CLEANING
    )
    maintenance_count = sum(
        1 for r in rooms if r.is_active and r.operational_state == OperationalState.MAINTENANCE
    )

    floor_items = [
        FloorOverviewItem(
            floor_id=floor.id,
            floor_number=floor.floor_number,
            name=floor.name,
            display_order=floor.display_order,
            is_active=floor.is_active,
            total_rooms=len(fl_rooms),
            active_rooms=sum(1 for r in fl_rooms if r.is_active),
            inactive_rooms=sum(1 for r in fl_rooms if not r.is_active),
            operational_ready=sum(
                1 for r in fl_rooms if r.is_active and r.operational_state == OperationalState.READY
            ),
            operational_cleaning=sum(
                1
                for r in fl_rooms
                if r.is_active and r.operational_state == OperationalState.CLEANING
            ),
            operational_maintenance=sum(
                1
                for r in fl_rooms
                if r.is_active and r.operational_state == OperationalState.MAINTENANCE
            ),
            rooms=[to_room_response(r) for r in fl_rooms],
        )
        for floor in floors
        for fl_rooms in (rooms_by_floor[floor.id],)
    ]

    rt_breakdown = [
        RoomTypeBreakdownItem(
            room_type_id=rt.id,
            code=rt.code,
            name=rt.name,
            climate_type=rt.climate_type,
            total_rooms=tot,
            active_rooms=act,
        )
        for rt, tot, act in sorted(rt_totals.values(), key=lambda x: x[0].name)
    ]

    return FloorWiseRoomOverviewResponse(
        total_rooms=total_rooms,
        active_rooms=active_rooms,
        inactive_rooms=inactive_rooms,
        operational_ready=ready_count,
        operational_cleaning=cleaning_count,
        operational_maintenance=maintenance_count,
        room_type_breakdown=rt_breakdown,
        floors=floor_items,
    )
