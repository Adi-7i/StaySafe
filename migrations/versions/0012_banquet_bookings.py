"""Integrate banquet customers, booking agreements and actual occupancy."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from migrations.rbac_seed import seed_permission
from sqlalchemy.dialects import postgresql

revision: str = "0012_banquet_bookings"
down_revision: str | Sequence[str] | None = "0011_banquet_scheduling"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SUPPORTING_KEYS = (
    ("guests", "uq_guests_id_hotel", ["id", "hotel_id"]),
    ("event_types", "uq_event_types_id_hotel", ["id", "hotel_id"]),
    ("banquet_hall_rates", "uq_banquet_rates_id_hotel", ["id", "hotel_id"]),
    (
        "banquet_allocations",
        "uq_banquet_allocation_owner_hall",
        ["id", "reservation_id", "hall_id"],
    ),
)
_ALL_STAFF = ("admin", "manager", "receptionist")
_MANAGEMENT = ("admin", "manager")
_PERMISSIONS = (
    ("customers.read", "Read banquet customer summaries.", _ALL_STAFF),
    ("customers.create", "Register banquet customers.", _ALL_STAFF),
    ("customers.update", "Update banquet customer profiles.", _ALL_STAFF),
    ("customers.contacts.read", "Read and search protected banquet contacts.", _MANAGEMENT),
    ("bookings.read", "Read banquet bookings.", _ALL_STAFF),
    ("bookings.create", "Create banquet bookings.", _ALL_STAFF),
    ("bookings.update", "Amend banquet event details.", _MANAGEMENT),
    ("bookings.confirm", "Confirm banquet bookings.", _MANAGEMENT),
    ("bookings.reschedule", "Reschedule banquet bookings.", _MANAGEMENT),
    ("bookings.change_hall", "Change the hall on a pre-event booking.", _MANAGEMENT),
    ("bookings.extend", "Extend banquet events.", _MANAGEMENT),
    ("bookings.cancel", "Cancel pre-event banquet bookings.", _MANAGEMENT),
    ("events.start", "Record actual banquet event commencement.", _ALL_STAFF),
    ("events.complete", "Record actual banquet event completion.", _ALL_STAFF),
    ("bookings.history.read", "Read protected banquet booking history.", _MANAGEMENT),
)


def upgrade() -> None:
    for table, name, columns in _SUPPORTING_KEYS:
        op.create_unique_constraint(name, table, columns)
    op.create_table(
        "banquet_customers",
        sa.Column("hotel_id", sa.Uuid(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "individual",
                "organization",
                name="banquet_customer_kind",
                native_enum=False,
                length=16,
            ),
            nullable=False,
        ),
        sa.Column("guest_id", sa.Uuid(), nullable=True),
        sa.Column("organization_name", sa.String(length=150), nullable=True),
        sa.Column("primary_name", sa.String(length=150), nullable=True),
        sa.Column("phone", sa.String(length=24), nullable=True),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("address", sa.String(length=500), nullable=True),
        sa.Column("alternate_name", sa.String(length=150), nullable=True),
        sa.Column("alternate_phone", sa.String(length=24), nullable=True),
        sa.Column("alternate_email", sa.String(length=255), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        sa.Column("updated_by_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "(alternate_name IS NULL AND alternate_phone IS NULL AND alternate_email IS NULL) OR (alternate_name IS NOT NULL AND length(btrim(alternate_name)) > 0 AND alternate_phone IS NOT NULL AND alternate_phone ~ '^[+]?[0-9]{7,15}$')",
            name=op.f("ck_banquet_customers_alternate_contact_valid"),
        ),
        sa.CheckConstraint(
            "(guest_id IS NULL AND primary_name IS NOT NULL AND length(btrim(primary_name)) > 0 AND phone IS NOT NULL AND phone ~ '^[+]?[0-9]{7,15}$') OR (guest_id IS NOT NULL AND primary_name IS NULL AND phone IS NULL AND email IS NULL AND address IS NULL)",
            name=op.f("ck_banquet_customers_primary_contact_valid"),
        ),
        sa.CheckConstraint(
            "(kind = 'individual' AND organization_name IS NULL) OR (kind = 'organization' AND guest_id IS NULL AND organization_name IS NOT NULL AND length(btrim(organization_name)) > 0)",
            name=op.f("ck_banquet_customers_kind_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_customers_created_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["guest_id", "hotel_id"],
            ["guests.id", "guests.hotel_id"],
            name="fk_banquet_customers_guest_property",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hotel_id"],
            ["hotels.id"],
            name=op.f("fk_banquet_customers_hotel_id_hotels"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_customers_updated_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_banquet_customers")),
        sa.UniqueConstraint("id", "hotel_id", name="uq_banquet_customers_id_hotel"),
    )
    op.create_index("ix_banquet_customers_email", "banquet_customers", ["email"], unique=False)
    op.create_index(
        "ix_banquet_customers_hotel_kind", "banquet_customers", ["hotel_id", "kind"], unique=False
    )
    op.create_index("ix_banquet_customers_phone", "banquet_customers", ["phone"], unique=False)
    op.create_index(
        "uq_banquet_customers_guest",
        "banquet_customers",
        ["guest_id"],
        unique=True,
        postgresql_where=sa.text("guest_id IS NOT NULL"),
    )
    op.create_table(
        "banquet_bookings",
        sa.Column("hotel_id", sa.Uuid(), nullable=False),
        sa.Column("reference", sa.String(length=41), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("contact_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("event_type_id", sa.Uuid(), nullable=False),
        sa.Column("event_name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("operational_notes", sa.String(length=1000), nullable=True),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("external_reference", sa.String(length=128), nullable=True),
        sa.Column("hall_id", sa.Uuid(), nullable=False),
        sa.Column("layout_id", sa.Uuid(), nullable=True),
        sa.Column("allocation_id", sa.Uuid(), nullable=True),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("setup_minutes", sa.Integer(), nullable=False),
        sa.Column("cleanup_minutes", sa.Integer(), nullable=False),
        sa.Column("guest_count", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "provisional",
                "confirmed",
                "in_progress",
                "completed",
                "cancelled",
                name="banquet_booking_state",
                native_enum=False,
                length=16,
            ),
            nullable=False,
        ),
        sa.Column("rate_id", sa.Uuid(), nullable=True),
        sa.Column(
            "agreed_basis",
            sa.Enum(
                "hourly",
                "session",
                "full_day",
                name="banquet_agreed_basis",
                native_enum=False,
                length=16,
            ),
            nullable=True,
        ),
        sa.Column("agreed_rate", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("currency_code", sa.String(length=3), nullable=True),
        sa.Column("rate_effective_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("agreed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("agreed_by_id", sa.Uuid(), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_by_id", sa.Uuid(), nullable=True),
        sa.Column("actual_start_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_by_id", sa.Uuid(), nullable=True),
        sa.Column("actual_end_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_by_id", sa.Uuid(), nullable=True),
        sa.Column("cleanup_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cleanup_conflicts", sa.Integer(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_by_id", sa.Uuid(), nullable=True),
        sa.Column("cancellation_reason", sa.String(length=500), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        sa.Column("updated_by_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "(confirmed_at IS NULL AND confirmed_by_id IS NULL AND allocation_id IS NULL AND agreed_basis IS NULL AND agreed_rate IS NULL AND currency_code IS NULL AND rate_effective_from IS NULL AND agreed_at IS NULL AND agreed_by_id IS NULL) OR (confirmed_at IS NOT NULL AND confirmed_by_id IS NOT NULL AND allocation_id IS NOT NULL AND rate_id IS NOT NULL AND agreed_basis IS NOT NULL AND agreed_basis IN ('hourly','session','full_day') AND agreed_rate IS NOT NULL AND agreed_rate >= 0 AND agreed_rate < 10000000000 AND currency_code IS NOT NULL AND currency_code ~ '^[A-Z]{3}$' AND rate_effective_from IS NOT NULL AND agreed_at IS NOT NULL AND agreed_by_id IS NOT NULL)",
            name=op.f("ck_banquet_bookings_agreement_valid"),
        ),
        sa.CheckConstraint(
            "(status = 'provisional' AND confirmed_at IS NULL AND actual_start_at IS NULL AND actual_end_at IS NULL AND cancelled_at IS NULL) OR (status = 'confirmed' AND confirmed_at IS NOT NULL AND actual_start_at IS NULL AND actual_end_at IS NULL AND cancelled_at IS NULL) OR (status = 'in_progress' AND confirmed_at IS NOT NULL AND actual_start_at IS NOT NULL AND actual_end_at IS NULL AND cancelled_at IS NULL) OR (status = 'completed' AND confirmed_at IS NOT NULL AND actual_start_at IS NOT NULL AND actual_end_at IS NOT NULL AND cancelled_at IS NULL) OR (status = 'cancelled' AND cancelled_at IS NOT NULL AND actual_start_at IS NULL AND actual_end_at IS NULL)",
            name=op.f("ck_banquet_bookings_state_valid"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(contact_snapshot) = 'object' AND contact_snapshot ? 'primary' AND jsonb_typeof(contact_snapshot->'primary') = 'object'",
            name=op.f("ck_banquet_bookings_contact_snapshot_valid"),
        ),
        sa.CheckConstraint(
            "reference ~ '^BQT-[0-9]{4}-[A-F0-9]{32}$' AND source ~ '^[A-Z][A-Z0-9_-]{0,31}$' AND length(btrim(event_name)) > 0",
            name=op.f("ck_banquet_bookings_identity_valid"),
        ),
        sa.CheckConstraint(
            "(actual_end_at IS NULL AND completed_by_id IS NULL AND cleanup_until IS NULL AND cleanup_conflicts IS NULL) OR (actual_end_at IS NOT NULL AND actual_start_at IS NOT NULL AND actual_end_at >= actual_start_at AND completed_by_id IS NOT NULL AND cleanup_until IS NOT NULL AND cleanup_until >= actual_end_at AND cleanup_conflicts IS NOT NULL AND cleanup_conflicts >= 0)",
            name=op.f("ck_banquet_bookings_completion_valid"),
        ),
        sa.CheckConstraint(
            "(actual_start_at IS NULL AND started_by_id IS NULL) OR (actual_start_at IS NOT NULL AND started_by_id IS NOT NULL AND actual_start_at >= confirmed_at AND actual_start_at >= start_at AND actual_start_at < end_at)",
            name=op.f("ck_banquet_bookings_start_valid"),
        ),
        sa.CheckConstraint(
            "(cancelled_at IS NULL AND cancelled_by_id IS NULL AND cancellation_reason IS NULL) OR (cancelled_at IS NOT NULL AND cancelled_by_id IS NOT NULL AND cancellation_reason IS NOT NULL AND length(btrim(cancellation_reason)) > 0)",
            name=op.f("ck_banquet_bookings_cancellation_valid"),
        ),
        sa.CheckConstraint(
            "isfinite(start_at) AND isfinite(end_at) AND start_at < end_at AND setup_minutes BETWEEN 0 AND 10080 AND cleanup_minutes BETWEEN 0 AND 10080 AND guest_count > 0",
            name=op.f("ck_banquet_bookings_schedule_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["agreed_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_bookings_agreed_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["allocation_id", "id", "hall_id"],
            [
                "banquet_allocations.id",
                "banquet_allocations.reservation_id",
                "banquet_allocations.hall_id",
            ],
            name="fk_banquet_bookings_owned_allocation",
            initially="DEFERRED",
            deferrable=True,
        ),
        sa.ForeignKeyConstraint(
            ["cancelled_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_bookings_cancelled_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["completed_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_bookings_completed_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["confirmed_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_bookings_confirmed_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_bookings_created_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id", "hotel_id"],
            ["banquet_customers.id", "banquet_customers.hotel_id"],
            name="fk_banquet_bookings_customer_property",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["event_type_id", "hotel_id"],
            ["event_types.id", "event_types.hotel_id"],
            name="fk_banquet_bookings_event_type_property",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hall_id", "hotel_id"],
            ["banquet_halls.id", "banquet_halls.hotel_id"],
            name="fk_banquet_bookings_hall_property",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["id", "hotel_id"],
            ["banquet_reservations.id", "banquet_reservations.hotel_id"],
            name="fk_banquet_bookings_owner_property",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["layout_id", "hall_id"],
            ["banquet_hall_layouts.id", "banquet_hall_layouts.hall_id"],
            name="fk_banquet_bookings_layout_hall",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["rate_id", "hotel_id"],
            ["banquet_hall_rates.id", "banquet_hall_rates.hotel_id"],
            name="fk_banquet_bookings_rate_property",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["started_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_bookings_started_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["staff_users.id"],
            name=op.f("fk_banquet_bookings_updated_by_id_staff_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_banquet_bookings")),
        sa.UniqueConstraint("reference", name=op.f("uq_banquet_bookings_reference")),
    )
    op.create_index(
        "ix_banquet_bookings_customer_start",
        "banquet_bookings",
        ["customer_id", "start_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_banquet_bookings_event_type", "banquet_bookings", ["event_type_id"], unique=False
    )
    op.create_index(
        "ix_banquet_bookings_hall_cleanup",
        "banquet_bookings",
        ["hall_id", "cleanup_until"],
        unique=False,
        postgresql_where=sa.text("status = 'completed'"),
    )
    op.create_index(
        "ix_banquet_bookings_hall_start", "banquet_bookings", ["hall_id", "start_at"], unique=False
    )
    op.create_index(
        "ix_banquet_bookings_hotel_start",
        "banquet_bookings",
        ["hotel_id", "start_at", "id"],
        unique=False,
    )
    op.create_index("ix_banquet_bookings_layout", "banquet_bookings", ["layout_id"], unique=False)
    op.create_index("ix_banquet_bookings_rate", "banquet_bookings", ["rate_id"], unique=False)
    op.create_index(
        "uq_banquet_bookings_in_progress_hall",
        "banquet_bookings",
        ["hall_id"],
        unique=True,
        postgresql_where=sa.text("status = 'in_progress'"),
    )

    op.execute(
        """
        CREATE FUNCTION protect_banquet_booking_update() RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF OLD.status IN ('completed', 'cancelled')
                OR NEW.id IS DISTINCT FROM OLD.id
                OR NEW.hotel_id IS DISTINCT FROM OLD.hotel_id
                OR NEW.reference IS DISTINCT FROM OLD.reference
                OR NEW.source IS DISTINCT FROM OLD.source
                OR NEW.created_at IS DISTINCT FROM OLD.created_at
                OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
                OR (OLD.confirmed_at IS NOT NULL AND (
                    NEW.confirmed_at IS DISTINCT FROM OLD.confirmed_at
                    OR NEW.confirmed_by_id IS DISTINCT FROM OLD.confirmed_by_id
                    OR NEW.customer_id IS DISTINCT FROM OLD.customer_id
                    OR NEW.contact_snapshot IS DISTINCT FROM OLD.contact_snapshot
                    OR NEW.event_type_id IS DISTINCT FROM OLD.event_type_id
                    OR NEW.allocation_id IS DISTINCT FROM OLD.allocation_id
                ))
                OR (OLD.actual_start_at IS NOT NULL AND (
                    NEW.actual_start_at IS DISTINCT FROM OLD.actual_start_at
                    OR NEW.started_by_id IS DISTINCT FROM OLD.started_by_id
                    OR NEW.hall_id IS DISTINCT FROM OLD.hall_id
                    OR NEW.layout_id IS DISTINCT FROM OLD.layout_id
                    OR NEW.start_at IS DISTINCT FROM OLD.start_at
                    OR NEW.setup_minutes IS DISTINCT FROM OLD.setup_minutes
                    OR NEW.cleanup_minutes IS DISTINCT FROM OLD.cleanup_minutes
                    OR NEW.guest_count IS DISTINCT FROM OLD.guest_count
                    OR NEW.end_at < OLD.end_at
                    OR NEW.rate_id IS DISTINCT FROM OLD.rate_id
                    OR NEW.agreed_rate IS DISTINCT FROM OLD.agreed_rate
                    OR NEW.agreed_basis IS DISTINCT FROM OLD.agreed_basis
                    OR NEW.currency_code IS DISTINCT FROM OLD.currency_code
                    OR NEW.agreed_at IS DISTINCT FROM OLD.agreed_at
                    OR NEW.agreed_by_id IS DISTINCT FROM OLD.agreed_by_id
                    OR NEW.rate_effective_from IS DISTINCT FROM OLD.rate_effective_from
                ))
            THEN
                RAISE EXCEPTION 'Banquet booking identity, confirmed contact or execution is immutable'
                    USING ERRCODE = '42501';
            END IF;
            IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
                (OLD.status = 'provisional' AND NEW.status IN ('confirmed', 'cancelled'))
                OR (OLD.status = 'confirmed' AND NEW.status IN ('in_progress', 'cancelled'))
                OR (OLD.status = 'in_progress' AND NEW.status = 'completed')
            ) THEN
                RAISE EXCEPTION 'Invalid banquet booking transition' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE FUNCTION check_banquet_booking_allocation() RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            expected banquet_bookings%ROWTYPE;
            booking_id uuid;
        BEGIN
            IF TG_TABLE_NAME = 'banquet_allocations' THEN
                booking_id := NEW.reservation_id;
            ELSE
                booking_id := NEW.id;
            END IF;
            IF booking_id IS NULL THEN
                RETURN NULL;
            END IF;
            SELECT * INTO expected FROM banquet_bookings WHERE id = booking_id;
            IF NOT FOUND THEN
                -- B03 can use its standalone owner without a B04 booking.
                RETURN NULL;
            END IF;
            IF expected.allocation_id IS NULL THEN
                IF EXISTS (
                    SELECT FROM banquet_allocations
                    WHERE reservation_id = booking_id AND released_at IS NULL
                ) THEN
                    RAISE EXCEPTION 'This banquet booking cannot have a blocking allocation'
                        USING ERRCODE = '23514', CONSTRAINT = 'ck_banquet_booking_projection';
                END IF;
            ELSIF NOT EXISTS (
                SELECT FROM banquet_allocations AS allocation
                WHERE allocation.id = expected.allocation_id
                    AND allocation.reservation_id = booking_id
                    AND allocation.hall_id = expected.hall_id
                    AND allocation.layout_id IS NOT DISTINCT FROM expected.layout_id
                    AND allocation.guest_count = expected.guest_count
                    AND allocation.start_at = expected.start_at
                    AND allocation.end_at = expected.end_at
                    AND allocation.setup_minutes = expected.setup_minutes
                    AND allocation.cleanup_minutes = expected.cleanup_minutes
                    AND (allocation.released_at IS NOT NULL) = (expected.status = 'cancelled')
            ) THEN
                RAISE EXCEPTION 'The banquet booking and allocation must agree'
                    USING ERRCODE = '23514', CONSTRAINT = 'ck_banquet_booking_projection';
            END IF;
            RETURN NULL;
        END;
        $$;
        """
    )
    op.execute(
        "CREATE TRIGGER protect_banquet_booking_update BEFORE UPDATE ON banquet_bookings "
        "FOR EACH ROW EXECUTE FUNCTION protect_banquet_booking_update()"
    )
    for table in ("banquet_bookings", "banquet_customers"):
        op.execute(
            f"CREATE TRIGGER retain_banquet_records BEFORE DELETE OR TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION reject_append_only_mutation()"
        )
    for table in ("banquet_bookings", "banquet_allocations"):
        op.execute(
            f"CREATE CONSTRAINT TRIGGER check_banquet_booking_allocation "
            f"AFTER INSERT OR UPDATE ON {table} DEFERRABLE INITIALLY DEFERRED "
            "FOR EACH ROW EXECUTE FUNCTION check_banquet_booking_allocation()"
        )
    for action, description, roles in _PERMISSIONS:
        seed_permission(f"banquet.{action}", "banquet", action, description, roles)


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            LOCK TABLE banquet_bookings, banquet_customers IN ACCESS EXCLUSIVE MODE;
            IF EXISTS (SELECT FROM banquet_bookings) OR EXISTS (SELECT FROM banquet_customers)
            THEN
                RAISE EXCEPTION 'Banquet bookings or customers exist. Use the reviewed recovery procedure.';
            END IF;
        END;
        $$;
        """
    )
    for action, _, _ in _PERMISSIONS:
        op.execute(
            sa.text("DELETE FROM permissions WHERE code = :code").bindparams(
                code=f"banquet.{action}"
            )
        )
    op.execute("DROP TRIGGER check_banquet_booking_allocation ON banquet_allocations")
    op.drop_table("banquet_bookings")
    op.drop_table("banquet_customers")
    op.execute("DROP FUNCTION check_banquet_booking_allocation()")
    op.execute("DROP FUNCTION protect_banquet_booking_update()")
    for table, name, _ in reversed(_SUPPORTING_KEYS):
        op.drop_constraint(name, table, type_="unique")
