"""Report aggregation logic using exact Decimal arithmetic and hotel timezone."""

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from stayeasy.core.config import Settings
from stayeasy.core.constants import (
    ACTIVE_ALLOCATION_STATUSES,
    BookingSource,
    BookingStatus,
    PaymentMethod,
    PaymentType,
    StayStatus,
)
from stayeasy.core.exceptions import BadRequestError
from stayeasy.core.money import ZERO_MONEY, quantize_money
from stayeasy.core.time import to_hotel_date, utc_now
from stayeasy.modules.bookings.models import Booking, RoomAllocation, Stay
from stayeasy.modules.guests.models import Guest
from stayeasy.modules.hotel.models import Hotel, Room, RoomType
from stayeasy.modules.payments.balance import (
    AdjustmentEntrySummary,
    LedgerEntrySummary,
    calculate_balance,
)
from stayeasy.modules.payments.models import FinancialAdjustment, Payment
from stayeasy.modules.reports.schemas import (
    CheckInReportItem,
    CheckInReportResponse,
    CheckOutReportItem,
    CheckOutReportResponse,
    CollectionMethodBreakdown,
    CollectionsByMethod,
    CollectionsReportResponse,
    CollectionTransactionItem,
    DailyReportResponse,
    OccupancySummaryResponse,
    OutstandingBalanceReportItem,
    OutstandingBalanceReportResponse,
    PendingBalanceItem,
    PendingBalancesReportResponse,
    ReservationSummaryReportResponse,
)

_MAX_REPORT_RANGE_DAYS = 366


def _resolve_hotel_context(db: Session, settings: Settings) -> tuple[str, str]:
    row = db.execute(select(Hotel.timezone, Hotel.currency_code).limit(1)).first()
    if row is None:
        return settings.hotel_timezone, settings.default_currency
    return str(row[0]), str(row[1])


def _validate_report_range(from_date: date, to_date: date) -> None:
    if to_date < from_date:
        raise BadRequestError(
            "to_date must be on or after from_date.",
            code="invalid_date_range",
        )
    if (to_date - from_date).days > _MAX_REPORT_RANGE_DAYS:
        raise BadRequestError(
            f"Report date range cannot exceed {_MAX_REPORT_RANGE_DAYS} days.",
            code="date_range_too_large",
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
    report_date: date | None,
    settings: Settings,
) -> DailyReportResponse:
    tz_name, currency_code = _resolve_hotel_context(db, settings)
    report_date = report_date or to_hotel_date(utc_now(), tz_name)
    start_utc, end_utc = day_bounds_utc(report_date, tz_name)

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

    payments = db.execute(
        select(Payment.method, Payment.payment_type, func.sum(Payment.amount))
        .where(
            Payment.occurred_at >= start_utc,
            Payment.occurred_at < end_utc,
            Payment.currency_code == currency_code,
        )
        .group_by(Payment.method, Payment.payment_type)
    )
    collected_by_method: dict[PaymentMethod, Decimal] = defaultdict(lambda: ZERO_MONEY)
    refunded_by_method: dict[PaymentMethod, Decimal] = defaultdict(lambda: ZERO_MONEY)
    total_collected = ZERO_MONEY
    total_refunded = ZERO_MONEY

    for method, payment_type, amount in payments:
        amt = quantize_money(amount)
        if payment_type == PaymentType.PAYMENT:
            collected_by_method[method] += amt
            total_collected += amt
        elif payment_type in (PaymentType.REFUND, PaymentType.REVERSAL):
            refunded_by_method[method] += amt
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
        currency_code=currency_code,
        report_date=report_date,
        timezone=tz_name,
        check_ins_count=check_ins,
        check_outs_count=check_outs,
        total_collected=quantize_money(total_collected),
        total_refunded=quantize_money(total_refunded),
        net_collections=quantize_money(total_collected - total_refunded),
        collections_by_method=by_method,
    )


def build_pending_balances_report(
    db: Session,
    *,
    settings: Settings,
) -> PendingBalancesReportResponse:
    _, currency_code = _resolve_hotel_context(db, settings)
    bookings = list(
        db.scalars(
            select(Booking)
            .where(
                Booking.status.not_in((BookingStatus.CANCELLED, BookingStatus.NO_SHOW)),
                Booking.currency_code == currency_code,
            )
            .order_by(Booking.check_in_date.asc())
        ).all()
    )
    if not bookings:
        return PendingBalancesReportResponse(
            currency_code=currency_code,
            total_outstanding=ZERO_MONEY,
            bookings_count=0,
            items=[],
        )

    booking_ids = [b.id for b in bookings]
    payment_rows = db.execute(
        select(Payment.booking_id, Payment.payment_type, Payment.amount).where(
            Payment.booking_id.in_(booking_ids), Payment.currency_code == currency_code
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
        ).where(
            FinancialAdjustment.booking_id.in_(booking_ids),
            FinancialAdjustment.currency_code == currency_code,
        )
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
        currency_code=currency_code,
        total_outstanding=quantize_money(total_outstanding),
        bookings_count=len(items),
        items=items,
    )


def build_occupancy_summary(
    db: Session,
    *,
    from_date: date,
    to_date: date,
    settings: Settings,
) -> OccupancySummaryResponse:
    """Count nights held by reservations plus nights used by current and completed stays."""
    if to_date <= from_date:
        raise BadRequestError("to_date must be strictly after from_date.")

    active_rooms = db.scalar(select(func.count(Room.id)).where(Room.is_active.is_(True))) or 0
    window_nights = (to_date - from_date).days
    available_room_nights = active_rooms * window_nights

    # A reservation without a stay is counted from its active allocation.
    allocations = db.execute(
        select(RoomAllocation.start_date, RoomAllocation.end_date)
        .outerjoin(Stay, Stay.booking_id == RoomAllocation.booking_id)
        .where(
            Stay.id.is_(None),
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
    # Checkout and transfers release allocations. Count each stay once from its booked
    # dates, ending at the actual checkout date when the guest left early.
    tz_name, _ = _resolve_hotel_context(db, settings)
    stays = db.execute(
        select(Booking.check_in_date, Booking.check_out_date, Stay.actual_check_out_at)
        .join(Stay, Stay.booking_id == Booking.id)
        .where(Booking.check_in_date < to_date, Booking.check_out_date > from_date)
    ).all()
    booked_nights += sum(
        compute_overlap_nights(
            alloc_start=start,
            alloc_end=end if left_at is None else min(end, to_hotel_date(left_at, tz_name)),
            window_start=from_date,
            window_end=to_date,
        )
        for start, end, left_at in stays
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


def build_check_ins_report(
    db: Session,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    settings: Settings,
    limit: int = 50,
    offset: int = 0,
) -> CheckInReportResponse:
    """Actual completed check-ins in hotel-local window (1 row per stay; no transfer inflation)."""
    tz_name, _ = _resolve_hotel_context(db, settings)
    today = to_hotel_date(utc_now(), tz_name)
    from_date = from_date or today
    to_date = to_date or from_date
    _validate_report_range(from_date, to_date)
    start_utc, _ = day_bounds_utc(from_date, tz_name)
    _, end_utc = day_bounds_utc(to_date, tz_name)

    base = select(Stay).where(
        Stay.actual_check_in_at >= start_utc,
        Stay.actual_check_in_at < end_utc,
    )
    total = (
        db.scalar(
            select(func.count(Stay.id)).where(
                Stay.actual_check_in_at >= start_utc,
                Stay.actual_check_in_at < end_utc,
            )
        )
        or 0
    )
    stays = list(
        db.scalars(
            base.options(
                selectinload(Stay.booking),
                selectinload(Stay.room_assignments),
            )
            .order_by(Stay.actual_check_in_at.desc(), Stay.id.asc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    guest_ids = {s.booking.primary_guest_id for s in stays}
    guest_map = (
        {
            r[0]: str(r[1])
            for r in db.execute(
                select(Guest.id, Guest.full_name).where(Guest.id.in_(guest_ids))
            ).all()
        }
        if guest_ids
        else {}
    )
    first_room_ids: set[uuid.UUID] = set()
    initial_room_by_stay: dict[uuid.UUID, uuid.UUID] = {}
    for s in stays:
        if s.room_assignments:
            first_assign = min(s.room_assignments, key=lambda a: a.assigned_at)
            initial_room_by_stay[s.id] = first_assign.room_id
            first_room_ids.add(first_assign.room_id)
    room_map = (
        {
            r[0]: str(r[1])
            for r in db.execute(
                select(Room.id, Room.room_number).where(Room.id.in_(first_room_ids))
            ).all()
        }
        if first_room_ids
        else {}
    )
    items = [
        CheckInReportItem(
            stay_id=s.id,
            booking_id=s.booking.id,
            booking_reference=s.booking.booking_reference,
            guest_name=guest_map.get(s.booking.primary_guest_id, "Unknown Guest"),
            room_number=(
                room_map.get(initial_room_by_stay[s.id]) if s.id in initial_room_by_stay else None
            ),
            planned_arrival_date=s.booking.check_in_date,
            actual_check_in_at=s.actual_check_in_at,
            guest_count=s.booking.guest_count,
            source=s.booking.source,
            checked_in_by_id=s.checked_in_by_id,
        )
        for s in stays
    ]
    return CheckInReportResponse(
        from_date=from_date,
        to_date=to_date,
        timezone=tz_name,
        total=int(total),
        limit=limit,
        offset=offset,
        items=items,
    )


def build_check_outs_report(
    db: Session,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    settings: Settings,
    include_financials: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> CheckOutReportResponse:
    """Actual completed check-outs with financial settlement strictly gated."""
    tz_name, _ = _resolve_hotel_context(db, settings)
    today = to_hotel_date(utc_now(), tz_name)
    from_date = from_date or today
    to_date = to_date or from_date
    _validate_report_range(from_date, to_date)
    start_utc, _ = day_bounds_utc(from_date, tz_name)
    _, end_utc = day_bounds_utc(to_date, tz_name)

    cond = (
        Stay.status == StayStatus.COMPLETED,
        Stay.actual_check_out_at.is_not(None),
        Stay.actual_check_out_at >= start_utc,
        Stay.actual_check_out_at < end_utc,
    )
    total = db.scalar(select(func.count(Stay.id)).where(*cond)) or 0
    stays = list(
        db.scalars(
            select(Stay)
            .where(*cond)
            .options(selectinload(Stay.booking), selectinload(Stay.room_assignments))
            .order_by(Stay.actual_check_out_at.desc(), Stay.id.asc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    guest_ids = {s.booking.primary_guest_id for s in stays}
    guest_map = (
        {
            r[0]: str(r[1])
            for r in db.execute(
                select(Guest.id, Guest.full_name).where(Guest.id.in_(guest_ids))
            ).all()
        }
        if guest_ids
        else {}
    )
    r_ids = {a.room_id for s in stays for a in s.room_assignments}
    r_map = (
        {
            r[0]: str(r[1])
            for r in db.execute(select(Room.id, Room.room_number).where(Room.id.in_(r_ids))).all()
        }
        if r_ids
        else {}
    )
    pay_by_booking: dict[object, list[LedgerEntrySummary]] = defaultdict(list)
    adj_by_booking: dict[object, list[AdjustmentEntrySummary]] = defaultdict(list)
    if include_financials and stays:
        b_ids = [s.booking_id for s in stays]
        for b_id, p_type, amt in db.execute(
            select(Payment.booking_id, Payment.payment_type, Payment.amount).where(
                Payment.booking_id.in_(b_ids)
            )
        ).all():
            pay_by_booking[b_id].append(LedgerEntrySummary(payment_type=p_type, amount=amt))
        for b_id, a_type, amt in db.execute(
            select(
                FinancialAdjustment.booking_id,
                FinancialAdjustment.adjustment_type,
                FinancialAdjustment.amount,
            ).where(FinancialAdjustment.booking_id.in_(b_ids))
        ).all():
            adj_by_booking[b_id].append(AdjustmentEntrySummary(adjustment_type=a_type, amount=amt))

    items: list[CheckOutReportItem] = []
    for s in stays:
        if s.actual_check_out_at is None:
            continue
        out_bal: Decimal | None = None
        pay_stat = None
        if include_financials:
            bal = calculate_balance(
                s.booking.expected_amount,
                pay_by_booking[s.booking_id],
                adj_by_booking[s.booking_id],
            )
            out_bal = bal.outstanding_balance
            pay_stat = bal.payment_status
        seen_rooms = list(
            dict.fromkeys(r_map[a.room_id] for a in s.room_assignments if a.room_id in r_map)
        )
        items.append(
            CheckOutReportItem(
                stay_id=s.id,
                booking_id=s.booking.id,
                booking_reference=s.booking.booking_reference,
                guest_name=guest_map.get(s.booking.primary_guest_id, "Unknown Guest"),
                room_numbers=seen_rooms,
                planned_departure_date=s.booking.check_out_date,
                actual_check_out_at=s.actual_check_out_at,
                checked_out_by_id=s.checked_out_by_id,
                outstanding_balance=out_bal,
                payment_status=pay_stat,
            )
        )
    return CheckOutReportResponse(
        from_date=from_date,
        to_date=to_date,
        timezone=tz_name,
        financial_fields_included=include_financials,
        balance_basis="current_live_balance" if include_financials else None,
        total=int(total),
        limit=limit,
        offset=offset,
        items=items,
    )


def build_collections_report(
    db: Session,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    settings: Settings,
    payment_method: PaymentMethod | None = None,
    recorded_by_id: object | None = None,
    limit: int = 50,
    offset: int = 0,
) -> CollectionsReportResponse:
    """Authoritative collections report separating receipts, refunds, and reversals."""
    now = utc_now()
    tz_name, currency_code = _resolve_hotel_context(db, settings)
    today = to_hotel_date(now, tz_name)
    from_date = from_date or today
    to_date = to_date or from_date
    _validate_report_range(from_date, to_date)
    start_utc, _ = day_bounds_utc(from_date, tz_name)
    _, end_utc = day_bounds_utc(to_date, tz_name)

    preds = [
        Payment.occurred_at >= start_utc,
        Payment.occurred_at < end_utc,
        Payment.currency_code == currency_code,
    ]
    if payment_method is not None:
        preds.append(Payment.method == payment_method)
    if recorded_by_id is not None:
        preds.append(Payment.recorded_by_id == recorded_by_id)

    agg_rows = db.execute(
        select(
            Payment.method,
            Payment.payment_type,
            func.coalesce(func.sum(Payment.amount), 0),
            func.count(Payment.id),
        )
        .where(*preds)
        .group_by(Payment.method, Payment.payment_type)
    ).all()

    rec_by_m: dict[PaymentMethod, Decimal] = defaultdict(lambda: ZERO_MONEY)
    ref_by_m: dict[PaymentMethod, Decimal] = defaultdict(lambda: ZERO_MONEY)
    rev_by_m: dict[PaymentMethod, Decimal] = defaultdict(lambda: ZERO_MONEY)
    cnt_by_m: dict[PaymentMethod, int] = defaultdict(int)
    total_cnt = 0

    for method, p_type, sum_amt, cnt in agg_rows:
        amt = quantize_money(Decimal(str(sum_amt)))
        c = int(cnt)
        total_cnt += c
        cnt_by_m[method] += c
        if p_type == PaymentType.PAYMENT:
            rec_by_m[method] += amt
        elif p_type == PaymentType.REFUND:
            ref_by_m[method] += amt
        elif p_type == PaymentType.REVERSAL:
            rev_by_m[method] += amt

    methods_to_emit = [payment_method] if payment_method is not None else list(PaymentMethod)
    breakdown = [
        CollectionMethodBreakdown(
            method=m,
            gross_receipts=quantize_money(rec_by_m[m]),
            completed_refunds=quantize_money(ref_by_m[m]),
            payment_reversals=quantize_money(rev_by_m[m]),
            net_collections=quantize_money(rec_by_m[m] - ref_by_m[m] - rev_by_m[m]),
            transaction_count=cnt_by_m[m],
        )
        for m in methods_to_emit
    ]
    gross_receipts = quantize_money(sum(rec_by_m.values(), start=ZERO_MONEY))
    total_refunds = quantize_money(sum(ref_by_m.values(), start=ZERO_MONEY))
    total_reversals = quantize_money(sum(rev_by_m.values(), start=ZERO_MONEY))

    tx_rows = db.execute(
        select(Payment, Booking.booking_reference)
        .join(Booking, Payment.booking_id == Booking.id)
        .where(*preds)
        .order_by(Payment.occurred_at.desc(), Payment.id.asc())
        .offset(offset)
        .limit(limit)
    ).all()
    tx_items = [
        CollectionTransactionItem(
            id=pay.id,
            receipt_reference=pay.receipt_reference,
            booking_id=pay.booking_id,
            booking_reference=str(b_ref),
            payment_type=pay.payment_type,
            method=pay.method,
            amount=pay.amount,
            currency_code=pay.currency_code,
            recorded_by_id=pay.recorded_by_id,
            occurred_at=pay.occurred_at,
        )
        for pay, b_ref in tx_rows
    ]
    return CollectionsReportResponse(
        as_of=now,
        from_date=from_date,
        to_date=to_date,
        timezone=tz_name,
        currency_code=currency_code,
        gross_receipts=gross_receipts,
        cash_receipts=quantize_money(rec_by_m[PaymentMethod.CASH]),
        upi_receipts=quantize_money(rec_by_m[PaymentMethod.UPI]),
        card_receipts=quantize_money(rec_by_m[PaymentMethod.CARD]),
        completed_refunds=total_refunds,
        payment_reversals=total_reversals,
        net_recorded_collections=quantize_money(gross_receipts - total_refunds - total_reversals),
        transaction_count=total_cnt,
        by_method=breakdown,
        total_transactions=total_cnt,
        limit=limit,
        offset=offset,
        transactions=tx_items,
    )


def build_outstanding_balances_report(
    db: Session,
    *,
    settings: Settings,
    scope: Literal["all", "active_stays", "future_reservations", "completed_stays"] = "all",
    limit: int = 50,
    offset: int = 0,
) -> OutstandingBalanceReportResponse:
    """Authoritative current live outstanding/credit balances (reusing calculate_balance)."""
    now = utc_now()
    tz_name, currency_code = _resolve_hotel_context(db, settings)
    today = to_hotel_date(now, tz_name)

    stmt = (
        select(Booking, Stay.id, Stay.status, Guest.full_name)
        .join(Guest, Booking.primary_guest_id == Guest.id)
        .outerjoin(Stay, Stay.booking_id == Booking.id)
        .where(
            Booking.status.not_in((BookingStatus.CANCELLED, BookingStatus.NO_SHOW)),
            Booking.currency_code == currency_code,
        )
    )
    if scope == "active_stays":
        stmt = stmt.where(Stay.status == StayStatus.ACTIVE)
    elif scope == "future_reservations":
        stmt = stmt.where(
            Booking.status.in_((BookingStatus.PENDING, BookingStatus.CONFIRMED)),
            Booking.check_in_date >= today,
        )
    elif scope == "completed_stays":
        stmt = stmt.where(Stay.status == StayStatus.COMPLETED)

    rows = db.execute(stmt.order_by(Booking.check_in_date.asc(), Booking.id.asc())).all()
    if not rows:
        return OutstandingBalanceReportResponse(
            as_of=now,
            scope=scope,
            currency_code=currency_code,
            total_outstanding=ZERO_MONEY,
            total_overpaid_credit=ZERO_MONEY,
            total=0,
            limit=limit,
            offset=offset,
            items=[],
        )

    booking_ids = [r[0].id for r in rows]
    pay_by_b: dict[object, list[LedgerEntrySummary]] = defaultdict(list)
    for b_id, p_type, amt in db.execute(
        select(Payment.booking_id, Payment.payment_type, Payment.amount).where(
            Payment.booking_id.in_(booking_ids), Payment.currency_code == currency_code
        )
    ).all():
        pay_by_b[b_id].append(LedgerEntrySummary(payment_type=p_type, amount=amt))

    adj_by_b: dict[object, list[AdjustmentEntrySummary]] = defaultdict(list)
    for b_id, a_type, amt in db.execute(
        select(
            FinancialAdjustment.booking_id,
            FinancialAdjustment.adjustment_type,
            FinancialAdjustment.amount,
        ).where(
            FinancialAdjustment.booking_id.in_(booking_ids),
            FinancialAdjustment.currency_code == currency_code,
        )
    ).all():
        adj_by_b[b_id].append(AdjustmentEntrySummary(adjustment_type=a_type, amount=amt))

    all_items: list[OutstandingBalanceReportItem] = []
    total_out = ZERO_MONEY
    total_credit = ZERO_MONEY
    for booking, stay_id, stay_status, g_name in rows:
        bal = calculate_balance(booking.expected_amount, pay_by_b[booking.id], adj_by_b[booking.id])
        if bal.outstanding_balance == ZERO_MONEY:
            continue
        if bal.outstanding_balance > ZERO_MONEY:
            total_out += bal.outstanding_balance
        else:
            total_credit += abs(bal.outstanding_balance)
        all_items.append(
            OutstandingBalanceReportItem(
                booking_id=booking.id,
                booking_reference=booking.booking_reference,
                stay_id=stay_id,
                guest_name=str(g_name),
                booking_status=booking.status,
                stay_status=stay_status,
                check_in_date=booking.check_in_date,
                check_out_date=booking.check_out_date,
                currency_code=booking.currency_code,
                gross_amount=bal.gross_amount,
                total_discounts=bal.total_discounts,
                total_charge_adjustments=bal.total_charge_adjustments,
                net_payable=bal.net_payable,
                net_received=bal.net_received,
                outstanding_balance=bal.outstanding_balance,
                payment_status=bal.payment_status,
            )
        )

    paged = all_items[offset : offset + limit]
    return OutstandingBalanceReportResponse(
        as_of=now,
        scope=scope,
        currency_code=currency_code,
        total_outstanding=quantize_money(total_out),
        total_overpaid_credit=quantize_money(total_credit),
        total=len(all_items),
        limit=limit,
        offset=offset,
        items=paged,
    )


def build_reservations_summary_report(
    db: Session,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    settings: Settings,
) -> ReservationSummaryReportResponse:
    """Separates reservations created in period from scheduled arrivals in period."""
    now = utc_now()
    tz_name, _ = _resolve_hotel_context(db, settings)
    today = to_hotel_date(now, tz_name)
    from_date = from_date or today
    to_date = to_date or from_date
    _validate_report_range(from_date, to_date)
    start_utc, _ = day_bounds_utc(from_date, tz_name)
    _, end_utc = day_bounds_utc(to_date, tz_name)

    created_count = (
        db.scalar(
            select(func.count(Booking.id)).where(
                Booking.created_at >= start_utc,
                Booking.created_at < end_utc,
            )
        )
        or 0
    )
    arr_rows = db.execute(
        select(Booking.source, func.count(Booking.id))
        .where(Booking.check_in_date >= from_date, Booking.check_in_date <= to_date)
        .group_by(Booking.source)
    ).all()
    by_source = {r[0].value: int(r[1]) for r in arr_rows}
    status_rows = db.execute(
        select(Booking.status, func.count(Booking.id))
        .where(Booking.check_in_date >= from_date, Booking.check_in_date <= to_date)
        .group_by(Booking.status)
    ).all()
    by_status = {r[0].value: int(r[1]) for r in status_rows}
    rt_rows = db.execute(
        select(RoomType.code, func.count(func.distinct(Booking.id)))
        .join(RoomAllocation, RoomAllocation.booking_id == Booking.id)
        .join(Room, RoomAllocation.room_id == Room.id)
        .join(RoomType, Room.room_type_id == RoomType.id)
        .where(Booking.check_in_date >= from_date, Booking.check_in_date <= to_date)
        .group_by(RoomType.code)
    ).all()
    by_rt = {str(r[0]): int(r[1]) for r in rt_rows}

    return ReservationSummaryReportResponse(
        as_of=now,
        from_date=from_date,
        to_date=to_date,
        timezone=tz_name,
        created_in_period_count=int(created_count),
        scheduled_arrivals_in_period_count=sum(by_status.values()),
        confirmed_count=by_status.get(BookingStatus.CONFIRMED.value, 0),
        cancelled_count=by_status.get(BookingStatus.CANCELLED.value, 0),
        walk_in_count=by_source.get(BookingSource.WALK_IN.value, 0),
        advance_count=by_source.get(BookingSource.ADVANCE.value, 0),
        no_show_count=by_status.get(BookingStatus.NO_SHOW.value, 0),
        by_source=by_source,
        by_status=by_status,
        by_room_type=by_rt,
    )
