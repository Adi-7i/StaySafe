"""ORM models for immutable payment ledger, adjustments, and idempotency records."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from stayeasy.core.constants import (
    AdjustmentType,
    PaymentMethod,
    PaymentRecordSource,
    PaymentStatus,
    PaymentType,
)
from stayeasy.core.database import Base, UUIDPrimaryKeyMixin, str_enum_type
from stayeasy.core.time import utc_now


class Payment(Base, UUIDPrimaryKeyMixin):
    """Immutable financial ledger entry (Decimal NUMERIC(12, 2); never floats).

    No full card numbers, CVVs, UPI PINs, or bank credentials are ever stored.
    """

    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="payment_amount_positive"),
        CheckConstraint("currency_code ~ '^[A-Z]{3}$'", name="payment_currency_iso3"),
        CheckConstraint(
            "payment_type = 'payment' OR related_payment_id IS NOT NULL",
            name="offset_requires_original",
        ),
        Index("ix_payments_booking_occurred", "booking_id", "occurred_at"),
    )

    receipt_reference: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    hotel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("hotels.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    booking_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("bookings.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    stay_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("stays.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    payment_type: Mapped[PaymentType] = mapped_column(
        str_enum_type(PaymentType, name="payment_type", length=24),
        nullable=False,
        default=PaymentType.PAYMENT,
    )
    method: Mapped[PaymentMethod] = mapped_column(
        str_enum_type(PaymentMethod, name="payment_method", length=24),
        nullable=False,
    )
    status: Mapped[PaymentStatus] = mapped_column(
        str_enum_type(PaymentStatus, name="payment_status", length=24),
        nullable=False,
        default=PaymentStatus.RECORDED,
    )
    entry_source: Mapped[PaymentRecordSource] = mapped_column(
        str_enum_type(PaymentRecordSource, name="payment_record_source", length=24),
        nullable=False,
        default=PaymentRecordSource.MANUAL_RECORD,
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    reference_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    related_payment_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("payments.id", ondelete="RESTRICT"),
        nullable=True,
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    recorded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class FinancialAdjustment(Base, UUIDPrimaryKeyMixin):
    """Immutable discount or charge adjustment separate from payment receipts."""

    __tablename__ = "financial_adjustments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="adjustment_amount_positive"),
        CheckConstraint("currency_code ~ '^[A-Z]{3}$'", name="adjustment_currency_iso3"),
        CheckConstraint(
            "original_net_payable >= 0 AND resulting_net_payable >= 0",
            name="adjustment_resulting_non_negative",
        ),
        Index("ix_financial_adjustments_booking_occurred", "booking_id", "occurred_at"),
    )

    adjustment_reference: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    hotel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("hotels.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    booking_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("bookings.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    stay_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("stays.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    adjustment_type: Mapped[AdjustmentType] = mapped_column(
        str_enum_type(AdjustmentType, name="adjustment_type", length=24),
        nullable=False,
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    original_net_payable: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    resulting_net_payable: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    applied_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class IdempotencyRecord(Base, UUIDPrimaryKeyMixin):
    """Stores canonical request hash and response for retry-safe mutations."""

    __tablename__ = "idempotency_records"
    __table_args__ = (UniqueConstraint("scope", "key", name="uq_idempotency_scope_key"),)

    scope: Mapped[str] = mapped_column(String(64), nullable=False)
    key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    response_status: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("staff_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
