"""Phase 04 normalized RBAC, session metadata, and PostgreSQL login throttling.

Seeds the three built-in roles (admin, manager, receptionist), granular
resource.action permissions, and baseline role-permission assignments.
Does NOT create any staff accounts or default administrator credentials.

Revision ID: 0002_phase04_auth_rbac
Revises: 0001_phase01_initial_schema
Create Date: 2026-12-25
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

from stayeasy.modules.accounts.permissions import (
    PERMISSION_CATALOG,
    PROVISIONAL_ROLE_PERMISSIONS,
    ROLE_METADATA,
    split_permission_code,
)

revision: str = "0002_phase04_auth_rbac"
down_revision: str | Sequence[str] | None = "0001_phase01_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _seed_rbac() -> None:
    bind = op.get_bind()
    now = datetime.now(UTC)

    role_ids: dict[str, uuid.UUID] = {}
    for role_enum, (name, description) in ROLE_METADATA.items():
        existing = bind.execute(
            sa.text("SELECT id FROM roles WHERE code = :code"),
            {"code": role_enum.value},
        ).scalar_one_or_none()
        if existing is None:
            role_id = uuid.uuid4()
            bind.execute(
                sa.text(
                    """
                    INSERT INTO roles (id, code, name, description, is_system, created_at, updated_at)
                    VALUES (:id, :code, :name, :description, true, :now, :now)
                    """
                ),
                {
                    "id": role_id,
                    "code": role_enum.value,
                    "name": name,
                    "description": description,
                    "now": now,
                },
            )
            role_ids[role_enum.value] = role_id
        else:
            role_ids[role_enum.value] = existing

    perm_ids: dict[str, uuid.UUID] = {}
    for meta in PERMISSION_CATALOG:
        code = meta.permission.value
        resource, action = split_permission_code(meta.permission)
        existing = bind.execute(
            sa.text("SELECT id FROM permissions WHERE code = :code"),
            {"code": code},
        ).scalar_one_or_none()
        if existing is None:
            perm_id = uuid.uuid4()
            bind.execute(
                sa.text(
                    """
                    INSERT INTO permissions
                        (id, code, resource, action, description, is_implemented, created_at, updated_at)
                    VALUES
                        (:id, :code, :resource, :action, :description, :is_impl, :now, :now)
                    """
                ),
                {
                    "id": perm_id,
                    "code": code,
                    "resource": resource,
                    "action": action,
                    "description": meta.description,
                    "is_impl": meta.is_implemented,
                    "now": now,
                },
            )
            perm_ids[code] = perm_id
        else:
            perm_ids[code] = existing

    for role_enum, perms in PROVISIONAL_ROLE_PERMISSIONS.items():
        role_id = role_ids[role_enum.value]
        for perm in perms:
            perm_id = perm_ids[perm.value]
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

    # Backfill staff_roles for any pre-existing staff_users rows safely.
    existing_staff = bind.execute(sa.text("SELECT id, role FROM staff_users")).all()
    for user_id, legacy_role in existing_staff:
        backfill_role_id = role_ids.get(str(legacy_role).lower())
        if backfill_role_id is not None:
            bind.execute(
                sa.text(
                    """
                    INSERT INTO staff_roles (staff_user_id, role_id, assigned_by_id, assigned_at)
                    VALUES (:user_id, :role_id, NULL, :now)
                    ON CONFLICT (staff_user_id, role_id) DO NOTHING
                    """
                ),
                {"user_id": user_id, "role_id": backfill_role_id, "now": now},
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
