"""Currency-aware, bounded reporting directly from the B05 financial ledger."""

import uuid
from datetime import date
from typing import Any

from sqlalchemy import String, case, cast, func, literal, or_, select
from sqlalchemy.orm import Session, aliased
from sqlalchemy.sql.selectable import CTE

from stayeasy.core.constants import DerivedPaymentStatus
from stayeasy.core.money import ZERO_MONEY
from stayeasy.core.time import to_hotel_date
from stayeasy.modules.banquet.booking_models import BanquetBooking, BookingState
from stayeasy.modules.banquet.financial_models import (
    BanquetFinancialAccount as Account,
)
from stayeasy.modules.banquet.financial_models import (
    BanquetFinancialEntry as Entry,
)
from stayeasy.modules.banquet.financial_models import EntryKind
from stayeasy.modules.banquet.financials import PAYMENT_KINDS
from stayeasy.modules.banquet.models import BanquetHall
from stayeasy.modules.banquet.reporting.periods import page_snapshot
from stayeasy.modules.banquet.reporting.schemas import (
    BalanceSummary,
    BalanceTotals,
    CashTotals,
    CollectionItem,
    CollectionsQuery,
    CollectionsReport,
    CustomerDisplay,
    FinancialOverview,
    MethodTotals,
    OutstandingItem,
    OutstandingQuery,
    OutstandingReport,
    PayableTotals,
    ReportingPeriod,
)
from stayeasy.modules.hotel.models import Hotel
from stayeasy.modules.payments.balance import net_recorded_amount, payable_after_adjustments


def current_balances(bookings: CTE, property_currency: str) -> CTE:
    """One ledger group per eligible booking, then shared exact payable/receipt arithmetic."""
    cols = {
        "hall_charges": EntryKind.HALL_CHARGE,
        "additional_charges": EntryKind.ADDITIONAL_CHARGE,
        "discounts": EntryKind.DISCOUNT,
        "charge_adjustments": EntryKind.CHARGE_ADJUSTMENT,
        "gross_receipts": EntryKind.PAYMENT,
        "completed_refunds": EntryKind.REFUND,
        "payment_reversals": EntryKind.REVERSAL,
    }
    accounts = (
        select(Account.id, Account.booking_id, Account.currency_code)
        .join(
            bookings,
            bookings.c.id == Account.booking_id,
        )
        .cte()
    )
    sums = (
        select(
            Entry.account_id,
            *(
                func.sum(Entry.amount).filter(Entry.kind == kind).label(name)
                for name, kind in cols.items()
            ),
            func.max(Entry.sequence_no)
            .filter(Entry.kind == EntryKind.DUE_DATE)
            .label("due_sequence"),
        )
        .join(accounts, accounts.c.id == Entry.account_id)
        .group_by(Entry.account_id)
        .cte()
    )
    latest = aliased(Entry)
    components = {
        key: func.coalesce(sums.c[key], ZERO_MONEY).label(key)
        for key in cols
        if key != "hall_charges"
    }
    payable = payable_after_adjustments(
        sums.c.hall_charges + components["additional_charges"],
        components["discounts"],
        components["charge_adjustments"],
    )
    received = net_recorded_amount(
        components["gross_receipts"],
        components["completed_refunds"] + components["payment_reversals"],
    )
    balance = payable - received
    return (
        select(
            *bookings.c,
            func.coalesce(accounts.c.currency_code, property_currency).label("currency_code"),
            sums.c.hall_charges,
            *components.values(),
            latest.due_date,
            payable.label("net_payable"),
            received.label("net_received"),
            balance.label("outstanding_balance"),
            case(
                (balance.is_(None), None),
                (balance < ZERO_MONEY, -balance),
                else_=ZERO_MONEY,
            ).label("customer_credit"),
            case(
                (balance.is_(None), "unknown"),
                (balance < ZERO_MONEY, DerivedPaymentStatus.OVERPAID.value),
                (balance == ZERO_MONEY, DerivedPaymentStatus.PAID.value),
                (received > ZERO_MONEY, DerivedPaymentStatus.PARTIALLY_PAID.value),
                else_=DerivedPaymentStatus.UNPAID.value,
            ).label("settlement"),
        )
        .select_from(
            bookings.outerjoin(accounts, accounts.c.booking_id == bookings.c.id)
            .outerjoin(sums, sums.c.account_id == accounts.c.id)
            .outerjoin(latest, latest.sequence_no == sums.c.due_sequence),
        )
        .cte()
    )


def page_balances(
    db: Session,
    hotel: Hotel,
    booking_ids: list[uuid.UUID],
) -> dict[uuid.UUID, BalanceSummary]:
    if not booking_ids:
        return {}
    bookings = (
        select(BanquetBooking.id)
        .where(
            BanquetBooking.hotel_id == hotel.id,
            BanquetBooking.id.in_(booking_ids),
        )
        .cte()
    )
    balances = current_balances(bookings, hotel.currency_code)
    return {
        row["id"]: BalanceSummary.model_validate(row)
        for row in db.execute(select(balances)).mappings()
    }


def customer_display_name() -> Any:
    return func.coalesce(
        BanquetBooking.contact_snapshot["organization_name"].as_string(),
        BanquetBooking.contact_snapshot["primary"]["name"].as_string(),
    )


def _totals_columns(balances: CTE) -> tuple[Any, ...]:
    return (
        balances.c.currency_code,
        func.coalesce(
            func.sum(balances.c.outstanding_balance).filter(
                balances.c.outstanding_balance > ZERO_MONEY,
            ),
            ZERO_MONEY,
        ).label("known_outstanding"),
        func.coalesce(func.sum(balances.c.customer_credit), ZERO_MONEY).label("customer_credits"),
        func.count().filter(balances.c.settlement == "unknown").label("unknown_bookings"),
    )


def property_balance_totals(
    db: Session,
    balances: CTE,
) -> list[BalanceTotals]:
    return [
        BalanceTotals.model_validate(row)
        for row in db.execute(
            select(*_totals_columns(balances))
            .group_by(balances.c.currency_code)
            .order_by(balances.c.currency_code)
        ).mappings()
    ]


def property_bookings(hotel_id: uuid.UUID) -> CTE:
    return select(BanquetBooking.id).where(BanquetBooking.hotel_id == hotel_id).cte()


def outstanding_report(
    db: Session,
    hotel: Hotel,
    now: Any,
    query: OutstandingQuery,
    *,
    include_customer: bool,
) -> OutstandingReport:
    local_today = to_hotel_date(now, hotel.timezone)
    booked = (
        select(
            BanquetBooking.id,
            BanquetBooking.reference,
            BanquetBooking.event_name,
            BanquetBooking.hall_id,
            BanquetHall.name.label("hall_name"),
            BanquetBooking.start_at,
            BanquetBooking.status,
            BanquetBooking.customer_id,
            (customer_display_name() if include_customer else literal(None)).label("display_name"),
        )
        .join(BanquetHall, BanquetHall.id == BanquetBooking.hall_id)
        .where(
            BanquetBooking.hotel_id == hotel.id,
        )
    )
    if query.hall_id is not None:
        booked = booked.where(BanquetBooking.hall_id == query.hall_id)
    if query.customer_id is not None:
        booked = booked.where(BanquetBooking.customer_id == query.customer_id)
    if query.scope == "upcoming":
        booked = booked.where(
            BanquetBooking.status.in_((BookingState.PROVISIONAL, BookingState.CONFIRMED)),
            BanquetBooking.start_at >= now,
        )
    elif query.scope != "all":
        booked = booked.where(
            BanquetBooking.status
            == (BookingState.IN_PROGRESS if query.scope == "active" else query.scope)
        )
    balances = current_balances(booked.cte(), hotel.currency_code)
    elig = [balances.c.outstanding_balance > ZERO_MONEY]
    if query.include_credits:
        elig.append(balances.c.outstanding_balance < ZERO_MONEY)
    if query.include_unknown:
        elig.append(balances.c.outstanding_balance.is_(None))
    filtered = select(balances)
    if query.settlement is not None:
        filtered = filtered.where(balances.c.settlement == query.settlement)
    else:
        filtered = filtered.where(or_(*elig))
    if query.due_from is not None:
        filtered = filtered.where(balances.c.due_date >= query.due_from)
    if query.due_to is not None:
        filtered = filtered.where(balances.c.due_date <= query.due_to)
    if query.overdue_only:
        filtered = filtered.where(
            balances.c.due_date < local_today,
            balances.c.outstanding_balance > ZERO_MONEY,
        )
    candidates = filtered.cte()
    amounts = _totals_columns(candidates)
    grouped = (
        select(*amounts)
        .group_by(candidates.c.currency_code)
        .order_by(
            candidates.c.currency_code,
        )
        .subquery()
    )
    rows, metadata = page_snapshot(
        db,
        candidates,
        ("start_at", "id"),
        limit=query.limit,
        offset=query.offset,
        metadata=(_exact_json_totals(grouped).label("balance_totals"),),
    )
    return OutstandingReport(
        as_of=now,
        timezone=hotel.timezone,
        totals=[BalanceTotals.model_validate(row) for row in metadata["balance_totals"] or []],
        items=[_outstanding_item(row, local_today, include_customer) for row in rows],
        total=metadata["page_total"],
        limit=query.limit,
        offset=query.offset,
    )


def _outstanding_item(row: Any, local_today: date, include_customer: bool) -> OutstandingItem:
    due_date, balance = row["due_date"], row["outstanding_balance"]
    return OutstandingItem.model_validate(
        dict(row)
        | {
            "booking_id": row["id"],
            "customer": (
                CustomerDisplay(id=row["customer_id"], display_name=row["display_name"])
                if include_customer
                else None
            ),
            "overdue": due_date < local_today and balance > ZERO_MONEY
            if due_date is not None and balance is not None
            else None,
        }
    )


def _transactions(hotel: Hotel, period: ReportingPeriod, query: CollectionsQuery) -> CTE:
    original = aliased(Entry)
    effective_method = func.coalesce(Entry.method, original.method)
    stmt = (
        select(
            Entry.id,
            BanquetBooking.id.label("booking_id"),
            BanquetBooking.reference.label("booking_reference"),
            BanquetBooking.hall_id,
            Entry.kind,
            Entry.amount,
            Entry.currency_code,
            effective_method.label("method"),
            Entry.receipt_reference,
            original.receipt_reference.label("original_receipt_reference"),
            Entry.recorded_by_id,
            Entry.occurred_at,
        )
        .join(Account, Account.id == Entry.account_id)
        .join(BanquetBooking, BanquetBooking.id == Account.booking_id)
        .outerjoin(original, original.id == Entry.related_id)
        .where(
            Account.hotel_id == hotel.id,
            Entry.kind.in_(PAYMENT_KINDS),
            Entry.occurred_at >= period.start_at,
            Entry.occurred_at < period.end_at,
        )
    )
    for column, value in (
        (BanquetBooking.hall_id, query.hall_id),
        (BanquetBooking.id, query.booking_id),
        (effective_method, query.payment_method),
        (Entry.recorded_by_id, query.staff_id),
    ):
        if value is not None:
            stmt = stmt.where(column == value)
    return stmt.cte()


def _cash_columns(tx: CTE) -> tuple[Any, ...]:
    receipts, refunds, reversals = (
        func.coalesce(func.sum(tx.c.amount).filter(tx.c.kind == kind), ZERO_MONEY)
        for kind in PAYMENT_KINDS
    )
    return (
        tx.c.currency_code,
        receipts.label("gross_receipts"),
        refunds.label("completed_refunds"),
        reversals.label("payment_reversals"),
        net_recorded_amount(receipts, refunds + reversals).label("net_recorded_collections"),
        func.count().label("transaction_count"),
    )


def collection_totals(db: Session, hotel: Hotel, period: ReportingPeriod) -> list[CashTotals]:
    tx = _transactions(hotel, period, CollectionsQuery())
    return _cash_totals(db, tx)


def _cash_totals(db: Session, tx: CTE) -> list[CashTotals]:
    return [
        CashTotals.model_validate(row)
        for row in db.execute(
            select(*_cash_columns(tx)).group_by(tx.c.currency_code).order_by(tx.c.currency_code)
        ).mappings()
    ]


def _exact_json_totals(grouped: Any) -> Any:
    # JSON numeric deserialization can use binary floating point. Serialize amounts as text.
    fields: list[Any] = []
    for name, column in grouped.c.items():
        fields.extend((name, cast(column, String)))
    return (
        select(func.json_agg(func.json_build_object(*fields)))
        .select_from(grouped)
        .scalar_subquery()
    )


def collections_report(
    db: Session,
    hotel: Hotel,
    period: ReportingPeriod,
    query: CollectionsQuery,
) -> CollectionsReport:
    tx = _transactions(hotel, period, query)
    totals = (
        select(*_cash_columns(tx))
        .group_by(tx.c.currency_code)
        .order_by(tx.c.currency_code)
        .subquery()
    )
    methods = (
        select(*_cash_columns(tx), tx.c.method)
        .group_by(tx.c.currency_code, tx.c.method)
        .order_by(
            tx.c.currency_code,
            tx.c.method,
        )
        .subquery()
    )
    rows, metadata = page_snapshot(
        db,
        tx,
        ("occurred_at", "id"),
        limit=query.limit,
        offset=query.offset,
        descending=True,
        metadata=(
            _exact_json_totals(totals).label("cash_totals"),
            _exact_json_totals(methods).label("methods"),
        ),
    )
    return CollectionsReport(
        period=period,
        total=metadata["page_total"],
        limit=query.limit,
        offset=query.offset,
        items=[CollectionItem.model_validate(row) for row in rows],
        totals=[CashTotals.model_validate(row) for row in metadata["cash_totals"] or []],
        by_method=[MethodTotals.model_validate(row) for row in metadata["methods"] or []],
    )


def financial_overview(
    db: Session,
    hotel: Hotel,
    period: ReportingPeriod,
    hall_id: uuid.UUID | None,
) -> FinancialOverview:
    cohort = select(BanquetBooking.id).where(
        BanquetBooking.hotel_id == hotel.id,
        BanquetBooking.start_at >= period.start_at,
        BanquetBooking.start_at < period.end_at,
    )
    if hall_id is not None:
        cohort = cohort.where(BanquetBooking.hall_id == hall_id)
    balances = current_balances(cohort.cte(), hotel.currency_code)
    cols = (
        ("hall_charges", "hall_charges"),
        ("additional_charges", "additional_charges"),
        ("discounts", "discounts"),
        ("charge_adjustments", "charge_adjustments"),
        ("net_payable", "known_net_payable"),
    )
    rows = db.execute(
        select(
            *_totals_columns(balances),
            *(
                func.coalesce(func.sum(balances.c[key]), ZERO_MONEY).label(name)
                for key, name in cols
            ),
            *(
                func.count()
                .filter(balances.c.settlement == status.value)
                .label(f"{status.value}_bookings")
                for status in DerivedPaymentStatus
            ),
        )
        .group_by(balances.c.currency_code)
        .order_by(balances.c.currency_code)
    ).mappings()
    return FinancialOverview(
        period=period,
        current_balances_for_planned_starts=[PayableTotals.model_validate(row) for row in rows],
        collections_by_transaction_time=_cash_totals(
            db,
            _transactions(
                hotel,
                period,
                CollectionsQuery(hall_id=hall_id),
            ),
        ),
    )
