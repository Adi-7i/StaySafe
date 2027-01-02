"""Banquet financial mutations coordinated by the existing booking row lock."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from stayeasy.core.constants import AdjustmentType, PaymentType
from stayeasy.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from stayeasy.core.money import ZERO_MONEY, stored_money
from stayeasy.core.pagination import PageParams, PageResponse
from stayeasy.core.time import to_hotel_date, utc_now
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.audit.service import record_audit
from stayeasy.modules.banquet import bookings
from stayeasy.modules.banquet.booking_models import BanquetBooking, BookingState
from stayeasy.modules.banquet.financial_models import (
    FINANCIAL_AUDIT_TARGET,
    BanquetFinancialAccount,
    BanquetFinancialEntry,
    EntryKind,
)
from stayeasy.modules.banquet.financial_schemas import (
    AdditionalChargeRequest,
    ChargeAdjustmentRequest,
    DiscountRequest,
    DueDateRequest,
    FinancialBalance,
    FinancialEntry,
    FinancialMutation,
    HallChargeRequest,
    PaymentRequest,
    RefundRequest,
    Settlement,
)
from stayeasy.modules.hotel.models import Hotel
from stayeasy.modules.hotel.service import get_hotel
from stayeasy.modules.payments.balance import (
    AdjustmentEntrySummary,
    LedgerEntrySummary,
    calculate_balance,
)

FinanceChange = AdditionalChargeRequest | ChargeAdjustmentRequest

CHARGE_KINDS = (EntryKind.HALL_CHARGE, EntryKind.ADDITIONAL_CHARGE)
PAYMENT_KINDS = (EntryKind.PAYMENT, EntryKind.REFUND, EntryKind.REVERSAL)
_PAYMENT_TYPES = {
    EntryKind.PAYMENT: PaymentType.PAYMENT,
    EntryKind.REFUND: PaymentType.REFUND,
    EntryKind.REVERSAL: PaymentType.REVERSAL,
}


def find_account(db: Session, booking_id: uuid.UUID) -> BanquetFinancialAccount | None:
    return db.scalar(select(BanquetFinancialAccount).filter_by(booking_id=booking_id))


def _account(
    db: Session, booking: BanquetBooking, actor: AuthenticatedActor
) -> BanquetFinancialAccount:
    account = find_account(db, booking.id)
    if account is None:
        hotel = get_hotel(db)
        account = BanquetFinancialAccount(
            booking_id=booking.id,
            hotel_id=booking.hotel_id,
            customer_id=booking.customer_id,
            currency_code=hotel.currency_code,
            created_at=utc_now(),
            created_by_id=actor.user_id,
        )
        db.add(account)
        db.flush()
    return account


def financial_totals(db: Session, account_id: uuid.UUID | None) -> dict[EntryKind, Decimal]:
    if account_id is None:
        return {}
    rows = db.execute(
        select(BanquetFinancialEntry.kind, func.sum(BanquetFinancialEntry.amount))
        .where(BanquetFinancialEntry.account_id == account_id)
        .group_by(BanquetFinancialEntry.kind)
    )
    totals: dict[EntryKind, Decimal] = {}
    for kind, amount in rows:
        totals[kind] = amount
    return totals


def derive_balance(
    booking_id: uuid.UUID,
    account_id: uuid.UUID | None,
    currency_code: str,
    totals: dict[EntryKind, Decimal],
    *,
    due_date: date | None = None,
    local_today: date | None = None,
) -> FinancialBalance:
    hall = totals.get(EntryKind.HALL_CHARGE)
    additional = totals.get(EntryKind.ADDITIONAL_CHARGE, ZERO_MONEY)
    discounts = totals.get(EntryKind.DISCOUNT, ZERO_MONEY)
    adjustments = totals.get(EntryKind.CHARGE_ADJUSTMENT, ZERO_MONEY)
    derived = calculate_balance(
        (hall if hall is not None else ZERO_MONEY) + additional,
        [
            LedgerEntrySummary(payment_type, totals.get(kind, ZERO_MONEY))
            for kind, payment_type in _PAYMENT_TYPES.items()
        ],
        [
            AdjustmentEntrySummary(AdjustmentType.DISCOUNT, discounts),
            AdjustmentEntrySummary(AdjustmentType.CHARGE_ADJUSTMENT, adjustments),
        ],
    )
    outstanding = derived.outstanding_balance if hall is not None else None
    return FinancialBalance(
        booking_id=booking_id,
        account_id=account_id,
        currency_code=currency_code,
        due_date=due_date,
        overdue=(
            local_today > due_date and outstanding > ZERO_MONEY
            if local_today is not None and due_date is not None and outstanding is not None
            else None
        ),
        hall_charge=hall,
        additional_charges=additional,
        gross_charges=derived.gross_amount if hall is not None else None,
        discounts=derived.total_discounts,
        charge_adjustments=derived.total_charge_adjustments,
        net_payable=derived.net_payable if hall is not None else None,
        gross_receipts=derived.total_receipts,
        refunds=derived.total_refunds,
        reversals=derived.total_reversals,
        net_received=derived.net_received,
        outstanding_balance=outstanding,
        customer_credit=max(-outstanding, ZERO_MONEY) if outstanding is not None else None,
        settlement=derived.payment_status if hall is not None else "unknown",
    )


def balance_for(
    db: Session,
    booking: BanquetBooking,
    account: BanquetFinancialAccount | None,
) -> FinancialBalance:
    if account is None:
        return derive_balance(booking.id, None, get_hotel(db).currency_code, {})
    account_id = account.id
    # All amounts and the most recent due date are read in a single READ COMMITTED snapshot.
    last_due_date = (
        select(BanquetFinancialEntry.due_date)
        .where(
            BanquetFinancialEntry.account_id == account_id,
            BanquetFinancialEntry.kind == EntryKind.DUE_DATE,
        )
        .order_by(BanquetFinancialEntry.sequence_no.desc())
        .limit(1)
        .correlate(None)
        .scalar_subquery()
    )
    rows = db.execute(
        select(BanquetFinancialEntry.kind, func.sum(BanquetFinancialEntry.amount), last_due_date)
        .where(BanquetFinancialEntry.account_id == account_id)
        .group_by(BanquetFinancialEntry.kind)
    ).all()
    due_date = rows[0][2] if rows else None
    local_today = to_hotel_date(utc_now(), get_hotel(db).timezone) if due_date is not None else None
    return derive_balance(
        booking.id,
        account_id,
        account.currency_code,
        {kind: amount for kind, amount, _ in rows},
        due_date=due_date,
        local_today=local_today,
    )


def settlement_for(db: Session, booking_id: uuid.UUID) -> Settlement:
    """Derive only the settlement status, using one ledger query."""
    rows = db.execute(
        select(BanquetFinancialEntry.kind, func.sum(BanquetFinancialEntry.amount))
        .join(
            BanquetFinancialAccount, BanquetFinancialEntry.account_id == BanquetFinancialAccount.id
        )
        .where(BanquetFinancialAccount.booking_id == booking_id)
        .group_by(BanquetFinancialEntry.kind)
    )
    totals: dict[EntryKind, Decimal] = {}
    for kind, amount in rows:
        totals[kind] = amount
    return derive_balance(booking_id, None, "", totals).settlement


def get_balance(db: Session, booking_id: uuid.UUID) -> FinancialBalance:
    booking = bookings.get_booking(db, booking_id)
    return balance_for(db, booking, find_account(db, booking_id))


def entry_response(entry: BanquetFinancialEntry) -> FinancialEntry:
    return FinancialEntry.model_validate(entry, from_attributes=True)


def entry_page(
    db: Session,
    booking_id: uuid.UUID,
    page: PageParams,
    *,
    kinds: tuple[EntryKind, ...] = (),
) -> PageResponse[FinancialEntry]:
    bookings.get_booking(db, booking_id)
    account = find_account(db, booking_id)
    if account is None:
        return PageResponse(items=[], total=0, limit=page.limit, offset=page.offset)
    query = select(BanquetFinancialEntry).where(BanquetFinancialEntry.account_id == account.id)
    if kinds:
        query = query.where(BanquetFinancialEntry.kind.in_(kinds))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(
        query.order_by(BanquetFinancialEntry.sequence_no.desc())
        .offset(page.offset)
        .limit(page.limit)
    )
    return PageResponse(
        items=[entry_response(entry) for entry in items],
        total=total,
        limit=page.limit,
        offset=page.offset,
    )


def get_receipt(
    db: Session,
    payment_id: uuid.UUID,
) -> tuple[BanquetFinancialEntry, BanquetFinancialAccount]:
    row = db.execute(
        select(BanquetFinancialEntry, BanquetFinancialAccount)
        .join(
            BanquetFinancialAccount, BanquetFinancialEntry.account_id == BanquetFinancialAccount.id
        )
        .where(
            BanquetFinancialEntry.id == payment_id,
            BanquetFinancialEntry.kind == EntryKind.PAYMENT,
            BanquetFinancialAccount.hotel_id == select(Hotel.id).scalar_subquery(),
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError("Banquet receipt was not found.", code="banquet_payment_not_found")
    return row[0], row[1]


def _currency(account: BanquetFinancialAccount, requested: str) -> None:
    if account.currency_code != requested:
        raise BadRequestError(
            "Use the account's property currency.", code="banquet_financial_currency_mismatch"
        )


def _active_financial_booking(booking: BanquetBooking) -> None:
    if booking.status == BookingState.CANCELLED:
        raise ConflictError(
            "The cancelled booking cannot accept a new charge, discount or receipt.",
            code="banquet_financial_booking_cancelled",
        )


def _persist(
    db: Session,
    booking: BanquetBooking,
    account: BanquetFinancialAccount,
    before: FinancialBalance,
    entry: BanquetFinancialEntry,
) -> FinancialMutation:
    db.add(entry)
    db.flush()
    after = balance_for(db, booking, account)
    result = entry_response(entry)
    provenance = {}
    if entry.kind == EntryKind.PAYMENT:
        provenance["received_before_event_start"] = (
            booking.actual_start_at is None or entry.occurred_at < booking.actual_start_at
        )
    record_audit(
        db,
        actor_id=entry.recorded_by_id,
        target_type=FINANCIAL_AUDIT_TARGET,
        target_id=booking.id,
        action=f"banquet.financial.{entry.kind}",
        old_values={"balance": before.model_dump(mode="json")},
        new_values={
            "booking_id": booking.id,
            "booking_status": booking.status,
            "entry": result.model_dump(mode="json"),
            "balance": after.model_dump(mode="json"),
            **provenance,
        },
    )
    return FinancialMutation(entry=result, balance=after)


def _new_entry(
    account: BanquetFinancialAccount,
    actor: AuthenticatedActor,
    kind: EntryKind,
    amount: Decimal,
    *,
    reason: str | None = None,
    occurred_at: datetime | None = None,
) -> BanquetFinancialEntry:
    now = utc_now()
    if occurred_at is not None and occurred_at > now:
        raise BadRequestError(
            "The transaction timestamp must be in the past or present.",
            code="banquet_financial_future_transaction",
        )
    return BanquetFinancialEntry(
        id=uuid.uuid4(),
        account_id=account.id,
        currency_code=account.currency_code,
        kind=kind,
        amount=amount,
        occurred_at=occurred_at or now,
        recorded_at=now,
        recorded_by_id=actor.user_id,
        reason=reason,
    )


def post_hall_charge(
    db: Session,
    booking_id: uuid.UUID,
    payload: HallChargeRequest,
    actor: AuthenticatedActor,
) -> FinancialMutation:
    booking = bookings.get_booking(db, booking_id, lock=True)
    _active_financial_booking(booking)
    if booking.agreed_at is None:
        raise ConflictError(
            "Confirm the booking's hall rate agreement before posting its final hall charge.",
            code="banquet_hall_agreement_required",
        )
    account = _account(db, booking, actor)
    _currency(account, payload.currency_code)
    _currency(account, booking.currency_code or "")
    before = balance_for(db, booking, account)
    if before.hall_charge is not None:
        raise ConflictError(
            "The original hall charge is already posted. Record a charge adjustment.",
            code="banquet_hall_charge_already_posted",
        )
    entry = _new_entry(account, actor, EntryKind.HALL_CHARGE, payload.amount, reason=payload.reason)
    entry.rate_id = booking.rate_id
    entry.hotel_id = booking.hotel_id
    entry.agreed_rate = booking.agreed_rate
    entry.rate_basis = booking.agreed_basis
    entry.rate_agreed_at = booking.agreed_at
    return _persist(db, booking, account, before, entry)


def add_charge(
    db: Session,
    booking_id: uuid.UUID,
    payload: AdditionalChargeRequest,
    actor: AuthenticatedActor,
) -> FinancialMutation:
    booking = bookings.get_booking(db, booking_id, lock=True)
    return _add_charge(db, booking, payload, actor)


def _add_charge(
    db: Session,
    booking: BanquetBooking,
    payload: AdditionalChargeRequest,
    actor: AuthenticatedActor,
) -> FinancialMutation:
    _active_financial_booking(booking)
    account = _account(db, booking, actor)
    _currency(account, payload.currency_code)
    before = balance_for(db, booking, account)
    entry = _new_entry(
        account,
        actor,
        EntryKind.ADDITIONAL_CHARGE,
        stored_money(payload.unit_price * payload.quantity),
        reason=payload.reason,
    )
    entry.unit_price = payload.unit_price
    entry.quantity = payload.quantity
    entry.description = payload.description
    return _persist(db, booking, account, before, entry)


def adjust_charge(
    db: Session,
    booking_id: uuid.UUID,
    payload: ChargeAdjustmentRequest,
    actor: AuthenticatedActor,
) -> FinancialMutation:
    booking = bookings.get_booking(db, booking_id, lock=True)
    return _adjust_charge(db, booking, payload, actor)


def _adjust_charge(
    db: Session,
    booking: BanquetBooking,
    payload: ChargeAdjustmentRequest,
    actor: AuthenticatedActor,
) -> FinancialMutation:
    account = find_account(db, booking.id)
    target = db.get(BanquetFinancialEntry, payload.related_id)
    if (
        account is None
        or target is None
        or target.account_id != account.id
        or target.kind
        not in (
            *CHARGE_KINDS,
            EntryKind.DISCOUNT,
        )
    ):
        raise NotFoundError(
            "The original charge or discount was not found.", code="banquet_charge_not_found"
        )
    _currency(account, payload.currency_code)
    if payload.amount == ZERO_MONEY:
        raise BadRequestError("An adjustment must be nonzero.", code="banquet_invalid_adjustment")
    if payload.amount > ZERO_MONEY:
        _active_financial_booking(booking)
    before = balance_for(db, booking, account)
    original = -target.amount if target.kind == EntryKind.DISCOUNT else target.amount
    adjusted = original + _related_total(db, target.id) + payload.amount
    discount_violation = (
        target.kind == EntryKind.DISCOUNT and not original <= adjusted <= ZERO_MONEY
    )
    if (
        (target.kind in CHARGE_KINDS and adjusted < ZERO_MONEY)
        or discount_violation
        or (before.net_payable is not None and before.net_payable + payload.amount < ZERO_MONEY)
    ):
        raise ConflictError(
            "The adjustment exceeds the eligible charge or discount.",
            code="banquet_adjustment_exceeds_eligible_amount",
        )
    entry = _new_entry(
        account, actor, EntryKind.CHARGE_ADJUSTMENT, payload.amount, reason=payload.reason
    )
    entry.related_id = target.id
    entry.related_kind = target.kind
    return _persist(db, booking, account, before, entry)


def authorize_amendment(payload: FinanceChange | None, actor: AuthenticatedActor) -> None:
    if payload is None:
        return
    permission = (
        Permission.BANQUET_CHARGES_MANAGE
        if isinstance(payload, AdditionalChargeRequest)
        else Permission.BANQUET_FINANCIAL_ADJUST
    )
    if not actor.has_permission(permission):
        raise ForbiddenError("Permission to post the financial amendment is required.")


def apply_amendment(
    db: Session,
    booking: BanquetBooking,
    payload: FinanceChange | None,
    actor: AuthenticatedActor,
) -> None:
    """Apply optional, explicitly agreed financial terms in the B04 mutation transaction."""
    authorize_amendment(payload, actor)
    if isinstance(payload, AdditionalChargeRequest):
        _add_charge(db, booking, payload, actor)
    elif payload is not None:
        _adjust_charge(db, booking, payload, actor)


def apply_discount(
    db: Session,
    booking_id: uuid.UUID,
    payload: DiscountRequest,
    actor: AuthenticatedActor,
) -> FinancialMutation:
    booking = bookings.get_booking(db, booking_id, lock=True)
    _active_financial_booking(booking)
    account = _account(db, booking, actor)
    _currency(account, payload.currency_code)
    before = balance_for(db, booking, account)
    if before.net_payable is None or before.net_payable < payload.amount:
        raise ConflictError(
            "A discount requires a known payable balance at least equal to the discount.",
            code="banquet_discount_exceeds_payable",
        )
    entry = _new_entry(account, actor, EntryKind.DISCOUNT, payload.amount, reason=payload.reason)
    entry.approved_by_id = actor.user_id
    entry.payable_before = before.net_payable
    entry.payable_after = before.net_payable - payload.amount
    return _persist(db, booking, account, before, entry)


def set_due_date(
    db: Session,
    booking_id: uuid.UUID,
    payload: DueDateRequest,
    actor: AuthenticatedActor,
) -> FinancialMutation:
    booking = bookings.get_booking(db, booking_id, lock=True)
    account = _account(db, booking, actor)
    before = balance_for(db, booking, account)
    entry = _new_entry(account, actor, EntryKind.DUE_DATE, ZERO_MONEY, reason=payload.reason)
    entry.due_date = payload.due_date
    return _persist(db, booking, account, before, entry)


def _external_reference(
    db: Session,
    entry: BanquetFinancialEntry,
    payload: PaymentRequest,
) -> None:
    entry.method = payload.method
    entry.external_reference = payload.external_reference
    if (
        payload.external_reference is not None
        and db.scalar(
            select(BanquetFinancialEntry.id).filter_by(
                account_id=entry.account_id,
                kind=entry.kind,
                method=entry.method,
                external_reference=entry.external_reference,
            )
        )
        is not None
    ):
        raise ConflictError(
            "This transaction reference was already recorded for the booking.",
            code="banquet_duplicate_transaction_reference",
        )


def record_payment(
    db: Session,
    booking_id: uuid.UUID,
    payload: PaymentRequest,
    actor: AuthenticatedActor,
) -> FinancialMutation:
    booking = bookings.get_booking(db, booking_id, lock=True)
    _active_financial_booking(booking)
    account = _account(db, booking, actor)
    _currency(account, payload.currency_code)
    before = balance_for(db, booking, account)
    if before.outstanding_balance is not None and payload.amount > before.outstanding_balance:
        raise ConflictError(
            "The receipt exceeds the known outstanding amount.",
            code="banquet_payment_exceeds_balance",
        )
    entry = _new_entry(
        account, actor, EntryKind.PAYMENT, payload.amount, occurred_at=payload.occurred_at
    )
    entry.receipt_reference = f"BPR-{entry.id.hex.upper()}"
    _external_reference(db, entry, payload)
    return _persist(db, booking, account, before, entry)


def _related_total(db: Session, entry_id: uuid.UUID) -> Decimal:
    return (
        db.scalar(
            select(func.sum(BanquetFinancialEntry.amount)).where(
                BanquetFinancialEntry.related_id == entry_id
            )
        )
        or ZERO_MONEY
    )


def refund_payment(
    db: Session,
    payment_id: uuid.UUID,
    payload: RefundRequest,
    actor: AuthenticatedActor,
) -> FinancialMutation:
    receipt, account = get_receipt(db, payment_id)
    booking = bookings.get_booking(db, account.booking_id, lock=True)
    _currency(account, payload.currency_code)
    if payload.occurred_at < receipt.occurred_at:
        raise BadRequestError(
            "The refund timestamp precedes the original receipt.",
            code="banquet_invalid_refund_time",
        )
    if payload.amount > receipt.amount - _related_total(db, receipt.id):
        raise ConflictError(
            "The refund exceeds the receipt's remaining refundable amount.",
            code="banquet_refund_exceeds_receipt",
        )
    before = balance_for(db, booking, account)
    entry = _new_entry(
        account,
        actor,
        EntryKind.REFUND,
        payload.amount,
        reason=payload.reason,
        occurred_at=payload.occurred_at,
    )
    entry.related_id = receipt.id
    entry.related_kind = EntryKind.PAYMENT
    entry.approved_by_id = actor.user_id
    _external_reference(db, entry, payload)
    return _persist(db, booking, account, before, entry)


def reverse_payment(
    db: Session,
    payment_id: uuid.UUID,
    reason: str,
    actor: AuthenticatedActor,
) -> FinancialMutation:
    receipt, account = get_receipt(db, payment_id)
    booking = bookings.get_booking(db, account.booking_id, lock=True)
    if _related_total(db, receipt.id) > ZERO_MONEY:
        raise ConflictError(
            "Only an entire receipt with no prior refund or reversal is reversible.",
            code="banquet_receipt_already_offset",
        )
    before = balance_for(db, booking, account)
    entry = _new_entry(account, actor, EntryKind.REVERSAL, receipt.amount, reason=reason)
    entry.related_id = receipt.id
    entry.related_kind = EntryKind.PAYMENT
    entry.approved_by_id = actor.user_id
    return _persist(db, booking, account, before, entry)


def audit_lifecycle(
    db: Session,
    booking: BanquetBooking,
    actor: AuthenticatedActor,
    reason: str | None,
) -> None:
    account = find_account(db, booking.id)
    if account is None:
        return
    summary = balance_for(db, booking, account)
    record_audit(
        db,
        actor_id=actor.user_id,
        target_type=FINANCIAL_AUDIT_TARGET,
        target_id=booking.id,
        action=f"banquet.financial.booking_{booking.status}",
        new_values={
            "booking_id": booking.id,
            "balance": summary.model_dump(mode="json"),
            "reason": reason,
        },
    )
