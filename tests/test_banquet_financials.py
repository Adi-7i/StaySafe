"""Banquet monetary contracts, balance arithmetic and permission isolation."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from tests.conftest import make_actor, override_db_dependency

from stayeasy.api.deps import get_current_actor
from stayeasy.core.constants import StaffRole
from stayeasy.core.database import get_db
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.banquet.financial_models import EntryKind
from stayeasy.modules.banquet.financial_schemas import HallChargeRequest, PaymentRequest
from stayeasy.modules.banquet.financials import derive_balance

_RECEIPT = {
    "amount": "0.10",
    "method": "upi",
    "currency_code": "INR",
    "occurred_at": "2026-01-01T10:00:00+05:30",
}


@pytest.mark.parametrize("value", [0.1, True, "0.010", "NaN", "Infinity", "0", "-0.01", "1e10"])
def test_receipt_rejects_inexact_or_invalid_money(value: object) -> None:
    with pytest.raises(ValidationError):
        PaymentRequest.model_validate(_RECEIPT | {"amount": value})


@pytest.mark.parametrize(
    "field",
    [
        {"card_number": "synthetic"},
        {"cvv": "synthetic"},
        {"upi_pin": "synthetic"},
        {"bank_account": "synthetic"},
        {"notes": "synthetic"},
        {"external_reference": "9999-9999-9999-9999"},
        {"external_reference": "CVV-1234"},
        {"external_reference": "123456"},
        {"occurred_at": "2026-01-01T10:00:00"},
    ],
)
def test_receipt_rejects_sensitive_or_ambiguous_evidence(field: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        PaymentRequest.model_validate(_RECEIPT | field)


def test_exact_money_and_unknown_zero_credit_balances() -> None:
    booking_id, account_id = uuid.uuid4(), uuid.uuid4()
    receipt = PaymentRequest.model_validate(_RECEIPT)
    assert receipt.model_dump(mode="json")["amount"] == "0.10"
    charge = HallChargeRequest(currency_code="INR", amount=Decimal("0"), reason="Agreed waiver")
    assert charge.amount == Decimal("0.00")
    pending = derive_balance(booking_id, account_id, "INR", {EntryKind.PAYMENT: receipt.amount})
    assert pending.net_received == Decimal("0.10")
    assert pending.outstanding_balance is None and pending.settlement == "unknown"
    credit = derive_balance(
        booking_id,
        account_id,
        "INR",
        {EntryKind.HALL_CHARGE: charge.amount, EntryKind.PAYMENT: receipt.amount},
    )
    assert credit.outstanding_balance == Decimal("-0.10")
    assert credit.customer_credit == receipt.amount and credit.settlement == "overpaid"
    precise = derive_balance(
        booking_id,
        account_id,
        "INR",
        {
            EntryKind.HALL_CHARGE: Decimal("0.30"),
            EntryKind.ADDITIONAL_CHARGE: Decimal("0.10"),
            EntryKind.DISCOUNT: Decimal("0.02"),
            EntryKind.CHARGE_ADJUSTMENT: Decimal("-0.03"),
            EntryKind.PAYMENT: Decimal("0.45"),
            EntryKind.REFUND: Decimal("0.04"),
            EntryKind.REVERSAL: Decimal("0.06"),
        },
        due_date=date(2026, 1, 1),
        local_today=date(2026, 1, 2),
    )
    assert precise.outstanding_balance == Decimal("0.00")
    assert precise.settlement == "paid" and precise.overdue is False


def test_restricted_staff_financial_permissions_and_openapi(client: TestClient) -> None:
    root = "/api/v1/banquet"
    booking = f"{root}/bookings/{uuid.uuid4()}"
    payment = f"{root}/payments/{uuid.uuid4()}"
    headers = {"Idempotency-Key": "synthetic-key"}
    assert client.post(f"{booking}/payments", json=_RECEIPT, headers=headers).status_code == 401
    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_db] = override_db_dependency
    receptionist = make_actor(StaffRole.RECEPTIONIST)
    app.dependency_overrides[get_current_actor] = lambda: receptionist
    assert client.get(f"{booking}/financial-history").status_code == 403
    assert client.get(f"{booking}/reconciliation").status_code == 403
    assert client.get(f"{booking}/charges").status_code == 403
    assert client.post(f"{booking}/discounts", json={}, headers=headers).status_code == 403
    assert client.post(f"{payment}/refund", json={}, headers=headers).status_code == 403
    assert client.post(f"{payment}/reverse", json={}, headers=headers).status_code == 403
    room_cashier = make_actor(
        StaffRole.RECEPTIONIST, denied_permissions={Permission.BANQUET_PAYMENTS_RECORD}
    )
    assert room_cashier.has_permission(Permission.PAYMENTS_RECORD)
    app.dependency_overrides[get_current_actor] = lambda: room_cashier
    response = client.post(f"{booking}/payments", json=_RECEIPT, headers=headers)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "insufficient_permissions"
    routes = client.get("/openapi.json").json()["paths"]
    receipt = routes[f"{root}/bookings/{{booking_id}}/payments"]["post"]
    assert receipt["security"] and "201" in receipt["responses"]
    assert "Idempotency-Key" in {parameter["name"] for parameter in receipt["parameters"]}
