"""Set-based, currency-aware room ledger projections for cross-domain reports."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from stayeasy.core.constants import AdjustmentType, BookingStatus, PaymentType
from stayeasy.core.money import ZERO_MONEY
from stayeasy.modules.bookings.models import Booking
from stayeasy.modules.payments.balance import net_recorded_amount, payable_after_adjustments
from stayeasy.modules.payments.models import FinancialAdjustment, Payment


def money_sum(amount: ColumnElement[Decimal]) -> ColumnElement[Decimal]:
    return func.coalesce(func.sum(amount), ZERO_MONEY)


def room_collection_rows(
    db: Session,
    hotel_id: uuid.UUID,
    start_at: datetime,
    end_at: datetime,
) -> dict[str, Decimal]:
    rows = db.execute(
        select(
            Payment.currency_code,
            money_sum(Payment.amount.expression),
            func.sum(Payment.amount).filter(Payment.payment_type == PaymentType.PAYMENT),
        )
        .where(
            Payment.hotel_id == hotel_id,
            Payment.occurred_at >= start_at,
            Payment.occurred_at < end_at,
        )
        .group_by(Payment.currency_code)
    )
    return {
        currency: net_recorded_amount(receipts or ZERO_MONEY, gross - (receipts or ZERO_MONEY))
        for currency, gross, receipts in rows
    }


def room_balance_rows(
    db: Session,
    hotel_id: uuid.UUID,
) -> dict[str, tuple[Decimal, Decimal, int]]:
    bookings = (
        select(
            Booking.id,
            Booking.currency_code,
            Booking.expected_amount,
        )
        .where(
            Booking.hotel_id == hotel_id,
            Booking.status.not_in((BookingStatus.CANCELLED, BookingStatus.NO_SHOW)),
        )
        .cte()
    )
    paid = (
        select(
            Payment.booking_id.label("id"),
            func.sum(Payment.amount)
            .filter(Payment.payment_type == PaymentType.PAYMENT)
            .label("receipts"),
            func.sum(Payment.amount)
            .filter(Payment.payment_type.in_((PaymentType.REFUND, PaymentType.REVERSAL)))
            .label("offsets"),
            func.bool_or(Payment.currency_code != bookings.c.currency_code).label("mismatch"),
        )
        .join(bookings, bookings.c.id == Payment.booking_id)
        .group_by(Payment.booking_id)
        .cte()
    )
    adjustments = (
        select(
            FinancialAdjustment.booking_id.label("id"),
            func.sum(FinancialAdjustment.amount)
            .filter(FinancialAdjustment.adjustment_type == AdjustmentType.DISCOUNT)
            .label("discounts"),
            func.sum(FinancialAdjustment.amount)
            .filter(FinancialAdjustment.adjustment_type == AdjustmentType.CHARGE_ADJUSTMENT)
            .label("changes"),
            func.bool_or(FinancialAdjustment.currency_code != bookings.c.currency_code).label(
                "mismatch"
            ),
        )
        .join(bookings, bookings.c.id == FinancialAdjustment.booking_id)
        .group_by(FinancialAdjustment.booking_id)
        .cte()
    )
    balances = (
        select(
            bookings.c.currency_code,
            (
                payable_after_adjustments(
                    bookings.c.expected_amount,
                    func.coalesce(adjustments.c.discounts, ZERO_MONEY),
                    func.coalesce(adjustments.c.changes, ZERO_MONEY),
                )
                - net_recorded_amount(
                    func.coalesce(paid.c.receipts, ZERO_MONEY),
                    func.coalesce(paid.c.offsets, ZERO_MONEY),
                )
            ).label("balance"),
            (
                func.coalesce(paid.c.mismatch, False) | func.coalesce(adjustments.c.mismatch, False)
            ).label("unknown"),
        )
        .select_from(
            bookings.outerjoin(paid, paid.c.id == bookings.c.id).outerjoin(
                adjustments,
                adjustments.c.id == bookings.c.id,
            )
        )
        .cte()
    )
    rows = db.execute(
        select(
            balances.c.currency_code,
            func.coalesce(
                func.sum(balances.c.balance).filter(
                    ~balances.c.unknown,
                    balances.c.balance > 0,
                ),
                ZERO_MONEY,
            ),
            func.coalesce(
                func.sum(-balances.c.balance).filter(
                    ~balances.c.unknown,
                    balances.c.balance < 0,
                ),
                ZERO_MONEY,
            ),
            func.count().filter(balances.c.unknown),
        ).group_by(balances.c.currency_code)
    )
    return {currency: (due, credit, unknown) for currency, due, credit, unknown in rows}
