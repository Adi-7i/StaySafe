"""Exact monetary requests and safe responses for the banquet ledger."""

import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from stayeasy.core.constants import DerivedPaymentStatus, PaymentRecordSource
from stayeasy.core.money import ExactMoneyDecimal
from stayeasy.modules.banquet.financial_models import BanquetPaymentMethod, EntryKind
from stayeasy.modules.banquet.models import ChargingBasis
from stayeasy.modules.banquet.scheduling import OffsetTimestamp
from stayeasy.modules.banquet.schemas import RequestModel

Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
PositiveMoney = Annotated[ExactMoneyDecimal, Field(gt=0)]
NonnegativeMoney = Annotated[ExactMoneyDecimal, Field(ge=0)]
Settlement = Literal["unknown"] | DerivedPaymentStatus

_CREDENTIAL_LABEL = re.compile(
    r"\b(?:cvv2?|cvc2?|pin|otp|passcode|password|card[ _-]*number|"
    r"(?:bank[ _-]*)?account[ _-]*number|security[ _-]*code)\b",
    re.IGNORECASE,
)
_LONG_DIGIT_SEQUENCE = re.compile(r"\d(?:[ ._-]*\d){12,}")


def _safe_evidence(value: str) -> str:
    if _CREDENTIAL_LABEL.search(value) or _LONG_DIGIT_SEQUENCE.search(value):
        raise ValueError("Use a transaction or agreement reference without payment credentials.")
    return value


def _safe_transaction_reference(value: str) -> str:
    if value.isdecimal() and len(value) < 10:
        raise ValueError("Use a transaction reference instead of a short numeric code.")
    return _safe_evidence(value)


def _plausible_transaction_time(value: datetime) -> datetime:
    # Ledger entries are permanent, so reject dates that cannot be read back reliably.
    if value.year < 1900:
        raise ValueError("The transaction timestamp must be in 1900 or later.")
    return value


FinancialReason = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
    AfterValidator(_safe_evidence),
]
FinancialDescription = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=150),
    AfterValidator(_safe_evidence),
]
TransactionReference = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{5,95}$"),
    AfterValidator(_safe_transaction_reference),
]


class CurrencyRequest(RequestModel):
    currency_code: Currency


class HallChargeRequest(CurrencyRequest):
    amount: NonnegativeMoney
    reason: FinancialReason


class AdditionalChargeRequest(CurrencyRequest):
    description: FinancialDescription
    unit_price: PositiveMoney
    quantity: Annotated[int, Field(strict=True, ge=1, le=2147483647)] = 1
    reason: FinancialReason


class ChargeAdjustmentRequest(CurrencyRequest):
    related_id: uuid.UUID
    amount: ExactMoneyDecimal
    reason: FinancialReason


class DiscountRequest(CurrencyRequest):
    amount: PositiveMoney
    reason: FinancialReason


class PaymentRequest(CurrencyRequest):
    amount: PositiveMoney
    method: BanquetPaymentMethod
    occurred_at: Annotated[OffsetTimestamp, AfterValidator(_plausible_transaction_time)]
    external_reference: TransactionReference | None = None


class RefundRequest(PaymentRequest):
    reason: FinancialReason


class ReversalRequest(RequestModel):
    reason: FinancialReason


class DueDateRequest(RequestModel):
    due_date: date | None
    reason: FinancialReason


class FinancialBalance(BaseModel):
    booking_id: uuid.UUID
    account_id: uuid.UUID | None
    currency_code: str
    due_date: date | None = None
    overdue: bool | None = None
    hall_charge: Decimal | None
    additional_charges: Decimal
    gross_charges: Decimal | None
    discounts: Decimal
    charge_adjustments: Decimal
    net_payable: Decimal | None
    gross_receipts: Decimal
    refunds: Decimal
    reversals: Decimal
    net_received: Decimal
    outstanding_balance: Decimal | None
    customer_credit: Decimal | None
    settlement: Settlement


class FinancialEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    account_id: uuid.UUID
    currency_code: str
    kind: EntryKind
    amount: Decimal
    occurred_at: datetime
    recorded_at: datetime
    recorded_by_id: uuid.UUID
    approved_by_id: uuid.UUID | None
    reason: str | None
    description: str | None
    quantity: int | None
    unit_price: Decimal | None
    related_id: uuid.UUID | None
    receipt_reference: str | None
    method: BanquetPaymentMethod | None
    external_reference: str | None
    rate_id: uuid.UUID | None
    rate_basis: ChargingBasis | None
    agreed_rate: Decimal | None
    rate_agreed_at: datetime | None
    payable_before: Decimal | None
    payable_after: Decimal | None
    due_date: date | None
    source: PaymentRecordSource | None


class FinancialMutation(BaseModel):
    entry: FinancialEntry
    balance: FinancialBalance


class ReconciliationIssue(BaseModel):
    code: str
    entry_id: uuid.UUID | None = None


class FinancialReconciliation(BaseModel):
    balance: FinancialBalance
    entries_checked: int
    reconciled: bool
    issues: list[ReconciliationIssue]
