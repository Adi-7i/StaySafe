"""V1.1 configuration coverage in a run-owned schema on configured PostgreSQL."""

import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import DateTime, Engine, Numeric, func, inspect, select, text, update
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session, sessionmaker
from tests.conftest import make_actor
from tests.postgres_schema import APP_DATABASE_URL, MIGRATION_DATABASE_URL, isolated_postgres

from stayeasy.core.config import Settings
from stayeasy.core.constants import StaffRole
from stayeasy.core.database import get_db, unit_of_work
from stayeasy.core.security import generate_opaque_token, hash_opaque_token
from stayeasy.core.time import utc_now
from stayeasy.db_models import Base
from stayeasy.main import create_app
from stayeasy.modules.accounts.bootstrap_target import BOOTSTRAP_REVISION
from stayeasy.modules.accounts.models import (
    PermissionRecord,
    Role,
    RolePermission,
    StaffPermissionOverride,
    StaffRoleAssignment,
    StaffSession,
    StaffUser,
)
from stayeasy.modules.accounts.permissions import PROVISIONAL_ROLE_PERMISSIONS, Permission
from stayeasy.modules.audit.models import AuditLog
from stayeasy.modules.banquet import service
from stayeasy.modules.banquet.models import BanquetHall, BanquetHallLayout, BanquetHallRate
from stayeasy.modules.banquet.schemas import HallCreate
from stayeasy.modules.hotel.models import Floor, Hotel

pytestmark = pytest.mark.postgres


@dataclass(frozen=True)
class BanquetFixture:
    client: TestClient
    owner: Engine = field(repr=False)
    factory: sessionmaker[Session] = field(repr=False)
    hotel_id: uuid.UUID
    floor_id: uuid.UUID
    actors: dict[StaffRole, uuid.UUID]
    tokens: dict[StaffRole, str] = field(repr=False)

    def headers(self, role: StaffRole, **extra: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.tokens[role]}", **extra}


@pytest.fixture(scope="module", name="banquet")
def banquet_fixture() -> Iterator[BanquetFixture]:
    if not APP_DATABASE_URL:
        pytest.skip("STAYEASY_DATABASE_URL is unset in .env.")
    with isolated_postgres(APP_DATABASE_URL, migration_url=MIGRATION_DATABASE_URL) as schemas:
        factory = sessionmaker(bind=schemas.runtime, autoflush=False, expire_on_commit=False)
        actors: dict[StaffRole, uuid.UUID] = {}
        tokens: dict[StaffRole, str] = {}
        with factory() as db, unit_of_work(db):
            hotel = Hotel(
                name="Synthetic Banquet Hotel",
                code="B02-HOTEL",
                currency_code="INR",
                timezone="Asia/Kolkata",
            )
            db.add(hotel)
            role_ids = {role.code: role.id for role in db.scalars(select(Role))}
            db.flush()
            floor = Floor(hotel_id=hotel.id, floor_number=1, name="Synthetic First Floor")
            db.add(floor)
            for role in StaffRole:
                staff = StaffUser(
                    id=uuid.uuid4(),
                    role=role,
                    email=f"banquet-{role.value}@example.invalid",
                    full_name=f"Synthetic {role.value}",
                    password_hash="test-only",
                )
                db.add(staff)
                actors[role] = staff.id
                tokens[role] = generate_opaque_token()
            db.flush()
            now = utc_now()
            for role in StaffRole:
                db.add(
                    StaffRoleAssignment(
                        staff_user_id=actors[role], role_id=role_ids[role.value], assigned_at=now
                    )
                )
                db.add(
                    StaffSession(
                        staff_user_id=actors[role],
                        token_hash=hash_opaque_token(tokens[role]),
                        created_at=now,
                        expires_at=now + timedelta(hours=4),
                    )
                )

        app = create_app(Settings(env="test", database_url=None, log_json=False))

        def get_isolated_session() -> Iterator[Session]:
            with factory() as db:
                yield db

        app.dependency_overrides[get_db] = get_isolated_session
        with TestClient(
            app, base_url="http://testserver/api/v1/", raise_server_exceptions=False
        ) as client:
            client.headers.update({"Authorization": f"Bearer {tokens[StaffRole.ADMIN]}"})
            yield BanquetFixture(client, schemas.owner, factory, hotel.id, floor.id, actors, tokens)


def _body(response: Response, status: int) -> dict[str, Any]:
    assert response.status_code == status, response.text
    payload = response.json()
    assert isinstance(payload, dict)
    return payload


def _hall_payload(code: str) -> dict[str, object]:
    return {
        "name": f"Synthetic {code} Hall",
        "code": code,
        "max_capacity": 150,
        "climate_type": "ac",
        "location": "Annex 50% entrance",
        "facilities": ["Stage", "Parking"],
    }


def _create_hall(banquet: BanquetFixture, code: str) -> str:
    hall_id = _body(banquet.client.post("banquet/halls", json=_hall_payload(code)), 201)["id"]
    assert isinstance(hall_id, str)
    return hall_id


def test_banquet_halls_layouts_lifecycle_and_history(banquet: BanquetFixture) -> None:
    client = banquet.client
    payload = _hall_payload("INVENTORY") | {
        "hotel_id": str(banquet.hotel_id),
        "floor_id": str(banquet.floor_id),
        "floor_area_sqm": "123.75",
        "classification": "Conference suite",
    }
    hall = _body(client.post("banquet/halls", json=payload), 201)
    assert hall["facilities"] == ["Stage", "Parking"]
    assert hall["floor_area_sqm"] == "123.75"
    assert hall["is_active"] is False and hall["operational_condition"] == "ready"
    assert hall["created_by_id"] == str(banquet.actors[StaffRole.ADMIN])
    path = f"banquet/halls/{hall['id']}"
    assert _body(client.get(path), 200) == hall
    _body(client.post("banquet/halls", json=payload | {"code": " inventory "}), 409)
    for key in ("hotel_id", "floor_id"):
        _body(client.post("banquet/halls", json=payload | {key: str(uuid.uuid4())}), 404)
    second = _body(
        client.post("banquet/halls", json=_hall_payload("OTHER") | {"climate_type": "non_ac"}), 201
    )
    layout = _body(
        client.post(f"{path}/layouts", json={"name": "Theatre", "max_capacity": 130}), 201
    )
    assert _body(client.get(f"{path}/layouts"), 200)["items"] == [layout]
    layout_path = f"{path}/layouts/{layout['id']}"
    invalid_hall_path = f"banquet/halls/{second['id']}/layouts/{layout['id']}"
    _body(client.patch(invalid_hall_path, json={"max_capacity": 100, "reason": "Review"}), 404)
    _body(client.patch(layout_path, json={"max_capacity": 151, "reason": "Review"}), 400)
    _body(client.post(f"{path}/layouts", json={"name": "theatre", "max_capacity": 120}), 409)
    _body(client.patch(path, json={"max_capacity": 120, "reason": "Resize"}), 409)
    _body(client.patch(layout_path, json={"max_capacity": 110, "reason": "Seat clearance"}), 200)
    updated = _body(
        client.patch(
            path,
            json={"max_capacity": 120, "facilities": ["Lighting"], "reason": "Resize"},
            headers={"X-Request-ID": "banquet-inventory-test"},
        ),
        200,
    )
    assert updated["max_capacity"] == 120 and updated["facilities"] == ["Lighting"]
    active = _body(client.post(f"{path}/activate", json={"reason": "Opened"}), 200)
    assert active["is_active"]
    maintenance = _body(
        client.patch(
            f"{path}/operational-condition",
            json={"operational_condition": "maintenance", "reason": "Synthetic inspection"},
        ),
        200,
    )
    assert maintenance["is_active"] and maintenance["operational_condition"] == "maintenance"
    filtered = _body(
        client.get(
            "banquet/halls",
            params={
                "location": "50%",
                "name": "inventory",
                "code": "inventory",
                "floor_id": str(banquet.floor_id),
                "min_capacity": 120,
                "climate_type": "ac",
                "is_active": True,
                "operational_condition": "maintenance",
                "limit": 1,
            },
        ),
        200,
    )
    assert filtered["total"] == 1 and filtered["items"] == [maintenance]
    assert (
        _body(client.post(f"{path}/deactivate", json={"reason": "Season ended"}), 200)[
            "operational_condition"
        ]
        == "maintenance"
    )
    _body(client.post(f"{path}/deactivate", json={"reason": "Same request"}), 200)
    history = _body(client.get(f"{path}/history"), 200)["items"]
    updates = [row for row in history if row["action"] == "banquet.hall.updated"]
    assert len(updates) == 1 and len(history) == 7
    change = updates[0]
    assert change["entity_id"] == hall["id"] and change["hotel_id"] == str(banquet.hotel_id)
    assert (
        change["old_values"]["max_capacity"] == 150 and change["new_values"]["max_capacity"] == 120
    )
    assert change["reason"] == "Resize" and change["correlation_id"] == "banquet-inventory-test"
    assert change["actor_id"] == str(banquet.actors[StaffRole.ADMIN])


def test_banquet_rates_event_types_and_live_rbac(banquet: BanquetFixture) -> None:
    client = banquet.client
    path = f"banquet/halls/{_create_hall(banquet, 'PRICING')}"
    for basis, value in (
        ("hourly", "102.03"),
        ("session", "200.00"),
        ("full_day", "9999999999.99"),
    ):
        rate = _body(
            client.post(f"{path}/rates", json={"charging_basis": basis, "amount": value}), 201
        )
        assert rate["amount"] == value and rate["currency_code"] == "INR"
    original = _body(client.get(f"{path}/rates", params={"charging_basis": "hourly"}), 200)[
        "items"
    ][0]
    hourly = {"charging_basis": "hourly", "amount": "120.00"}
    _body(client.post(f"{path}/rates", json=hourly), 409)
    _body(client.post(f"{path}/rates", json=hourly | {"currency_code": "USD"}), 400)
    _body(client.post(f"{path}/rates", json=hourly | {"amount": "-0.10"}), 422)
    rate_path = f"{path}/rates/{original['id']}"
    updated = _body(client.patch(rate_path, json={"amount": "120.19", "reason": "New season"}), 200)
    assert updated["effective_from"] > original["effective_from"]
    assert updated["amount"] == "120.19"
    with banquet.factory() as db:
        stored = db.get(BanquetHallRate, uuid.UUID(original["id"]))
        assert stored is not None and stored.amount == Decimal("120.19")
        assert stored.effective_from.utcoffset() is not None

    event_types = "banquet/event-types"
    event = _body(client.post(event_types, json={"code": "SIM", "name": "Synthetic meeting"}), 201)
    _body(client.post(event_types, json={"code": "sim", "name": "Duplicate"}), 409)
    event_path = f"{event_types}/{event['id']}"
    off = _body(
        client.patch(event_path, json={"is_active": False, "reason": "Category retired"}), 200
    )
    assert off["is_active"] is False
    on = _body(
        client.patch(event_path, json={"is_active": True, "name": "Meeting", "reason": "Reopened"}),
        200,
    )
    assert on["is_active"] and on["name"] == "Meeting"
    assert _body(client.get(event_path), 200) == on
    assert (
        _body(client.get(event_types, params={"is_active": True, "code": "sim"}), 200)["total"] == 1
    )

    receptionist = banquet.headers(StaffRole.RECEPTIONIST)
    for endpoint in (path, f"{path}/rates", event_types):
        _body(client.get(endpoint, headers=receptionist), 200)
    _body(
        client.patch(rate_path, json={"amount": "1.00", "reason": "Test"}, headers=receptionist),
        403,
    )
    _body(
        client.patch(event_path, json={"reason": "Test", "name": "Denied"}, headers=receptionist),
        403,
    )
    _body(client.post(f"{path}/deactivate", json={"reason": "Test"}, headers=receptionist), 403)
    _body(client.get(f"{path}/history", headers=receptionist), 403)
    _body(client.delete(event_path), 405)

    manager = banquet.headers(StaffRole.MANAGER)
    change = {"operational_condition": "maintenance", "reason": "Review"}
    _body(client.patch(f"{path}/operational-condition", headers=manager, json=change), 403)
    rate_history = _body(client.get(f"{path}/history", headers=manager), 200)["items"]
    revision = next(row for row in rate_history if row["action"] == "banquet.rate.updated")
    assert (
        revision["old_values"]["amount"] == "102.03"
        and revision["new_values"]["amount"] == "120.19"
    )
    assert _body(client.get(f"{event_path}/history", headers=manager), 200)["total"] == 3
    with banquet.factory() as db, unit_of_work(db):
        db.add_all(
            [
                StaffPermissionOverride(
                    staff_user_id=banquet.actors[StaffRole.MANAGER],
                    effect="allow",
                    permission=Permission.BANQUET_HALLS_MAINTENANCE_MANAGE.value,
                ),
                StaffPermissionOverride(
                    staff_user_id=banquet.actors[StaffRole.MANAGER],
                    effect="deny",
                    permission=Permission.BANQUET_RATES_READ.value,
                ),
            ]
        )
    condition = _body(
        client.patch(f"{path}/operational-condition", headers=manager, json=change), 200
    )
    assert condition["updated_by_id"] == str(banquet.actors[StaffRole.MANAGER])
    history = _body(client.get(f"{path}/history", headers=manager), 200)
    assert [row["action"] for row in history["items"]] == [
        "banquet.hall.condition_changed",
        "banquet.hall.created",
    ]
    assert (
        _body(
            client.get("audit-logs", params={"target_type": "banquet_hall_rate"}, headers=manager),
            200,
        )["total"]
        == 0
    )
    _body(client.get("banquet/halls?charging_basis=hourly", headers=manager), 403)
    assert _body(client.get("banquet/halls?charging_basis=hourly&code=pricing"), 200)["total"] == 1
    _body(client.patch(rate_path, json={"is_active": False, "reason": "Replaced"}), 200)
    assert _body(client.post(f"{path}/rates", json=hourly), 201)["id"] != original["id"]
    assert _body(client.get(f"{path}/rates?is_active=false"), 200)["total"] == 1


def test_banquet_database_constraints_and_permission_seed(banquet: BanquetFixture) -> None:
    hall_id = uuid.UUID(_create_hall(banquet, "CONSTRAINT"))
    client = banquet.client
    path = f"banquet/halls/{hall_id}"
    layout = _body(
        client.post(f"{path}/layouts", json={"name": "Dining", "max_capacity": 130}), 201
    )
    rate = _body(
        client.post(f"{path}/rates", json={"amount": "20.01", "charging_basis": "hourly"}), 201
    )
    with banquet.owner.connect() as conn:
        inspector = inspect(conn)
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == BOOTSTRAP_REVISION
        for table_name in (
            "banquet_halls",
            "banquet_hall_layouts",
            "event_types",
            "banquet_hall_rates",
        ):
            columns = {column["name"]: column for column in inspector.get_columns(table_name)}
            assert set(columns) == set(Base.metadata.tables[table_name].columns.keys())
            for key in ("created_at", "updated_at"):
                timestamp = columns[key]["type"]
                assert isinstance(timestamp, DateTime) and timestamp.timezone is True
        amount = columns["amount"]["type"]
        assert isinstance(amount, Numeric) and (amount.precision, amount.scale) == (12, 2)
        floor_fk = next(
            key
            for key in inspector.get_foreign_keys("banquet_halls")
            if key["name"] == "fk_banquet_halls_floor_property"
        )
        assert floor_fk["constrained_columns"] == ["floor_id", "hotel_id"]
        assert floor_fk["referred_columns"] == ["id", "hotel_id"]
        permissions = conn.execute(
            select(Role.code, PermissionRecord.code)
            .join(RolePermission, RolePermission.role_id == Role.id)
            .join(PermissionRecord, PermissionRecord.id == RolePermission.permission_id)
            .where(PermissionRecord.code.startswith("banquet."))
        ).all()
        assert {(role, code) for role, code in permissions} == {
            (role.value, permission.value)
            for role, codes in PROVISIONAL_ROLE_PERMISSIONS.items()
            for permission in codes
            if permission.value.startswith("banquet.")
        }

    probes = (
        (update(BanquetHall).where(BanquetHall.id == hall_id).values(max_capacity=0), "23514"),
        (update(BanquetHall).where(BanquetHall.id == hall_id).values(max_capacity=120), "23514"),
        (
            update(BanquetHall).where(BanquetHall.id == hall_id).values(hotel_id=uuid.uuid4()),
            "23503",
        ),
        (
            update(BanquetHall).where(BanquetHall.id == hall_id).values(floor_id=uuid.uuid4()),
            "23503",
        ),
        (
            update(BanquetHall).where(BanquetHall.id == hall_id).values(climate_type="unknown"),
            "23514",
        ),
        (
            update(BanquetHallLayout)
            .where(BanquetHallLayout.id == uuid.UUID(layout["id"]))
            .values(hall_capacity=151),
            "23503",
        ),
        (
            update(BanquetHallRate)
            .where(BanquetHallRate.id == uuid.UUID(rate["id"]))
            .values(currency_code="USD"),
            "23503",
        ),
        (
            update(BanquetHallRate)
            .where(BanquetHallRate.id == uuid.UUID(rate["id"]))
            .values(amount=Decimal("NaN")),
            "23514",
        ),
        (update(Hotel).where(Hotel.id == banquet.hotel_id).values(currency_code="USD"), "23503"),
    )
    with banquet.factory() as db:
        for statement, sqlstate in probes:
            with pytest.raises(IntegrityError) as error, db.begin_nested():
                db.execute(statement)
            assert getattr(error.value.orig, "sqlstate", None) == sqlstate
        for stmt in (
            "UPDATE audit_logs SET action = action",
            "DELETE FROM audit_logs",
            "TRUNCATE audit_logs",
        ):
            with pytest.raises(ProgrammingError) as denial, db.begin_nested():
                db.execute(text(stmt))
            assert getattr(denial.value.orig, "sqlstate", None) == "42501"


def test_banquet_duplicate_race_and_audit_rollback(
    banquet: BanquetFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    actor = make_actor(StaffRole.ADMIN).model_copy(
        update={"user_id": banquet.actors[StaffRole.ADMIN]}
    )
    barrier = Barrier(2, timeout=70)
    payload = HallCreate.model_validate(_hall_payload("RACE"))

    def attempt() -> str:
        with banquet.factory() as db:
            barrier.wait()
            try:
                return service.create_hall(db, payload, actor).code
            except IntegrityError as error:
                assert getattr(error.orig, "sqlstate", None) == "23505"
                return "duplicate"

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(lambda _: attempt(), range(2))) == ["RACE", "duplicate"]

    def reject_audit(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Synthetic audit failure")

    monkeypatch.setattr(service, "record_audit", reject_audit)
    with banquet.factory() as db:
        winner = db.scalar(select(BanquetHall).where(BanquetHall.code == "RACE"))
        assert winner is not None
        hall_id = winner.id
        assert (
            db.scalar(
                select(func.count()).select_from(AuditLog).where(AuditLog.target_id == str(hall_id))
            )
            == 1
        )
        with pytest.raises(RuntimeError, match="Synthetic audit failure"):
            service.set_hall_activation(db, hall_id, actor, active=True, reason="Audit required")
        restored = db.get(BanquetHall, hall_id)
        assert restored is not None and restored.is_active is False
        with pytest.raises(RuntimeError, match="Synthetic audit failure"):
            service.create_hall(db, HallCreate.model_validate(_hall_payload("ROLLBACK")), actor)
        assert db.scalar(select(BanquetHall).where(BanquetHall.code == "ROLLBACK")) is None
