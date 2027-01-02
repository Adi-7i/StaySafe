"""Pydantic schemas for immutable payments, adjustments, balances, history & reconciliation."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from stayeasy.core.constants import (
    AdjustmentType,
    DerivedPaymentStatus,
    PaymentMethod,
    PaymentRecordSource,
    PaymentStatus,
    PaymentType,
)
from stayeasy.core.money import ZERO_MONEY, ExactMoneyDecimal
from stayeasy.core.text import require_text


class PaymentEntryCreate(BaseModel):
    """Reservation-scoped payment receipt input (no card/CVV/UPI PIN fields allowed)."""

    method: PaymentMethod
    amount: ExactMoneyDecimal = Field(gt=Decimal("0.00"))
    reference_code: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=1000)


class PaymentCreate(PaymentEntryCreate):
    """Legacy /payments creation input preserving booking_id in body."""

    booking_id: uuid.UUID


class RefundOrReversalCreate(BaseModel):
    method: PaymentMethod | None = None
    amount: ExactMoneyDecimal | None = Field(default=None, gt=Decimal("0.00"))
    reason: str = Field(min_length=2, max_length=500)
    reference_code: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("reason")
    @classmethod
    def check_text(cls, value: str | None) -> str | None:
        return require_text(value)


class DiscountCreate(BaseModel):
    amount: ExactMoneyDecimal = Field(gt=Decimal("0.00"))
    reason: str = Field(min_length=2, max_length=500)
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("reason")
    @classmethod
    def check_text(cls, value: str | None) -> str | None:
        return require_text(value)


class ChargeAdjustmentCreate(BaseModel):
    amount: ExactMoneyDecimal = Field(gt=Decimal("0.00"))
    reason: str = Field(min_length=2, max_length=500)
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("reason")
    @classmethod
    def check_text(cls, value: str | None) -> str | None:
        return require_text(value)


class PaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    booking_id: uuid.UUID
    payment_type: PaymentType
    method: PaymentMethod
    status: PaymentStatus
    amount: Decimal
    reference_code: str | None
    related_payment_id: uuid.UUID | None
    reason: str | None
    notes: str | None
    idempotency_key: str | None
    recorded_by_id: uuid.UUID | None
    approved_by_id: uuid.UUID | None
    occurred_at: datetime
    # Phase 09 metadata with backward-compatible defaults for existing tests/clients
    receipt_reference: str | None = None
    stay_id: uuid.UUID | None = None
    currency_code: str = "INR"
    entry_source: PaymentRecordSource = PaymentRecordSource.MANUAL_RECORD
    created_at: datetime | None = None


class FinancialAdjustmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    adjustment_reference: str
    booking_id: uuid.UUID
    stay_id: uuid.UUID | None
    adjustment_type: AdjustmentType
    amount: Decimal
    currency_code: str
    original_net_payable: Decimal
    resulting_net_payable: Decimal
    reason: str
    notes: str | None
    idempotency_key: str | None
    applied_by_id: uuid.UUID | None
    approved_by_id: uuid.UUID | None
    occurred_at: datetime
    created_at: datetime


class BookingBalanceResponse(BaseModel):
    booking_id: uuid.UUID
    currency_code: str = "INR"
    gross_amount: Decimal = ZERO_MONEY
    total_discounts: Decimal = ZERO_MONEY
    total_charge_adjustments: Decimal = ZERO_MONEY
    net_payable: Decimal = ZERO_MONEY
    expected_amount: Decimal
    total_paid: Decimal
    total_receipts: Decimal = ZERO_MONEY
    total_refunds: Decimal = ZERO_MONEY
    total_reversals: Decimal = ZERO_MONEY
    total_refunded: Decimal
    net_paid: Decimal
    net_received: Decimal = ZERO_MONEY
    outstanding_balance: Decimal
    payment_status: DerivedPaymentStatus = DerivedPaymentStatus.UNPAID
    payments: list[PaymentResponse] = Field(default_factory=list)
    adjustments: list[FinancialAdjustmentResponse] = Field(default_factory=list)


class FinancialHistoryItem(BaseModel):
    id: uuid.UUID
    entry_kind: Literal["payment", "refund", "reversal", "discount", "charge_adjustment"]
    reference: str
    amount: Decimal
    currency_code: str
    method: PaymentMethod | None = None
    related_payment_id: uuid.UUID | None = None
    reason: str | None = None
    entry_source: PaymentRecordSource | None = None
    actor_id: uuid.UUID | None = None
    approved_by_id: uuid.UUID | None = None
    occurred_at: datetime


class FinancialHistoryResponse(BaseModel):
    booking_id: uuid.UUID
    balance: BookingBalanceResponse
    total: int
    limit: int
    offset: int
    items: list[FinancialHistoryItem]


class FinancialReconciliationResponse(BaseModel):
    booking_id: uuid.UUID
    currency_code: str
    is_consistent: bool
    anomalies: list[str]
    gross_amount: Decimal
    total_discounts: Decimal
    total_charge_adjustments: Decimal
    net_payable: Decimal
    total_receipts: Decimal
    total_refunds: Decimal
    total_reversals: Decimal
    net_received: Decimal
    outstanding_balance: Decimal
    payment_status: DerivedPaymentStatus
    payments_count: int
    adjustments_count: int
