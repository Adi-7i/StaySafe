"""Phase 09 immutable payment ledger extensions, financial adjustments, and permissions.

Non-destructive migration preserving all existing payment rows, bookings, and stays.

Revision ID: 0007_phase09_payments
Revises: 0006_phase08_stays
Create Date: 2026-12-25
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0007_phase09_payments"
down_revision: str | Sequence[str] | None = "0006_phase08_stays"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _seed_phase09_permissions() -> None:
    bind = op.get_bind()
    now = datetime.now(UTC)

    bind.execute(
        sa.text(
            """
            UPDATE permissions
            SET is_implemented = true, updated_at = :now
            WHERE code IN (
                'payments.read',
                'payments.record',
                'payments.refund',
                'payments.reverse'
            )
            """
        ),
        {"now": now},
    )

    new_perms = (
        (
            "payments.history.read",
            "payments",
            "history.read",
            "View chronological financial ledger history.",
            ("admin", "manager", "receptionist"),
        ),
        (
            "payments.discount.apply",
            "payments",
            "discount.apply",
            "Apply authorized accommodation discounts.",
            ("admin", "manager"),
        ),
        (
            "payments.adjust",
            "payments",
            "adjust",
            "Apply authorized charge adjustments.",
            ("admin", "manager"),
        ),
        (
            "payments.reconcile",
            "payments",
            "reconcile",
            "Run internal booking financial reconciliation checks.",
            ("admin", "manager"),
        ),
    )
    for code, resource, action, description, role_codes in new_perms:
        perm_id = bind.execute(
            sa.text("SELECT id FROM permissions WHERE code = :code"),
            {"code": code},
        ).scalar_one_or_none()
        if perm_id is None:
            perm_id = uuid.uuid4()
            bind.execute(
                sa.text(
                    """
                    INSERT INTO permissions
                        (id, code, resource, action, description, is_implemented, created_at, updated_at)
                    VALUES
                        (:id, :code, :resource, :action, :description, true, :now, :now)
                    """
                ),
                {
                    "id": perm_id,
                    "code": code,
                    "resource": resource,
                    "action": action,
                    "description": description,
                    "now": now,
                },
            )
        for role_code in role_codes:
            role_id = bind.execute(
                sa.text("SELECT id FROM roles WHERE code = :code"),
                {"code": role_code},
            ).scalar_one_or_none()
            if role_id is not None:
                bind.execute(
                    sa.text(
                        """
                        INSERT INTO role_permissions (role_id, permission_id, created_at)
                        VALUES (:role_id, :perm_id, :now)
                        ON CONFLICT (role_id, permission_id) DO NOTHING
                        """
                    ),
                    {"role_id": role_id, "perm_id": perm_id, "now": now},
                )


def upgrade() -> None:
    op.add_column("payments", sa.Column("receipt_reference", sa.String(length=40), nullable=True))
    op.add_column("payments", sa.Column("stay_id", sa.Uuid(as_uuid=True), nullable=True))
    op.add_column(
        "payments",
        sa.Column("currency_code", sa.String(length=3), nullable=False, server_default="INR"),
    )
    op.add_column(
        "payments",
        sa.Column(
            "entry_source",
            sa.Enum(
                "manual_record",
                name="payment_record_source",
                native_enum=False,
                length=24,
            ),
            nullable=False,
            server_default="manual_record",
        ),
    )
    op.add_column(
        "payments",
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.execute(
        """
        UPDATE payments
        SET receipt_reference = 'PAY-MIG-' || upper(substr(replace(id::text, '-', ''), 1, 12))
        WHERE receipt_reference IS NULL
        """
    )
    op.execute("UPDATE payments SET created_at = occurred_at WHERE created_at IS NULL")
    op.alter_column("payments", "receipt_reference", nullable=False)
    op.alter_column("payments", "created_at", nullable=False)

    op.create_unique_constraint("uq_payments_receipt_reference", "payments", ["receipt_reference"])
    op.create_foreign_key(
        "fk_payments_stay_id_stays",
        "payments",
        "stays",
        ["stay_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index("ix_payments_stay_id", "payments", ["stay_id"])
    op.create_check_constraint(
        "payment_currency_iso3",
        "payments",
        "currency_code ~ '^[A-Z]{3}$'",
    )
    op.create_check_constraint(
        "offset_requires_original",
        "payments",
        "payment_type = 'payment' OR related_payment_id IS NOT NULL",
    )

    op.create_table(
        "financial_adjustments",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("adjustment_reference", sa.String(length=40), nullable=False),
        sa.Column("hotel_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("booking_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("stay_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column(
            "adjustment_type",
            sa.Enum(
                "discount",
                "charge_adjustment",
                name="adjustment_type",
                native_enum=False,
                length=24,
            ),
            nullable=False,
        ),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("currency_code", sa.String(length=3), nullable=False, server_default="INR"),
        sa.Column("original_net_payable", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("resulting_net_payable", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("applied_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approved_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount > 0", name="adjustment_amount_positive"),
        sa.CheckConstraint("currency_code ~ '^[A-Z]{3}$'", name="adjustment_currency_iso3"),
        sa.CheckConstraint(
            "original_net_payable >= 0 AND resulting_net_payable >= 0",
            name="adjustment_resulting_non_negative",
        ),
        sa.ForeignKeyConstraint(
            ["hotel_id"],
            ["hotels.id"],
            name="fk_financial_adjustments_hotel_id_hotels",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["booking_id"],
            ["bookings.id"],
            name="fk_financial_adjustments_booking_id_bookings",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["stay_id"],
            ["stays.id"],
            name="fk_financial_adjustments_stay_id_stays",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["applied_by_id"],
            ["staff_users.id"],
            name="fk_financial_adjustments_applied_by_id_staff_users",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["approved_by_id"],
            ["staff_users.id"],
            name="fk_financial_adjustments_approved_by_id_staff_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_financial_adjustments"),
        sa.UniqueConstraint(
            "adjustment_reference", name="uq_financial_adjustments_adjustment_reference"
        ),
    )
    op.create_index("ix_financial_adjustments_hotel_id", "financial_adjustments", ["hotel_id"])
    op.create_index("ix_financial_adjustments_booking_id", "financial_adjustments", ["booking_id"])
    op.create_index("ix_financial_adjustments_stay_id", "financial_adjustments", ["stay_id"])
    op.create_index(
        "ix_financial_adjustments_occurred_at", "financial_adjustments", ["occurred_at"]
    )
    op.create_index(
        "ix_financial_adjustments_booking_occurred",
        "financial_adjustments",
        ["booking_id", "occurred_at"],
    )

    _seed_phase09_permissions()


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            DELETE FROM permissions
            WHERE code IN (
                'payments.history.read',
                'payments.discount.apply',
                'payments.adjust',
                'payments.reconcile'
            )
            """
        )
    )
    bind.execute(
        sa.text(
            """
            UPDATE permissions
            SET is_implemented = false
            WHERE code IN (
                'payments.read',
                'payments.record',
                'payments.refund',
                'payments.reverse'
            )
            """
        )
    )
    op.drop_index("ix_financial_adjustments_booking_occurred", table_name="financial_adjustments")
    op.drop_index("ix_financial_adjustments_occurred_at", table_name="financial_adjustments")
    op.drop_index("ix_financial_adjustments_stay_id", table_name="financial_adjustments")
    op.drop_index("ix_financial_adjustments_booking_id", table_name="financial_adjustments")
    op.drop_index("ix_financial_adjustments_hotel_id", table_name="financial_adjustments")
    op.drop_table("financial_adjustments")
    op.drop_constraint("ck_payments_offset_requires_original", "payments", type_="check")
    op.drop_constraint("ck_payments_payment_currency_iso3", "payments", type_="check")
    op.drop_index("ix_payments_stay_id", table_name="payments")
    op.drop_constraint("fk_payments_stay_id_stays", "payments", type_="foreignkey")
    op.drop_constraint("uq_payments_receipt_reference", "payments", type_="unique")
    op.drop_column("payments", "created_at")
    op.drop_column("payments", "entry_source")
    op.drop_column("payments", "currency_code")
    op.drop_column("payments", "stay_id")
    op.drop_column("payments", "receipt_reference")
