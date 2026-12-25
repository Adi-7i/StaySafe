"""Phase 09 unit, precision, balance, adjustment, RBAC, immutability, and OpenAPI tests."""

import uuid
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError
from tests.conftest import make_actor, override_db_dependency

from stayeasy.api.deps import get_current_actor
from stayeasy.core.config import Settings
from stayeasy.core.constants import (
    AdjustmentType,
    DerivedPaymentStatus,
    PaymentMethod,
    PaymentRecordSource,
    PaymentStatus,
    PaymentType,
    StaffRole,
)
from stayeasy.core.database import get_db
from stayeasy.core.money import ExactMoneyDecimal
from stayeasy.core.time import utc_now
from stayeasy.main import create_app
from stayeasy.modules.accounts.permissions import PROVISIONAL_ROLE_PERMISSIONS, Permission
from stayeasy.modules.payments.balance import (
    AdjustmentEntrySummary,
    LedgerEntrySummary,
    calculate_balance,
)
from stayeasy.modules.payments.schemas import (
    ChargeAdjustmentCreate,
    DiscountCreate,
    PaymentEntryCreate,
    PaymentResponse,
)
from stayeasy.modules.stays.payment_port import SqlAlchemyPaymentBalanceProvider


class _ExactMoneyModel(BaseModel):
    amount: ExactMoneyDecimal


def test_exact_money_rejects_floats_and_extra_precision() -> None:
    assert _ExactMoneyModel(amount="1250.5").amount == Decimal("1250.50")
    assert _ExactMoneyModel(amount="1250.55").amount == Decimal("1250.55")
    assert _ExactMoneyModel(amount=500).amount == Decimal("500.00")

    for bad in (12.34, True, "NaN", "Infinity", "100.123", "0.001", "abc"):
        with pytest.raises(ValueError):
            _ExactMoneyModel(amount=bad)

    # Reject sensitive payment credentials fields never present in schema
    fields = set(PaymentEntryCreate.model_fields.keys())
    for forbidden in ("card_number", "cvv", "cvc", "upi_pin", "password"):
        assert forbidden not in fields

    with pytest.raises(ValidationError):
        PaymentEntryCreate(method=PaymentMethod.CASH, amount="0.00")
    with pytest.raises(ValidationError):
        DiscountCreate(amount="100.125", reason="Invalid precision")
    with pytest.raises(ValidationError):
        ChargeAdjustmentCreate(amount="-50.00", reason="Must be positive")


def test_authoritative_balance_and_status_derivation() -> None:
    # Unpaid with gross 5000, discount 500, charge_adj 200 -> net_payable 4700
    b_unpaid = calculate_balance(
        Decimal("5000.00"),
        [],
        [
            AdjustmentEntrySummary(AdjustmentType.DISCOUNT, Decimal("500.00")),
            AdjustmentEntrySummary(AdjustmentType.CHARGE_ADJUSTMENT, Decimal("200.00")),
        ],
    )
    assert b_unpaid.gross_amount == Decimal("5000.00")
    assert b_unpaid.total_discounts == Decimal("500.00")
    assert b_unpaid.total_charge_adjustments == Decimal("200.00")
    assert b_unpaid.net_payable == Decimal("4700.00")
    assert b_unpaid.outstanding_balance == Decimal("4700.00")
    assert b_unpaid.payment_status == DerivedPaymentStatus.UNPAID

    # Advance 1000 + partial 2000 - refund 400 - reversal 100 = net_received 2500
    b_partial = calculate_balance(
        Decimal("5000.00"),
        [
            LedgerEntrySummary(PaymentType.PAYMENT, Decimal("1000.00")),
            LedgerEntrySummary(PaymentType.PAYMENT, Decimal("2000.00")),
            LedgerEntrySummary(PaymentType.REFUND, Decimal("400.00")),
            LedgerEntrySummary(PaymentType.REVERSAL, Decimal("100.00")),
        ],
        [AdjustmentEntrySummary(AdjustmentType.DISCOUNT, Decimal("500.00"))],
    )
    assert b_partial.total_receipts == Decimal("3000.00")
    assert b_partial.total_refunds == Decimal("400.00")
    assert b_partial.total_reversals == Decimal("100.00")
    assert b_partial.total_refunded == Decimal("500.00")
    assert b_partial.net_received == Decimal("2500.00")
    assert b_partial.outstanding_balance == Decimal("2000.00")
    assert b_partial.payment_status == DerivedPaymentStatus.PARTIALLY_PAID

    # Exact settlement -> PAID
    b_paid = calculate_balance(
        Decimal("5000.00"),
        [LedgerEntrySummary(PaymentType.PAYMENT, Decimal("4500.00"))],
        [AdjustmentEntrySummary(AdjustmentType.DISCOUNT, Decimal("500.00"))],
    )
    assert b_paid.outstanding_balance == Decimal("0.00")
    assert b_paid.payment_status == DerivedPaymentStatus.PAID

    # Overpayment never clamped to 0 -> negative outstanding + OVERPAID
    b_over = calculate_balance(
        Decimal("3000.00"),
        [LedgerEntrySummary(PaymentType.PAYMENT, Decimal("3500.00"))],
    )
    assert b_over.outstanding_balance == Decimal("-500.00")
    assert b_over.payment_status == DerivedPaymentStatus.OVERPAID


def test_checkout_balance_port_includes_adjustments() -> None:
    fake_db = MagicMock()
    res_payments = MagicMock()
    res_payments.all.return_value = [(PaymentType.PAYMENT, Decimal("4500.00"))]
    res_adjs = MagicMock()
    res_adjs.all.return_value = [(AdjustmentType.DISCOUNT, Decimal("500.00"))]
    fake_db.execute.side_effect = [res_payments, res_adjs]

    result = SqlAlchemyPaymentBalanceProvider().get_booking_balance(
        fake_db,
        booking_id=uuid.uuid4(),
        expected_amount=Decimal("5000.00"),
    )
    assert result.status == "confirmed"
    assert result.outstanding_balance == Decimal("0.00")
    assert result.balance is not None
    assert result.balance.payment_status == DerivedPaymentStatus.PAID


def test_phase09_rbac_and_reservation_payment_idempotency(test_settings: Settings) -> None:
    rec = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.RECEPTIONIST]
    mgr = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.MANAGER]
    adm = PROVISIONAL_ROLE_PERMISSIONS[StaffRole.ADMIN]

    for p in (
        Permission.PAYMENTS_READ,
        Permission.PAYMENTS_RECORD,
        Permission.PAYMENTS_HISTORY_READ,
    ):
        assert p in rec and p in mgr and p in adm

    for p in (
        Permission.PAYMENTS_REFUND,
        Permission.PAYMENTS_REVERSE,
        Permission.PAYMENTS_DISCOUNT_APPLY,
        Permission.PAYMENTS_ADJUST,
        Permission.PAYMENTS_RECONCILE,
    ):
        assert p not in rec
        assert p in mgr and p in adm

    app = create_app(test_settings)
    rec_actor = make_actor(StaffRole.RECEPTIONIST)
    app.dependency_overrides[get_db] = override_db_dependency
    app.dependency_overrides[get_current_actor] = lambda: rec_actor

    bid = uuid.uuid4()
    pid = uuid.uuid4()
    sample = PaymentResponse(
        id=pid,
        receipt_reference="PAY-20261225-AABBCCDD",
        booking_id=bid,
        payment_type=PaymentType.PAYMENT,
        method=PaymentMethod.CARD,
        status=PaymentStatus.RECORDED,
        entry_source=PaymentRecordSource.MANUAL_RECORD,
        amount=Decimal("1500.00"),
        currency_code="INR",
        reference_code="CARD-TERM-1",
        related_payment_id=None,
        reason=None,
        notes=None,
        idempotency_key="res-pay-1",
        recorded_by_id=rec_actor.user_id,
        approved_by_id=None,
        occurred_at=utc_now(),
        created_at=utc_now(),
    )

    with (
        patch(
            "stayeasy.modules.payments.router.record_payment",
            side_effect=[(sample, False), (sample, True)],
        ),
        TestClient(app) as client,
    ):
        first = client.post(
            f"/api/v1/reservations/{bid}/payments",
            json={"method": "card", "amount": "1500.00", "reference_code": "CARD-TERM-1"},
            headers={"Idempotency-Key": "res-pay-1"},
        )
        assert first.status_code == 201
        assert first.json()["entry_source"] == "manual_record"
        replay = client.post(
            f"/api/v1/reservations/{bid}/payments",
            json={"method": "card", "amount": "1500.00", "reference_code": "CARD-TERM-1"},
            headers={"Idempotency-Key": "res-pay-1"},
        )
        assert replay.status_code == 200
        assert replay.headers.get("X-Idempotency-Replayed") == "true"

        for method, path, body in (
            ("POST", f"/api/v1/reservations/{bid}/discounts", {"amount": "100.00", "reason": "No"}),
            (
                "POST",
                f"/api/v1/reservations/{bid}/adjustments",
                {"amount": "100.00", "reason": "No"},
            ),
            ("POST", f"/api/v1/payments/{pid}/refund", {"reason": "No"}),
            ("POST", f"/api/v1/payments/{pid}/reverse", {"reason": "No"}),
            ("GET", f"/api/v1/reservations/{bid}/reconcile", None),
        ):
            resp = client.request(method, path, json=body)
            assert resp.status_code == 403, (
                f"Expected 403 on {method} {path}, got {resp.status_code}"
            )
            assert resp.json()["error"]["code"] == "insufficient_permissions"


def test_openapi_exposes_phase09_routes_and_no_delete_or_edit(test_settings: Settings) -> None:
    app = create_app(test_settings)
    with TestClient(app) as client:
        paths = client.get("/openapi.json").json()["paths"]

    expected = {
        "/api/v1/reservations/{booking_id}/payments",
        "/api/v1/reservations/{booking_id}/balance",
        "/api/v1/bookings/{booking_id}/balance",
        "/api/v1/stays/{stay_id}/balance",
        "/api/v1/payments",
        "/api/v1/payments/{payment_id}",
        "/api/v1/payments/{payment_id}/refund",
        "/api/v1/payments/{payment_id}/reverse",
        "/api/v1/reservations/{booking_id}/discounts",
        "/api/v1/reservations/{booking_id}/adjustments",
        "/api/v1/reservations/{booking_id}/financial-history",
        "/api/v1/reservations/{booking_id}/reconcile",
    }
    assert not (expected - set(paths.keys())), f"Missing routes: {sorted(expected - set(paths))}"

    # Verify NO delete/patch/put methods exist on any payment or financial adjustment path
    for path, ops in paths.items():
        if any(seg in path for seg in ("/payments", "/discounts", "/adjustments")):
            for forbidden_method in ("delete", "patch", "put"):
                assert forbidden_method not in ops, (
                    f"Mutable endpoint found: {forbidden_method} {path}"
                )
