"""HTTP routes for payment ledger, idempotency, refunds, reversals, and balances."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Response, status

from stayeasy.api.deps import DbSession, require_permissions
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.payments.schemas import (
    BookingBalanceResponse,
    PaymentCreate,
    PaymentResponse,
    RefundOrReversalCreate,
)
from stayeasy.modules.payments.service import (
    get_booking_balance,
    record_payment,
    record_refund,
    record_reversal,
)

router = APIRouter(tags=["Payments"])


@router.get(
    "/bookings/{booking_id}/balance",
    response_model=BookingBalanceResponse,
    summary="Get booking expected amount, payment history, and outstanding balance",
)
def read_booking_balance(
    booking_id: uuid.UUID,
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.PAYMENTS_VIEW))],
) -> BookingBalanceResponse:
    return get_booking_balance(db, booking_id)


@router.post(
    "/payments",
    response_model=PaymentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record a payment (retry-safe with Idempotency-Key)",
)
def create_payment(
    payload: PaymentCreate,
    response: Response,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.PAYMENTS_RECORD))],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> PaymentResponse:
    payment, replayed = record_payment(
        db,
        payload=payload,
        actor=actor,
        idempotency_key=idempotency_key,
    )
    if replayed:
        response.status_code = status.HTTP_200_OK
        response.headers["X-Idempotency-Replayed"] = "true"
    return payment


@router.post(
    "/payments/{payment_id}/refund",
    response_model=PaymentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record an authorized refund (retry-safe with Idempotency-Key)",
)
def refund_payment(
    payment_id: uuid.UUID,
    payload: RefundOrReversalCreate,
    response: Response,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.PAYMENTS_REFUND))],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> PaymentResponse:
    entry, replayed = record_refund(
        db,
        original_payment_id=payment_id,
        payload=payload,
        actor=actor,
        idempotency_key=idempotency_key,
    )
    if replayed:
        response.status_code = status.HTTP_200_OK
        response.headers["X-Idempotency-Replayed"] = "true"
    return entry


@router.post(
    "/payments/{payment_id}/reverse",
    response_model=PaymentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record an authorized reversal (retry-safe with Idempotency-Key)",
)
def reverse_payment(
    payment_id: uuid.UUID,
    payload: RefundOrReversalCreate,
    response: Response,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.PAYMENTS_REVERSE))],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> PaymentResponse:
    entry, replayed = record_reversal(
        db,
        original_payment_id=payment_id,
        payload=payload,
        actor=actor,
        idempotency_key=idempotency_key,
    )
    if replayed:
        response.status_code = status.HTTP_200_OK
        response.headers["X-Idempotency-Replayed"] = "true"
    return entry
