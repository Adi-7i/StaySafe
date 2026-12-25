"""Phase 07 unit, schema, idempotency, RBAC, availability, and OpenAPI tests."""

import uuid
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from tests.conftest import make_actor, override_db_dependency

from stayeasy.api.deps import get_current_actor
from stayeasy.core.config import Settings
from stayeasy.core.constants import (
    BookingSource,
    BookingStatus,
    ClimateType,
    OperationalState,
    StaffRole,
)
from stayeasy.core.database import get_db
from stayeasy.core.exceptions import ConflictError
from stayeasy.core.time import utc_now
from stayeasy.main import create_app
from stayeasy.modules.accounts.permissions import PROVISIONAL_ROLE_PERMISSIONS, Permission
from stayeasy.modules.availability.schemas import (
    AvailabilityResponse,
    AvailabilitySummaryResponse,
    AvailabilityTypeSummary,
    AvailableRoomItem,
)
from stayeasy.modules.bookings.rules import (
    compute_expected_stay_amount,
    ensure_booking_transition,
)
from stayeasy.modules.bookings.schemas import (
    BookingCreate,
    BookingResponse,
    ReservationAmendRequest,
)
from stayeasy.modules.payments.idempotency import compute_request_hash, verify_idempotency_match


def _sample_booking_response(
    *,
    booking_id: uuid.UUID | None = None,
    guest_id: uuid.UUID | None = None,
    source: BookingSource = BookingSource.DIRECT,
) -> BookingResponse:
    now = utc_now()
    return BookingResponse(
        id=booking_id or uuid.uuid4(),
        booking_reference="SE-20261228-ABCD1234",
        primary_guest_id=guest_id or uuid.uuid4(),
        source=source,
        status=BookingStatus.CONFIRMED,
        check_in_date=date(2026, 12, 28),
        check_out_date=date(2026, 12, 30),
        guest_count=2,
        agreed_nightly_rate=Decimal("3200.00"),
        currency_code="INR",
        expected_amount=Decimal("6400.00"),
        external_reference=None,
        notes=None,
        confirmed_at=now,
        confirmed_by_id=uuid.uuid4(),
        cancelled_reason=None,
        cancelled_at=None,
        cancelled_by_id=None,
        created_by_id=uuid.uuid4(),
        created_at=now,
        updated_at=now,
        occupants=[],
        allocations=[],
        stay=None,
    )


def test_booking_sources_and_create_schema_validation() -> None:
    assert {s.value for s in BookingSource} == {"advance", "direct", "phone", "walk_in", "other"}

    gid = uuid.uuid4()
    rid = uuid.uuid4()
    req = BookingCreate(
        primary_guest_id=gid,
        room_id=rid,
        check_in_date=date(2026, 12, 28),
        check_out_date=date(2026, 12, 30),
        guest_count=2,
        nightly_rate_override="3500.50",
    )
    assert req.source == BookingSource.DIRECT
    assert req.auto_check_in is False
    assert req.nightly_rate_override == Decimal("3500.50")

    # Reject non-positive interval
    with pytest.raises(ValidationError):
        BookingCreate(
            primary_guest_id=gid,
            room_id=rid,
            check_in_date=date(2026, 12, 28),
            check_out_date=date(2026, 12, 28),
        )

    # Reject float monetary override
    with pytest.raises(ValidationError):
        BookingCreate(
            primary_guest_id=gid,
            room_id=rid,
            check_in_date=date(2026, 12, 28),
            check_out_date=date(2026, 12, 30),
            nightly_rate_override=3500.5,
        )

    # Reject auto_check_in for non-walk-in sources
    for non_walk_in in (
        BookingSource.ADVANCE,
        BookingSource.DIRECT,
        BookingSource.PHONE,
        BookingSource.OTHER,
    ):
        with pytest.raises(ValidationError):
            BookingCreate(
                primary_guest_id=gid,
                room_id=rid,
                source=non_walk_in,
                check_in_date=date(2026, 12, 28),
                check_out_date=date(2026, 12, 30),
                auto_check_in=True,
            )

    # Walk-in reservation without auto_check_in is permitted (Phase 08 owns actual occupancy)
    walk_in = BookingCreate(
        primary_guest_id=gid,
        room_id=rid,
        source=BookingSource.WALK_IN,
        check_in_date=date(2026, 12, 28),
        check_out_date=date(2026, 12, 29),
    )
    assert walk_in.auto_check_in is False


def test_amend_schema_and_lifecycle_rules() -> None:
    amend = ReservationAmendRequest(
        check_out_date=date(2026, 12, 31),
        reason="Guest extended planned departure",
    )
    assert amend.reason == "Guest extended planned departure"
    with pytest.raises(ValidationError):
        ReservationAmendRequest(reason="x")

    assert compute_expected_stay_amount(
        nightly_rate=Decimal("2450.25"),
        check_in_date=date(2026, 12, 28),
        check_out_date=date(2026, 12, 31),
    ) == Decimal("7350.75")

    ensure_booking_transition(BookingStatus.PENDING, BookingStatus.CONFIRMED)
    ensure_booking_transition(BookingStatus.CONFIRMED, BookingStatus.CANCELLED)
    with pytest.raises(ConflictError) as exc_info:
        ensure_booking_transition(BookingStatus.CANCELLED, BookingStatus.CONFIRMED)
    assert exc_info.value.code == "invalid_booking_transition"


def test_reservation_idempotency_hash_and_conflict() -> None:
    gid, rid = str(uuid.uuid4()), str(uuid.uuid4())
    payload_a = {
        "primary_guest_id": gid,
        "room_id": rid,
        "check_in_date": "2026-12-28",
        "check_out_date": "2026-12-30",
        "guest_count": 2,
    }
    payload_b = {
        "guest_count": 2,
        "check_out_date": "2026-12-30",
        "check_in_date": "2026-12-28",
        "room_id": rid,
        "primary_guest_id": gid,
    }
    hash_a = compute_request_hash(payload_a)
    hash_b = compute_request_hash(payload_b)
    assert hash_a == hash_b
    verify_idempotency_match(stored_hash=hash_a, incoming_hash=hash_b, key="res-idem-1")

    different = dict(payload_a, guest_count=3)
    hash_diff = compute_request_hash(different)
    with pytest.raises(ConflictError) as exc_info:
        verify_idempotency_match(stored_hash=hash_a, incoming_hash=hash_diff, key="res-idem-1")
    assert exc_info.value.code == "idempotency_key_reused"


def test_reservation_http_idempotency_replay_header(test_settings: Settings) -> None:
    app = create_app(test_settings)
    actor = make_actor(StaffRole.RECEPTIONIST)
    app.dependency_overrides[get_db] = override_db_dependency
    app.dependency_overrides[get_current_actor] = lambda: actor

    sample = _sample_booking_response()
    payload = {
        "primary_guest_id": str(sample.primary_guest_id),
        "room_id": str(uuid.uuid4()),
        "source": "direct",
        "check_in_date": "2026-12-28",
        "check_out_date": "2026-12-30",
        "guest_count": 2,
    }
    with (
        patch(
            "stayeasy.modules.bookings.router.create_reservation_idempotent",
            side_effect=[(sample, False), (sample, True)],
        ),
        TestClient(app) as client,
    ):
        first = client.post(
            "/api/v1/reservations",
            json=payload,
            headers={"Idempotency-Key": "res-key-001"},
        )
        assert first.status_code == 201
        assert "X-Idempotency-Replayed" not in first.headers
        assert first.json()["currency_code"] == "INR"

        replay = client.post(
            "/api/v1/reservations",
            json=payload,
            headers={"Idempotency-Key": "res-key-001"},
        )
        assert replay.status_code == 200
        assert replay.headers.get("X-Idempotency-Replayed") == "true"
        assert replay.json()["id"] == str(sample.id)


def test_availability_response_keeps_operational_state_separate(test_settings: Settings) -> None:
    app = create_app(test_settings)
    actor = make_actor(StaffRole.RECEPTIONIST)
    app.dependency_overrides[get_db] = override_db_dependency
    app.dependency_overrides[get_current_actor] = lambda: actor

    room_item = AvailableRoomItem(
        room_id=uuid.uuid4(),
        room_number="101",
        floor_id=uuid.uuid4(),
        floor_number=1,
        room_type_id=uuid.uuid4(),
        room_type_code="DLX",
        room_type_name="Deluxe",
        climate_type=ClimateType.AC,
        effective_capacity=2,
        effective_base_rate=Decimal("3200.00"),
        operational_state=OperationalState.CLEANING,
        is_date_available=True,
    )
    avail = AvailabilityResponse(
        check_in_date=date(2027, 1, 10),
        check_out_date=date(2027, 1, 12),
        total_active_rooms=1,
        available_count=1,
        rooms=[room_item],
    )
    summary = AvailabilitySummaryResponse(
        check_in_date=date(2027, 1, 10),
        check_out_date=date(2027, 1, 12),
        total_active_rooms=1,
        available_rooms=1,
        blocked_rooms=0,
        ready_available_rooms=0,
        by_room_type=[
            AvailabilityTypeSummary(
                room_type_code="DLX",
                room_type_name="Deluxe",
                climate_type=ClimateType.AC,
                total_active=1,
                available=1,
                blocked=0,
            )
        ],
    )

    with (
        patch("stayeasy.modules.availability.router.check_availability", return_value=avail),
        patch(
            "stayeasy.modules.availability.router.get_availability_summary", return_value=summary
        ),
        TestClient(app) as client,
    ):
        resp = client.get(
            "/api/v1/availability/rooms",
            params={
                "check_in_date": "2027-01-10",
                "check_out_date": "2027-01-12",
                "climate_type": "ac",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["rooms"][0]["operational_state"] == "cleaning"
        assert body["rooms"][0]["is_date_available"] is True

        sum_resp = client.get(
            "/api/v1/availability/summary",
            params={"check_in_date": "2027-01-10", "check_out_date": "2027-01-12"},
        )
        assert sum_resp.status_code == 200
        assert sum_resp.json()["available_rooms"] == 1
        assert sum_resp.json()["ready_available_rooms"] == 0


def test_phase07_permissions_and_rbac_guard(test_settings: Settings) -> None:
    rec = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.RECEPTIONIST]
    mgr = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.MANAGER]
    adm = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.ADMIN]

    assert Permission.BOOKINGS_READ in rec
    assert Permission.BOOKINGS_CREATE in rec
    assert Permission.BOOKINGS_MANAGE in rec
    assert Permission.BOOKINGS_CANCEL in rec
    assert Permission.BOOKINGS_OVERRIDE_RATE not in rec

    assert Permission.BOOKINGS_CANCEL in mgr
    assert Permission.BOOKINGS_OVERRIDE_RATE in mgr
    assert Permission.BOOKINGS_OVERRIDE_RATE in adm

    app = create_app(test_settings)
    # Strip bookings.cancel via a deny override to verify endpoint enforces backend RBAC.
    restricted_actor = make_actor(
        StaffRole.RECEPTIONIST,
        denied_permissions={Permission.BOOKINGS_CANCEL},
    )
    app.dependency_overrides[get_db] = override_db_dependency
    app.dependency_overrides[get_current_actor] = lambda: restricted_actor
    with TestClient(app) as client:
        denied = client.post(
            f"/api/v1/reservations/{uuid.uuid4()}/cancel",
            json={"reason": "Unauthorized attempt"},
        )
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "insufficient_permissions"


def test_openapi_exposes_phase07_routes_and_aliases(test_settings: Settings) -> None:
    app = create_app(test_settings)
    with TestClient(app) as client:
        paths = set(client.get("/openapi.json").json()["paths"].keys())
    expected = {
        "/api/v1/availability",
        "/api/v1/availability/rooms",
        "/api/v1/availability/summary",
        "/api/v1/reservations",
        "/api/v1/reservations/{booking_id}",
        "/api/v1/reservations/{booking_id}/confirm",
        "/api/v1/reservations/{booking_id}/cancel",
        "/api/v1/reservations/{booking_id}/history",
        "/api/v1/bookings",
        "/api/v1/bookings/{booking_id}",
        "/api/v1/bookings/{booking_id}/confirm",
        "/api/v1/bookings/{booking_id}/cancel",
    }
    assert not (expected - paths), f"Missing Phase 07 routes: {sorted(expected - paths)}"
