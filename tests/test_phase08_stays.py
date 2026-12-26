"""Phase 08 unit, schema, payment-port, idempotency, RBAC, and OpenAPI tests."""

import uuid
from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Table
from sqlalchemy.exc import OperationalError
from tests.conftest import make_actor, override_db_dependency

from stayeasy.api.deps import get_current_actor
from stayeasy.core.config import Settings
from stayeasy.core.constants import (
    BookingSource,
    BookingStatus,
    StaffRole,
    StayAssignmentStatus,
    StayStatus,
)
from stayeasy.core.database import get_db
from stayeasy.core.exceptions import BadRequestError, ConflictError, ForbiddenError
from stayeasy.core.time import utc_now
from stayeasy.main import create_app
from stayeasy.modules.accounts.permissions import PROVISIONAL_ROLE_PERMISSIONS, Permission
from stayeasy.modules.bookings.models import StayRoomAssignment
from stayeasy.modules.guests.schemas import GuestCreate
from stayeasy.modules.payments.balance import BookingBalance
from stayeasy.modules.stays.payment_port import (
    BalanceLookupResult,
    SqlAlchemyPaymentBalanceProvider,
    evaluate_checkout_balance_policy,
)
from stayeasy.modules.stays.schemas import (
    StayCheckOutResponse,
    StayDetailResponse,
    StayExtensionRequest,
    StayGuestSummary,
    StayRoomTransferRequest,
    WalkInCheckInRequest,
)


def _sample_stay_detail() -> StayDetailResponse:
    now = utc_now()
    return StayDetailResponse(
        id=uuid.uuid4(),
        hotel_id=uuid.uuid4(),
        booking_id=uuid.uuid4(),
        booking_reference="SE-20261228-ABCD1234",
        source=BookingSource.WALK_IN,
        booking_status=BookingStatus.CHECKED_IN,
        status=StayStatus.ACTIVE,
        primary_guest=StayGuestSummary(
            id=uuid.uuid4(),
            full_name="Synthetic Guest",
            phone="+919900000001",
        ),
        check_in_date=date(2026, 12, 28),
        check_out_date=date(2026, 12, 30),
        guest_count=2,
        agreed_nightly_rate=Decimal("3000.00"),
        currency_code="INR",
        expected_amount=Decimal("6000.00"),
        actual_check_in_at=now,
        actual_check_out_at=None,
        checked_in_by_id=uuid.uuid4(),
        checked_out_by_id=None,
        current_room_id=uuid.uuid4(),
        current_room_number="101",
        is_overdue=False,
        notes=None,
        created_at=now,
        updated_at=now,
        occupants=[],
        allocations=[],
        room_assignments=[],
    )


def test_stay_assignment_enum_and_partial_unique_indexes() -> None:
    assert {s.value for s in StayAssignmentStatus} == {"active", "transferred", "ended"}
    table = StayRoomAssignment.__table__
    assert isinstance(table, Table)
    idx_names = {idx.name for idx in table.indexes}
    assert "uq_stay_room_assignments_active_room" in idx_names
    assert "uq_stay_room_assignments_active_stay" in idx_names


def test_walk_in_extension_and_transfer_schemas() -> None:
    rid = uuid.uuid4()
    gid = uuid.uuid4()

    # Must supply exactly one of primary_guest_id or new_guest
    with pytest.raises(ValidationError):
        WalkInCheckInRequest(
            room_id=rid,
            check_in_date=date(2026, 12, 28),
            check_out_date=date(2026, 12, 30),
        )
    with pytest.raises(ValidationError):
        WalkInCheckInRequest(
            primary_guest_id=gid,
            new_guest=GuestCreate(full_name="Walk In Guest"),
            room_id=rid,
            check_in_date=date(2026, 12, 28),
            check_out_date=date(2026, 12, 30),
        )
    with pytest.raises(ValidationError):
        WalkInCheckInRequest(
            primary_guest_id=gid,
            room_id=rid,
            check_in_date=date(2026, 12, 28),
            check_out_date=date(2026, 12, 28),
        )
    with pytest.raises(ValidationError):
        WalkInCheckInRequest(
            primary_guest_id=gid,
            room_id=rid,
            check_in_date=date(2026, 12, 28),
            check_out_date=date(2026, 12, 30),
            nightly_rate_override=2500.5,
        )

    valid = WalkInCheckInRequest(
        new_guest=GuestCreate(full_name="Walk In Guest", phone="9876543210"),
        room_id=rid,
        check_in_date=date(2026, 12, 28),
        check_out_date=date(2026, 12, 30),
        guest_count=2,
    )
    assert valid.new_guest is not None

    ext = StayExtensionRequest(new_check_out_date=date(2026, 12, 31))
    assert ext.reason
    with pytest.raises(ValidationError):
        StayRoomTransferRequest(new_room_id=rid, reason="x")


def test_payment_balance_port_distinguishes_unavailable_from_zero() -> None:
    rec = make_actor(StaffRole.RECEPTIONIST)
    mgr = make_actor(StaffRole.MANAGER)

    # DB failure yields unavailable (NOT 0.00)
    fake_db = MagicMock()
    fake_db.execute.side_effect = OperationalError("SELECT 1", {}, Exception("down"))
    res_unavail = SqlAlchemyPaymentBalanceProvider().get_booking_balance(
        fake_db,
        booking_id=uuid.uuid4(),
        expected_amount=Decimal("3000.00"),
    )
    assert res_unavail.status == "unavailable"
    assert res_unavail.outstanding_balance is None

    with pytest.raises(ConflictError) as exc_unavail:
        evaluate_checkout_balance_policy(res_unavail, actor=rec, override_balance_check=False)
    assert exc_unavail.value.code == "balance_verification_unavailable"

    with pytest.raises(ConflictError) as exc_unverified_override:
        evaluate_checkout_balance_policy(
            res_unavail, actor=mgr, override_balance_check=True, override_reason="Guest departure"
        )
    assert exc_unverified_override.value.code == "balance_verification_unavailable"

    # Confirmed zero balance passes cleanly
    res_zero = BalanceLookupResult(
        status="confirmed",
        balance=BookingBalance(
            expected_amount=Decimal("3000.00"),
            total_paid=Decimal("3000.00"),
            total_refunded=Decimal("0.00"),
            net_paid=Decimal("3000.00"),
            outstanding_balance=Decimal("0.00"),
        ),
    )
    evaluate_checkout_balance_policy(res_zero, actor=rec, override_balance_check=False)

    # Confirmed outstanding balance blocks without override
    res_due = BalanceLookupResult(
        status="confirmed",
        balance=BookingBalance(
            expected_amount=Decimal("3000.00"),
            total_paid=Decimal("1000.00"),
            total_refunded=Decimal("0.00"),
            net_paid=Decimal("1000.00"),
            outstanding_balance=Decimal("2000.00"),
        ),
    )
    with pytest.raises(ConflictError) as exc_due:
        evaluate_checkout_balance_policy(res_due, actor=rec, override_balance_check=False)
    assert exc_due.value.code == "outstanding_balance"

    with pytest.raises(ForbiddenError) as exc_forbidden:
        evaluate_checkout_balance_policy(
            res_due, actor=rec, override_balance_check=True, override_reason="Guest departure"
        )
    assert exc_forbidden.value.code == "force_checkout_forbidden"

    with pytest.raises(BadRequestError) as exc_reason:
        evaluate_checkout_balance_policy(
            res_due, actor=mgr, override_balance_check=True, override_reason="   "
        )
    assert exc_reason.value.code == "checkout_override_reason_required"
    assert (
        evaluate_checkout_balance_policy(
            res_due, actor=mgr, override_balance_check=True, override_reason=" Follow up tomorrow "
        )
        == "Follow up tomorrow"
    )


def test_stay_http_idempotency_and_history_rbac(test_settings: Settings) -> None:
    app = create_app(test_settings)
    rec = make_actor(StaffRole.RECEPTIONIST)
    app.dependency_overrides[get_db] = override_db_dependency
    app.dependency_overrides[get_current_actor] = lambda: rec

    sample = _sample_stay_detail()
    checkout = StayCheckOutResponse(
        stay=sample.model_copy(
            update={"status": StayStatus.COMPLETED, "booking_status": BookingStatus.CHECKED_OUT}
        ),
        balance_status="confirmed",
        outstanding_balance=Decimal("0.00"),
        rooms_moved_to_cleaning=[sample.current_room_id] if sample.current_room_id else [],
    )
    with (
        patch(
            "stayeasy.modules.stays.router.check_in_reservation_idempotent",
            side_effect=[(sample, False), (sample, True)],
        ),
        patch(
            "stayeasy.modules.stays.router.check_out_stay_idempotent",
            side_effect=[(checkout, False), (checkout, True)],
        ),
        TestClient(app) as client,
    ):
        r1 = client.post(
            f"/api/v1/reservations/{sample.booking_id}/check-in",
            json={"notes": "Early arrival approved"},
            headers={"Idempotency-Key": "ci-idem-1"},
        )
        assert r1.status_code == 201
        assert "X-Idempotency-Replayed" not in r1.headers

        r2 = client.post(
            f"/api/v1/reservations/{sample.booking_id}/check-in",
            json={"notes": "Early arrival approved"},
            headers={"Idempotency-Key": "ci-idem-1"},
        )
        assert r2.status_code == 200
        assert r2.headers.get("X-Idempotency-Replayed") == "true"

        c1 = client.post(
            f"/api/v1/stays/{sample.id}/check-out",
            json={},
            headers={"Idempotency-Key": "co-idem-1"},
        )
        assert c1.status_code == 200
        assert "X-Idempotency-Replayed" not in c1.headers

        c2 = client.post(
            f"/api/v1/stays/{sample.id}/check-out",
            json={},
            headers={"Idempotency-Key": "co-idem-1"},
        )
        assert c2.status_code == 200
        assert c2.headers.get("X-Idempotency-Replayed") == "true"

        # Receptionist lacks stays.history.read
        denied = client.get(f"/api/v1/stays/{sample.id}/history")
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "insufficient_permissions"


def test_phase08_permissions_and_openapi_routes(test_settings: Settings) -> None:
    rec = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.RECEPTIONIST]
    mgr = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.MANAGER]
    adm = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.ADMIN]

    for perm in (
        Permission.STAYS_READ,
        Permission.STAYS_CHECK_IN,
        Permission.STAYS_CHECK_OUT,
        Permission.STAYS_EXTEND,
        Permission.STAYS_ROOM_CHANGE,
        Permission.STAYS_OCCUPANCY_READ,
    ):
        assert perm in rec and perm in mgr and perm in adm

    assert Permission.STAYS_HISTORY_READ not in rec
    assert Permission.STAYS_HISTORY_READ in mgr and Permission.STAYS_HISTORY_READ in adm
    assert Permission.STAYS_FORCE_CHECK_OUT not in rec
    assert Permission.STAYS_FORCE_CHECK_OUT in mgr and Permission.STAYS_FORCE_CHECK_OUT in adm

    app = create_app(test_settings)
    with TestClient(app) as client:
        paths = set(client.get("/openapi.json").json()["paths"].keys())
    expected = {
        "/api/v1/reservations/{booking_id}/check-in",
        "/api/v1/stays/walk-in",
        "/api/v1/stays",
        "/api/v1/stays/{stay_id}",
        "/api/v1/stays/{stay_id}/extend",
        "/api/v1/stays/{stay_id}/transfer-room",
        "/api/v1/stays/{stay_id}/check-out",
        "/api/v1/stays/{stay_id}/history",
        "/api/v1/operations/arrivals",
        "/api/v1/operations/departures",
        "/api/v1/operations/in-house",
        "/api/v1/operations/occupancy",
    }
    assert not (expected - paths), f"Missing Phase 08 routes: {sorted(expected - paths)}"
    # No-show endpoint remains intentionally deferred until business policy approval
    assert not any("no-show" in p for p in paths)
