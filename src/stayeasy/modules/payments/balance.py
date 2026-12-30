"""Pure Decimal balance and payment-status derivation shared across modules.

Calculation model:
    net_payable = gross_amount - total_discounts + total_charge_adjustments
    net_received = total_receipts - total_reversals - total_refunds
    outstanding_balance = net_payable - net_received
    (Never clamped to 0: negative outstanding indicates overpayment/guest credit.)
"""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import ColumnElement

from stayeasy.core.constants import AdjustmentType, DerivedPaymentStatus, PaymentType
from stayeasy.core.money import ZERO_MONEY, quantize_money


@dataclass(frozen=True, slots=True)
class LedgerEntrySummary:
    payment_type: PaymentType
    amount: Decimal


@dataclass(frozen=True, slots=True)
class AdjustmentEntrySummary:
    adjustment_type: AdjustmentType
    amount: Decimal


@dataclass(frozen=True, slots=True)
class BookingBalance:
    expected_amount: Decimal
    total_paid: Decimal
    total_refunded: Decimal
    net_paid: Decimal
    outstanding_balance: Decimal
    gross_amount: Decimal = ZERO_MONEY
    total_discounts: Decimal = ZERO_MONEY
    total_charge_adjustments: Decimal = ZERO_MONEY
    net_payable: Decimal = ZERO_MONEY
    total_receipts: Decimal = ZERO_MONEY
    total_refunds: Decimal = ZERO_MONEY
    total_reversals: Decimal = ZERO_MONEY
    net_received: Decimal = ZERO_MONEY
    payment_status: DerivedPaymentStatus = DerivedPaymentStatus.UNPAID


def net_recorded_amount[T: (Decimal, ColumnElement[Decimal])](receipts: T, offsets: T) -> T:
    return receipts - offsets


def payable_after_adjustments[T: (Decimal, ColumnElement[Decimal])](
    gross: T,
    discounts: T,
    adjustments: T,
) -> T:
    return gross - discounts + adjustments


def derive_payment_status(
    *,
    net_payable: Decimal,
    net_received: Decimal,
    outstanding_balance: Decimal,
) -> DerivedPaymentStatus:
    """Derive payment status strictly from authoritative financial totals."""
    if outstanding_balance < ZERO_MONEY:
        return DerivedPaymentStatus.OVERPAID
    if outstanding_balance == ZERO_MONEY:
        return DerivedPaymentStatus.PAID
    if net_received > ZERO_MONEY and net_payable > ZERO_MONEY:
        return DerivedPaymentStatus.PARTIALLY_PAID
    return DerivedPaymentStatus.UNPAID


def calculate_balance(
    expected_amount: Decimal,
    entries: Iterable[LedgerEntrySummary],
    adjustments: Iterable[AdjustmentEntrySummary] = (),
) -> BookingBalance:
    """Compute exact Decimal totals from immutable payment and adjustment records."""
    discounts = ZERO_MONEY
    charge_adjustments = ZERO_MONEY
    for adj in adjustments:
        amt = quantize_money(adj.amount)
        if adj.adjustment_type == AdjustmentType.DISCOUNT:
            discounts += amt
        elif adj.adjustment_type == AdjustmentType.CHARGE_ADJUSTMENT:
            charge_adjustments += amt

    gross = quantize_money(expected_amount)
    discounts = quantize_money(discounts)
    charge_adjustments = quantize_money(charge_adjustments)
    net_payable = quantize_money(payable_after_adjustments(gross, discounts, charge_adjustments))

    receipts = ZERO_MONEY
    refunds = ZERO_MONEY
    reversals = ZERO_MONEY
    for entry in entries:
        amt = quantize_money(entry.amount)
        if entry.payment_type == PaymentType.PAYMENT:
            receipts += amt
        elif entry.payment_type == PaymentType.REFUND:
            refunds += amt
        elif entry.payment_type == PaymentType.REVERSAL:
            reversals += amt

    receipts = quantize_money(receipts)
    refunds = quantize_money(refunds)
    reversals = quantize_money(reversals)
    combined_offsets = quantize_money(refunds + reversals)
    net_received = quantize_money(net_recorded_amount(receipts, combined_offsets))
    outstanding = quantize_money(net_payable - net_received)
    status = derive_payment_status(
        net_payable=net_payable,
        net_received=net_received,
        outstanding_balance=outstanding,
    )
    return BookingBalance(
        expected_amount=net_payable,
        total_paid=receipts,
        total_refunded=combined_offsets,
        net_paid=net_received,
        outstanding_balance=outstanding,
        gross_amount=gross,
        total_discounts=discounts,
        total_charge_adjustments=charge_adjustments,
        net_payable=net_payable,
        total_receipts=receipts,
        total_refunds=refunds,
        total_reversals=reversals,
        net_received=net_received,
        payment_status=status,
    )
