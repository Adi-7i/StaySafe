"""Atomic, append-only payment ledger, discounts, refunds, reversals, and reconciliation.

Lock hierarchy across financial and checkout flows:
    1. Lock ``bookings`` row (SELECT ... FOR UPDATE)
    2. Lock target ``payments`` row (SELECT ... FOR UPDATE) when refunding/reversing
    This prevents checkout-vs-payment/refund/reversal/discount races and deadlocks.
"""

import secrets
import uuid
from collections import defaultdict
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from stayeasy.core.constants import (
    AdjustmentType,
    PaymentRecordSource,
    PaymentStatus,
    PaymentType,
)
from stayeasy.core.exceptions import BadRequestError, ConflictError, NotFoundError
from stayeasy.core.money import ZERO_MONEY, quantize_money, stored_money
from stayeasy.core.time import utc_now
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.audit.service import record_audit
from stayeasy.modules.bookings.models import Booking, Stay
from stayeasy.modules.payments.balance import (
    AdjustmentEntrySummary,
    BookingBalance,
    LedgerEntrySummary,
    calculate_balance,
)
from stayeasy.modules.payments.idempotency import compute_request_hash, verify_idempotency_match
from stayeasy.modules.payments.models import FinancialAdjustment, IdempotencyRecord, Payment
from stayeasy.modules.payments.schemas import (
    BookingBalanceResponse,
    ChargeAdjustmentCreate,
    DiscountCreate,
    FinancialAdjustmentResponse,
    FinancialHistoryItem,
    FinancialHistoryResponse,
    FinancialReconciliationResponse,
    PaymentCreate,
    PaymentResponse,
    RefundOrReversalCreate,
)

_SCOPE_RECORD = "payment:record"
_SCOPE_REFUND = "payment:refund"
_SCOPE_REVERSAL = "payment:reversal"
_SCOPE_DISCOUNT = "payment:discount"
_SCOPE_ADJUSTMENT = "payment:adjustment"


def _generate_ref(prefix: str) -> str:
    day_tag = utc_now().strftime("%Y%m%d")
    return f"{prefix}-{day_tag}-{secrets.token_hex(4).upper()}"


def _clean_idempotency_key(raw_key: str | None) -> str | None:
    if raw_key is None:
        return None
    cleaned = raw_key.strip()
    if not cleaned:
        return None
    if len(cleaned) > 128:
        raise BadRequestError("Idempotency-Key must be at most 128 characters.")
    return cleaned


def _lookup_idempotency(
    db: Session,
    *,
    scope: str,
    key: str,
    request_hash: str,
) -> IdempotencyRecord | None:
    existing = db.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.scope == scope,
            IdempotencyRecord.key == key,
        )
    )
    if existing is None:
        return None
    verify_idempotency_match(
        stored_hash=existing.request_hash,
        incoming_hash=request_hash,
        key=key,
    )
    return existing


def _store_idempotency(
    db: Session,
    *,
    scope: str,
    key: str | None,
    request_hash: str | None,
    response_status: int,
    response_body: dict[str, Any],
    actor_id: uuid.UUID,
) -> None:
    if key is None or request_hash is None:
        return
    db.add(
        IdempotencyRecord(
            scope=scope,
            key=key,
            request_hash=request_hash,
            response_status=response_status,
            response_body=response_body,
            created_by_id=actor_id,
            created_at=utc_now(),
        )
    )
    db.flush()


def _execute_idempotent[T](
    db: Session,
    *,
    scope: str,
    idempotency_key: str | None,
    hash_payload: dict[str, Any],
    replay_factory: Callable[[dict[str, Any]], T],
    action: Callable[[str | None, str | None], T],
) -> tuple[T, bool]:
    key = _clean_idempotency_key(idempotency_key)
    req_hash = compute_request_hash(hash_payload)
    if key is not None:
        replay = _lookup_idempotency(db, scope=scope, key=key, request_hash=req_hash)
        if replay is not None:
            return replay_factory(replay.response_body), True
    try:
        result = action(key, req_hash)
    except ConflictError as exc:
        db.rollback()
        if key is not None and exc.code in (
            "payment_already_offset",
            "refund_exceeds_eligible",
            "discount_exceeds_payable",
            "conflict",
        ):
            replay = _lookup_idempotency(db, scope=scope, key=key, request_hash=req_hash)
            if replay is not None:
                return replay_factory(replay.response_body), True
        raise
    except IntegrityError as exc:
        db.rollback()
        sqlstate = getattr(getattr(exc, "orig", None), "sqlstate", None)
        if key is not None and sqlstate == "23505":
            replay = _lookup_idempotency(db, scope=scope, key=key, request_hash=req_hash)
            if replay is not None:
                return replay_factory(replay.response_body), True
        raise
    return result, False


def _load_booking_payments_and_adjustments(
    db: Session, booking_id: uuid.UUID
) -> tuple[list[Payment], list[FinancialAdjustment]]:
    payments = list(
        db.scalars(
            select(Payment)
            .where(Payment.booking_id == booking_id)
            .order_by(Payment.occurred_at.asc(), Payment.created_at.asc())
        ).all()
    )
    adjustments = list(
        db.scalars(
            select(FinancialAdjustment)
            .where(FinancialAdjustment.booking_id == booking_id)
            .order_by(FinancialAdjustment.occurred_at.asc(), FinancialAdjustment.created_at.asc())
        ).all()
    )
    return payments, adjustments


def _compute_booking_balance(
    booking: Booking,
    payments: list[Payment],
    adjustments: list[FinancialAdjustment],
) -> BookingBalance:
    return calculate_balance(
        booking.expected_amount,
        [LedgerEntrySummary(payment_type=p.payment_type, amount=p.amount) for p in payments],
        [
            AdjustmentEntrySummary(adjustment_type=a.adjustment_type, amount=a.amount)
            for a in adjustments
        ],
    )


def _to_balance_response(
    booking: Booking,
    payments: list[Payment],
    adjustments: list[FinancialAdjustment],
    *,
    include_items: bool = True,
) -> BookingBalanceResponse:
    bal = _compute_booking_balance(booking, payments, adjustments)
    return BookingBalanceResponse(
        booking_id=booking.id,
        currency_code=booking.currency_code,
        gross_amount=bal.gross_amount,
        total_discounts=bal.total_discounts,
        total_charge_adjustments=bal.total_charge_adjustments,
        net_payable=bal.net_payable,
        expected_amount=bal.net_payable,
        total_paid=bal.total_paid,
        total_receipts=bal.total_receipts,
        total_refunds=bal.total_refunds,
        total_reversals=bal.total_reversals,
        total_refunded=bal.total_refunded,
        net_paid=bal.net_paid,
        net_received=bal.net_received,
        outstanding_balance=bal.outstanding_balance,
        payment_status=bal.payment_status,
        payments=[PaymentResponse.model_validate(p) for p in payments] if include_items else [],
        adjustments=(
            [FinancialAdjustmentResponse.model_validate(a) for a in adjustments]
            if include_items
            else []
        ),
    )


def _get_stay_id_for_booking(db: Session, booking_id: uuid.UUID) -> uuid.UUID | None:
    return db.scalar(select(Stay.id).where(Stay.booking_id == booking_id).limit(1))


def get_payment(db: Session, payment_id: uuid.UUID) -> PaymentResponse:
    payment = db.get(Payment, payment_id)
    if payment is None:
        raise NotFoundError("Payment record not found.")
    return PaymentResponse.model_validate(payment)


def list_booking_payments(
    db: Session,
    booking_id: uuid.UUID,
    *,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[PaymentResponse], int]:
    if db.get(Booking, booking_id) is None:
        raise NotFoundError("Booking not found.")
    total = db.scalar(select(func.count(Payment.id)).where(Payment.booking_id == booking_id)) or 0
    rows = list(
        db.scalars(
            select(Payment)
            .where(Payment.booking_id == booking_id)
            .order_by(Payment.occurred_at.desc(), Payment.created_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return [PaymentResponse.model_validate(r) for r in rows], total


def get_booking_balance(db: Session, booking_id: uuid.UUID) -> BookingBalanceResponse:
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise NotFoundError("Booking not found.")
    payments, adjustments = _load_booking_payments_and_adjustments(db, booking_id)
    return _to_balance_response(booking, payments, adjustments)


def get_stay_balance(db: Session, stay_id: uuid.UUID) -> BookingBalanceResponse:
    stay = db.get(Stay, stay_id)
    if stay is None:
        raise NotFoundError("Stay not found.")
    return get_booking_balance(db, stay.booking_id)


def record_payment(
    db: Session,
    *,
    payload: PaymentCreate,
    actor: AuthenticatedActor,
    idempotency_key: str | None = None,
) -> tuple[PaymentResponse, bool]:
    """Record an advance/partial/full payment atomically with audit & idempotency."""
    hash_payload = payload.model_dump(mode="json")

    def _run(key: str | None, req_hash: str | None) -> PaymentResponse:
        booking = db.scalar(
            select(Booking).where(Booking.id == payload.booking_id).with_for_update()
        )
        if booking is None:
            raise NotFoundError("Booking not found.")
        stay_id = _get_stay_id_for_booking(db, booking.id)
        now = utc_now()
        payment = Payment(
            receipt_reference=_generate_ref("PAY"),
            hotel_id=booking.hotel_id,
            booking_id=booking.id,
            stay_id=stay_id,
            payment_type=PaymentType.PAYMENT,
            method=payload.method,
            status=PaymentStatus.RECORDED,
            entry_source=PaymentRecordSource.MANUAL_RECORD,
            amount=quantize_money(payload.amount),
            currency_code=booking.currency_code,
            reference_code=payload.reference_code.strip() if payload.reference_code else None,
            notes=payload.notes,
            idempotency_key=key,
            recorded_by_id=actor.user_id,
            occurred_at=now,
            created_at=now,
        )
        db.add(payment)
        db.flush()

        payments, adjustments = _load_booking_payments_and_adjustments(db, booking.id)
        bal = _compute_booking_balance(booking, payments, adjustments)
        response = PaymentResponse.model_validate(payment)
        record_audit(
            db,
            actor_id=actor.user_id,
            action="payment.recorded",
            target_type="payment",
            target_id=payment.id,
            new_values={
                "receipt_reference": payment.receipt_reference,
                "booking_id": booking.id,
                "stay_id": stay_id,
                "payment_type": payment.payment_type,
                "method": payment.method,
                "entry_source": payment.entry_source,
                "amount": payment.amount,
                "currency_code": payment.currency_code,
                "reference_code": payment.reference_code,
                "resulting_outstanding_balance": bal.outstanding_balance,
                "resulting_payment_status": bal.payment_status,
            },
        )
        _store_idempotency(
            db,
            scope=_SCOPE_RECORD,
            key=key,
            request_hash=req_hash,
            response_status=status.HTTP_201_CREATED,
            response_body=response.model_dump(mode="json"),
            actor_id=actor.user_id,
        )
        db.commit()
        return response

    return _execute_idempotent(
        db,
        scope=_SCOPE_RECORD,
        idempotency_key=idempotency_key,
        hash_payload=hash_payload,
        replay_factory=PaymentResponse.model_validate,
        action=_run,
    )


def _create_offset_entry(
    db: Session,
    *,
    original_payment_id: uuid.UUID,
    entry_type: PaymentType,
    payload: RefundOrReversalCreate,
    actor: AuthenticatedActor,
    idempotency_key: str | None,
) -> tuple[PaymentResponse, bool]:
    scope = _SCOPE_REFUND if entry_type == PaymentType.REFUND else _SCOPE_REVERSAL
    ref_prefix = "REF" if entry_type == PaymentType.REFUND else "REV"
    hash_payload = {
        "original_payment_id": str(original_payment_id),
        **payload.model_dump(mode="json"),
    }

    def _run(key: str | None, req_hash: str | None) -> PaymentResponse:
        # The booking lock serializes all ledger writes and checkout for this booking.
        booking_id = db.scalar(
            select(Payment.booking_id).where(Payment.id == original_payment_id).limit(1)
        )
        if booking_id is None:
            raise NotFoundError("Original payment not found.")
        booking = db.scalar(select(Booking).where(Booking.id == booking_id).with_for_update())
        if booking is None:
            raise NotFoundError("Booking not found.")
        original = db.scalar(
            select(Payment).where(
                Payment.id == original_payment_id, Payment.booking_id == booking.id
            )
        )
        if original is None:
            raise NotFoundError("Original payment not found.")
        if original.payment_type != PaymentType.PAYMENT:
            raise ConflictError(
                "Only recorded incoming payments can be refunded or reversed.",
                code="payment_not_eligible",
            )

        already_offset = db.scalars(
            select(Payment.amount).where(
                Payment.related_payment_id == original.id,
                Payment.payment_type.in_((PaymentType.REFUND, PaymentType.REVERSAL)),
            )
        ).all()
        total_offset = sum(already_offset, start=ZERO_MONEY)
        remaining_refundable = quantize_money(original.amount - total_offset)
        if remaining_refundable <= ZERO_MONEY:
            raise ConflictError(
                "This payment has already been fully refunded or reversed.",
                code="payment_already_offset",
            )

        target_amount = (
            remaining_refundable if payload.amount is None else quantize_money(payload.amount)
        )
        if entry_type == PaymentType.REVERSAL and target_amount != remaining_refundable:
            raise BadRequestError(
                "A reversal must equal the full remaining unreversed amount of the payment.",
                code="partial_reversal_not_enabled",
            )
        if target_amount > remaining_refundable:
            raise ConflictError(
                f"Requested {entry_type.value} amount ({target_amount}) exceeds "
                f"remaining refundable balance ({remaining_refundable}).",
                code="refund_exceeds_eligible",
            )

        stay_id = original.stay_id or _get_stay_id_for_booking(db, booking.id)
        now = utc_now()
        entry = Payment(
            receipt_reference=_generate_ref(ref_prefix),
            hotel_id=original.hotel_id,
            booking_id=original.booking_id,
            stay_id=stay_id,
            payment_type=entry_type,
            method=payload.method or original.method,
            status=PaymentStatus.RECORDED,
            entry_source=PaymentRecordSource.MANUAL_RECORD,
            amount=Decimal(target_amount),
            currency_code=original.currency_code,
            reference_code=payload.reference_code.strip() if payload.reference_code else None,
            related_payment_id=original.id,
            reason=payload.reason.strip(),
            notes=payload.notes,
            idempotency_key=key,
            recorded_by_id=actor.user_id,
            approved_by_id=actor.user_id,
            occurred_at=now,
            created_at=now,
        )
        db.add(entry)
        db.flush()

        payments, adjustments = _load_booking_payments_and_adjustments(db, booking.id)
        bal = _compute_booking_balance(booking, payments, adjustments)
        response = PaymentResponse.model_validate(entry)
        record_audit(
            db,
            actor_id=actor.user_id,
            action=f"payment.{entry_type.value}",
            target_type="payment",
            target_id=entry.id,
            new_values={
                "receipt_reference": entry.receipt_reference,
                "booking_id": original.booking_id,
                "related_payment_id": original.id,
                "payment_type": entry.payment_type,
                "method": entry.method,
                "entry_source": entry.entry_source,
                "amount": entry.amount,
                "currency_code": entry.currency_code,
                "reason": entry.reason,
                "resulting_outstanding_balance": bal.outstanding_balance,
                "resulting_payment_status": bal.payment_status,
            },
        )
        _store_idempotency(
            db,
            scope=scope,
            key=key,
            request_hash=req_hash,
            response_status=status.HTTP_201_CREATED,
            response_body=response.model_dump(mode="json"),
            actor_id=actor.user_id,
        )
        db.commit()
        return response

    return _execute_idempotent(
        db,
        scope=scope,
        idempotency_key=idempotency_key,
        hash_payload=hash_payload,
        replay_factory=PaymentResponse.model_validate,
        action=_run,
    )


def record_refund(
    db: Session,
    *,
    original_payment_id: uuid.UUID,
    payload: RefundOrReversalCreate,
    actor: AuthenticatedActor,
    idempotency_key: str | None = None,
) -> tuple[PaymentResponse, bool]:
    return _create_offset_entry(
        db,
        original_payment_id=original_payment_id,
        entry_type=PaymentType.REFUND,
        payload=payload,
        actor=actor,
        idempotency_key=idempotency_key,
    )


def record_reversal(
    db: Session,
    *,
    original_payment_id: uuid.UUID,
    payload: RefundOrReversalCreate,
    actor: AuthenticatedActor,
    idempotency_key: str | None = None,
) -> tuple[PaymentResponse, bool]:
    return _create_offset_entry(
        db,
        original_payment_id=original_payment_id,
        entry_type=PaymentType.REVERSAL,
        payload=payload,
        actor=actor,
        idempotency_key=idempotency_key,
    )


def _apply_financial_adjustment(
    db: Session,
    *,
    booking_id: uuid.UUID,
    adjustment_type: AdjustmentType,
    amount: Decimal,
    reason: str,
    notes: str | None,
    actor: AuthenticatedActor,
    idempotency_key: str | None,
) -> tuple[FinancialAdjustmentResponse, bool]:
    scope = _SCOPE_DISCOUNT if adjustment_type == AdjustmentType.DISCOUNT else _SCOPE_ADJUSTMENT
    prefix = "DSC" if adjustment_type == AdjustmentType.DISCOUNT else "ADJ"
    hash_payload = {
        "booking_id": str(booking_id),
        "adjustment_type": adjustment_type.value,
        "amount": str(quantize_money(amount)),
        "reason": reason,
        "notes": notes,
    }

    def _run(key: str | None, req_hash: str | None) -> FinancialAdjustmentResponse:
        booking = db.scalar(select(Booking).where(Booking.id == booking_id).with_for_update())
        if booking is None:
            raise NotFoundError("Booking not found.")
        payments, adjustments = _load_booking_payments_and_adjustments(db, booking.id)
        before_bal = _compute_booking_balance(booking, payments, adjustments)
        clean_amount = quantize_money(amount)
        if adjustment_type == AdjustmentType.DISCOUNT:
            if clean_amount > before_bal.net_payable:
                raise ConflictError(
                    f"Discount amount ({clean_amount}) exceeds current net payable "
                    f"({before_bal.net_payable}).",
                    code="discount_exceeds_payable",
                )
            resulting = stored_money(before_bal.net_payable - clean_amount)
        else:
            resulting = stored_money(before_bal.net_payable + clean_amount)

        stay_id = _get_stay_id_for_booking(db, booking.id)
        now = utc_now()
        adj = FinancialAdjustment(
            adjustment_reference=_generate_ref(prefix),
            hotel_id=booking.hotel_id,
            booking_id=booking.id,
            stay_id=stay_id,
            adjustment_type=adjustment_type,
            amount=clean_amount,
            currency_code=booking.currency_code,
            original_net_payable=before_bal.net_payable,
            resulting_net_payable=resulting,
            reason=reason.strip(),
            notes=notes,
            idempotency_key=key,
            applied_by_id=actor.user_id,
            approved_by_id=actor.user_id,
            occurred_at=now,
            created_at=now,
        )
        db.add(adj)
        db.flush()

        response = FinancialAdjustmentResponse.model_validate(adj)
        record_audit(
            db,
            actor_id=actor.user_id,
            action=f"payment.{adjustment_type.value}_applied",
            target_type="financial_adjustment",
            target_id=adj.id,
            old_values={"net_payable": before_bal.net_payable},
            new_values={
                "adjustment_reference": adj.adjustment_reference,
                "booking_id": booking.id,
                "stay_id": stay_id,
                "adjustment_type": adj.adjustment_type,
                "amount": adj.amount,
                "currency_code": adj.currency_code,
                "net_payable": resulting,
                "reason": adj.reason,
            },
        )
        _store_idempotency(
            db,
            scope=scope,
            key=key,
            request_hash=req_hash,
            response_status=status.HTTP_201_CREATED,
            response_body=response.model_dump(mode="json"),
            actor_id=actor.user_id,
        )
        db.commit()
        return response

    return _execute_idempotent(
        db,
        scope=scope,
        idempotency_key=idempotency_key,
        hash_payload=hash_payload,
        replay_factory=FinancialAdjustmentResponse.model_validate,
        action=_run,
    )


def apply_discount(
    db: Session,
    *,
    booking_id: uuid.UUID,
    payload: DiscountCreate,
    actor: AuthenticatedActor,
    idempotency_key: str | None = None,
) -> tuple[FinancialAdjustmentResponse, bool]:
    return _apply_financial_adjustment(
        db,
        booking_id=booking_id,
        adjustment_type=AdjustmentType.DISCOUNT,
        amount=payload.amount,
        reason=payload.reason,
        notes=payload.notes,
        actor=actor,
        idempotency_key=idempotency_key,
    )


def apply_charge_adjustment(
    db: Session,
    *,
    booking_id: uuid.UUID,
    payload: ChargeAdjustmentCreate,
    actor: AuthenticatedActor,
    idempotency_key: str | None = None,
) -> tuple[FinancialAdjustmentResponse, bool]:
    return _apply_financial_adjustment(
        db,
        booking_id=booking_id,
        adjustment_type=AdjustmentType.CHARGE_ADJUSTMENT,
        amount=payload.amount,
        reason=payload.reason,
        notes=payload.notes,
        actor=actor,
        idempotency_key=idempotency_key,
    )


def get_financial_history(
    db: Session,
    *,
    booking_id: uuid.UUID,
    limit: int = 50,
    offset: int = 0,
) -> FinancialHistoryResponse:
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise NotFoundError("Booking not found.")
    payments, adjustments = _load_booking_payments_and_adjustments(db, booking_id)
    balance_resp = _to_balance_response(booking, payments, adjustments, include_items=False)

    items: list[FinancialHistoryItem] = [
        FinancialHistoryItem(
            id=p.id,
            entry_kind=p.payment_type.value,
            reference=p.receipt_reference,
            amount=p.amount,
            currency_code=p.currency_code,
            method=p.method,
            related_payment_id=p.related_payment_id,
            reason=p.reason,
            entry_source=p.entry_source,
            actor_id=p.recorded_by_id,
            approved_by_id=p.approved_by_id,
            occurred_at=p.occurred_at,
        )
        for p in payments
    ]
    for a in adjustments:
        items.append(
            FinancialHistoryItem(
                id=a.id,
                entry_kind=a.adjustment_type.value,
                reference=a.adjustment_reference,
                amount=a.amount,
                currency_code=a.currency_code,
                method=None,
                related_payment_id=None,
                reason=a.reason,
                entry_source=None,
                actor_id=a.applied_by_id,
                approved_by_id=a.approved_by_id,
                occurred_at=a.occurred_at,
            )
        )
    items.sort(key=lambda item: item.occurred_at, reverse=True)
    paged = items[offset : offset + limit]
    return FinancialHistoryResponse(
        booking_id=booking.id,
        balance=balance_resp,
        total=len(items),
        limit=limit,
        offset=offset,
        items=paged,
    )


def reconcile_booking_finances(
    db: Session,
    *,
    booking_id: uuid.UUID,
) -> FinancialReconciliationResponse:
    """Run read-only internal consistency verification on a booking's ledger."""
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise NotFoundError("Booking not found.")
    payments, adjustments = _load_booking_payments_and_adjustments(db, booking_id)
    stay_id = _get_stay_id_for_booking(db, booking_id)
    anomalies: list[str] = []

    payments_by_id = {p.id: p for p in payments}
    offsets_by_original: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO_MONEY)

    for p in payments:
        if p.currency_code != booking.currency_code:
            anomalies.append(
                f"Payment {p.receipt_reference} currency {p.currency_code} "
                f"!= booking currency {booking.currency_code}."
            )
        if p.stay_id is not None and stay_id is not None and p.stay_id != stay_id:
            anomalies.append(f"Payment {p.receipt_reference} references mismatched stay_id.")
        if p.payment_type in (PaymentType.REFUND, PaymentType.REVERSAL):
            if p.related_payment_id is None:
                anomalies.append(f"{p.receipt_reference} is missing related_payment_id.")
            else:
                orig = payments_by_id.get(p.related_payment_id)
                if orig is None:
                    anomalies.append(
                        f"{p.receipt_reference} links to missing/cross-booking payment."
                    )
                elif orig.payment_type != PaymentType.PAYMENT:
                    anomalies.append(
                        f"{p.receipt_reference} links to non-receipt {orig.receipt_reference}."
                    )
                else:
                    offsets_by_original[orig.id] += quantize_money(p.amount)

    for orig_id, offset_total in offsets_by_original.items():
        orig = payments_by_id[orig_id]
        if offset_total > quantize_money(orig.amount):
            anomalies.append(
                f"Offsets ({offset_total}) exceed original payment {orig.receipt_reference} "
                f"({orig.amount})."
            )

    for a in adjustments:
        if a.currency_code != booking.currency_code:
            anomalies.append(
                f"Adjustment {a.adjustment_reference} currency {a.currency_code} "
                f"!= booking currency {booking.currency_code}."
            )
        if a.stay_id is not None and stay_id is not None and a.stay_id != stay_id:
            anomalies.append(f"Adjustment {a.adjustment_reference} references mismatched stay_id.")

    bal = _compute_booking_balance(booking, payments, adjustments)
    if bal.net_payable < ZERO_MONEY:
        anomalies.append(f"Negative net_payable detected ({bal.net_payable}).")
    expected_outstanding = quantize_money(bal.net_payable - bal.net_received)
    if bal.outstanding_balance != expected_outstanding:
        anomalies.append("Outstanding balance reconciliation mismatch.")

    return FinancialReconciliationResponse(
        booking_id=booking.id,
        currency_code=booking.currency_code,
        is_consistent=len(anomalies) == 0,
        anomalies=anomalies,
        gross_amount=bal.gross_amount,
        total_discounts=bal.total_discounts,
        total_charge_adjustments=bal.total_charge_adjustments,
        net_payable=bal.net_payable,
        total_receipts=bal.total_receipts,
        total_refunds=bal.total_refunds,
        total_reversals=bal.total_reversals,
        net_received=bal.net_received,
        outstanding_balance=bal.outstanding_balance,
        payment_status=bal.payment_status,
        payments_count=len(payments),
        adjustments_count=len(adjustments),
    )
