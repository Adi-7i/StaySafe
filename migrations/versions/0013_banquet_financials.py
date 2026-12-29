"""Create the dedicated banquet financial accounts and immutable ledger."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from migrations.rbac_seed import seed_permission

revision: str = "0013_banquet_financials"
down_revision: str | Sequence[str] | None = "0012_banquet_bookings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ALL_STAFF = ("admin", "manager", "receptionist")
_MANAGEMENT = ("admin", "manager")
_PERMISSIONS = (
    ("financial.read", "Read banquet financial balances.", _ALL_STAFF),
    ("financial.history.read", "Read banquet charge and adjustment history.", _MANAGEMENT),
    ("charges.manage", "Post agreed banquet hall and additional charges.", _MANAGEMENT),
    ("payments.record", "Record banquet receipts.", _ALL_STAFF),
    ("payments.history.read", "Read banquet payment history.", _ALL_STAFF),
    ("discounts.apply", "Approve and apply fixed banquet discounts.", _MANAGEMENT),
    ("refunds.record", "Approve and record completed banquet refunds.", _MANAGEMENT),
    ("payments.reverse", "Approve and reverse whole unrefunded banquet receipts.", _MANAGEMENT),
    ("financial.adjust", "Apply authorized banquet charge adjustments.", _MANAGEMENT),
    ("financial.due_date", "Record agreed banquet payment due dates.", _MANAGEMENT),
    ("financial.reconcile", "Reconcile banquet financial records.", _MANAGEMENT),
)
_TABLES = ("banquet_financial_accounts", "banquet_financial_entries")


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_banquet_booking_financial_owner", "banquet_bookings", ["id", "hotel_id", "customer_id"]
    )
    op.create_table(
        "banquet_financial_accounts",
        sa.Column("booking_id", sa.Uuid(), nullable=False),
        sa.Column("hotel_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("currency_code", sa.String(length=3), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["booking_id", "hotel_id", "customer_id"],
            ["banquet_bookings.id", "banquet_bookings.hotel_id", "banquet_bookings.customer_id"],
            name="fk_banquet_financial_booking_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_financial_accounts_created_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hotel_id", "currency_code"],
            ["hotels.id", "hotels.currency_code"],
            name="fk_banquet_financial_property_currency",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_banquet_financial_accounts")),
        sa.UniqueConstraint("booking_id", name=op.f("uq_banquet_financial_accounts_booking_id")),
        sa.UniqueConstraint("id", "currency_code", name="uq_banquet_financial_account_currency"),
    )
    op.create_table(
        "banquet_financial_entries",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("currency_code", sa.String(length=3), nullable=False),
        sa.Column("sequence_no", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "hall_charge",
                "additional_charge",
                "discount",
                "charge_adjustment",
                "payment",
                "refund",
                "reversal",
                "due_date",
                name="banquet_entry_kind",
                native_enum=False,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_by_id", sa.Uuid(), nullable=False),
        sa.Column("approved_by_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("description", sa.String(length=150), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=True),
        sa.Column("unit_price", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("related_id", sa.Uuid(), nullable=True),
        sa.Column(
            "related_kind",
            sa.Enum(
                "hall_charge",
                "additional_charge",
                "discount",
                "charge_adjustment",
                "payment",
                "refund",
                "reversal",
                "due_date",
                name="banquet_related_entry_kind",
                native_enum=False,
                length=20,
            ),
            nullable=True,
        ),
        sa.Column("receipt_reference", sa.String(length=36), nullable=True),
        sa.Column(
            "method",
            sa.Enum(
                "cash",
                "upi",
                "card",
                "bank_transfer",
                name="banquet_payment_method",
                native_enum=False,
                length=16,
            ),
            nullable=True,
        ),
        sa.Column("external_reference", sa.String(length=96), nullable=True),
        sa.Column("rate_id", sa.Uuid(), nullable=True),
        sa.Column("hotel_id", sa.Uuid(), nullable=True),
        sa.Column(
            "rate_basis",
            sa.Enum(
                "hourly",
                "session",
                "full_day",
                name="banquet_charge_basis",
                native_enum=False,
                length=16,
            ),
            nullable=True,
        ),
        sa.Column("agreed_rate", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("rate_agreed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payable_before", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("payable_after", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "CASE WHEN kind = 'additional_charge' THEN description IS NOT NULL  AND length(btrim(description)) > 0 AND quantity IS NOT NULL AND quantity > 0  AND unit_price IS NOT NULL AND unit_price > 0 AND unit_price < 10000000000  AND amount = quantity * unit_price ELSE description IS NULL AND quantity IS NULL AND unit_price IS NULL END",
            name=op.f("ck_banquet_financial_entries_additional_charge_valid"),
        ),
        sa.CheckConstraint(
            "CASE WHEN kind = 'discount' THEN payable_before IS NOT NULL  AND payable_before >= amount AND payable_before < 'Infinity'::numeric  AND payable_after IS NOT NULL AND payable_after = payable_before - amount ELSE payable_before IS NULL AND payable_after IS NULL END",
            name=op.f("ck_banquet_financial_entries_discount_valid"),
        ),
        sa.CheckConstraint(
            "CASE WHEN kind = 'hall_charge' THEN rate_id IS NOT NULL AND hotel_id IS NOT NULL  AND rate_basis IS NOT NULL AND rate_basis IN ('hourly','session','full_day')  AND agreed_rate IS NOT NULL AND agreed_rate >= 0 AND agreed_rate < 10000000000  AND rate_agreed_at IS NOT NULL AND isfinite(rate_agreed_at) ELSE rate_id IS NULL AND hotel_id IS NULL AND rate_basis IS NULL  AND agreed_rate IS NULL AND rate_agreed_at IS NULL END",
            name=op.f("ck_banquet_financial_entries_hall_agreement_valid"),
        ),
        sa.CheckConstraint(
            "CASE WHEN kind = 'payment' THEN receipt_reference IS NOT NULL  AND receipt_reference ~ '^BPR-[A-F0-9]{32}$' ELSE receipt_reference IS NULL END AND CASE WHEN kind IN ('payment','refund') THEN method IS NOT NULL  AND method IN ('cash','upi','card','bank_transfer') ELSE method IS NULL END AND (external_reference IS NULL OR kind IN ('payment','refund')) AND ((kind IN ('discount','refund','reversal')) = (approved_by_id IS NOT NULL))",
            name=op.f("ck_banquet_financial_entries_payment_fields_valid"),
        ),
        sa.CheckConstraint(
            "CASE WHEN kind IN ('refund','reversal') THEN  related_id IS NOT NULL AND related_kind IS NOT DISTINCT FROM 'payment' WHEN kind = 'charge_adjustment' THEN related_id IS NOT NULL  AND related_kind IS NOT NULL  AND related_kind IN ('hall_charge','additional_charge','discount') ELSE related_id IS NULL AND related_kind IS NULL END AND (related_id IS NULL OR related_id <> id)",
            name=op.f("ck_banquet_financial_entries_related_valid"),
        ),
        sa.CheckConstraint(
            "isfinite(recorded_at) AND isfinite(occurred_at) AND occurred_at <= recorded_at AND (due_date IS NULL OR (kind = 'due_date' AND isfinite(due_date))) AND ((kind = 'payment' AND reason IS NULL) OR  (kind <> 'payment' AND reason IS NOT NULL AND length(btrim(reason)) > 0))",
            name=op.f("ck_banquet_financial_entries_evidence_valid"),
        ),
        sa.CheckConstraint(
            "kind IN ('hall_charge','additional_charge','discount','charge_adjustment','payment','refund','reversal','due_date') AND amount > -10000000000 AND amount < 10000000000 AND CASE kind WHEN 'hall_charge' THEN amount >= 0 WHEN 'due_date' THEN amount = 0 WHEN 'charge_adjustment' THEN amount <> 0 ELSE amount > 0 END",
            name=op.f("ck_banquet_financial_entries_kind_amount_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id", "currency_code"],
            ["banquet_financial_accounts.id", "banquet_financial_accounts.currency_code"],
            name="fk_banquet_entry_account_currency",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["approved_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_financial_entries_approved_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["rate_id", "hotel_id"],
            ["banquet_hall_rates.id", "banquet_hall_rates.hotel_id"],
            name="fk_banquet_entry_rate_property",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_financial_entries_recorded_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["related_id", "account_id", "related_kind"],
            [
                "banquet_financial_entries.id",
                "banquet_financial_entries.account_id",
                "banquet_financial_entries.kind",
            ],
            name="fk_banquet_entry_related",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_banquet_financial_entries")),
        sa.UniqueConstraint("id", "account_id", "kind", name="uq_banquet_entry_account_kind"),
        sa.UniqueConstraint(
            "receipt_reference", name=op.f("uq_banquet_financial_entries_receipt_reference")
        ),
        sa.UniqueConstraint("sequence_no", name=op.f("uq_banquet_financial_entries_sequence_no")),
    )
    op.create_index(
        "ix_banquet_entries_history",
        "banquet_financial_entries",
        ["account_id", "sequence_no"],
        unique=False,
    )
    op.create_index(
        "ix_banquet_entries_related",
        "banquet_financial_entries",
        ["related_id", "kind"],
        unique=False,
    )
    op.create_index(
        "uq_banquet_entries_external_reference",
        "banquet_financial_entries",
        ["account_id", "kind", "method", "external_reference"],
        unique=True,
        postgresql_where=sa.text("external_reference IS NOT NULL"),
    )
    op.create_index(
        "uq_banquet_entries_hall_charge",
        "banquet_financial_entries",
        ["account_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'hall_charge'"),
    )
    op.create_index(
        "uq_banquet_entries_reversal",
        "banquet_financial_entries",
        ["related_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'reversal'"),
    )

    for table in _TABLES:
        op.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON TABLE {table} FROM PUBLIC")
        op.execute(
            f"CREATE TRIGGER protect_append_only_records BEFORE UPDATE OR DELETE OR TRUNCATE "
            f"ON {table} FOR EACH STATEMENT EXECUTE FUNCTION reject_append_only_mutation()"
        )

    op.execute(
        """
        CREATE FUNCTION validate_banquet_financial_entry() RETURNS trigger
        LANGUAGE plpgsql VOLATILE SET search_path FROM CURRENT
        AS $$
        DECLARE
            booking banquet_bookings%ROWTYPE;
            receipt banquet_financial_entries%ROWTYPE;
            already_offset numeric;
        BEGIN
            SELECT b.* INTO booking
            FROM banquet_bookings AS b JOIN banquet_financial_accounts AS a ON a.booking_id = b.id
            WHERE a.id = NEW.account_id
            FOR UPDATE OF b;

            IF booking.status = 'cancelled' AND
                    (NEW.kind IN ('hall_charge','additional_charge','discount','payment')
                     OR (NEW.kind = 'charge_adjustment' AND NEW.amount > 0))
            THEN
                RAISE EXCEPTION 'Cancelled banquet cannot accept a new charge, discount or receipt'
                    USING ERRCODE = '23514', CONSTRAINT = 'ck_banquet_financial_booking_state';
            END IF;

            IF NEW.kind = 'hall_charge' AND (
                booking.agreed_at IS NULL
                OR NEW.rate_id IS DISTINCT FROM booking.rate_id
                OR NEW.hotel_id IS DISTINCT FROM booking.hotel_id
                OR NEW.currency_code IS DISTINCT FROM booking.currency_code
                OR NEW.rate_basis IS DISTINCT FROM booking.agreed_basis
                OR NEW.agreed_rate IS DISTINCT FROM booking.agreed_rate
                OR NEW.rate_agreed_at IS DISTINCT FROM booking.agreed_at)
            THEN
                RAISE EXCEPTION 'Hall charge must use the documented booking agreement'
                    USING ERRCODE = '23514', CONSTRAINT = 'ck_banquet_financial_booking_agreement';
            END IF;

            IF NEW.kind IN ('refund','reversal') THEN
                SELECT * INTO receipt FROM banquet_financial_entries
                WHERE id = NEW.related_id AND account_id = NEW.account_id AND kind = 'payment';
                SELECT coalesce(sum(amount), 0) INTO already_offset
                FROM banquet_financial_entries
                WHERE related_id = NEW.related_id AND kind IN ('refund','reversal');
                IF receipt.id IS NULL OR NEW.occurred_at < receipt.occurred_at
                    OR already_offset + NEW.amount > receipt.amount
                    OR (NEW.kind = 'reversal' AND NEW.amount <> receipt.amount)
                THEN
                    RAISE EXCEPTION 'Refund or reversal exceeds the eligible receipt amount'
                        USING ERRCODE = '23514', CONSTRAINT = 'ck_banquet_financial_receipt_offset';
                END IF;
            END IF;

            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        "CREATE TRIGGER validate_banquet_financial_entry BEFORE INSERT ON banquet_financial_entries "
        "FOR EACH ROW EXECUTE FUNCTION validate_banquet_financial_entry()"
    )
    for action, description, roles in _PERMISSIONS:
        seed_permission(f"banquet.{action}", "banquet", action, description, roles)


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            LOCK TABLE banquet_financial_accounts, banquet_financial_entries IN ACCESS EXCLUSIVE MODE;
            IF EXISTS (SELECT FROM banquet_financial_accounts)
               OR EXISTS (SELECT FROM banquet_financial_entries)
            THEN
                RAISE EXCEPTION 'Banquet financial history exists. Use the reviewed recovery procedure.';
            END IF;
        END;
        $$;
        """
    )
    op.drop_table("banquet_financial_entries")
    op.drop_table("banquet_financial_accounts")
    op.execute("DROP FUNCTION validate_banquet_financial_entry()")
    op.drop_constraint("uq_banquet_booking_financial_owner", "banquet_bookings", type_="unique")
    for action, _, _ in _PERMISSIONS:
        op.execute(
            sa.text("DELETE FROM permissions WHERE code = :code").bindparams(
                code=f"banquet.{action}"
            )
        )
