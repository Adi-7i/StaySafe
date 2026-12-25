"""Real PostgreSQL integration and concurrency tests against remote ``stayeasy_test``.

These tests intentionally skip when ``STAYEASY_TEST_DATABASE_URL`` is not set.
All mutating operations enforce the test database identity guard so they can
never touch ``stayeasy`` or any unrelated database.
Do NOT substitute SQLite for PostgreSQL tests.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError
from sqlalchemy.orm import Session, sessionmaker

from stayeasy.core.config import Settings, normalize_psycopg_url
from stayeasy.core.constants import (
    AllocationStatus,
    BookingSource,
    BookingStatus,
    PaymentMethod,
    PaymentType,
)
from stayeasy.core.database import DatabaseManager, unit_of_work
from stayeasy.core.db_guards import (
    assert_live_engine_is_test_db,
    assert_test_url_targets_expected_db,
)
from stayeasy.core.time import utc_now
from stayeasy.modules.audit.models import AuditLog
from stayeasy.modules.bookings.models import Booking, RoomAllocation
from stayeasy.modules.guests.models import Guest
from stayeasy.modules.hotel.models import Floor, Hotel, Room, RoomType
from stayeasy.modules.payments.models import Payment

_SETTINGS = Settings()
_TEST_RUNTIME_URL = _SETTINGS.test_database_url_value or ""
_TEST_MIGRATION_URL = _SETTINGS.test_database_migration_url_value or ""

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(
        not _TEST_RUNTIME_URL,
        reason=(
            "STAYEASY_TEST_DATABASE_URL is not configured; "
            "remote PostgreSQL integration tests skipped."
        ),
    ),
]


@pytest.fixture(scope="module")
def migrated_test_engine() -> Iterator[Engine]:
    """Verify test DB identity, test upgrade->downgrade->upgrade, yield runtime engine."""
    assert_test_url_targets_expected_db(
        _TEST_RUNTIME_URL,
        expected_test_db=_SETTINGS.test_database_name,
        forbidden_db=_SETTINGS.dev_database_name,
    )
    if _TEST_MIGRATION_URL:
        assert_test_url_targets_expected_db(
            _TEST_MIGRATION_URL,
            expected_test_db=_SETTINGS.test_database_name,
            forbidden_db=_SETTINGS.dev_database_name,
        )
        cfg = Config("alembic.ini")
        cfg.set_main_option("script_location", "migrations")
        cfg.cmd_opts = type("Opts", (), {"x": ["target=test"]})()
        command.upgrade(cfg, "head")
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")

    engine = create_engine(normalize_psycopg_url(_TEST_RUNTIME_URL), hide_parameters=True)
    assert_live_engine_is_test_db(engine, expected_test_db=_SETTINGS.test_database_name)
    try:
        yield engine
    finally:
        engine.dispose()


def test_postgres_connectivity_version_and_schema(migrated_test_engine: Engine) -> None:
    with migrated_test_engine.connect() as conn:
        version = conn.execute(text("SHOW server_version")).scalar_one()
        assert version
        ext = conn.execute(
            text("SELECT extname FROM pg_extension WHERE extname = 'btree_gist'")
        ).scalar_one_or_none()
        assert ext == "btree_gist"

    tables = set(inspect(migrated_test_engine).get_table_names())
    expected = {
        "staff_users",
        "staff_permission_overrides",
        "staff_sessions",
        "audit_logs",
        "hotels",
        "floors",
        "room_types",
        "rooms",
        "guests",
        "bookings",
        "booking_occupants",
        "room_allocations",
        "stays",
        "payments",
        "idempotency_records",
    }
    assert expected.issubset(tables)


def test_constraints_transactions_timestamps_and_decimal_precision(
    migrated_test_engine: Engine,
) -> None:
    factory = sessionmaker(bind=migrated_test_engine, expire_on_commit=False)
    hotel_id = uuid.uuid4()
    floor_id = uuid.uuid4()
    rt_id = uuid.uuid4()
    room_id = uuid.uuid4()
    guest_id = uuid.uuid4()
    booking_id = uuid.uuid4()
    ts = datetime(2026, 12, 25, 12, 30, 0, tzinfo=UTC)

    # Atomic commit + UTC timestamp + exact Decimal precision + single-hotel invariant
    with Session(migrated_test_engine) as s, unit_of_work(s):
        s.execute(text("DELETE FROM payments"))
        s.execute(text("DELETE FROM stays"))
        s.execute(text("DELETE FROM room_allocations"))
        s.execute(text("DELETE FROM booking_occupants"))
        s.execute(text("DELETE FROM bookings"))
        s.execute(text("DELETE FROM guests"))
        s.execute(text("DELETE FROM rooms"))
        s.execute(text("DELETE FROM room_types"))
        s.execute(text("DELETE FROM floors"))
        s.execute(text("DELETE FROM audit_logs"))
        s.execute(text("DELETE FROM hotels"))

    with factory() as s, unit_of_work(s):
        s.add(
            Hotel(
                id=hotel_id,
                singleton_key=True,
                name="Test Hotel",
                code="TST",
                timezone="UTC",
                currency_code="INR",
                created_at=ts,
                updated_at=ts,
            )
        )
        s.add(Floor(id=floor_id, hotel_id=hotel_id, floor_number=1, name="First"))
        s.add(
            RoomType(
                id=rt_id,
                hotel_id=hotel_id,
                code="STD",
                name="Standard",
                max_occupancy=2,
                base_rate=Decimal("1000.10"),
            )
        )
        s.add(
            Room(
                id=room_id,
                hotel_id=hotel_id,
                room_number="101",
                floor_id=floor_id,
                room_type_id=rt_id,
            )
        )
        s.add(Guest(id=guest_id, hotel_id=hotel_id, full_name="Integration Guest"))
        s.flush()
        s.add(
            Booking(
                id=booking_id,
                hotel_id=hotel_id,
                booking_reference="SE-INT-001",
                primary_guest_id=guest_id,
                source=BookingSource.ADVANCE,
                status=BookingStatus.CONFIRMED,
                check_in_date=date(2026, 12, 26),
                check_out_date=date(2026, 12, 28),
                guest_count=1,
                agreed_nightly_rate=Decimal("1000.10"),
                expected_amount=Decimal("2000.20"),
            )
        )
        s.flush()
        s.add(
            RoomAllocation(
                booking_id=booking_id,
                room_id=room_id,
                start_date=date(2026, 12, 26),
                end_date=date(2026, 12, 28),
                agreed_nightly_rate=Decimal("1000.10"),
                status=AllocationStatus.RESERVED,
            )
        )
        s.add(
            Payment(
                hotel_id=hotel_id,
                booking_id=booking_id,
                payment_type=PaymentType.PAYMENT,
                method=PaymentMethod.UPI,
                amount=Decimal("0.10"),
            )
        )
        s.add(
            Payment(
                hotel_id=hotel_id,
                booking_id=booking_id,
                payment_type=PaymentType.PAYMENT,
                method=PaymentMethod.CASH,
                amount=Decimal("0.20"),
            )
        )
        s.add(
            AuditLog(
                actor_id=None,
                action="test.commit",
                target_type="booking",
                target_id=str(booking_id),
                occurred_at=utc_now(),
            )
        )

    # Verify exact NUMERIC(12, 2) sum and UTC timestamp
    with factory() as s:
        loaded_hotel = s.get(Hotel, hotel_id)
        assert loaded_hotel is not None
        assert loaded_hotel.created_at.utcoffset() == UTC.utcoffset(ts)
        total_paid = s.execute(text("SELECT SUM(amount) FROM payments")).scalar_one()
        assert total_paid == Decimal("0.30")

    # Verify atomic rollback leaves no partial audit or booking row
    rollback_ref = "SE-INT-ROLLBACK"
    with pytest.raises(RuntimeError, match="forced"), factory() as s, unit_of_work(s):
        b = Booking(
            hotel_id=hotel_id,
            booking_reference=rollback_ref,
            primary_guest_id=guest_id,
            source=BookingSource.ADVANCE,
            status=BookingStatus.PENDING,
            check_in_date=date(2026, 12, 29),
            check_out_date=date(2026, 12, 30),
            guest_count=1,
            agreed_nightly_rate=Decimal("1000.00"),
            expected_amount=Decimal("1000.00"),
        )
        s.add(b)
        s.flush()
        s.add(
            AuditLog(
                actor_id=None,
                action="test.rollback",
                target_type="booking",
                target_id=str(b.id),
            )
        )
        raise RuntimeError("forced")

    with factory() as s:
        assert (
            s.execute(
                text("SELECT COUNT(*) FROM bookings WHERE booking_reference = :r"),
                {"r": rollback_ref},
            ).scalar_one()
            == 0
        )
        assert (
            s.execute(
                text("SELECT COUNT(*) FROM audit_logs WHERE action = 'test.rollback'")
            ).scalar_one()
            == 0
        )

    # Concurrent double-booking conflict enforced by PostgreSQL GiST exclusion (23P01)
    def _attempt_overlap(_idx: int) -> str:
        with Session(migrated_test_engine) as s:
            try:
                b = Booking(
                    hotel_id=hotel_id,
                    booking_reference=f"SE-RACE-{uuid.uuid4().hex[:8]}",
                    primary_guest_id=guest_id,
                    source=BookingSource.ADVANCE,
                    status=BookingStatus.CONFIRMED,
                    check_in_date=date(2027, 1, 10),
                    check_out_date=date(2027, 1, 12),
                    guest_count=1,
                    agreed_nightly_rate=Decimal("1000.00"),
                    expected_amount=Decimal("2000.00"),
                )
                s.add(b)
                s.flush()
                s.add(
                    RoomAllocation(
                        booking_id=b.id,
                        room_id=room_id,
                        start_date=date(2027, 1, 10),
                        end_date=date(2027, 1, 12),
                        agreed_nightly_rate=Decimal("1000.00"),
                        status=AllocationStatus.RESERVED,
                    )
                )
                s.commit()
                return "ok"
            except IntegrityError as exc:
                s.rollback()
                sqlstate = getattr(exc.orig, "sqlstate", None)
                return f"conflict:{sqlstate}"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = sorted(pool.map(_attempt_overlap, (1, 2)))
    assert outcomes == ["conflict:23P01", "ok"]


def test_runtime_role_is_least_privilege_and_readiness_ok(migrated_test_engine: Engine) -> None:
    mgr = DatabaseManager(settings=Settings(env="test", database_url=_SETTINGS.test_database_url))
    try:
        state, _ = mgr.check_readiness()
        assert state == "ok"
    finally:
        mgr.dispose()

    with migrated_test_engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT rolsuper, rolcreatedb, rolcreaterole "
                "FROM pg_roles WHERE rolname = current_user"
            )
        ).one()
        assert row == (False, False, False)

    # Runtime role must not be permitted to execute DDL
    with pytest.raises(ProgrammingError), migrated_test_engine.connect() as conn:
        conn.execute(text("CREATE TABLE should_fail_runtime (id int)"))


def test_pool_exhaustion_is_bounded() -> None:
    engine = create_engine(
        normalize_psycopg_url(_TEST_RUNTIME_URL),
        pool_size=1,
        max_overflow=0,
        pool_timeout=1,
        hide_parameters=True,
    )
    try:
        with engine.connect(), pytest.raises(SQLAlchemyTimeoutError):
            engine.connect()
    finally:
        engine.dispose()
