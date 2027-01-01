"""Persist a single administrator initialization and reconcile legacy evidence."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015_admin_bootstrap"
down_revision: str | Sequence[str] | None = "0014_banquet_reporting"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Wait for legacy bootstrap, role writes and account writes to finish before
    # taking the reconciliation snapshot. The release runbook also pauses writers.
    op.execute("LOCK TABLE roles, staff_users, staff_roles, audit_logs IN SHARE MODE")
    op.create_table(
        "admin_bootstrap_state",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("singleton_key", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("staff_user_id", sa.Uuid(), sa.ForeignKey("staff_users.id", ondelete="RESTRICT")),
        sa.Column(
            "recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("prior_admin_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("prior_bootstrap_events", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("singleton_key"),
        sa.CheckConstraint("singleton_key = 1", name="singleton"),
        sa.CheckConstraint(
            "(source = 'terminal' AND staff_user_id IS NOT NULL "
            "AND prior_admin_count = 0 AND prior_bootstrap_events = 0) OR "
            "(source = 'reconciled' AND staff_user_id IS NULL AND prior_admin_count >= 0 "
            "AND prior_bootstrap_events >= 0 AND (prior_admin_count + prior_bootstrap_events > 0))",
            name="evidence",
        ),
    )
    op.execute(
        """
        INSERT INTO admin_bootstrap_state (id, source, prior_admin_count, prior_bootstrap_events)
        SELECT gen_random_uuid(), 'reconciled', administrator_count, event_count
        FROM (
            SELECT count(*) AS administrator_count
            FROM staff_users u
            WHERE u.role = 'admin' OR EXISTS (
                SELECT 1 FROM staff_roles sr JOIN roles r ON r.id = sr.role_id
                WHERE sr.staff_user_id = u.id AND r.code = 'admin'
            )
        ) administrators
        CROSS JOIN (
            SELECT count(*) AS event_count FROM audit_logs
            WHERE action = 'auth.bootstrap_admin_created'
        ) events
        WHERE administrator_count > 0 OR event_count > 0
        """
    )
    op.execute("REVOKE UPDATE, DELETE, TRUNCATE ON TABLE admin_bootstrap_state FROM PUBLIC")
    op.execute(
        "CREATE TRIGGER protect_append_only_records BEFORE UPDATE OR DELETE OR TRUNCATE "
        "ON admin_bootstrap_state FOR EACH STATEMENT EXECUTE FUNCTION reject_append_only_mutation()"
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            LOCK TABLE admin_bootstrap_state IN ACCESS EXCLUSIVE MODE;
            IF EXISTS (SELECT FROM admin_bootstrap_state) THEN
                RAISE EXCEPTION 'Retain administrator initialization evidence.';
            END IF;
        END;
        $$;
        """
    )
    op.drop_table("admin_bootstrap_state")
