"""B03 scheduling behavior, PostgreSQL invariants, and independent transaction races."""

import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier
from typing import Any

import pytest
from sqlalchemy import func, insert, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError
from sqlalchemy.orm import Session, aliased
from tests.conftest import make_actor
from tests.test_postgres_banquet import BanquetFixture, _body
from tests.test_postgres_banquet import banquet_fixture as banquet_fixture

from stayeasy.core.constants import ClimateType, StaffRole
from stayeasy.core.database import unit_of_work
from stayeasy.core.exceptions import ConflictError, NotFoundError
from stayeasy.core.time import utc_now
from stayeasy.modules.accounts.models import StaffPermissionOverride
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.accounts.schemas import AuthenticatedActor
from stayeasy.modules.audit.models import AuditLog
from stayeasy.modules.banquet import allocations
from stayeasy.modules.banquet import service as hall_service
from stayeasy.modules.banquet.allocation_models import (
    AllocationCategory,
    BanquetAllocation,
    BanquetReservation,
)
from stayeasy.modules.banquet.allocation_schemas import MaintenanceCreate, ReservationSchedule
from stayeasy.modules.banquet.models import BanquetHall, BanquetHallLayout, HallCondition
from stayeasy.modules.banquet.schemas import HallPatch
from stayeasy.modules.payments.models import IdempotencyRecord

pytestmark = pytest.mark.postgres
_TEST_DAY = (utc_now() + timedelta(days=45)).replace(hour=0, minute=0, second=0, microsecond=0)


def _day() -> datetime:
    return _TEST_DAY


def _staff(banquet: BanquetFixture) -> AuthenticatedActor:
    return make_actor(StaffRole.ADMIN).model_copy(
        update={"user_id": banquet.actors[StaffRole.ADMIN]}
    )


def _hall(
    db: Session,
    banquet: BanquetFixture,
    *,
    active: bool = True,
    condition: HallCondition = HallCondition.READY,
) -> BanquetHall:
    identity = uuid.uuid4()
    actor_id = banquet.actors[StaffRole.ADMIN]
    hall = BanquetHall(
        id=identity,
        hotel_id=banquet.hotel_id,
        code=identity.hex.upper(),
        name="Synthetic B03 Hall",
        location="Banquet annex",
        max_capacity=200,
        climate_type=ClimateType.AC,
        is_active=active,
        operational_condition=condition,
        created_by_id=actor_id,
        updated_by_id=actor_id,
    )
    db.add(hall)
    return hall


def _owner(db: Session, banquet: BanquetFixture) -> uuid.UUID:
    actor_id = banquet.actors[StaffRole.ADMIN]
    identity = uuid.uuid4()
    db.add(
        BanquetReservation(
            id=identity,
            hotel_id=banquet.hotel_id,
            created_by_id=actor_id,
            updated_by_id=actor_id,
        )
    )
    return identity


def _reservation(
    hall_id: uuid.UUID,
    start: int,
    end: int,
    *,
    setup: int = 0,
    cleanup: int = 0,
    guests: int = 100,
    layout_id: uuid.UUID | None = None,
) -> ReservationSchedule:
    base = _day()
    return ReservationSchedule(
        hall_id=hall_id,
        start_at=base + timedelta(minutes=start),
        end_at=base + timedelta(minutes=end),
        setup_minutes=setup,
        cleanup_minutes=cleanup,
        guest_count=guests,
        layout_id=layout_id,
    )


def _window(start: int, end: int) -> dict[str, str]:
    base = _day()
    return {
        key: (base + timedelta(minutes=minutes)).isoformat()
        for key, minutes in (("start_at", start), ("end_at", end))
    }


def _maintenance(start: int, end: int) -> MaintenanceCreate:
    return MaintenanceCreate.model_validate(
        _window(start, end) | {"reason": "Synthetic inspection"}
    )


def _race[T](
    banquet: BanquetFixture,
    first: Callable[[Session], T],
    second: Callable[[Session], T],
) -> list[T | str]:
    barrier = Barrier(2, timeout=90)

    def attempt(action: Callable[[Session], T]) -> T | str:
        with banquet.factory() as db:
            db.connection()
            barrier.wait()
            try:
                with unit_of_work(db):
                    return action(db)
            except ConflictError as exc:
                return exc.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(attempt, action) for action in (first, second)]
        return [future.result(timeout=120) for future in futures]


def _assert_no_conflicts(db: Session, *hall_ids: uuid.UUID) -> None:
    left, right = aliased(BanquetAllocation), aliased(BanquetAllocation)
    conflict = db.scalar(
        select(left.id)
        .join(
            right,
            (left.hall_id == right.hall_id)
            & (left.id < right.id)
            & left.effective_range.overlaps(right.effective_range),
        )
        .where(
            left.hall_id.in_(hall_ids),
            left.released_at.is_(None),
            right.released_at.is_(None),
        )
        .limit(1)
    )
    assert conflict is None


def test_effective_boundaries_lifecycle_and_audit(banquet: BanquetFixture) -> None:
    actor = _staff(banquet)
    with banquet.factory() as db, unit_of_work(db):
        hall, other = _hall(db, banquet), _hall(db, banquet)
        a = allocations.create_reservation_allocation(
            db, _owner(db, banquet), _reservation(hall.id, 540, 840, setup=30, cleanup=60), actor
        )
        b = allocations.create_reservation_allocation(
            db, _owner(db, banquet), _reservation(hall.id, 1080, 1380, setup=60, cleanup=30), actor
        )
        allocations.create_reservation_allocation(
            db, _owner(db, banquet), _reservation(other.id, 540, 840, setup=30, cleanup=60), actor
        )
        adjacent = allocations.create_reservation_allocation(
            db, _owner(db, banquet), _reservation(hall.id, 900, 960), actor
        )
        night = allocations.create_reservation_allocation(
            db, _owner(db, banquet), _reservation(hall.id, 1410, 2970, cleanup=30), actor
        )
        assert a.effective_range.upper == adjacent.effective_range.lower
        assert b.effective_range.upper == night.effective_range.lower
        assert night.effective_range.upper == _day() + timedelta(minutes=3000)
        assert a.effective_range.lower == _day() + timedelta(minutes=510)
        hall_id, b_id, a_id = hall.id, b.id, a.id

    with banquet.factory() as db:
        owner_count = db.scalar(select(func.count()).select_from(BanquetReservation))
        conflicts: tuple[tuple[Callable[[], BanquetAllocation], str], ...] = (
            (
                lambda: allocations.create_maintenance(db, hall_id, _maintenance(870, 885), actor),
                "banquet_allocation_conflict",
            ),
            (
                lambda: allocations.create_reservation_allocation(
                    db, _owner(db, banquet), _reservation(hall_id, 850, 890), actor
                ),
                "banquet_allocation_conflict",
            ),
            (
                lambda: allocations.modify_reservation_allocation(
                    db, b_id, _reservation(hall_id, 870, 950), actor, reason="Conflicting change"
                ),
                "banquet_allocation_conflict",
            ),
        )
        for conflict, code in conflicts:
            with pytest.raises(ConflictError) as caught, unit_of_work(db):
                conflict()
            assert caught.value.code == code
        changed = db.get(BanquetAllocation, b_id)
        assert changed is not None and changed.start_at == _day() + timedelta(minutes=1080)
        assert db.scalar(select(func.count()).select_from(BanquetReservation)) == owner_count
        assert (
            db.scalar(
                select(func.count()).select_from(AuditLog).where(AuditLog.target_id == str(b_id))
            )
            == 1
        )

        orphan = uuid.uuid4()
        with pytest.raises(NotFoundError), unit_of_work(db):
            allocations.create_reservation_allocation(
                db, orphan, _reservation(hall_id, 300, 360), actor
            )
        with unit_of_work(db):
            released = allocations.release_allocation(db, a_id, actor, reason="Synthetic release")
            assert not released.is_blocking
            replacement = allocations.create_maintenance(db, hall_id, _maintenance(510, 900), actor)
            assert replacement.effective_range.upper == _day() + timedelta(minutes=900)
        with pytest.raises(ConflictError, match="already been released"), unit_of_work(db):
            allocations.release_allocation(db, a_id, actor, reason="Retry without operation key")
        _assert_no_conflicts(db, hall_id)
        assert (
            db.scalar(
                select(func.count()).select_from(AuditLog).where(AuditLog.target_id == str(a_id))
            )
            == 2
        )


def test_postgresql_rejects_invalid_writes_without_application_validation(
    banquet: BanquetFixture,
) -> None:
    actor = _staff(banquet)
    with banquet.factory() as db, unit_of_work(db):
        hall, second = _hall(db, banquet), _hall(db, banquet)
        allocation = allocations.create_reservation_allocation(
            db, _owner(db, banquet), _reservation(hall.id, 120, 180), actor
        )
        layout_id = uuid.uuid4()
        db.add(
            BanquetHallLayout(
                id=layout_id,
                hall_id=second.id,
                hall_capacity=200,
                name="Synthetic classroom",
                max_capacity=140,
                created_by_id=actor.user_id,
                updated_by_id=actor.user_id,
            )
        )
        hall_id, allocation_id = hall.id, allocation.id
    base: dict[str, Any] = {
        "hotel_id": banquet.hotel_id,
        "hall_id": hall_id,
        "category": AllocationCategory.MAINTENANCE,
        "start_at": _day() + timedelta(minutes=180),
        "end_at": _day() + timedelta(minutes=240),
        "maintenance_reason": "Direct synthetic write",
        "created_by_id": actor.user_id,
        "updated_by_id": actor.user_id,
    }
    with banquet.factory() as db:
        valid_maintenance = db.execute(
            insert(BanquetAllocation).values(**base).returning(BanquetAllocation.id)
        ).scalar_one()
        clear_window = {
            "start_at": _day() + timedelta(minutes=240),
            "end_at": _day() + timedelta(minutes=300),
        }
        reservation_values = clear_window | {
            "category": AllocationCategory.RESERVATION,
            "guest_count": 10,
            "maintenance_reason": None,
        }
        for changes, expected in (
            ({"start_at": _day() + timedelta(minutes=179)}, "23P01"),
            (
                {
                    "start_at": _day() + timedelta(minutes=239),
                    "end_at": _day() + timedelta(minutes=250),
                },
                "23P01",
            ),
            ({"end_at": base["start_at"]}, "23514"),
            ({"end_at": _day()}, "22000"),
            ({"cleanup_minutes": -1}, "23514"),
            (clear_window | {"hotel_id": uuid.uuid4()}, "23503"),
            (clear_window | {"hall_id": uuid.uuid4()}, "23503"),
            (reservation_values, "23514"),
            (reservation_values | {"reservation_id": uuid.uuid4()}, "23503"),
        ):
            with pytest.raises(DBAPIError) as caught, db.begin_nested():
                db.execute(insert(BanquetAllocation).values(**(base | changes)))
            assert getattr(caught.value.orig, "sqlstate", None) == expected
        owner_id = _owner(db, banquet)
        db.flush()
        with pytest.raises(IntegrityError) as invalid_layout, db.begin_nested():
            db.execute(
                insert(BanquetAllocation).values(
                    **(
                        base
                        | reservation_values
                        | {"reservation_id": owner_id, "layout_id": layout_id}
                    )
                )
            )
        assert getattr(invalid_layout.value.orig, "sqlstate", None) == "23503"
        # Drain the deferred projection checks before exercising the hard-delete guards.
        db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        with pytest.raises(DBAPIError) as referenced, db.begin_nested():
            db.execute(text("TRUNCATE banquet_allocations"))
        assert getattr(referenced.value.orig, "sqlstate", None) == "0A000"
        for statement in (
            update(BanquetAllocation)
            .where(BanquetAllocation.id == allocation_id)
            .values(category=AllocationCategory.MAINTENANCE),
            text("DELETE FROM banquet_allocations WHERE id = :id").bindparams(id=valid_maintenance),
            text(
                "TRUNCATE banquet_allocations, banquet_bookings, "
                "banquet_financial_accounts, banquet_financial_entries"
            ),
        ):
            with pytest.raises(ProgrammingError) as protected, db.begin_nested():
                db.execute(statement)
            assert getattr(protected.value.orig, "sqlstate", None) == "42501"
        with pytest.raises(ProgrammingError) as generated, db.begin_nested():
            db.execute(
                text("UPDATE banquet_allocations SET effective_range = 'empty' WHERE id = :id"),
                {"id": valid_maintenance},
            )
        assert getattr(generated.value.orig, "sqlstate", None) == "428C9"
        db.rollback()


def test_availability_filters_maintenance_and_privacy(banquet: BanquetFixture) -> None:
    actor = _staff(banquet)
    with banquet.factory() as db, unit_of_work(db):
        ready = _hall(db, banquet)
        inactive = _hall(db, banquet, active=False)
        uncertain = _hall(db, banquet, condition=HallCondition.MAINTENANCE)
        db.flush()
        layout_id = uuid.uuid4()
        db.add(
            BanquetHallLayout(
                id=layout_id,
                hall_id=ready.id,
                hall_capacity=200,
                name="Theatre",
                max_capacity=130,
                created_by_id=actor.user_id,
                updated_by_id=actor.user_id,
            )
        )
        ready_id, inactive_id, uncertain_id = ready.id, inactive.id, uncertain.id
        allocations.create_reservation_allocation(
            db, _owner(db, banquet), _reservation(ready_id, 540, 840, cleanup=60), actor
        )
        maintenance = allocations.create_maintenance(db, ready_id, _maintenance(1020, 1080), actor)
    client = banquet.client
    receptionist = banquet.headers(StaffRole.RECEPTIONIST)

    def query(start: int, end: int, **filters: Any) -> dict[str, Any]:
        return _body(
            client.get(
                "banquet/availability",
                headers=receptionist,
                params=_window(start, end) | {"hall_id": str(ready_id)} | filters,
            ),
            200,
        )

    assert query(860, 895)["total"] == 0
    assert query(1020, 1030)["total"] == 0
    assert query(900, 940, setup_minutes=1)["total"] == 0
    result = query(
        900, 940, guest_count=120, layout_name="theatre", location="annex", climate_type="ac"
    )
    assert result["items"][0]["layout_id"] == str(layout_id)
    assert result["items"][0]["eligibility"] == "available"
    assert result["hotel_timezone"] == "Asia/Kolkata"
    assert datetime.fromisoformat(result["effective_start"]).utcoffset() == timedelta(
        hours=5, minutes=30
    )
    assert query(900, 940, guest_count=131, layout_name="theatre")["total"] == 0
    assert query(900, 940, guest_count=201)["total"] == 0
    assert query(900, 940, hall_id=str(inactive_id))["total"] == 0
    assert query(900, 940, hall_id=str(uncertain_id))["total"] == 0
    assert (
        query(900, 940, hall_id=str(uncertain_id), include_uncertain=True)["items"][0][
            "eligibility"
        ]
        == "maintenance_end_unknown"
    )
    assert query(900, 940, offset=1)["total"] == 1
    read = _body(
        client.get(
            f"banquet/halls/{ready_id}/allocations", params=_window(500, 1100), headers=receptionist
        ),
        200,
    )
    assert read["total"] == 2
    assert all(
        "reservation_id" not in item and "maintenance_reason" not in item for item in read["items"]
    )
    assert (
        client.get(
            f"banquet/allocations/{maintenance.id}/history", headers=receptionist
        ).status_code
        == 403
    )
    assert client.post("banquet/allocations", json={}).status_code == 404


def test_maintenance_api_retries_permissions_and_audit(banquet: BanquetFixture) -> None:
    actor = _staff(banquet)
    with banquet.factory() as db, unit_of_work(db):
        hall = _hall(db, banquet)
        hall_id = hall.id
        allocations.create_reservation_allocation(
            db, _owner(db, banquet), _reservation(hall_id, 300, 360), actor
        )
    client = banquet.client
    path = f"banquet/halls/{hall_id}/maintenance"
    manager = banquet.headers(StaffRole.MANAGER)
    payload = _window(150, 210) | {
        "reason": "Synthetic inspection",
        "note": "Private technician note",
    }
    assert (
        client.post(path, json=payload, headers=manager | {"Idempotency-Key": "create"}).status_code
        == 403
    )
    assert client.post(path, json=payload).status_code == 422
    with banquet.factory() as db, unit_of_work(db):
        db.add(
            StaffPermissionOverride(
                staff_user_id=banquet.actors[StaffRole.MANAGER],
                effect="allow",
                permission=Permission.BANQUET_MAINTENANCE_MANAGE.value,
            )
        )
    headers = manager | {"Idempotency-Key": uuid.uuid4().hex}
    barrier = Barrier(2, timeout=45)

    def submit() -> dict[str, Any]:
        barrier.wait()
        return _body(client.post(path, json=payload, headers=headers), 201)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = executor.submit(submit), executor.submit(submit)
        created = first.result(timeout=120)
        assert second.result(timeout=120) == created
    assert _body(client.post(path, json=payload, headers=headers), 201) == created
    assert (
        _body(client.post(path, json=payload | {"note": "Different"}, headers=headers), 409)[
            "error"
        ]["code"]
        == "idempotency_key_reused"
    )

    block_id = created["id"]
    block_path = f"banquet/maintenance/{block_id}"
    rejected = _body(
        client.patch(
            block_path,
            json=_window(290, 320) | {"reason": "Conflicting move"},
            headers=manager
            | {"Idempotency-Key": "failed-move", "X-Request-ID": "maintenance-conflict"},
        ),
        409,
    )
    assert rejected["error"]["code"] == "banquet_allocation_conflict"
    assert rejected["error"]["correlation_id"] == "maintenance-conflict"
    assert _body(client.get(block_path, headers=manager), 200) == created
    update_headers = manager | {"Idempotency-Key": "edit", "X-Request-ID": "maintenance-edit"}
    edited = _body(
        client.patch(
            block_path,
            json={"end_at": _window(0, 240)["end_at"], "reason": "Extra time", "note": None},
            headers=update_headers,
        ),
        200,
    )
    assert edited["note"] is None and edited["effective_end"] == edited["end_at"]
    assert _body(client.get(path, params=_window(140, 250), headers=manager), 200)["total"] == 1
    release = manager | {"Idempotency-Key": "cancel"}
    released = _body(
        client.post(
            f"{block_path}/cancel", json={"reason": "Inspection cancelled"}, headers=release
        ),
        200,
    )
    assert released["is_blocking"] is False
    assert released["released_by_id"] == str(banquet.actors[StaffRole.MANAGER])
    assert released["release_reason"] == "Inspection cancelled"
    assert (
        _body(
            client.post(
                f"{block_path}/cancel", json={"reason": "Inspection cancelled"}, headers=release
            ),
            200,
        )
        == released
    )
    assert (
        _body(
            client.post(
                f"{block_path}/cancel",
                json={"reason": "Duplicate"},
                headers=manager | {"Idempotency-Key": "new-key"},
            ),
            409,
        )["error"]["code"]
        == "banquet_allocation_released"
    )
    assert _body(client.get(path, params=_window(140, 250), headers=manager), 200)["total"] == 0
    assert _body(
        client.get(path, params=_window(140, 250) | {"include_released": True}, headers=manager),
        200,
    )["items"] == [released]
    history = _body(client.get(f"banquet/allocations/{block_id}/history", headers=manager), 200)
    assert history["total"] == 3
    assert history["items"][1]["reason"] == "Extra time"
    assert history["items"][1]["correlation_id"] == "maintenance-edit"
    assert history["items"][1]["old_values"]["effective_end"] == created["effective_end"]
    assert history["items"][1]["new_values"]["effective_end"] == edited["effective_end"]
    with banquet.factory() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(IdempotencyRecord)
                .where(IdempotencyRecord.key == headers["Idempotency-Key"])
            )
            == 1
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(IdempotencyRecord)
                .where(IdempotencyRecord.key == "failed-move")
            )
            == 0
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(BanquetAllocation)
                .where(
                    BanquetAllocation.hall_id == hall_id,
                    BanquetAllocation.category == AllocationCategory.MAINTENANCE,
                )
            )
            == 1
        )


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [("overlap", 1), ("adjacent", 2), ("different", 2), ("maintenance", 1)],
)
def test_concurrent_creation(banquet: BanquetFixture, scenario: str, expected: int) -> None:
    actor = _staff(banquet)
    with banquet.factory() as db, unit_of_work(db):
        hall, other = _hall(db, banquet), _hall(db, banquet)
    first_window = _reservation(hall.id, 420, 480)
    second_window = (
        _reservation(other.id, 420, 480)
        if scenario == "different"
        else _reservation(hall.id, 480 if scenario == "adjacent" else 440, 520)
    )

    def first(db: Session) -> BanquetAllocation:
        return allocations.create_reservation_allocation(
            db, _owner(db, banquet), first_window, actor
        )

    def second(db: Session) -> BanquetAllocation:
        if scenario == "maintenance":
            return allocations.create_maintenance(db, hall.id, _maintenance(440, 520), actor)
        return allocations.create_reservation_allocation(
            db, _owner(db, banquet), second_window, actor
        )

    outcomes = _race(banquet, first, second)
    errors = [outcome for outcome in outcomes if isinstance(outcome, str)]
    assert errors == ["banquet_allocation_conflict"] * (2 - expected)
    with banquet.factory() as db:
        persisted = db.scalars(
            select(BanquetAllocation).where(BanquetAllocation.hall_id.in_([hall.id, other.id]))
        ).all()
        assert len(persisted) == expected
        assert (
            db.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(AuditLog.target_id.in_([str(item.id) for item in persisted]))
            )
            == expected
        )
        _assert_no_conflicts(db, hall.id, other.id)


@pytest.mark.parametrize("move_hall", [False, True], ids=["same-hall", "hall-moves"])
def test_concurrent_modifications(banquet: BanquetFixture, move_hall: bool) -> None:
    actor = _staff(banquet)
    with banquet.factory() as db, unit_of_work(db):
        a, b, destination = _hall(db, banquet), _hall(db, banquet), _hall(db, banquet)
        first_hall, second_hall = (a.id, b.id) if move_hall else (destination.id, destination.id)
        first = allocations.create_reservation_allocation(
            db, _owner(db, banquet), _reservation(first_hall, 360, 420), actor
        )
        second = allocations.create_reservation_allocation(
            db, _owner(db, banquet), _reservation(second_hall, 480, 540), actor
        )

    def change(db: Session, allocation_id: uuid.UUID) -> BanquetAllocation:
        return allocations.modify_reservation_allocation(
            db,
            allocation_id,
            _reservation(destination.id, 420, 480),
            actor,
            reason="Synthetic move",
        )

    results = _race(banquet, lambda db: change(db, first.id), lambda db: change(db, second.id))
    assert results.count("banquet_allocation_conflict") == 1
    with banquet.factory() as db:
        records = db.scalars(
            select(BanquetAllocation).where(BanquetAllocation.id.in_((first.id, second.id)))
        ).all()
        assert len(records) == 2
        assert {
            record.id for record in records if record.start_at == _day() + timedelta(minutes=420)
        }
        failed = next(
            record for record in records if record.start_at != _day() + timedelta(minutes=420)
        )
        previous = first if failed.id == first.id else second
        assert (failed.hall_id, failed.effective_range) == (
            previous.hall_id,
            previous.effective_range,
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(AuditLog.target_id.in_((str(first.id), str(second.id))))
            )
            == 3
        )
        _assert_no_conflicts(db, a.id, b.id, destination.id)


def test_concurrent_release_and_reallocation(banquet: BanquetFixture) -> None:
    actor = _staff(banquet)
    with banquet.factory() as db, unit_of_work(db):
        hall = _hall(db, banquet)
        original = allocations.create_maintenance(db, hall.id, _maintenance(360, 420), actor)
    request = _reservation(hall.id, 360, 420)

    def allocate(db: Session) -> BanquetAllocation:
        return allocations.create_reservation_allocation(db, _owner(db, banquet), request, actor)

    results = _race(
        banquet,
        lambda db: allocations.release_allocation(db, original.id, actor, reason="Released block"),
        allocate,
    )
    assert isinstance(results[0], BanquetAllocation)
    with banquet.factory() as db, unit_of_work(db):
        if isinstance(results[1], str):
            assert results[1] == "banquet_allocation_conflict"
            allocate(db)
        persisted = db.scalars(
            select(BanquetAllocation).where(BanquetAllocation.hall_id == hall.id)
        ).all()
        assert len(persisted) == 2 and sum(item.is_blocking for item in persisted) == 1
        assert any(
            item.id == original.id and item.released_by_id == actor.user_id for item in persisted
        )
        _assert_no_conflicts(db, hall.id)


def test_inventory_capacity_and_activation_coordinate_with_reservations(
    banquet: BanquetFixture,
) -> None:
    actor = _staff(banquet)
    with banquet.factory() as db, unit_of_work(db):
        hall, pool, smaller = _hall(db, banquet), _hall(db, banquet), _hall(db, banquet)
        db.flush()
        layout_id = uuid.uuid4()
        db.add(
            BanquetHallLayout(
                id=layout_id,
                hall_id=hall.id,
                hall_capacity=200,
                name="Theatre",
                max_capacity=180,
                created_by_id=actor.user_id,
                updated_by_id=actor.user_id,
            )
        )
        db.flush()
        allocations.create_reservation_allocation(
            db,
            _owner(db, banquet),
            _reservation(hall.id, 600, 660, guests=150, layout_id=layout_id),
            actor,
        )
    client = banquet.client
    assert (
        _body(
            client.patch(
                f"banquet/halls/{hall.id}/layouts/{layout_id}",
                json={"reason": "Resize", "max_capacity": 140},
            ),
            409,
        )["error"]["code"]
        == "banquet_capacity_in_use"
    )
    assert (
        _body(
            client.post(
                f"banquet/halls/{hall.id}/deactivate", json={"reason": "Temporarily closed"}
            ),
            409,
        )["error"]["code"]
        == "banquet_hall_in_use"
    )

    def reserve(db: Session) -> BanquetAllocation | BanquetHall:
        return allocations.create_reservation_allocation(
            db, _owner(db, banquet), _reservation(pool.id, 600, 660), actor
        )

    def deactivate(db: Session) -> BanquetAllocation | BanquetHall:
        return hall_service.set_hall_activation(db, pool.id, actor, active=False, reason="Closed")

    result = _race(banquet, reserve, deactivate)
    assert [item for item in result if isinstance(item, str)] in [
        ["banquet_hall_inactive"],
        ["banquet_hall_in_use"],
    ]
    with banquet.factory() as db:
        stored = db.get(BanquetHall, pool.id)
        assert stored is not None
        count = db.scalar(
            select(func.count())
            .select_from(BanquetAllocation)
            .where(BanquetAllocation.hall_id == pool.id)
        )
        assert count == int(stored.is_active)

    def reserve_larger(db: Session) -> BanquetAllocation | BanquetHall:
        return allocations.create_reservation_allocation(
            db, _owner(db, banquet), _reservation(smaller.id, 600, 660, guests=150), actor
        )

    def shrink(db: Session) -> BanquetAllocation | BanquetHall:
        return hall_service.update_hall(
            db, smaller.id, HallPatch(max_capacity=120, reason="Reduce capacity"), actor
        )

    result = _race(banquet, reserve_larger, shrink)
    assert [item for item in result if isinstance(item, str)] in [
        ["banquet_capacity_in_use"],
        ["banquet_capacity_conflict"],
    ]
    with banquet.factory() as db:
        stored = db.get(BanquetHall, smaller.id)
        assert stored is not None
        count = db.scalar(
            select(func.count())
            .select_from(BanquetAllocation)
            .where(BanquetAllocation.hall_id == smaller.id)
        )
        assert count == int(stored.max_capacity == 200)


def test_exclusion_protects_simultaneous_direct_writes(banquet: BanquetFixture) -> None:
    actor = _staff(banquet)
    with banquet.factory() as db, unit_of_work(db):
        hall = _hall(db, banquet)
        owners = [_owner(db, banquet), _owner(db, banquet)]
    base = _reservation(hall.id, 420, 480, cleanup=20).model_dump()

    def direct_insert(db: Session, reservation_id: uuid.UUID) -> str:
        try:
            return str(
                db.execute(
                    insert(BanquetAllocation)
                    .values(
                        **base,
                        hotel_id=banquet.hotel_id,
                        reservation_id=reservation_id,
                        category=AllocationCategory.RESERVATION,
                        created_by_id=actor.user_id,
                        updated_by_id=actor.user_id,
                    )
                    .returning(BanquetAllocation.id)
                ).scalar_one()
            )
        except DBAPIError as exc:
            # Two raw writers can take opposing GiST waits. Production writers take hall locks.
            sqlstate = getattr(exc.orig, "sqlstate", None)
            assert sqlstate in ("23P01", "40P01")
            raise ConflictError("Direct insert rejected", code=sqlstate) from exc

    results = _race(
        banquet, lambda db: direct_insert(db, owners[0]), lambda db: direct_insert(db, owners[1])
    )
    assert sum(result in ("23P01", "40P01") for result in results) == 1
    with banquet.factory() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(BanquetAllocation)
                .where(BanquetAllocation.hall_id == hall.id)
            )
            == 1
        )
        _assert_no_conflicts(db, hall.id)


def test_maintenance_audit_failure_rolls_back_record_and_replay(
    banquet: BanquetFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with banquet.factory() as db, unit_of_work(db):
        hall = _hall(db, banquet)
    headers = {"Idempotency-Key": uuid.uuid4().hex}
    payload = _window(60, 90) | {"reason": "Synthetic inspection"}
    path = f"banquet/halls/{hall.id}/maintenance"

    def fail_audit(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Synthetic scheduling audit failure")

    with monkeypatch.context() as patches:
        patches.setattr(allocations, "record_audit", fail_audit)
        assert banquet.client.post(path, json=payload, headers=headers).status_code == 500
    with banquet.factory() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(BanquetAllocation)
                .where(BanquetAllocation.hall_id == hall.id)
            )
            == 0
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(IdempotencyRecord)
                .where(IdempotencyRecord.key == headers["Idempotency-Key"])
            )
            == 0
        )
    record = _body(banquet.client.post(path, json=payload, headers=headers), 201)
    assert _body(banquet.client.post(path, json=payload, headers=headers), 201) == record


def test_representative_availability_plan(
    banquet: BanquetFixture, request: pytest.FixtureRequest
) -> None:
    actor = _staff(banquet)
    day = _day()
    with banquet.factory() as db, unit_of_work(db):
        halls = [_hall(db, banquet) for _ in range(24)]
        db.flush()
        db.execute(
            insert(BanquetAllocation),
            [
                {
                    "hall_id": hall.id,
                    "hotel_id": banquet.hotel_id,
                    "category": AllocationCategory.MAINTENANCE,
                    "start_at": day + timedelta(hours=hour),
                    "end_at": day + timedelta(hours=hour, minutes=30),
                    "maintenance_reason": "Synthetic plan data",
                    "created_by_id": actor.user_id,
                    "updated_by_id": actor.user_id,
                }
                for hall in halls
                for hour in range(48)
            ],
        )
    with banquet.owner.begin() as connection:
        connection.exec_driver_sql("ANALYZE banquet_allocations")
        explain = connection.execute(
            text("""
                EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)
                SELECT hall.id
                FROM banquet_halls AS hall
                WHERE hall.hotel_id = :hotel AND hall.id = :hall AND hall.is_active
                  AND NOT EXISTS (
                    SELECT FROM banquet_allocations AS allocation
                    WHERE allocation.hall_id = hall.id AND allocation.released_at IS NULL
                      AND allocation.effective_range &&
                          tstzrange(:start_at, :end_at, '[)')
                  )
                """),
            {
                "hotel": banquet.hotel_id,
                "hall": halls[0].id,
                "start_at": day + timedelta(hours=12, minutes=30),
                "end_at": day + timedelta(hours=13),
            },
        ).scalar_one()
    document = explain[0]
    pending = [document["Plan"]]
    indexes = []
    while pending:
        node = pending.pop()
        pending.extend(node.get("Plans", []))
        if "Index Name" in node:
            indexes.append(node["Index Name"])
    assert document["Plan"]["Actual Rows"] == 1
    request.node.user_properties.extend(
        [
            ("availability_plan_indexes", ", ".join(indexes)),
            ("availability_plan_execution_ms", str(document["Execution Time"])),
        ]
    )
