"""Report aggregation logic using exact Decimal arithmetic and hotel timezone."""

from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from stayeasy.core.config import Settings
from stayeasy.core.constants import (
    ACTIVE_ALLOCATION_STATUSES,
    BookingStatus,
    PaymentMethod,
    PaymentType,
)
from stayeasy.core.exceptions import BadRequestError
from stayeasy.core.money import ZERO_MONEY, quantize_money
from stayeasy.modules.bookings.models import Booking, RoomAllocation, Stay
from stayeasy.modules.hotel.models import Room
from stayeasy.modules.payments.balance import (
    AdjustmentEntrySummary,
    LedgerEntrySummary,
    calculate_balance,
)
from stayeasy.modules.payments.models import FinancialAdjustment, Payment
from stayeasy.modules.reports.schemas import (
    CollectionsByMethod,
    DailyReportResponse,
    OccupancySummaryResponse,
    PendingBalanceItem,
    PendingBalancesReportResponse,
)


def day_bounds_utc(report_date: date, tz_name: str) -> tuple[datetime, datetime]:
    """Return half-open UTC datetime bounds ``[start, end)`` for a local calendar day."""
    tz = ZoneInfo(tz_name)
    start_local = datetime.combine(report_date, time.min, tzinfo=tz)
    end_local = datetime.combine(report_date + timedelta(days=1), time.min, tzinfo=tz)
    return start_local.astimezone(UTC), end_local.astimezone(UTC)


def compute_overlap_nights(
    *,
    alloc_start: date,
    alloc_end: date,
    window_start: date,
    window_end: date,
) -> int:
    """Count overlapping nights between two half-open intervals."""
    overlap_start = max(alloc_start, window_start)
    overlap_end = min(alloc_end, window_end)
    if overlap_end <= overlap_start:
        return 0
    return (overlap_end - overlap_start).days


def build_daily_report(
    db: Session,
    *,
    report_date: date,
    settings: Settings,
) -> DailyReportResponse:
    start_utc, end_utc = day_bounds_utc(report_date, settings.hotel_timezone)

    check_ins = (
        db.scalar(
            select(func.count(Stay.id)).where(
                Stay.actual_check_in_at >= start_utc,
                Stay.actual_check_in_at < end_utc,
            )
        )
        or 0
    )
    check_outs = (
        db.scalar(
            select(func.count(Stay.id)).where(
                Stay.actual_check_out_at.is_not(None),
                Stay.actual_check_out_at >= start_utc,
                Stay.actual_check_out_at < end_utc,
            )
        )
        or 0
    )

    payments = list(
        db.scalars(
            select(Payment).where(
                Payment.occurred_at >= start_utc,
                Payment.occurred_at < end_utc,
            )
        ).all()
    )
    collected_by_method: dict[PaymentMethod, Decimal] = defaultdict(lambda: ZERO_MONEY)
    refunded_by_method: dict[PaymentMethod, Decimal] = defaultdict(lambda: ZERO_MONEY)
    total_collected = ZERO_MONEY
    total_refunded = ZERO_MONEY

    for pay in payments:
        amt = quantize_money(pay.amount)
        if pay.payment_type == PaymentType.PAYMENT:
            collected_by_method[pay.method] += amt
            total_collected += amt
        elif pay.payment_type in (PaymentType.REFUND, PaymentType.REVERSAL):
            refunded_by_method[pay.method] += amt
            total_refunded += amt

    by_method = [
        CollectionsByMethod(
            method=method,
            collected=quantize_money(collected_by_method[method]),
            refunded=quantize_money(refunded_by_method[method]),
            net=quantize_money(collected_by_method[method] - refunded_by_method[method]),
        )
        for method in PaymentMethod
    ]

    return DailyReportResponse(
        report_date=report_date,
        timezone=settings.hotel_timezone,
        check_ins_count=check_ins,
        check_outs_count=check_outs,
        total_collected=quantize_money(total_collected),
        total_refunded=quantize_money(total_refunded),
        net_collections=quantize_money(total_collected - total_refunded),
        collections_by_method=by_method,
    )


def build_pending_balances_report(db: Session) -> PendingBalancesReportResponse:
    bookings = list(
        db.scalars(
            select(Booking)
            .where(Booking.status.not_in((BookingStatus.CANCELLED, BookingStatus.NO_SHOW)))
            .order_by(Booking.check_in_date.asc())
        ).all()
    )
    if not bookings:
        return PendingBalancesReportResponse(
            total_outstanding=ZERO_MONEY,
            bookings_count=0,
            items=[],
        )

    booking_ids = [b.id for b in bookings]
    payment_rows = db.execute(
        select(Payment.booking_id, Payment.payment_type, Payment.amount).where(
            Payment.booking_id.in_(booking_ids)
        )
    ).all()
    ledger_by_booking: dict[object, list[LedgerEntrySummary]] = defaultdict(list)
    for b_id, p_type, amt in payment_rows:
        ledger_by_booking[b_id].append(LedgerEntrySummary(payment_type=p_type, amount=amt))

    adj_rows = db.execute(
        select(
            FinancialAdjustment.booking_id,
            FinancialAdjustment.adjustment_type,
            FinancialAdjustment.amount,
        ).where(FinancialAdjustment.booking_id.in_(booking_ids))
    ).all()
    adj_by_booking: dict[object, list[AdjustmentEntrySummary]] = defaultdict(list)
    for b_id, a_type, amt in adj_rows:
        adj_by_booking[b_id].append(AdjustmentEntrySummary(adjustment_type=a_type, amount=amt))

    items: list[PendingBalanceItem] = []
    total_outstanding = ZERO_MONEY
    for booking in bookings:
        bal = calculate_balance(
            booking.expected_amount,
            ledger_by_booking[booking.id],
            adj_by_booking[booking.id],
        )
        if bal.outstanding_balance > ZERO_MONEY:
            total_outstanding += bal.outstanding_balance
            items.append(
                PendingBalanceItem(
                    booking_id=booking.id,
                    booking_reference=booking.booking_reference,
                    status=booking.status,
                    check_in_date=booking.check_in_date,
                    check_out_date=booking.check_out_date,
                    expected_amount=bal.expected_amount,
                    net_paid=bal.net_paid,
                    outstanding_balance=bal.outstanding_balance,
                )
            )
    return PendingBalancesReportResponse(
        total_outstanding=quantize_money(total_outstanding),
        bookings_count=len(items),
        items=items,
    )


def build_occupancy_summary(
    db: Session,
    *,
    from_date: date,
    to_date: date,
) -> OccupancySummaryResponse:
    if to_date <= from_date:
        raise BadRequestError("to_date must be strictly after from_date.")

    active_rooms = db.scalar(select(func.count(Room.id)).where(Room.is_active.is_(True))) or 0
    window_nights = (to_date - from_date).days
    available_room_nights = active_rooms * window_nights

    allocations = db.execute(
        select(RoomAllocation.start_date, RoomAllocation.end_date).where(
            RoomAllocation.status.in_(ACTIVE_ALLOCATION_STATUSES),
            RoomAllocation.start_date < to_date,
            RoomAllocation.end_date > from_date,
        )
    ).all()
    booked_nights = sum(
        compute_overlap_nights(
            alloc_start=start,
            alloc_end=end,
            window_start=from_date,
            window_end=to_date,
        )
        for start, end in allocations
    )

    occupancy_pct = (
        quantize_money((Decimal(booked_nights) / Decimal(available_room_nights)) * Decimal("100"))
        if available_room_nights > 0
        else ZERO_MONEY
    )

    status_rows = db.execute(
        select(Booking.status, func.count(Booking.id))
        .where(Booking.check_in_date < to_date, Booking.check_out_date > from_date)
        .group_by(Booking.status)
    ).all()
    by_status = {row[0].value: row[1] for row in status_rows}

    return OccupancySummaryResponse(
        from_date=from_date,
        to_date=to_date,
        active_rooms=active_rooms,
        total_room_nights_available=available_room_nights,
        total_room_nights_booked=booked_nights,
        occupancy_rate_percent=occupancy_pct,
        bookings_by_status=by_status,
    )
