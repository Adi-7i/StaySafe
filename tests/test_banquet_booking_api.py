"""Booking/customer contracts and authorization without a database."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from tests.conftest import make_actor, override_db_dependency

from stayeasy.api.deps import get_current_actor
from stayeasy.core.constants import StaffRole
from stayeasy.core.database import get_db
from stayeasy.modules.banquet.booking_schemas import BookingCreate, Contact, CustomerCreate


@pytest.mark.parametrize("phone", ["12", "human", "202+5550147", ""])
def test_banquet_contact_rejects_invalid_phone(phone: str) -> None:
    with pytest.raises(ValidationError):
        Contact(name="Synthetic Contact", phone=phone)


def test_customer_contract_preserves_optional_identity_boundaries() -> None:
    payload = {
        "kind": "organization",
        "organization_name": "Synthetic Organization",
        "primary": {
            "name": "Synthetic Contact",
            "phone": "+1 (202) 555-0147",
            "email": "CONTACT@EXAMPLE.INVALID",
        },
    }
    customer = CustomerCreate.model_validate(payload)
    assert customer.primary is not None
    assert customer.primary.phone == "+12025550147"
    assert customer.primary.email == "contact@example.invalid"
    with pytest.raises(ValidationError):
        CustomerCreate.model_validate(payload | {"guest_id": uuid.uuid4()})
    with pytest.raises(ValidationError):
        CustomerCreate.model_validate(payload | {"identity_document": "forbidden"})


def test_confirmed_request_requires_rate_and_explicit_offset() -> None:
    beginning = datetime(2031, 6, 1, 8, tzinfo=UTC)
    payload = {
        "customer_id": uuid.uuid4(),
        "event_type_id": uuid.uuid4(),
        "hall_id": uuid.uuid4(),
        "event_name": "Synthetic Seminar",
        "guest_count": 50,
        "source": "phone",
        "start_at": beginning,
        "end_at": beginning + timedelta(hours=1),
        "status": "confirmed",
    }
    with pytest.raises(ValidationError):
        BookingCreate.model_validate(payload)
    with pytest.raises(ValidationError):
        BookingCreate.model_validate(
            payload | {"start_at": "2031-06-01T08:00:00", "rate_id": uuid.uuid4()}
        )
    assert BookingCreate.model_validate(payload | {"rate_id": uuid.uuid4()}).source == "PHONE"


def test_booking_api_keeps_sensitive_filters_and_mutations_behind_permissions(
    client: TestClient,
) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_db] = override_db_dependency
    prefix = "/api/v1/banquet"
    booking = f"{prefix}/bookings/{uuid.uuid4()}"
    assert client.get(f"{prefix}/bookings").status_code == 401
    staff = make_actor(StaffRole.RECEPTIONIST)
    app.dependency_overrides[get_current_actor] = lambda: staff
    headers = {"Idempotency-Key": "synthetic"}
    assert client.get(f"{prefix}/customers", params={"phone": "+12025550147"}).status_code == 403
    assert (
        client.get(f"{prefix}/bookings", params={"email": "contact@example.invalid"}).status_code
        == 403
    )
    assert client.get(f"{booking}/contact").status_code == 403
    assert client.get(f"{booking}/history").status_code == 403
    assert (
        client.post(f"{booking}/cancel", json={"reason": "Synthetic"}, headers=headers).status_code
        == 403
    )
    assert client.post(f"{booking}/confirm", json={}, headers=headers).status_code == 403
    assert (
        client.get(f"{prefix}/bookings", params={"start_at": "2031-01-01T08:00:00Z"}).status_code
        == 422
    )
    api = client.get("/openapi.json").json()["paths"]
    key = api[f"{prefix}/bookings"]["post"]["parameters"][0]
    assert key["name"] == "Idempotency-Key" and key["required"]
