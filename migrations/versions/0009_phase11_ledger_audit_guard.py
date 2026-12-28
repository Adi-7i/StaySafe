"""Enforce append-only financial ledger and material audit records in PostgreSQL."""

from collections.abc import Sequence

from alembic import op

revision: str = "0009_phase11_ledger_audit_guard"
down_revision: str | Sequence[str] | None = "0008_phase10_reporting"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("payments", "financial_adjustments", "audit_logs")


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION reject_append_only_mutation() RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'StayEasy append-only records cannot be changed'
                USING ERRCODE = '42501';
        END;
        $$
        """
    )
    for table in _TABLES:
        op.execute(
            f"CREATE TRIGGER protect_append_only_records BEFORE UPDATE OR DELETE OR TRUNCATE "
            f"ON {table} FOR EACH STATEMENT EXECUTE FUNCTION reject_append_only_mutation()"
        )


def downgrade() -> None:
    for table in _TABLES:
        op.execute(f"DROP TRIGGER protect_append_only_records ON {table}")
    op.execute("DROP FUNCTION reject_append_only_mutation()")
