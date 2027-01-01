"""Versioned banquet financial endpoints and domain-specific permissions."""

import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel

from stayeasy.api.deps import DbSession, require_permissions
from stayeasy.core.pagination import PageParams, PageResponse
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.banquet import financial_reconciliation, financials
from stayeasy.modules.banquet.financial_schemas import (
    AdditionalChargeRequest,
    ChargeAdjustmentRequest,
    DiscountRequest,
    DueDateRequest,
    FinancialBalance,
    FinancialEntry,
    FinancialMutation,
    FinancialReconciliation,
    HallChargeRequest,
    PaymentRequest,
    RefundRequest,
    ReversalRequest,
)
from stayeasy.modules.banquet.mutations import IdempotencyKey, perform_mutation

router = APIRouter(prefix="/banquet", tags=["Banquet financials"])
_BOOKING = "/bookings/{booking_id}"
_PAYMENT = "/payments/{payment_id}"
_CREATED = status.HTTP_201_CREATED

ReadBalance = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_FINANCIAL_READ))
]
ReadHistory = Annotated[
    AuthenticatedActor,
    Depends(
        require_permissions(
            Permission.BANQUET_FINANCIAL_READ,
            Permission.BANQUET_FINANCIAL_HISTORY_READ,
            Permission.BANQUET_PAYMENTS_HISTORY_READ,
        )
    ),
]
ReadCharges = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_FINANCIAL_HISTORY_READ))
]
ReadPayments = Annotated[
    AuthenticatedActor, Depends(require_permissions(Permission.BANQUET_PAYMENTS_HISTORY_READ))
]
ManageCharges = Annotated[
    AuthenticatedActor,
    Depends(
        require_permissions(Permission.BANQUET_FINANCIAL_READ, Permission.BANQUET_CHARGES_MANAGE)
    ),
]
RecordPayment = Annotated[
    AuthenticatedActor,
    Depends(
        require_permissions(Permission.BANQUET_FINANCIAL_READ, Permission.BANQUET_PAYMENTS_RECORD)
    ),
]
ApplyDiscount = Annotated[
    AuthenticatedActor,
    Depends(
        require_permissions(Permission.BANQUET_FINANCIAL_READ, Permission.BANQUET_DISCOUNTS_APPLY)
    ),
]
AdjustCharge = Annotated[
    AuthenticatedActor,
    Depends(
        require_permissions(Permission.BANQUET_FINANCIAL_READ, Permission.BANQUET_FINANCIAL_ADJUST)
    ),
]
RecordRefund = Annotated[
    AuthenticatedActor,
    Depends(
        require_permissions(Permission.BANQUET_FINANCIAL_READ, Permission.BANQUET_REFUNDS_RECORD)
    ),
]
ReversePayment = Annotated[
    AuthenticatedActor,
    Depends(
        require_permissions(Permission.BANQUET_FINANCIAL_READ, Permission.BANQUET_PAYMENTS_REVERSE)
    ),
]
ManageDueDate = Annotated[
    AuthenticatedActor,
    Depends(
        require_permissions(
            Permission.BANQUET_FINANCIAL_READ, Permission.BANQUET_FINANCIAL_DUE_DATE
        )
    ),
]
Reconcile = Annotated[
    AuthenticatedActor,
    Depends(
        require_permissions(
            Permission.BANQUET_FINANCIAL_READ,
            Permission.BANQUET_FINANCIAL_RECONCILE,
        )
    ),
]
Page = Annotated[PageParams, Query()]


def _create(
    db: DbSession,
    actor: AuthenticatedActor,
    key: str,
    operation: str,
    target_id: uuid.UUID,
    payload: BaseModel,
    action: Callable[[], FinancialMutation],
) -> FinancialMutation:
    return perform_mutation(
        db,
        actor,
        key,
        f"finance:{operation}",
        target_id,
        payload,
        FinancialMutation,
        action,
        response_status=_CREATED,
    )


@router.get(_BOOKING + "/balance", summary="Read authoritative banquet settlement")
def get_balance(db: DbSession, _actor: ReadBalance, booking_id: uuid.UUID) -> FinancialBalance:
    return financials.get_balance(db, booking_id)


@router.get(_BOOKING + "/financial-history", summary="Read the banquet financial ledger")
def history(
    db: DbSession,
    _actor: ReadHistory,
    booking_id: uuid.UUID,
    page: Page,
) -> PageResponse[FinancialEntry]:
    return financials.entry_page(db, booking_id, page)


@router.get(_BOOKING + "/charges", summary="Read the original hall and additional charges")
def charges(
    db: DbSession,
    _actor: ReadCharges,
    booking_id: uuid.UUID,
    page: Page,
) -> PageResponse[FinancialEntry]:
    return financials.entry_page(db, booking_id, page, kinds=financials.CHARGE_KINDS)


@router.post(_BOOKING + "/hall-charge", status_code=_CREATED, summary="Post the agreed hall total")
def post_hall_charge(
    db: DbSession,
    actor: ManageCharges,
    booking_id: uuid.UUID,
    payload: HallChargeRequest,
    key: IdempotencyKey,
) -> FinancialMutation:
    return _create(
        db,
        actor,
        key,
        "hall-charge",
        booking_id,
        payload,
        lambda: financials.post_hall_charge(db, booking_id, payload, actor),
    )


@router.post(
    _BOOKING + "/charges", status_code=_CREATED, summary="Post an agreed additional charge"
)
def add_charge(
    db: DbSession,
    actor: ManageCharges,
    booking_id: uuid.UUID,
    payload: AdditionalChargeRequest,
    key: IdempotencyKey,
) -> FinancialMutation:
    return _create(
        db,
        actor,
        key,
        "charge",
        booking_id,
        payload,
        lambda: financials.add_charge(db, booking_id, payload, actor),
    )


@router.post(
    _BOOKING + "/discounts", status_code=_CREATED, summary="Approve and apply a fixed discount"
)
def apply_discount(
    db: DbSession,
    actor: ApplyDiscount,
    booking_id: uuid.UUID,
    payload: DiscountRequest,
    key: IdempotencyKey,
) -> FinancialMutation:
    return _create(
        db,
        actor,
        key,
        "discount",
        booking_id,
        payload,
        lambda: financials.apply_discount(db, booking_id, payload, actor),
    )


@router.post(
    _BOOKING + "/adjustments", status_code=_CREATED, summary="Post a linked charge correction"
)
def adjust_charge(
    db: DbSession,
    actor: AdjustCharge,
    booking_id: uuid.UUID,
    payload: ChargeAdjustmentRequest,
    key: IdempotencyKey,
) -> FinancialMutation:
    return _create(
        db,
        actor,
        key,
        "adjustment",
        booking_id,
        payload,
        lambda: financials.adjust_charge(db, booking_id, payload, actor),
    )


@router.post(
    _BOOKING + "/due-date", status_code=_CREATED, summary="Record or clear an agreed due date"
)
def set_due_date(
    db: DbSession,
    actor: ManageDueDate,
    booking_id: uuid.UUID,
    payload: DueDateRequest,
    key: IdempotencyKey,
) -> FinancialMutation:
    return _create(
        db,
        actor,
        key,
        "due-date",
        booking_id,
        payload,
        lambda: financials.set_due_date(db, booking_id, payload, actor),
    )


@router.get(_BOOKING + "/payments", summary="Read receipts, completed refunds and reversals")
def payments(
    db: DbSession,
    _actor: ReadPayments,
    booking_id: uuid.UUID,
    page: Page,
) -> PageResponse[FinancialEntry]:
    return financials.entry_page(db, booking_id, page, kinds=financials.PAYMENT_KINDS)


@router.post(_BOOKING + "/payments", status_code=_CREATED, summary="Record money received by staff")
def record_payment(
    db: DbSession,
    actor: RecordPayment,
    booking_id: uuid.UUID,
    payload: PaymentRequest,
    key: IdempotencyKey,
) -> FinancialMutation:
    return _create(
        db,
        actor,
        key,
        "receipt",
        booking_id,
        payload,
        lambda: financials.record_payment(db, booking_id, payload, actor),
    )


@router.get(_PAYMENT, summary="Read a banquet receipt")
def get_payment(db: DbSession, _actor: ReadPayments, payment_id: uuid.UUID) -> FinancialEntry:
    receipt, _ = financials.get_receipt(db, payment_id)
    return financials.entry_response(receipt)


@router.post(_PAYMENT + "/refund", status_code=_CREATED, summary="Record money actually returned")
def refund(
    db: DbSession,
    actor: RecordRefund,
    payment_id: uuid.UUID,
    payload: RefundRequest,
    key: IdempotencyKey,
) -> FinancialMutation:
    return _create(
        db,
        actor,
        key,
        "refund",
        payment_id,
        payload,
        lambda: financials.refund_payment(db, payment_id, payload, actor),
    )


@router.post(
    _PAYMENT + "/reverse", status_code=_CREATED, summary="Reverse an incorrectly recorded receipt"
)
def reverse(
    db: DbSession,
    actor: ReversePayment,
    payment_id: uuid.UUID,
    payload: ReversalRequest,
    key: IdempotencyKey,
) -> FinancialMutation:
    return _create(
        db,
        actor,
        key,
        "reversal",
        payment_id,
        payload,
        lambda: financials.reverse_payment(db, payment_id, payload.reason, actor),
    )


@router.get(_BOOKING + "/reconciliation", summary="Check internal ledger and audit consistency")
def reconcile(
    db: DbSession,
    _actor: Reconcile,
    booking_id: uuid.UUID,
) -> FinancialReconciliation:
    return financial_reconciliation.reconcile(db, booking_id)
