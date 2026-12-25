"""Unit tests for core domain rules: intervals, money, bookings, payments, audit, reports."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from pydantic import BaseModel

from stayeasy.core.constants import BookingStatus, PaymentType
from stayeasy.core.exceptions import ConflictError, IdempotencyConflictError
from stayeasy.core.money import MoneyDecimal
from stayeasy.core.time import dates_overlap, nights_between
from stayeasy.modules.audit.service import sanitize_audit_payload
from stayeasy.modules.bookings.rules import (
    compute_expected_stay_amount,
    ensure_booking_transition,
)
from stayeasy.modules.payments.balance import LedgerEntrySummary, calculate_balance
from stayeasy.modules.payments.idempotency import compute_request_hash, verify_idempotency_match
from stayeasy.modules.reports.service import compute_overlap_nights, day_bounds_utc


class _PriceModel(BaseModel):
    amount: MoneyDecimal


def test_half_open_date_interval_overlap_and_nights() -> None:
    d1, d2, d3, d4 = date(2026, 12, 10), date(2026, 12, 12), date(2026, 12, 14), date(2026, 12, 15)
    # Back-to-back checkout/check-in on d2 must NOT overlap.
    assert dates_overlap(d1, d2, d2, d3) is False
    # Overlapping middle night DOES overlap.
    assert dates_overlap(d1, d3, d2, d4) is True
    assert nights_between(d1, d3) == 4
    with pytest.raises(ValueError):
        nights_between(d2, d2)
    with pytest.raises(ValueError):
        nights_between(d3, d1)


def test_money_decimal_rejects_floats_and_quantizes() -> None:
    assert _PriceModel(amount="1500.5").amount == Decimal("1500.50")
    assert _PriceModel(amount="99.995").amount == Decimal("100.00")
    assert _PriceModel(amount=250).amount == Decimal("250.00")
    assert _PriceModel(amount=Decimal("42.1")).amount == Decimal("42.10")

    for bad in (10.5, True, "NaN", "Infinity", "abc"):
        with pytest.raises(ValueError):
            _PriceModel(amount=bad)


def test_booking_lifecycle_transitions_and_expected_amount() -> None:
    ensure_booking_transition(BookingStatus.PENDING, BookingStatus.CONFIRMED)
    ensure_booking_transition(BookingStatus.PENDING, BookingStatus.CANCELLED)
    ensure_booking_transition(BookingStatus.CONFIRMED, BookingStatus.CHECKED_IN)
    ensure_booking_transition(BookingStatus.CHECKED_IN, BookingStatus.CHECKED_OUT)

    with pytest.raises(ConflictError):
        ensure_booking_transition(BookingStatus.CANCELLED, BookingStatus.CHECKED_IN)
    with pytest.raises(ConflictError):
        ensure_booking_transition(BookingStatus.CHECKED_OUT, BookingStatus.CANCELLED)
    with pytest.raises(ConflictError):
        ensure_booking_transition(BookingStatus.CHECKED_IN, BookingStatus.CANCELLED)

    # Historical agreed nightly rate snapshot calculation
    total = compute_expected_stay_amount(
        nightly_rate=Decimal("3250.50"),
        check_in_date=date(2026, 12, 20),
        check_out_date=date(2026, 12, 23),
    )
    assert total == Decimal("9751.50")


def test_audit_payload_redacts_secrets_and_pii() -> None:
    sample_id = uuid.uuid4()
    cleaned = sanitize_audit_payload(
        {
            "email": "staff@example.com",
            "password_hash": "scrypt$secret",
            "access_token": "tok_123",
            "nested": {
                "id_reference": "A123456789",
                "amount": Decimal("1200.00"),
                "target_id": sample_id,
                "status": BookingStatus.CONFIRMED,
            },
        }
    )
    assert cleaned is not None
    assert cleaned["email"] == "staff@example.com"
    assert cleaned["password_hash"] == "[REDACTED]"
    assert cleaned["access_token"] == "[REDACTED]"
    assert cleaned["nested"]["id_reference"] == "[REDACTED]"
    assert cleaned["nested"]["amount"] == "1200.00"
    assert cleaned["nested"]["target_id"] == str(sample_id)
    assert cleaned["nested"]["status"] == "confirmed"


def test_payment_balance_exact_decimal_math() -> None:
    bal = calculate_balance(
        Decimal("5000.00"),
        [
            LedgerEntrySummary(PaymentType.PAYMENT, Decimal("2000.25")),
            LedgerEntrySummary(PaymentType.PAYMENT, Decimal("1500.75")),
            LedgerEntrySummary(PaymentType.REFUND, Decimal("500.00")),
            LedgerEntrySummary(PaymentType.REVERSAL, Decimal("200.50")),
        ],
    )
    assert bal.total_paid == Decimal("3501.00")
    assert bal.total_refunded == Decimal("700.50")
    assert bal.net_paid == Decimal("2800.50")
    assert bal.outstanding_balance == Decimal("2199.50")


def test_idempotency_hash_and_conflict() -> None:
    h1 = compute_request_hash({"booking_id": "abc", "amount": "100.00", "method": "upi"})
    h2 = compute_request_hash({"method": "upi", "amount": "100.00", "booking_id": "abc"})
    h3 = compute_request_hash({"method": "cash", "amount": "100.00", "booking_id": "abc"})
    assert h1 == h2
    assert h1 != h3

    verify_idempotency_match(stored_hash=h1, incoming_hash=h2, key="k1")
    with pytest.raises(IdempotencyConflictError):
        verify_idempotency_match(stored_hash=h1, incoming_hash=h3, key="k1")


def test_report_timezone_bounds_and_overlap_nights() -> None:
    start_utc, end_utc = day_bounds_utc(date(2026, 12, 25), "Asia/Kolkata")
    assert start_utc == datetime(2026, 12, 24, 18, 30, tzinfo=UTC)
    assert end_utc == datetime(2026, 12, 25, 18, 30, tzinfo=UTC)

    assert (
        compute_overlap_nights(
            alloc_start=date(2026, 12, 20),
            alloc_end=date(2026, 12, 28),
            window_start=date(2026, 12, 24),
            window_end=date(2026, 12, 27),
        )
        == 3
    )
    assert (
        compute_overlap_nights(
            alloc_start=date(2026, 12, 20),
            alloc_end=date(2026, 12, 24),
            window_start=date(2026, 12, 24),
            window_end=date(2026, 12, 27),
        )
        == 0
    )
