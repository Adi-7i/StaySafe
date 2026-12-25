"""Atomic payment ledger, refunds, reversals, and idempotency service."""

import uuid
from decimal import Decimal
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from stayeasy.core.constants import PaymentStatus, PaymentType
from stayeasy.core.exceptions import BadRequestError, ConflictError, NotFoundError
from stayeasy.core.money import ZERO_MONEY, quantize_money
from stayeasy.core.time import utc_now
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.audit.service import record_audit
from stayeasy.modules.bookings.models import Booking
from stayeasy.modules.payments.balance import LedgerEntrySummary, calculate_balance
from stayeasy.modules.payments.idempotency import compute_request_hash, verify_idempotency_match
from stayeasy.modules.payments.models import IdempotencyRecord, Payment
from stayeasy.modules.payments.schemas import (
    BookingBalanceResponse,
    PaymentCreate,
    PaymentResponse,
    RefundOrReversalCreate,
)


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
    key: str,
    request_hash: str,
    response_status: int,
    response_body: dict[str, Any],
    actor_id: uuid.UUID,
) -> None:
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


def get_booking_balance(db: Session, booking_id: uuid.UUID) -> BookingBalanceResponse:
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise NotFoundError("Booking not found.")
    payments = list(
        db.scalars(
            select(Payment)
            .where(Payment.booking_id == booking_id)
            .order_by(Payment.occurred_at.asc())
        ).all()
    )
    balance = calculate_balance(
        booking.expected_amount,
        [LedgerEntrySummary(payment_type=p.payment_type, amount=p.amount) for p in payments],
    )
    return BookingBalanceResponse(
        booking_id=booking.id,
        expected_amount=balance.expected_amount,
        total_paid=balance.total_paid,
        total_refunded=balance.total_refunded,
        net_paid=balance.net_paid,
        outstanding_balance=balance.outstanding_balance,
        payments=[PaymentResponse.model_validate(p) for p in payments],
    )


def record_payment(
    db: Session,
    *,
    payload: PaymentCreate,
    actor: AuthenticatedActor,
    idempotency_key: str | None = None,
) -> tuple[PaymentResponse, bool]:
    """Record an advance/partial/full payment atomically with audit & idempotency.

    Returns ``(payment_response, replayed)``.
    """
    key = _clean_idempotency_key(idempotency_key)
    scope = "payment:record"
    req_hash = compute_request_hash(payload.model_dump(mode="json"))

    if key is not None:
        replay = _lookup_idempotency(db, scope=scope, key=key, request_hash=req_hash)
        if replay is not None:
            return PaymentResponse.model_validate(replay.response_body), True

    booking = db.scalar(select(Booking).where(Booking.id == payload.booking_id).with_for_update())
    if booking is None:
        raise NotFoundError("Booking not found.")

    payment = Payment(
        hotel_id=booking.hotel_id,
        booking_id=booking.id,
        payment_type=PaymentType.PAYMENT,
        method=payload.method,
        status=PaymentStatus.RECORDED,
        amount=quantize_money(payload.amount),
        reference_code=payload.reference_code.strip() if payload.reference_code else None,
        notes=payload.notes,
        idempotency_key=key,
        recorded_by_id=actor.user_id,
        occurred_at=utc_now(),
    )
    db.add(payment)
    db.flush()

    response = PaymentResponse.model_validate(payment)
    record_audit(
        db,
        actor_id=actor.user_id,
        action="payment.recorded",
        target_type="payment",
        target_id=payment.id,
        new_values={
            "booking_id": booking.id,
            "payment_type": payment.payment_type,
            "method": payment.method,
            "amount": payment.amount,
            "reference_code": payment.reference_code,
        },
    )
    if key is not None:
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
    return response, False


def _create_offset_entry(
    db: Session,
    *,
    original_payment_id: uuid.UUID,
    entry_type: PaymentType,
    payload: RefundOrReversalCreate,
    actor: AuthenticatedActor,
    idempotency_key: str | None,
) -> tuple[PaymentResponse, bool]:
    key = _clean_idempotency_key(idempotency_key)
    scope = f"payment:{entry_type.value}"
    req_hash = compute_request_hash(
        {
            "original_payment_id": str(original_payment_id),
            **payload.model_dump(mode="json"),
        }
    )

    if key is not None:
        replay = _lookup_idempotency(db, scope=scope, key=key, request_hash=req_hash)
        if replay is not None:
            return PaymentResponse.model_validate(replay.response_body), True

    original = db.scalar(select(Payment).where(Payment.id == original_payment_id).with_for_update())
    if original is None:
        raise NotFoundError("Original payment not found.")
    if original.payment_type != PaymentType.PAYMENT:
        raise ConflictError("Only recorded incoming payments can be refunded or reversed.")

    already_offset = db.scalars(
        select(Payment.amount).where(
            Payment.related_payment_id == original.id,
            Payment.payment_type.in_((PaymentType.REFUND, PaymentType.REVERSAL)),
        )
    ).all()
    total_offset = sum(already_offset, start=ZERO_MONEY)
    remaining_refundable = quantize_money(original.amount - total_offset)
    if remaining_refundable <= ZERO_MONEY:
        raise ConflictError("This payment has already been fully refunded or reversed.")

    target_amount = (
        remaining_refundable if payload.amount is None else quantize_money(payload.amount)
    )
    if entry_type == PaymentType.REVERSAL and target_amount != remaining_refundable:
        raise BadRequestError(
            "A reversal must equal the remaining unreversed amount of the payment."
        )
    if target_amount > remaining_refundable:
        raise ConflictError(
            f"Requested {entry_type.value} amount ({target_amount}) exceeds "
            f"remaining refundable balance ({remaining_refundable})."
        )

    entry = Payment(
        hotel_id=original.hotel_id,
        booking_id=original.booking_id,
        payment_type=entry_type,
        method=payload.method or original.method,
        status=PaymentStatus.RECORDED,
        amount=Decimal(target_amount),
        reference_code=payload.reference_code.strip() if payload.reference_code else None,
        related_payment_id=original.id,
        reason=payload.reason.strip(),
        notes=payload.notes,
        idempotency_key=key,
        recorded_by_id=actor.user_id,
        approved_by_id=actor.user_id,
        occurred_at=utc_now(),
    )
    db.add(entry)
    db.flush()

    response = PaymentResponse.model_validate(entry)
    record_audit(
        db,
        actor_id=actor.user_id,
        action=f"payment.{entry_type.value}",
        target_type="payment",
        target_id=entry.id,
        new_values={
            "booking_id": original.booking_id,
            "related_payment_id": original.id,
            "payment_type": entry.payment_type,
            "method": entry.method,
            "amount": entry.amount,
            "reason": entry.reason,
        },
    )
    if key is not None:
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
    return response, False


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
