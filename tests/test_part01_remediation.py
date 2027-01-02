"""Regression cases for the Part 01 response and database error corrections."""

import uuid
from datetime import date
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, TypeAdapter, ValidationError
from sqlalchemy.exc import DataError, OperationalError

from stayeasy.core.config import Settings
from stayeasy.core.constants import BookingSource, StaffRole
from stayeasy.core.database import build_postgres_connect_args
from stayeasy.core.exceptions import ForbiddenError
from stayeasy.core.time import BusinessDate
from stayeasy.main import create_app
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.bookings.schemas import (
    BookingCancelRequest,
    BookingCreate,
    OccupantInput,
    ReservationAmendRequest,
    RoomChangeRequest,
)
from stayeasy.modules.bookings.service import create_booking
from stayeasy.modules.dashboard.schemas import GlobalSearchRequest
from stayeasy.modules.guests.rules import normalize_name_query
from stayeasy.modules.guests.schemas import GuestArchiveRequest, GuestCreate, GuestUpdate
from stayeasy.modules.hotel.schemas import (
    FloorCreate,
    FloorUpdate,
    HotelUpsert,
    PropertyUpdate,
    RoomCreate,
    RoomLifecycleRequest,
    RoomTypeCreate,
    RoomTypeUpdate,
    RoomUpdate,
)
from stayeasy.modules.payments.schemas import (
    ChargeAdjustmentCreate,
    DiscountCreate,
    RefundOrReversalCreate,
)
from stayeasy.modules.stays.schemas import StayExtensionRequest, StayRoomTransferRequest
from tests.conftest import make_actor


class _PgError(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__("SENSITIVE_DB_PAYLOAD")
        self.sqlstate = sqlstate


@pytest.mark.parametrize(
    ("sqlstate", "status_code", "code"),
    [
        ("40P01", 409, "concurrent_update"),
        ("40001", 409, "concurrent_update"),
        ("55P03", 409, "concurrent_update"),
        ("57014", 503, "database_statement_timeout"),
        ("53300", 503, "database_connections_exhausted"),
        ("57P01", 503, "database_unavailable"),
    ],
)
def test_operational_errors_have_distinct_codes(
    test_settings: Settings, sqlstate: str, status_code: int, code: str
) -> None:
    app = create_app(test_settings)

    @app.get("/_test/operational")
    def _operational() -> None:
        raise OperationalError("SELECT 1", {}, _PgError(sqlstate))

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/_test/operational")
    assert response.status_code == status_code
    assert response.json()["error"]["code"] == code
    assert "SENSITIVE_DB_PAYLOAD" not in response.text


def test_out_of_range_database_value_is_a_client_error(test_settings: Settings) -> None:
    app = create_app(test_settings)

    @app.get("/_test/data")
    def _data() -> None:
        raise DataError("SELECT 1", {}, _PgError("22003"))

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/_test/data")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_value"
    assert "SENSITIVE_DB_PAYLOAD" not in response.text


def test_connections_use_tcp_keepalives() -> None:
    args = build_postgres_connect_args(
        "postgresql+psycopg://u:pw@192.0.2.1:5432/stayeasy",
        connect_timeout=20,
        statement_timeout_ms=3000,
    )
    assert args["keepalives"] == 1
    assert args["connect_timeout"] == 20


@pytest.mark.parametrize("payload", [{"full_name": "   "}, {"id_reference": "12"}])
def test_invalid_guest_identity_fails_validation(payload: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        GuestCreate.model_validate({"full_name": "Synthetic Guest"} | payload)
    with pytest.raises(ValidationError):
        GuestUpdate.model_validate(payload)


def test_search_accepts_one_character_and_rejects_blank_text() -> None:
    assert GlobalSearchRequest(query="5").query == "5"
    assert normalize_name_query("  A  ") == "a"
    with pytest.raises(ValidationError):
        GlobalSearchRequest(query="   ")


def test_refused_login_reports_full_server(test_settings: Settings) -> None:
    app = create_app(test_settings)

    @app.get("/_test/full")
    def _full() -> None:
        raise OperationalError(None, None, Exception("FATAL: sorry, too many clients already"))

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/_test/full")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "database_connections_exhausted"


@pytest.mark.parametrize("value", ["0001-01-01", "9999-12-31"])
def test_dates_beyond_calendar_arithmetic_are_rejected(value: str) -> None:
    adapter: TypeAdapter[date] = TypeAdapter(BusinessDate)
    assert adapter.validate_python("2027-01-02") == date(2027, 1, 2)
    with pytest.raises(ValidationError):
        adapter.validate_python(value)


@pytest.mark.parametrize("field", ["name", "code", "timezone", "currency_code"])
def test_required_property_fields_reject_null(field: str) -> None:
    with pytest.raises(ValidationError):
        PropertyUpdate.model_validate({field: None})
    assert PropertyUpdate.model_validate({"city": None}).city is None


def test_blank_occupant_name_is_rejected() -> None:
    with pytest.raises(ValidationError):
        OccupantInput(full_name="   ")


def test_automatic_check_in_requires_check_in_permission(test_settings: Settings) -> None:
    payload = BookingCreate(
        primary_guest_id=uuid.uuid4(),
        room_id=uuid.uuid4(),
        source=BookingSource.WALK_IN,
        check_in_date=date(2027, 1, 2),
        check_out_date=date(2027, 1, 3),
        auto_check_in=True,
    )
    actor = make_actor(StaffRole.RECEPTIONIST, denied_permissions={Permission.STAYS_CHECK_IN})
    db = MagicMock()
    with pytest.raises(ForbiddenError):
        create_booking(db, payload=payload, actor=actor, settings=test_settings)
    db.add.assert_not_called()


@pytest.mark.parametrize(
    ("schema", "field"),
    [
        (HotelUpsert, "name"),
        (HotelUpsert, "code"),
        (PropertyUpdate, "name"),
        (PropertyUpdate, "code"),
        (FloorCreate, "name"),
        (FloorUpdate, "name"),
        (RoomTypeCreate, "code"),
        (RoomTypeCreate, "name"),
        (RoomTypeUpdate, "name"),
        (RoomCreate, "room_number"),
        (RoomUpdate, "room_number"),
        (RoomLifecycleRequest, "reason"),
        (GuestArchiveRequest, "reason"),
        (ReservationAmendRequest, "reason"),
        (BookingCancelRequest, "reason"),
        (RoomChangeRequest, "reason"),
        (StayExtensionRequest, "reason"),
        (StayRoomTransferRequest, "reason"),
        (RefundOrReversalCreate, "reason"),
        (DiscountCreate, "reason"),
        (ChargeAdjustmentCreate, "reason"),
    ],
)
def test_blank_text_is_rejected(schema: type[BaseModel], field: str) -> None:
    with pytest.raises(ValidationError) as caught:
        schema.model_validate({field: "   "})
    messages = {error["loc"]: error["msg"] for error in caught.value.errors()}
    assert "cannot be blank" in messages[(field,)]


@pytest.mark.parametrize("value", ["America", "Not/AZone", "../etc/passwd", ""])
def test_invalid_timezone_is_a_validation_error(value: str) -> None:
    with pytest.raises(ValidationError):
        PropertyUpdate(timezone=value)
    assert PropertyUpdate(timezone="Asia/Kolkata").timezone == "Asia/Kolkata"
