"""Phase 05 unit, schema, transition, RBAC, and OpenAPI tests for Property & Rooms."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.orm import Session
from tests.conftest import make_actor

from stayeasy.core.config import Settings
from stayeasy.core.constants import ClimateType, OperationalState, StaffRole
from stayeasy.core.exceptions import ConflictError, ForbiddenError
from stayeasy.main import create_app
from stayeasy.modules.accounts.permissions import PROVISIONAL_ROLE_PERMISSIONS, Permission
from stayeasy.modules.hotel.models import Floor, Hotel, Room, RoomType
from stayeasy.modules.hotel.rules import ensure_operational_transition
from stayeasy.modules.hotel.schemas import (
    FloorCreate,
    FloorWiseRoomOverviewResponse,
    HotelUpsert,
    PropertyUpdate,
    RoomCreate,
    RoomTypeCreate,
)
from stayeasy.modules.hotel.service import (
    _require_rates_permission,
    activate_room,
    to_room_response,
    upsert_hotel,
)


def test_property_update_uses_its_committed_snapshot_without_refresh() -> None:
    now = datetime.now(UTC)
    hotel = Hotel(id=uuid.uuid4(), name="Old Hotel", created_at=now, updated_at=now)
    db = Mock(spec=Session)
    db.scalar.return_value = hotel
    db.refresh.side_effect = AssertionError("Property response issued a query after commit")

    result = upsert_hotel(
        db,
        payload=HotelUpsert(name="Updated Hotel", code="HTL", timezone="Asia/Kolkata"),
        actor=make_actor(StaffRole.ADMIN),
    )

    assert result.id == hotel.id
    assert result.name == "Updated Hotel"
    db.commit.assert_called_once_with()


def test_operational_condition_transitions() -> None:
    ensure_operational_transition(OperationalState.READY, OperationalState.CLEANING)
    ensure_operational_transition(OperationalState.READY, OperationalState.MAINTENANCE)
    ensure_operational_transition(OperationalState.CLEANING, OperationalState.READY)
    ensure_operational_transition(OperationalState.CLEANING, OperationalState.MAINTENANCE)
    ensure_operational_transition(OperationalState.MAINTENANCE, OperationalState.CLEANING)
    ensure_operational_transition(OperationalState.MAINTENANCE, OperationalState.READY)

    for state in OperationalState:
        with pytest.raises(ConflictError) as exc:
            ensure_operational_transition(state, state)
        assert exc.value.code == "invalid_operational_transition"


@pytest.mark.parametrize("inactive_parent", ["floor", "room_type"])
def test_room_activation_requires_active_inventory_parents(inactive_parent: str) -> None:
    room = Room(id=uuid.uuid4(), floor_id=uuid.uuid4(), room_type_id=uuid.uuid4(), is_active=False)
    parents = {
        Floor: Floor(id=room.floor_id, is_active=inactive_parent != "floor"),
        RoomType: RoomType(id=room.room_type_id, is_active=inactive_parent != "room_type"),
    }
    db = Mock(spec=Session)
    db.scalar.return_value = room
    db.get.side_effect = lambda model, pk, **options: parents[model]

    with pytest.raises(ConflictError) as exc:
        activate_room(
            db, room_id=room.id, reason="Return to inventory", actor=make_actor(StaffRole.MANAGER)
        )

    assert exc.value.code == f"{inactive_parent}_inactive"
    assert room.is_active is False
    db.flush.assert_not_called()
    db.commit.assert_not_called()


def test_room_effective_rate_capacity_and_climate_source() -> None:
    now = datetime.now(UTC)
    hotel_id = uuid.uuid4()
    floor = Floor(
        id=uuid.uuid4(),
        hotel_id=hotel_id,
        floor_number=0,
        name="Ground Floor",
        display_order=1,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    rt = RoomType(
        id=uuid.uuid4(),
        hotel_id=hotel_id,
        code="DLX-AC",
        name="Deluxe AC",
        climate_type=ClimateType.AC,
        max_occupancy=2,
        base_rate=Decimal("3200.50"),
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    room_default = Room(
        id=uuid.uuid4(),
        hotel_id=hotel_id,
        room_number="G-01",
        floor_id=floor.id,
        room_type_id=rt.id,
        capacity_override=None,
        base_rate_override=None,
        is_active=True,
        operational_state=OperationalState.READY,
        created_at=now,
        updated_at=now,
    )
    room_default.floor = floor
    room_default.room_type = rt

    resp_default = to_room_response(room_default)
    assert resp_default.effective_base_rate == Decimal("3200.50")
    assert resp_default.rate_source == "room_type"
    assert resp_default.effective_capacity == 2
    assert resp_default.climate_type == ClimateType.AC

    room_override = Room(
        id=uuid.uuid4(),
        hotel_id=hotel_id,
        room_number="PENT-A",
        floor_id=floor.id,
        room_type_id=rt.id,
        capacity_override=4,
        base_rate_override=Decimal("4500.00"),
        is_active=True,
        operational_state=OperationalState.MAINTENANCE,
        created_at=now,
        updated_at=now,
    )
    room_override.floor = floor
    room_override.room_type = rt

    resp_override = to_room_response(room_override)
    assert resp_override.effective_base_rate == Decimal("4500.00")
    assert resp_override.rate_source == "room_override"
    assert resp_override.effective_capacity == 4
    assert resp_override.climate_type == ClimateType.AC
    # Operational state is independent of inventory activation flag
    assert resp_override.is_active is True
    assert resp_override.operational_state == OperationalState.MAINTENANCE


def test_property_floor_room_type_validation() -> None:
    hotel = HotelUpsert(
        name="Sample Hotel",
        code="SH01",
        timezone="Asia/Kolkata",
        currency_code="inr",
        city="Bengaluru",
        state="Karnataka",
        country="India",
        postal_code="560001",
        contact_email="Desk@Sample.Example",
    )
    assert hotel.currency_code == "INR"
    assert hotel.contact_email == "desk@sample.example"

    with pytest.raises(ValidationError):
        PropertyUpdate(currency_code="12A")
    with pytest.raises(ValidationError):
        PropertyUpdate(contact_email="not-an-email")
    with pytest.raises(ValidationError):
        PropertyUpdate(timezone="Mars/Olympus")

    # Supports negative basement floors & non-integer room identifiers
    basement = FloorCreate(floor_number=-1, name="Basement", display_order=-10)
    assert basement.floor_number == -1
    room = RoomCreate(
        room_number="G-101A",
        floor_id=uuid.uuid4(),
        room_type_id=uuid.uuid4(),
    )
    assert room.room_number == "G-101A"

    # Rejects floats and negative rates
    with pytest.raises(ValidationError):
        RoomTypeCreate(code="STD", name="Std", max_occupancy=2, base_rate=1000.5)
    with pytest.raises(ValidationError):
        RoomTypeCreate(code="STD", name="Std", max_occupancy=2, base_rate="-10.00")
    with pytest.raises(ValidationError):
        RoomTypeCreate(code="STD", name="Std", max_occupancy=0, base_rate="1000.00")


def test_phase05_permissions_and_rates_guard() -> None:
    rec = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.RECEPTIONIST]
    mgr = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.MANAGER]
    adm = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.ADMIN]

    assert Permission.ROOMS_READ in rec
    assert Permission.ROOMS_HISTORY_READ not in rec
    assert Permission.ROOMS_RATES_MANAGE not in rec
    assert Permission.ROOMS_MANAGE not in rec

    assert Permission.ROOMS_HISTORY_READ in mgr
    assert Permission.ROOMS_RATES_MANAGE not in mgr

    assert Permission.ROOMS_RATES_MANAGE in adm
    assert Permission.ROOMS_HISTORY_READ in adm

    with pytest.raises(ForbiddenError):
        _require_rates_permission(make_actor(StaffRole.MANAGER))
    _require_rates_permission(make_actor(StaffRole.ADMIN))


def test_overview_schema_excludes_fabricated_reservation_fields() -> None:
    fields = set(FloorWiseRoomOverviewResponse.model_fields.keys())
    for forbidden in ("reserved_count", "occupied_count", "available_count", "available_rooms"):
        assert forbidden not in fields


def test_openapi_exposes_phase05_routes(test_settings: Settings) -> None:
    app = create_app(test_settings)
    with TestClient(app) as client:
        paths = set(client.get("/openapi.json").json()["paths"].keys())
    expected = {
        "/api/v1/property",
        "/api/v1/hotel",
        "/api/v1/floors",
        "/api/v1/floors/{floor_id}",
        "/api/v1/room-types",
        "/api/v1/room-types/{room_type_id}",
        "/api/v1/rooms",
        "/api/v1/rooms/overview/by-floor",
        "/api/v1/rooms/{room_id}",
        "/api/v1/rooms/{room_id}/activate",
        "/api/v1/rooms/{room_id}/deactivate",
        "/api/v1/rooms/{room_id}/operational-condition",
        "/api/v1/rooms/{room_id}/state",
        "/api/v1/rooms/{room_id}/history",
    }
    assert not (expected - paths), f"Missing Phase 05 routes: {sorted(expected - paths)}"
