"""HTTP & schema tests for guest masking, bookings validation, and payment idempotency."""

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
    GuestIdType,
    PaymentMethod,
    PaymentStatus,
    PaymentType,
    StaffRole,
)
from stayeasy.core.database import get_db
from stayeasy.core.time import utc_now
from stayeasy.main import create_app
from stayeasy.modules.bookings.schemas import BookingCreate
from stayeasy.modules.guests.models import Guest
from stayeasy.modules.guests.service import to_guest_response
from stayeasy.modules.payments.schemas import PaymentCreate, PaymentResponse


def test_guest_sensitive_fields_masked_without_permission() -> None:
    now = utc_now()
    guest = Guest(
        id=uuid.uuid4(),
        full_name="Asha Rao",
        phone="9876543210",
        email="asha@example.com",
        id_type=GuestIdType.PASSPORT,
        id_reference="P9876543",
        address="12 MG Road, Bengaluru",
        notes="Prefers quiet floor",
        created_at=now,
        updated_at=now,
    )
    masked = to_guest_response(guest, include_sensitive=False)
    assert masked.id_masked is True
    assert masked.id_reference == "****6543"
    assert masked.address is None

    full = to_guest_response(guest, include_sensitive=True)
    assert full.id_masked is False
    assert full.id_reference == "P9876543"
    assert full.address == "12 MG Road, Bengaluru"


def test_booking_and_payment_schema_guards() -> None:
    gid = uuid.uuid4()
    rid = uuid.uuid4()

    with pytest.raises(ValidationError):
        BookingCreate(
            primary_guest_id=gid,
            room_id=rid,
            check_in_date=date(2026, 12, 25),
            check_out_date=date(2026, 12, 25),
        )

    with pytest.raises(ValidationError):
        BookingCreate(
            primary_guest_id=gid,
            room_id=rid,
            source=BookingSource.ADVANCE,
            check_in_date=date(2026, 12, 25),
            check_out_date=date(2026, 12, 27),
            auto_check_in=True,
        )

    with pytest.raises(ValidationError):
        PaymentCreate(
            booking_id=gid,
            method=PaymentMethod.UPI,
            amount=1500.5,
        )

    with pytest.raises(ValidationError):
        PaymentCreate(
            booking_id=gid,
            method=PaymentMethod.CASH,
            amount="0.00",
        )


def test_payment_endpoint_idempotency_replay_header(test_settings: Settings) -> None:
    app = create_app(test_settings)
    actor = make_actor(StaffRole.RECEPTIONIST)
    app.dependency_overrides[get_db] = override_db_dependency
    app.dependency_overrides[get_current_actor] = lambda: actor

    sample_payment = PaymentResponse(
        id=uuid.uuid4(),
        booking_id=uuid.uuid4(),
        payment_type=PaymentType.PAYMENT,
        method=PaymentMethod.UPI,
        status=PaymentStatus.RECORDED,
        amount=Decimal("2500.00"),
        reference_code="UPI-REF-1",
        related_payment_id=None,
        reason=None,
        notes=None,
        idempotency_key="idem-key-001",
        recorded_by_id=actor.user_id,
        approved_by_id=None,
        occurred_at=utc_now(),
    )

    payload = {
        "booking_id": str(sample_payment.booking_id),
        "method": "upi",
        "amount": "2500.00",
        "reference_code": "UPI-REF-1",
    }

    with (
        patch(
            "stayeasy.modules.payments.router.record_payment",
            side_effect=[(sample_payment, False), (sample_payment, True)],
        ),
        TestClient(app) as client,
    ):
        first = client.post(
            "/api/v1/payments",
            json=payload,
            headers={"Idempotency-Key": "idem-key-001"},
        )
        assert first.status_code == 201
        assert "X-Idempotency-Replayed" not in first.headers

        replay = client.post(
            "/api/v1/payments",
            json=payload,
            headers={"Idempotency-Key": "idem-key-001"},
        )
        assert replay.status_code == 200
        assert replay.headers.get("X-Idempotency-Replayed") == "true"
        assert replay.json()["id"] == str(sample_payment.id)
