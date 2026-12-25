"""Pure Decimal balance calculation helpers shared by bookings and payments."""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from stayeasy.core.constants import PaymentType
from stayeasy.core.money import ZERO_MONEY, quantize_money


@dataclass(frozen=True, slots=True)
class LedgerEntrySummary:
    payment_type: PaymentType
    amount: Decimal


@dataclass(frozen=True, slots=True)
class BookingBalance:
    expected_amount: Decimal
    total_paid: Decimal
    total_refunded: Decimal
    net_paid: Decimal
    outstanding_balance: Decimal


def calculate_balance(
    expected_amount: Decimal,
    entries: Iterable[LedgerEntrySummary],
) -> BookingBalance:
    """Compute exact Decimal totals from immutable payment ledger entries."""
    paid = ZERO_MONEY
    refunded = ZERO_MONEY
    for entry in entries:
        amt = quantize_money(entry.amount)
        if entry.payment_type == PaymentType.PAYMENT:
            paid += amt
        elif entry.payment_type in (PaymentType.REFUND, PaymentType.REVERSAL):
            refunded += amt
    net = quantize_money(paid - refunded)
    expected = quantize_money(expected_amount)
    return BookingBalance(
        expected_amount=expected,
        total_paid=quantize_money(paid),
        total_refunded=quantize_money(refunded),
        net_paid=net,
        outstanding_balance=quantize_money(expected - net),
    )
