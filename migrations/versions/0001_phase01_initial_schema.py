"""Phase 01 initial PostgreSQL schema.

Includes ``btree_gist`` extension and GiST exclusion constraint preventing
overlapping active room allocations (``status IN ('reserved', 'occupied')``)
using half-open ``[start_date, end_date)`` intervals.

NOTE: Verify that the remote PostgreSQL role has permission to run
``CREATE EXTENSION IF NOT EXISTS btree_gist;`` before applying this migration.

Revision ID: 0001_phase01_initial_schema
Revises:
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_phase01_initial_schema"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    migration_config = op.get_context().config
    extension_schema = (
        migration_config.attributes.get("test_btree_gist_schema")
        if migration_config is not None
        else None
    )
    room_opclass = ""
    if extension_schema is None:
        op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    else:
        # Resolve only the required opclass outside the run schema, without extending search_path.
        namespace = op.get_bind().dialect.identifier_preparer.quote_identifier(extension_schema)
        room_opclass = f" {namespace}.gist_uuid_ops"

    op.create_table(
        "staff_users",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("full_name", sa.String(length=150), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column(
            "role",
            sa.Enum(
                "receptionist", "manager", "admin", name="staff_role", native_enum=False, length=32
            ),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_staff_users"),
        sa.UniqueConstraint("email", name="uq_staff_users_email"),
    )

    op.create_table(
        "staff_permission_overrides",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("staff_user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("permission", sa.String(length=64), nullable=False),
        sa.Column("effect", sa.String(length=10), nullable=False),
        sa.Column("updated_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("effect IN ('allow', 'deny')", name="valid_override_effect"),
        sa.ForeignKeyConstraint(
            ["staff_user_id"],
            ["staff_users.id"],
            name="fk_staff_permission_overrides_staff_user_id_staff_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["staff_users.id"],
            name="fk_staff_permission_overrides_updated_by_id_staff_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_staff_permission_overrides"),
        sa.UniqueConstraint("staff_user_id", "permission", name="uq_staff_perm_override"),
    )
    op.create_index(
        "ix_staff_permission_overrides_staff_user_id",
        "staff_permission_overrides",
        ["staff_user_id"],
    )

    op.create_table(
        "staff_sessions",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("staff_user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["staff_user_id"],
            ["staff_users.id"],
            name="fk_staff_sessions_staff_user_id_staff_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_staff_sessions"),
        sa.UniqueConstraint("token_hash", name="uq_staff_sessions_token_hash"),
    )
    op.create_index("ix_staff_sessions_staff_user_id", "staff_sessions", ["staff_user_id"])
    op.create_index(
        "ix_staff_sessions_user_active", "staff_sessions", ["staff_user_id", "revoked_at"]
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("actor_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("target_type", sa.String(length=64), nullable=False),
        sa.Column("target_id", sa.String(length=64), nullable=False),
        sa.Column("old_values", sa.JSON(), nullable=True),
        sa.Column("new_values", sa.JSON(), nullable=True),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["staff_users.id"],
            name="fk_audit_logs_actor_id_staff_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_audit_logs"),
    )
    op.create_index("ix_audit_logs_actor_id", "audit_logs", ["actor_id"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_logs_target", "audit_logs", ["target_type", "target_id"])
    op.create_index("ix_audit_logs_occurred_at", "audit_logs", ["occurred_at"])

    op.create_table(
        "hotels",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("singleton_key", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False, server_default="UTC"),
        sa.Column("currency_code", sa.String(length=3), nullable=False, server_default="INR"),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("contact_phone", sa.String(length=32), nullable=True),
        sa.Column("contact_email", sa.String(length=255), nullable=True),
        sa.Column("default_check_in_time", sa.String(length=10), nullable=True),
        sa.Column("default_check_out_time", sa.String(length=10), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("singleton_key IS TRUE", name="single_hotel_only"),
        sa.CheckConstraint("currency_code ~ '^[A-Z]{3}$'", name="hotel_currency_iso3"),
        sa.PrimaryKeyConstraint("id", name="pk_hotels"),
        sa.UniqueConstraint("singleton_key", name="uq_hotels_singleton_key"),
        sa.UniqueConstraint("code", name="uq_hotels_code"),
    )

    op.create_table(
        "floors",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("hotel_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("floor_number", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["hotel_id"], ["hotels.id"], name="fk_floors_hotel_id_hotels", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_floors"),
        sa.UniqueConstraint("floor_number", name="uq_floors_floor_number"),
    )
    op.create_index("ix_floors_hotel_id", "floors", ["hotel_id"])

    op.create_table(
        "room_types",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("hotel_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("max_occupancy", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("base_rate", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("max_occupancy >= 1", name="room_type_capacity_positive"),
        sa.CheckConstraint("base_rate >= 0", name="room_type_base_rate_non_negative"),
        sa.ForeignKeyConstraint(
            ["hotel_id"], ["hotels.id"], name="fk_room_types_hotel_id_hotels", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_room_types"),
        sa.UniqueConstraint("code", name="uq_room_types_code"),
    )
    op.create_index("ix_room_types_hotel_id", "room_types", ["hotel_id"])

    op.create_table(
        "rooms",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("hotel_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("room_number", sa.String(length=32), nullable=False),
        sa.Column("floor_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("room_type_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("capacity_override", sa.Integer(), nullable=True),
        sa.Column("base_rate_override", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "operational_state",
            sa.Enum(
                "ready",
                "cleaning",
                "maintenance",
                name="operational_state",
                native_enum=False,
                length=24,
            ),
            nullable=False,
            server_default="ready",
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "capacity_override IS NULL OR capacity_override >= 1",
            name="room_capacity_override_positive",
        ),
        sa.CheckConstraint(
            "base_rate_override IS NULL OR base_rate_override >= 0",
            name="room_base_rate_override_non_negative",
        ),
        sa.ForeignKeyConstraint(
            ["hotel_id"], ["hotels.id"], name="fk_rooms_hotel_id_hotels", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["floor_id"], ["floors.id"], name="fk_rooms_floor_id_floors", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["room_type_id"],
            ["room_types.id"],
            name="fk_rooms_room_type_id_room_types",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_rooms"),
        sa.UniqueConstraint("room_number", name="uq_rooms_room_number"),
    )
    op.create_index("ix_rooms_hotel_id", "rooms", ["hotel_id"])
    op.create_index("ix_rooms_floor_id", "rooms", ["floor_id"])
    op.create_index("ix_rooms_room_type_id", "rooms", ["room_type_id"])
    op.create_index("ix_rooms_is_active", "rooms", ["is_active"])
    op.create_index("ix_rooms_operational_state", "rooms", ["operational_state"])

    op.create_table(
        "guests",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("hotel_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("full_name", sa.String(length=150), nullable=False),
        sa.Column("phone", sa.String(length=32), nullable=True),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column(
            "id_type",
            sa.Enum(
                "passport",
                "national_id",
                "driving_license",
                "voter_id",
                "other",
                name="guest_id_type",
                native_enum=False,
                length=32,
            ),
            nullable=True,
        ),
        sa.Column("id_reference", sa.String(length=100), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["hotel_id"], ["hotels.id"], name="fk_guests_hotel_id_hotels", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["staff_users.id"],
            name="fk_guests_created_by_id_staff_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_guests"),
    )
    op.create_index("ix_guests_hotel_id", "guests", ["hotel_id"])
    op.create_index("ix_guests_full_name", "guests", ["full_name"])
    op.create_index("ix_guests_phone", "guests", ["phone"])
    op.create_index("ix_guests_email", "guests", ["email"])

    op.create_table(
        "bookings",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("hotel_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("booking_reference", sa.String(length=32), nullable=False),
        sa.Column("primary_guest_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "source",
            sa.Enum("advance", "walk_in", name="booking_source", native_enum=False, length=24),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "confirmed",
                "checked_in",
                "checked_out",
                "cancelled",
                "no_show",
                name="booking_status",
                native_enum=False,
                length=24,
            ),
            nullable=False,
        ),
        sa.Column("check_in_date", sa.Date(), nullable=False),
        sa.Column("check_out_date", sa.Date(), nullable=False),
        sa.Column("guest_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("agreed_nightly_rate", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("expected_amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("cancelled_reason", sa.Text(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("check_out_date > check_in_date", name="booking_valid_dates"),
        sa.CheckConstraint("guest_count >= 1", name="booking_guest_count_positive"),
        sa.CheckConstraint("agreed_nightly_rate >= 0", name="booking_rate_non_negative"),
        sa.CheckConstraint("expected_amount >= 0", name="booking_expected_non_negative"),
        sa.ForeignKeyConstraint(
            ["hotel_id"], ["hotels.id"], name="fk_bookings_hotel_id_hotels", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["primary_guest_id"],
            ["guests.id"],
            name="fk_bookings_primary_guest_id_guests",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["staff_users.id"],
            name="fk_bookings_created_by_id_staff_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_bookings"),
        sa.UniqueConstraint("booking_reference", name="uq_bookings_booking_reference"),
    )
    op.create_index("ix_bookings_hotel_id", "bookings", ["hotel_id"])
    op.create_index("ix_bookings_primary_guest_id", "bookings", ["primary_guest_id"])
    op.create_index("ix_bookings_status", "bookings", ["status"])
    op.create_index(
        "ix_bookings_dates_status", "bookings", ["check_in_date", "check_out_date", "status"]
    )

    op.create_table(
        "booking_occupants",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("booking_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("guest_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("full_name", sa.String(length=150), nullable=False),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.ForeignKeyConstraint(
            ["booking_id"],
            ["bookings.id"],
            name="fk_booking_occupants_booking_id_bookings",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["guest_id"],
            ["guests.id"],
            name="fk_booking_occupants_guest_id_guests",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_booking_occupants"),
    )
    op.create_index("ix_booking_occupants_booking_id", "booking_occupants", ["booking_id"])

    op.create_table(
        "room_allocations",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("booking_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("room_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("agreed_nightly_rate", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "reserved",
                "occupied",
                "released",
                "cancelled",
                name="allocation_status",
                native_enum=False,
                length=24,
            ),
            nullable=False,
        ),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("release_reason", sa.String(length=200), nullable=True),
        sa.Column("created_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("end_date > start_date", name="allocation_valid_dates"),
        sa.CheckConstraint("agreed_nightly_rate >= 0", name="allocation_rate_non_negative"),
        sa.ForeignKeyConstraint(
            ["booking_id"],
            ["bookings.id"],
            name="fk_room_allocations_booking_id_bookings",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["room_id"], ["rooms.id"], name="fk_room_allocations_room_id_rooms", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["staff_users.id"],
            name="fk_room_allocations_created_by_id_staff_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_room_allocations"),
    )
    op.create_index("ix_room_allocations_booking_id", "room_allocations", ["booking_id"])
    op.create_index("ix_room_allocations_room_id", "room_allocations", ["room_id"])
    op.create_index("ix_room_allocations_status", "room_allocations", ["status"])
    op.create_index(
        "ix_room_allocations_room_dates", "room_allocations", ["room_id", "start_date", "end_date"]
    )

    # Database-level concurrency guard against overlapping active room allocations.
    # Half-open [start_date, end_date) permits back-to-back check-out/check-in on the same day.
    op.execute(
        f"""
        ALTER TABLE room_allocations
        ADD CONSTRAINT ex_room_allocations_no_active_overlap
        EXCLUDE USING gist (
            room_id{room_opclass} WITH =,
            daterange(start_date, end_date, '[)') WITH &&
        )
        WHERE (status IN ('reserved', 'occupied'))
        """
    )

    op.create_table(
        "stays",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("booking_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "status",
            sa.Enum("active", "completed", name="stay_status", native_enum=False, length=24),
            nullable=False,
        ),
        sa.Column("actual_check_in_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actual_check_out_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("checked_in_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("checked_out_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["booking_id"], ["bookings.id"], name="fk_stays_booking_id_bookings", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["checked_in_by_id"],
            ["staff_users.id"],
            name="fk_stays_checked_in_by_id_staff_users",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["checked_out_by_id"],
            ["staff_users.id"],
            name="fk_stays_checked_out_by_id_staff_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_stays"),
        sa.UniqueConstraint("booking_id", name="uq_stays_booking_id"),
    )
    op.create_index("ix_stays_status", "stays", ["status"])

    op.create_table(
        "payments",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("hotel_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("booking_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "payment_type",
            sa.Enum(
                "payment", "refund", "reversal", name="payment_type", native_enum=False, length=24
            ),
            nullable=False,
        ),
        sa.Column(
            "method",
            sa.Enum("cash", "upi", "card", name="payment_method", native_enum=False, length=24),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum("recorded", name="payment_status", native_enum=False, length=24),
            nullable=False,
        ),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("reference_code", sa.String(length=100), nullable=True),
        sa.Column("related_payment_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("recorded_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approved_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount > 0", name="payment_amount_positive"),
        sa.ForeignKeyConstraint(
            ["hotel_id"], ["hotels.id"], name="fk_payments_hotel_id_hotels", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["booking_id"],
            ["bookings.id"],
            name="fk_payments_booking_id_bookings",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["related_payment_id"],
            ["payments.id"],
            name="fk_payments_related_payment_id_payments",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by_id"],
            ["staff_users.id"],
            name="fk_payments_recorded_by_id_staff_users",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["approved_by_id"],
            ["staff_users.id"],
            name="fk_payments_approved_by_id_staff_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_payments"),
    )
    op.create_index("ix_payments_hotel_id", "payments", ["hotel_id"])
    op.create_index("ix_payments_booking_id", "payments", ["booking_id"])
    op.create_index("ix_payments_occurred_at", "payments", ["occurred_at"])
    op.create_index("ix_payments_booking_occurred", "payments", ["booking_id", "occurred_at"])

    op.create_table(
        "idempotency_records",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("scope", sa.String(length=64), nullable=False),
        sa.Column("key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("response_status", sa.Integer(), nullable=False),
        sa.Column("response_body", sa.JSON(), nullable=False),
        sa.Column("created_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["staff_users.id"],
            name="fk_idempotency_records_created_by_id_staff_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_idempotency_records"),
        sa.UniqueConstraint("scope", "key", name="uq_idempotency_scope_key"),
    )


def downgrade() -> None:
    op.drop_table("idempotency_records")
    op.drop_table("payments")
    op.drop_table("stays")
    op.execute(
        "ALTER TABLE room_allocations DROP CONSTRAINT IF EXISTS ex_room_allocations_no_active_overlap"
    )
    op.drop_table("room_allocations")
    op.drop_table("booking_occupants")
    op.drop_table("bookings")
    op.drop_table("guests")
    op.drop_table("rooms")
    op.drop_table("room_types")
    op.drop_table("floors")
    op.drop_table("hotels")
    op.drop_table("audit_logs")
    op.drop_table("staff_sessions")
    op.drop_table("staff_permission_overrides")
    op.drop_table("staff_users")
