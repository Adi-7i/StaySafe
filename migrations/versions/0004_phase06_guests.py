"""Phase 06 guest normalization, archival lifecycle, and masked ID references.

Non-destructive migration preserving all existing guest records.
Adds granular guest permissions and marks Phase 06 guest permissions implemented.
Does NOT create ID file upload tables or seed any fictional guest records.

Revision ID: 0004_phase06_guests
Revises: 0003_phase05_property_rooms
Create Date: 2026-12-25
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0004_phase06_guests"
down_revision: str | Sequence[str] | None = "0003_phase05_property_rooms"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _seed_phase06_permissions() -> None:
    bind = op.get_bind()
    now = datetime.now(UTC)

    bind.execute(
        sa.text(
            """
            UPDATE permissions
            SET is_implemented = true, updated_at = :now
            WHERE code IN ('guests.read', 'guests.manage', 'guests.read_sensitive')
            """
        ),
        {"now": now},
    )

    new_perms = (
        (
            "guests.create",
            "create",
            "Create new guest profiles.",
            ("admin", "manager", "receptionist"),
        ),
        (
            "guests.update",
            "update",
            "Update operational guest profiles.",
            ("admin", "manager", "receptionist"),
        ),
        (
            "guests.archive",
            "archive",
            "Archive guest profiles without deletion.",
            ("admin", "manager"),
        ),
        (
            "guests.reactivate",
            "reactivate",
            "Reactivate archived guest profiles.",
            ("admin", "manager"),
        ),
        (
            "guests.identity.read",
            "identity.read",
            "View masked guest identification references.",
            ("admin", "manager", "receptionist"),
        ),
        (
            "guests.identity.manage",
            "identity.manage",
            "Record/update masked guest ID references.",
            ("admin", "manager", "receptionist"),
        ),
        (
            "guests.history.read",
            "history.read",
            "View guest operational history.",
            ("admin", "manager"),
        ),
    )

    for code, action, description, role_codes in new_perms:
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
                        (:id, :code, 'guests', :action, :description, true, :now, :now)
                    """
                ),
                {
                    "id": perm_id,
                    "code": code,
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
    op.add_column("guests", sa.Column("normalized_name", sa.String(length=150), nullable=True))
    op.add_column("guests", sa.Column("phone_normalized", sa.String(length=24), nullable=True))
    op.add_column("guests", sa.Column("nationality", sa.String(length=80), nullable=True))
    op.add_column(
        "guests",
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "guests",
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "guests",
        sa.Column("archived_by_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column("guests", sa.Column("archive_reason", sa.Text(), nullable=True))

    # Backfill normalized_name safely for any pre-existing guests before NOT NULL.
    op.execute(
        "UPDATE guests SET normalized_name = lower(regexp_replace(trim(full_name), '\\s+', ' ', 'g')) "
        "WHERE normalized_name IS NULL"
    )
    op.alter_column("guests", "normalized_name", nullable=False)

    op.create_foreign_key(
        "fk_guests_archived_by_id_staff_users",
        "guests",
        "staff_users",
        ["archived_by_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_guests_normalized_name", "guests", ["normalized_name"])
    op.create_index("ix_guests_phone_normalized", "guests", ["phone_normalized"])
    op.create_index("ix_guests_is_archived", "guests", ["is_archived"])

    op.create_table(
        "guest_identification_references",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("hotel_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("guest_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "document_type",
            sa.Enum(
                "aadhaar",
                "passport",
                "national_id",
                "driving_license",
                "voter_id",
                "other",
                name="guest_id_type",
                native_enum=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("masked_reference", sa.String(length=64), nullable=False),
        sa.Column(
            "verification_status",
            sa.Enum(
                "unverified",
                "verified",
                "rejected",
                name="id_verification_status",
                native_enum=False,
                length=24,
            ),
            nullable=False,
            server_default="unverified",
        ),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verified_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("recorded_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "verification_status <> 'verified' OR verified_at IS NOT NULL",
            name="id_ref_verified_requires_timestamp",
        ),
        sa.ForeignKeyConstraint(
            ["hotel_id"],
            ["hotels.id"],
            name="fk_guest_identification_references_hotel_id_hotels",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["guest_id"],
            ["guests.id"],
            name="fk_guest_identification_references_guest_id_guests",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["verified_by_id"],
            ["staff_users.id"],
            name="fk_guest_identification_references_verified_by_id_staff_users",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by_id"],
            ["staff_users.id"],
            name="fk_guest_identification_references_recorded_by_id_staff_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_guest_identification_references"),
    )
    op.create_index(
        "ix_guest_identification_references_hotel_id",
        "guest_identification_references",
        ["hotel_id"],
    )
    op.create_index(
        "ix_guest_id_refs_guest_id",
        "guest_identification_references",
        ["guest_id"],
    )

    _seed_phase06_permissions()


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            DELETE FROM permissions WHERE code IN (
                'guests.create', 'guests.update', 'guests.archive', 'guests.reactivate',
                'guests.identity.read', 'guests.identity.manage', 'guests.history.read'
            )
            """
        )
    )
    bind.execute(
        sa.text(
            """
            UPDATE permissions SET is_implemented = false
            WHERE code IN ('guests.read', 'guests.manage', 'guests.read_sensitive')
            """
        )
    )
    op.drop_table("guest_identification_references")
    op.drop_index("ix_guests_is_archived", table_name="guests")
    op.drop_index("ix_guests_phone_normalized", table_name="guests")
    op.drop_index("ix_guests_normalized_name", table_name="guests")
    op.drop_constraint("fk_guests_archived_by_id_staff_users", "guests", type_="foreignkey")
    op.drop_column("guests", "archive_reason")
    op.drop_column("guests", "archived_by_id")
    op.drop_column("guests", "archived_at")
    op.drop_column("guests", "is_archived")
    op.drop_column("guests", "nationality")
    op.drop_column("guests", "phone_normalized")
    op.drop_column("guests", "normalized_name")
