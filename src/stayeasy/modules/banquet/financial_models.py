"""Immutable financial accounts and entries owned by banquet bookings."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from stayeasy.core.constants import PaymentRecordSource
from stayeasy.core.database import Base, UUIDPrimaryKeyMixin, str_enum_type
from stayeasy.modules.banquet.models import ChargingBasis

FINANCIAL_AUDIT_TARGET = "banquet_financial_account"


class EntryKind(StrEnum):
    HALL_CHARGE = "hall_charge"
    ADDITIONAL_CHARGE = "additional_charge"
    DISCOUNT = "discount"
    CHARGE_ADJUSTMENT = "charge_adjustment"
    PAYMENT = "payment"
    REFUND = "refund"
    REVERSAL = "reversal"
    DUE_DATE = "due_date"


class BanquetPaymentMethod(StrEnum):
    CASH = "cash"
    UPI = "upi"
    CARD = "card"
    BANK_TRANSFER = "bank_transfer"


class BanquetFinancialAccount(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "banquet_financial_accounts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["booking_id", "hotel_id", "customer_id"],
            ["banquet_bookings.id", "banquet_bookings.hotel_id", "banquet_bookings.customer_id"],
            name="fk_banquet_financial_booking_owner",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["hotel_id", "currency_code"],
            ["hotels.id", "hotels.currency_code"],
            name="fk_banquet_financial_property_currency",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "currency_code", name="uq_banquet_financial_account_currency"),
    )

    booking_id: Mapped[uuid.UUID] = mapped_column(Uuid, unique=True)
    hotel_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    currency_code: Mapped[str] = mapped_column(String(3))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_by_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("staff_users.id", ondelete="RESTRICT")
    )


class BanquetFinancialEntry(Base, UUIDPrimaryKeyMixin):
    """Typed entries share one history. References are constrained by account and kind."""

    __tablename__ = "banquet_financial_entries"
    __table_args__ = (
        ForeignKeyConstraint(
            ["account_id", "currency_code"],
            ["banquet_financial_accounts.id", "banquet_financial_accounts.currency_code"],
            name="fk_banquet_entry_account_currency",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "account_id", "kind", name="uq_banquet_entry_account_kind"),
        ForeignKeyConstraint(
            ["related_id", "account_id", "related_kind"],
            [
                "banquet_financial_entries.id",
                "banquet_financial_entries.account_id",
                "banquet_financial_entries.kind",
            ],
            name="fk_banquet_entry_related",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["rate_id", "hotel_id"],
            ["banquet_hall_rates.id", "banquet_hall_rates.hotel_id"],
            name="fk_banquet_entry_rate_property",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "kind IN ('hall_charge','additional_charge','discount','charge_adjustment',"
            "'payment','refund','reversal','due_date') AND "
            "amount > -10000000000 AND amount < 10000000000 AND "
            "CASE kind WHEN 'hall_charge' THEN amount >= 0 WHEN 'due_date' THEN amount = 0 "
            "WHEN 'charge_adjustment' THEN amount <> 0 ELSE amount > 0 END",
            name="kind_amount_valid",
        ),
        CheckConstraint(
            "isfinite(recorded_at) AND isfinite(occurred_at) AND occurred_at <= recorded_at "
            "AND (due_date IS NULL OR (kind = 'due_date' AND isfinite(due_date))) "
            "AND ((kind = 'payment' AND reason IS NULL) OR "
            " (kind <> 'payment' AND reason IS NOT NULL AND length(btrim(reason)) > 0))",
            name="evidence_valid",
        ),
        CheckConstraint(
            "CASE WHEN kind IN ('refund','reversal') THEN "
            " related_id IS NOT NULL AND related_kind IS NOT DISTINCT FROM 'payment' "
            "WHEN kind = 'charge_adjustment' THEN related_id IS NOT NULL "
            " AND related_kind IS NOT NULL "
            " AND related_kind IN ('hall_charge','additional_charge','discount') "
            "ELSE related_id IS NULL AND related_kind IS NULL END AND "
            "(related_id IS NULL OR related_id <> id)",
            name="related_valid",
        ),
        CheckConstraint(
            "CASE WHEN kind = 'payment' THEN receipt_reference IS NOT NULL "
            " AND receipt_reference ~ '^BPR-[A-F0-9]{32}$' ELSE receipt_reference IS NULL END "
            "AND CASE WHEN kind IN ('payment','refund') THEN method IS NOT NULL "
            " AND method IN ('cash','upi','card','bank_transfer') ELSE method IS NULL END "
            "AND (external_reference IS NULL OR kind IN ('payment','refund')) "
            "AND ((kind IN ('discount','refund','reversal')) = (approved_by_id IS NOT NULL))",
            name="payment_fields_valid",
        ),
        CheckConstraint(
            "CASE WHEN kind = 'additional_charge' THEN description IS NOT NULL "
            " AND length(btrim(description)) > 0 AND quantity IS NOT NULL AND quantity > 0 "
            " AND unit_price IS NOT NULL AND unit_price > 0 AND unit_price < 10000000000 "
            " AND amount = quantity * unit_price "
            "ELSE description IS NULL AND quantity IS NULL AND unit_price IS NULL END",
            name="additional_charge_valid",
        ),
        CheckConstraint(
            "CASE WHEN kind = 'hall_charge' THEN rate_id IS NOT NULL AND hotel_id IS NOT NULL "
            " AND rate_basis IS NOT NULL AND rate_basis IN ('hourly','session','full_day') "
            " AND agreed_rate IS NOT NULL AND agreed_rate >= 0 AND agreed_rate < 10000000000 "
            " AND rate_agreed_at IS NOT NULL AND isfinite(rate_agreed_at) "
            "ELSE rate_id IS NULL AND hotel_id IS NULL AND rate_basis IS NULL "
            " AND agreed_rate IS NULL AND rate_agreed_at IS NULL END",
            name="hall_agreement_valid",
        ),
        CheckConstraint(
            "CASE WHEN kind = 'discount' THEN payable_before IS NOT NULL "
            " AND payable_before >= amount AND payable_before < 'Infinity'::numeric "
            " AND payable_after IS NOT NULL AND payable_after = payable_before - amount "
            "ELSE payable_before IS NULL AND payable_after IS NULL END",
            name="discount_valid",
        ),
        Index(
            "ix_banquet_entries_collection_time",
            "occurred_at",
            "id",
            postgresql_where=text("kind IN ('payment','refund','reversal')"),
        ),
        Index(
            "ix_banquet_entries_collection_time",
            "occurred_at",
            "id",
            postgresql_where=text("kind IN ('payment','refund','reversal')"),
        ),
        Index("ix_banquet_entries_history", "account_id", "sequence_no"),
        Index("ix_banquet_entries_related", "related_id", "kind"),
        Index(
            "uq_banquet_entries_external_reference",
            "account_id",
            "kind",
            "method",
            "external_reference",
            unique=True,
            postgresql_where=text("external_reference IS NOT NULL"),
        ),
        Index(
            "uq_banquet_entries_hall_charge",
            "account_id",
            unique=True,
            postgresql_where=text("kind = 'hall_charge'"),
        ),
        Index(
            "uq_banquet_entries_reversal",
            "related_id",
            unique=True,
            postgresql_where=text("kind = 'reversal'"),
        ),
    )

    account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    currency_code: Mapped[str] = mapped_column(String(3))
    sequence_no: Mapped[int] = mapped_column(BigInteger, Identity(always=True), unique=True)
    kind: Mapped[EntryKind] = mapped_column(
        str_enum_type(EntryKind, name="banquet_entry_kind", length=20)
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recorded_by_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("staff_users.id", ondelete="RESTRICT")
    )
    approved_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("staff_users.id", ondelete="RESTRICT")
    )
    reason: Mapped[str | None] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(String(150))
    quantity: Mapped[int | None] = mapped_column(Integer)
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    related_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    related_kind: Mapped[EntryKind | None] = mapped_column(
        str_enum_type(EntryKind, name="banquet_related_entry_kind", length=20)
    )
    receipt_reference: Mapped[str | None] = mapped_column(String(36), unique=True)
    method: Mapped[BanquetPaymentMethod | None] = mapped_column(
        str_enum_type(BanquetPaymentMethod, name="banquet_payment_method", length=16)
    )
    external_reference: Mapped[str | None] = mapped_column(String(96))
    rate_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    hotel_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    rate_basis: Mapped[ChargingBasis | None] = mapped_column(
        str_enum_type(ChargingBasis, name="banquet_charge_basis", length=16)
    )
    agreed_rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    rate_agreed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    payable_before: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    payable_after: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    due_date: Mapped[date | None] = mapped_column(Date)

    @property
    def source(self) -> PaymentRecordSource | None:
        if self.kind in (EntryKind.PAYMENT, EntryKind.REFUND, EntryKind.REVERSAL):
            return PaymentRecordSource.MANUAL_RECORD
        return None
