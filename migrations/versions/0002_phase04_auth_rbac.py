"""Phase 04 normalized RBAC, session metadata, and PostgreSQL login throttling.

Seeds the three built-in roles (admin, manager, receptionist), granular
resource.action permissions, and baseline role-permission assignments.
Does NOT create any staff accounts or default administrator credentials.

Revision ID: 0002_phase04_auth_rbac
Revises: 0001_phase01_initial_schema
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from migrations.rbac_seed import seed_permission

revision: str = "0002_phase04_auth_rbac"
down_revision: str | Sequence[str] | None = "0001_phase01_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _seed_rbac() -> None:
    # Snapshot of the shipped catalog so later application changes cannot alter this revision.
    roles = (
        (
            "admin",
            "Administrator",
            "Full application administration, staff accounts, RBAC, and audit access.",
        ),
        (
            "manager",
            "Manager",
            "Reception operations, room states, reports, and approved financial actions.",
        ),
        (
            "receptionist",
            "Receptionist",
            "Front-desk rooms, guests, bookings, check-in/out, and recorded payments.",
        ),
    )
    for code, name, description in roles:
        op.execute(
            sa.text(
                """
                INSERT INTO roles (id, code, name, description, is_system, created_at, updated_at)
                VALUES (gen_random_uuid(), :code, :name, :description, true, now(), now())
                ON CONFLICT (code) DO NOTHING
                """
            ).bindparams(code=code, name=name, description=description)
        )

    permissions = (
        ("staff.read", "View staff accounts and profiles.", ("manager", "admin")),
        ("staff.create", "Create new staff accounts.", ("admin",)),
        ("staff.update", "Update staff profile details.", ("admin",)),
        ("staff.activate", "Activate disabled staff accounts.", ("admin",)),
        ("staff.deactivate", "Deactivate staff accounts.", ("admin",)),
        ("staff.reset_password", "Reset another staff member's password.", ("admin",)),
        ("staff.revoke_sessions", "Revoke a staff member's sessions.", ("admin",)),
        ("roles.read", "View roles and permission catalog.", ("manager", "admin")),
        ("roles.manage", "Assign roles and modify permissions.", ("admin",)),
        ("audit.read", "View security and operational audit records.", ("manager", "admin")),
        ("hotel.manage", "Manage single-hotel configuration.", ("admin",)),
        (
            "rooms.read",
            "View floors, room types, rooms, overview.",
            ("receptionist", "manager", "admin"),
        ),
        ("rooms.manage", "Create/update/toggle floors, types, rooms.", ("manager", "admin")),
        ("rooms.rates_manage", "Configure room type base rates & room overrides.", ("admin",)),
        (
            "rooms.state_update",
            "Update cleaning/maintenance states.",
            ("receptionist", "manager", "admin"),
        ),
        (
            "rooms.history_read",
            "View room configuration and condition history.",
            ("manager", "admin"),
        ),
        (
            "guests.read",
            "Search and view guest profiles (masked).",
            ("receptionist", "manager", "admin"),
        ),
        ("guests.create", "Create new guest profiles.", ("receptionist", "manager", "admin")),
        (
            "guests.update",
            "Update operational guest profiles.",
            ("receptionist", "manager", "admin"),
        ),
        (
            "guests.manage",
            "Full operational guest management.",
            ("receptionist", "manager", "admin"),
        ),
        ("guests.archive", "Archive guest profiles without deletion.", ("manager", "admin")),
        ("guests.reactivate", "Reactivate archived guest profiles.", ("manager", "admin")),
        ("guests.read_sensitive", "View sensitive guest details.", ("manager", "admin")),
        (
            "guests.identity.read",
            "View masked guest identification references.",
            ("receptionist", "manager", "admin"),
        ),
        (
            "guests.identity.manage",
            "Record/update masked guest ID references.",
            ("receptionist", "manager", "admin"),
        ),
        ("guests.history.read", "View guest operational history.", ("manager", "admin")),
        (
            "bookings.read",
            "View bookings, arrivals, departures.",
            ("receptionist", "manager", "admin"),
        ),
        (
            "bookings.create",
            "Create reservations and walk-ins.",
            ("receptionist", "manager", "admin"),
        ),
        ("bookings.manage", "Confirm/amend reservations.", ("receptionist", "manager", "admin")),
        (
            "bookings.cancel",
            "Cancel reservations preserving history.",
            ("receptionist", "manager", "admin"),
        ),
        ("bookings.override_rate", "Override nightly booking rate.", ("manager", "admin")),
        (
            "stays.read",
            "View stays and active room assignments.",
            ("receptionist", "manager", "admin"),
        ),
        ("stays.check_in", "Check guests in.", ("receptionist", "manager", "admin")),
        ("stays.check_out", "Check guests out.", ("receptionist", "manager", "admin")),
        ("stays.extend", "Extend active stays.", ("receptionist", "manager", "admin")),
        (
            "stays.room_change",
            "Change allocated room during stay.",
            ("receptionist", "manager", "admin"),
        ),
        ("stays.force_check_out", "Override balance check on checkout.", ("manager", "admin")),
        (
            "stays.occupancy.read",
            "View arrivals, departures, in-house guests, and live occupancy.",
            ("receptionist", "manager", "admin"),
        ),
        (
            "stays.history.read",
            "View stay lifecycle history and room assignment trail.",
            ("manager", "admin"),
        ),
        (
            "payments.read",
            "View payment records and balances.",
            ("receptionist", "manager", "admin"),
        ),
        (
            "payments.record",
            "Record incoming advance/partial payments.",
            ("receptionist", "manager", "admin"),
        ),
        (
            "payments.history.read",
            "View chronological financial ledger history.",
            ("receptionist", "manager", "admin"),
        ),
        ("payments.refund", "Record authorized refunds.", ("manager", "admin")),
        ("payments.reverse", "Record authorized payment reversals.", ("manager", "admin")),
        (
            "payments.discount.apply",
            "Apply authorized accommodation discounts.",
            ("manager", "admin"),
        ),
        ("payments.adjust", "Apply authorized charge adjustments.", ("manager", "admin")),
        (
            "payments.reconcile",
            "Run internal booking financial reconciliation checks.",
            ("manager", "admin"),
        ),
        (
            "dashboard.read",
            "View operational dashboard summary.",
            ("receptionist", "manager", "admin"),
        ),
        (
            "dashboard.financial.read",
            "View financial summary metrics inside the dashboard.",
            ("manager", "admin"),
        ),
        (
            "search.guests",
            "Search guest profiles in global search.",
            ("receptionist", "manager", "admin"),
        ),
        (
            "search.reservations",
            "Search reservations in centralized/global search.",
            ("receptionist", "manager", "admin"),
        ),
        (
            "search.stays",
            "Search active and historical stays.",
            ("receptionist", "manager", "admin"),
        ),
        ("reports.read", "View operational and financial reports.", ("manager", "admin")),
        ("reports.occupancy.read", "View occupancy reports.", ("manager", "admin")),
        (
            "reports.arrivals.read",
            "View daily check-in reports.",
            ("receptionist", "manager", "admin"),
        ),
        (
            "reports.departures.read",
            "View daily check-out reports.",
            ("receptionist", "manager", "admin"),
        ),
        ("reports.reservations.read", "View reservation summary reports.", ("manager", "admin")),
        (
            "reports.collections.read",
            "View daily collection financial reports.",
            ("manager", "admin"),
        ),
        (
            "reports.outstanding.read",
            "View outstanding balance financial reports.",
            ("manager", "admin"),
        ),
    )
    for code, description, role_codes in permissions:
        resource, action = code.split(".", 1)
        seed_permission(code, resource, action, description, role_codes)

    op.execute(
        """
        INSERT INTO staff_roles (staff_user_id, role_id, assigned_by_id, assigned_at)
        SELECT staff_users.id, roles.id, NULL, now()
        FROM staff_users JOIN roles ON roles.code = lower(staff_users.role)
        ON CONFLICT (staff_user_id, role_id) DO NOTHING
        """
    )


def upgrade() -> None:
    op.create_table(
        "roles",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_roles"),
        sa.UniqueConstraint("code", name="uq_roles_code"),
    )

    op.create_table(
        "permissions",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("resource", sa.String(length=32), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_implemented", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_permissions"),
        sa.UniqueConstraint("code", name="uq_permissions_code"),
        sa.UniqueConstraint("resource", "action", name="uq_permissions_res_action"),
    )

    op.create_table(
        "role_permissions",
        sa.Column("role_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("permission_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["role_id"], ["roles.id"], name="fk_role_permissions_role_id_roles", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["permission_id"],
            ["permissions.id"],
            name="fk_role_permissions_permission_id_permissions",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("role_id", "permission_id", name="pk_role_permissions"),
    )

    op.create_table(
        "staff_roles",
        sa.Column("staff_user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("role_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("assigned_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["staff_user_id"],
            ["staff_users.id"],
            name="fk_staff_roles_staff_user_id_staff_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["role_id"], ["roles.id"], name="fk_staff_roles_role_id_roles", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["assigned_by_id"],
            ["staff_users.id"],
            name="fk_staff_roles_assigned_by_id_staff_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("staff_user_id", "role_id", name="pk_staff_roles"),
    )
    op.create_index("ix_staff_roles_role_id", "staff_roles", ["role_id"])

    op.create_table(
        "login_attempts",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("identifier_hash", sa.String(length=64), nullable=False),
        sa.Column("source_ip_key", sa.String(length=64), nullable=False, server_default="unknown"),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_failed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("throttled_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("failed_count >= 0", name="login_failed_count_non_negative"),
        sa.PrimaryKeyConstraint("id", name="pk_login_attempts"),
        sa.UniqueConstraint("identifier_hash", "source_ip_key", name="uq_login_attempts_id_ip"),
    )
    op.create_index("ix_login_attempts_identifier_hash", "login_attempts", ["identifier_hash"])
    op.create_index("ix_login_attempts_throttled_until", "login_attempts", ["throttled_until"])

    # Extend existing staff_users & staff_sessions without losing data.
    op.add_column(
        "staff_users",
        sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "staff_users",
        sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "staff_users",
        sa.Column("deactivated_by_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_staff_users_deactivated_by_id_staff_users",
        "staff_users",
        "staff_users",
        ["deactivated_by_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.add_column(
        "staff_sessions",
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "staff_sessions",
        sa.Column("revoked_by_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column(
        "staff_sessions",
        sa.Column("revocation_reason", sa.String(length=100), nullable=True),
    )
    op.create_foreign_key(
        "fk_staff_sessions_revoked_by_id_staff_users",
        "staff_sessions",
        "staff_users",
        ["revoked_by_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_staff_sessions_expires_at", "staff_sessions", ["expires_at"])

    _seed_rbac()


def downgrade() -> None:
    op.drop_index("ix_staff_sessions_expires_at", table_name="staff_sessions")
    op.drop_constraint(
        "fk_staff_sessions_revoked_by_id_staff_users", "staff_sessions", type_="foreignkey"
    )
    op.drop_column("staff_sessions", "revocation_reason")
    op.drop_column("staff_sessions", "revoked_by_id")
    op.drop_column("staff_sessions", "last_used_at")

    op.drop_constraint(
        "fk_staff_users_deactivated_by_id_staff_users", "staff_users", type_="foreignkey"
    )
    op.drop_column("staff_users", "deactivated_by_id")
    op.drop_column("staff_users", "deactivated_at")
    op.drop_column("staff_users", "password_changed_at")

    op.drop_table("login_attempts")
    op.drop_table("staff_roles")
    op.drop_table("role_permissions")
    op.drop_table("permissions")
    op.drop_table("roles")
