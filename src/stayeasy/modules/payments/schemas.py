"""Pydantic schemas for payment recording, refunds, reversals, and balances."""

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from stayeasy.core.constants import PaymentMethod, PaymentStatus, PaymentType
from stayeasy.core.money import MoneyDecimal


class PaymentCreate(BaseModel):
    booking_id: uuid.UUID
    method: PaymentMethod
    amount: MoneyDecimal = Field(gt=Decimal("0.00"))
    reference_code: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=1000)


class RefundOrReversalCreate(BaseModel):
    method: PaymentMethod | None = None
    amount: MoneyDecimal | None = Field(default=None, gt=Decimal("0.00"))
    reason: str = Field(min_length=2, max_length=500)
    reference_code: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=1000)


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


class BookingBalanceResponse(BaseModel):
    booking_id: uuid.UUID
    expected_amount: Decimal
    total_paid: Decimal
    total_refunded: Decimal
    net_paid: Decimal
    outstanding_balance: Decimal
    payments: list[PaymentResponse] = Field(default_factory=list)
