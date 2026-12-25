"""HTTP routes for Phase 09 immutable payment ledger, adjustments, balances & reconciliation."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Response, status

from stayeasy.api.deps import DbSession, require_permissions
from stayeasy.core.pagination import PageResponse
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.payments.schemas import (
    BookingBalanceResponse,
    ChargeAdjustmentCreate,
    DiscountCreate,
    FinancialAdjustmentResponse,
    FinancialHistoryResponse,
    FinancialReconciliationResponse,
    PaymentCreate,
    PaymentEntryCreate,
    PaymentResponse,
    RefundOrReversalCreate,
)
from stayeasy.modules.payments.service import (
    apply_charge_adjustment,
    apply_discount,
    get_booking_balance,
    get_financial_history,
    get_payment,
    get_stay_balance,
    list_booking_payments,
    reconcile_booking_finances,
    record_payment,
    record_refund,
    record_reversal,
)

router = APIRouter(tags=["Payments"])


@router.get(
    "/reservations/{booking_id}/balance",
    response_model=BookingBalanceResponse,
    summary="Get authoritative reservation balance and derived payment status",
)
@router.get(
    "/bookings/{booking_id}/balance",
    response_model=BookingBalanceResponse,
    summary="Get booking expected amount, payment history, and outstanding balance (alias)",
)
def read_booking_balance(
    booking_id: uuid.UUID,
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.PAYMENTS_READ))],
) -> BookingBalanceResponse:
    return get_booking_balance(db, booking_id)


@router.get(
    "/stays/{stay_id}/balance",
    response_model=BookingBalanceResponse,
    summary="Get authoritative balance for an active or completed stay",
)
def read_stay_balance(
    stay_id: uuid.UUID,
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.PAYMENTS_READ))],
) -> BookingBalanceResponse:
    return get_stay_balance(db, stay_id)


@router.post(
    "/reservations/{booking_id}/payments",
    response_model=PaymentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record advance or partial payment for reservation (retry-safe with Idempotency-Key)",
)
def create_reservation_payment(
    booking_id: uuid.UUID,
    payload: PaymentEntryCreate,
    response: Response,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.PAYMENTS_RECORD))],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> PaymentResponse:
    payment, replayed = record_payment(
        db,
        payload=PaymentCreate(booking_id=booking_id, **payload.model_dump()),
        actor=actor,
        idempotency_key=idempotency_key,
    )
    if replayed:
        response.status_code = status.HTTP_200_OK
        response.headers["X-Idempotency-Replayed"] = "true"
    return payment


@router.get(
    "/reservations/{booking_id}/payments",
    response_model=PageResponse[PaymentResponse],
    summary="List paginated payment ledger entries for a reservation",
)
def read_reservation_payments(
    booking_id: uuid.UUID,
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.PAYMENTS_READ))],
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> PageResponse[PaymentResponse]:
    items, total = list_booking_payments(db, booking_id, limit=limit, offset=offset)
    return PageResponse(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/payments/{payment_id}",
    response_model=PaymentResponse,
    summary="Get a single immutable payment ledger entry",
)
def read_payment_detail(
    payment_id: uuid.UUID,
    db: DbSession,
    _actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.PAYMENTS_READ))],
) -> PaymentResponse:
    return get_payment(db, payment_id)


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


@router.post(
    "/reservations/{booking_id}/discounts",
    response_model=FinancialAdjustmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Apply an authorized discount (separate from received payments)",
)
def create_discount(
    booking_id: uuid.UUID,
    payload: DiscountCreate,
    response: Response,
    db: DbSession,
    actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.PAYMENTS_DISCOUNT_APPLY))
    ],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> FinancialAdjustmentResponse:
    adj, replayed = apply_discount(
        db,
        booking_id=booking_id,
        payload=payload,
        actor=actor,
        idempotency_key=idempotency_key,
    )
    if replayed:
        response.status_code = status.HTTP_200_OK
        response.headers["X-Idempotency-Replayed"] = "true"
    return adj


@router.post(
    "/reservations/{booking_id}/adjustments",
    response_model=FinancialAdjustmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Apply an authorized charge adjustment",
)
def create_charge_adjustment(
    booking_id: uuid.UUID,
    payload: ChargeAdjustmentCreate,
    response: Response,
    db: DbSession,
    actor: Annotated[AuthenticatedActor, Depends(require_permissions(Permission.PAYMENTS_ADJUST))],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> FinancialAdjustmentResponse:
    adj, replayed = apply_charge_adjustment(
        db,
        booking_id=booking_id,
        payload=payload,
        actor=actor,
        idempotency_key=idempotency_key,
    )
    if replayed:
        response.status_code = status.HTTP_200_OK
        response.headers["X-Idempotency-Replayed"] = "true"
    return adj


@router.get(
    "/reservations/{booking_id}/financial-history",
    response_model=FinancialHistoryResponse,
    summary="Chronological financial history combining receipts, refunds, reversals & adjustments",
)
def read_financial_history(
    booking_id: uuid.UUID,
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.PAYMENTS_HISTORY_READ))
    ],
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> FinancialHistoryResponse:
    return get_financial_history(db, booking_id=booking_id, limit=limit, offset=offset)


@router.get(
    "/reservations/{booking_id}/reconcile",
    response_model=FinancialReconciliationResponse,
    summary="Run read-only internal financial consistency reconciliation for a reservation",
)
def reconcile_reservation_route(
    booking_id: uuid.UUID,
    db: DbSession,
    _actor: Annotated[
        AuthenticatedActor, Depends(require_permissions(Permission.PAYMENTS_RECONCILE))
    ],
) -> FinancialReconciliationResponse:
    return reconcile_booking_finances(db, booking_id=booking_id)
