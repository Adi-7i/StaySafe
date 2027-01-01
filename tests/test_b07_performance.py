"""Bounded API samples and actual PostgreSQL plans for banquet and combined reads."""

import json
import uuid
from collections.abc import Callable
from datetime import timedelta
from time import perf_counter
from typing import Any

import pytest
from httpx import Response
from sqlalchemy import Engine, event, insert
from tests.test_postgres_banquet import BanquetFixture, _body
from tests.test_postgres_banquet import banquet_fixture as banquet_fixture
from tests.test_postgres_banquet_booking import Inventory, _at, _create, _inventory, _request
from tests.test_postgres_banquet_financials import _booking_path, _payment, _record, _send
from tests.test_postgres_banquet_scheduling import _staff
from tests.test_postgres_integration import _create_guest, _reservation

from stayeasy.core.database import unit_of_work
from stayeasy.core.time import to_hotel_date, utc_now
from stayeasy.modules.banquet.allocation_models import BanquetReservation
from stayeasy.modules.banquet.booking_models import BanquetBooking, BookingState

pytestmark = pytest.mark.postgres


def _seed_drafts(banquet: BanquetFixture, inv: Inventory, count: int) -> None:
    actor = _staff(banquet)
    ids = [uuid.uuid4() for _ in range(count)]
    metadata = {
        "hotel_id": banquet.hotel_id,
        "created_by_id": actor.user_id,
        "updated_by_id": actor.user_id,
    }
    with banquet.factory() as db, unit_of_work(db):
        db.execute(insert(BanquetReservation), [metadata | {"id": item} for item in ids])
        db.execute(
            insert(BanquetBooking),
            [
                metadata
                | {
                    "id": item,
                    "reference": f"BQT-2026-{item.hex.upper()}",
                    "customer_id": inv.customer,
                    "event_type_id": inv.event_type,
                    "event_name": "Synthetic dated event",
                    "hall_id": inv.halls[i % len(inv.halls)],
                    "guest_count": 16,
                    "source": "DIRECT",
                    "start_at": _at(30 * i - 7000),
                    "end_at": _at(30 * i - 6970),
                    "setup_minutes": 0,
                    "cleanup_minutes": 0,
                    "status": BookingState.PROVISIONAL,
                    "contact_snapshot": {
                        "primary": {"name": "Synthetic Planner", "phone": "+12025550181"}
                    },
                }
                for i, item in enumerate(ids)
            ],
        )


def _plan_summary(node: dict[str, Any]) -> list[str]:
    return [node.get("Index Name", node["Node Type"])] + [
        label for child in node.get("Plans", []) for label in _plan_summary(child)
    ]


def test_bounded_reporting_performance_with_actual_query_plans(
    banquet: BanquetFixture,
    record_property: Callable[[str, object], None],
) -> None:
    inv = _inventory(banquet)
    _seed_drafts(banquet, inv, 360)
    booking = _create(banquet, _request(inv, 60, 120, state=BookingState.PROVISIONAL))
    room_type = _body(
        banquet.client.post(
            "room-types",
            json={
                "code": "BENCH",
                "name": "Synthetic room type",
                "base_rate": "100.00",
                "max_occupancy": 2,
            },
        ),
        201,
    )
    room = _body(
        banquet.client.post(
            "rooms",
            json={
                "room_number": "810",
                "floor_id": str(banquet.floor_id),
                "room_type_id": room_type["id"],
            },
        ),
        201,
    )["id"]
    guest = _create_guest(banquet.client)
    today = to_hotel_date(utc_now(), "Asia/Kolkata")
    booked_room = _reservation(
        banquet.client, guest=guest, room=room, arrival=today, departure=today + timedelta(days=1)
    )

    engine = banquet.factory.kw["bind"]
    assert isinstance(engine, Engine)
    elapsed_sql: list[float] = []
    started_sql: list[float] = []
    read_statements: list[tuple[str, Any]] = []
    measurements: dict[str, list[dict[str, float | int]]] = {}
    explain_inputs: dict[str, tuple[str, Any]] = {}
    pids: set[int] = set()

    def begin(connection: Any, _cur: Any, statement: str, parameters: Any, *_args: Any) -> None:
        started_sql.append(perf_counter())
        pids.add(connection.connection.driver_connection.info.backend_pid)
        if (
            statement.lstrip().upper().startswith(("SELECT", "WITH"))
            and "FOR UPDATE" not in statement
        ):
            read_statements.append((statement, parameters))

    def end(*_args: Any) -> None:
        elapsed_sql.append((perf_counter() - started_sql.pop()) * 1000)

    def sample(
        key: str, call: Callable[[], Response], expected: int = 200, *, plan: bool = False
    ) -> None:
        elapsed_sql.clear()
        read_statements.clear()
        start = perf_counter()
        response = call()
        wall_time = (perf_counter() - start) * 1000
        assert response.status_code == expected, response.text
        assert 0 < len(elapsed_sql) <= 45
        measurements.setdefault(key, []).append(
            {
                "wall_ms": round(wall_time, 2),
                "sql_count": len(elapsed_sql),
                "dbapi_ms": round(sum(elapsed_sql), 2),
            }
        )
        if plan and read_statements:
            explain_inputs[key] = read_statements[-1]

    date_params = {
        "period": "custom",
        "start_at": _at(0).isoformat(),
        "end_at": _at(240).isoformat(),
    }
    event.listen(engine, "before_cursor_execute", begin)
    event.listen(engine, "after_cursor_execute", end)
    try:
        sample(
            "room_check_in",
            lambda: banquet.client.post(f"reservations/{booked_room}/check-in", json={}),
            201,
        )
        sample(
            "banquet_confirmation", lambda: _send(banquet, f"{_booking_path(booking)}/confirm", {})
        )
        _record(banquet, booking)
        for i in range(2):
            sample(
                "banquet_payment",
                lambda: _send(
                    banquet,
                    f"{_booking_path(booking)}/payments",
                    _payment("10.00", "upi"),
                ),
                201,
            )
            sample(
                "hall_availability",
                lambda: banquet.client.get(
                    "banquet/availability",
                    params={
                        "start_at": _at(0).isoformat(),
                        "end_at": _at(240).isoformat(),
                    },
                ),
                plan=i == 0,
            )
            sample(
                "calendar",
                lambda: banquet.client.get("banquet/calendar", params=date_params),
                plan=i == 0,
            )
            sample(
                "banquet_search",
                lambda: banquet.client.post(
                    "banquet/search",
                    json={
                        "event_name": "Synthetic",
                        "limit": 15,
                    },
                ),
                plan=i == 0,
            )
            sample(
                "banquet_dashboard",
                lambda: banquet.client.get("banquet/dashboard/overview", params=date_params),
            )
            sample(
                "banquet_collections",
                lambda: banquet.client.get("banquet/reports/collections"),
                plan=i == 0,
            )
            sample(
                "banquet_balances",
                lambda: banquet.client.get("banquet/reports/outstanding-balances"),
                plan=i == 0,
            )
            sample(
                "utilisation",
                lambda: banquet.client.get("banquet/reports/utilisation", params=date_params),
            )
            sample("combined", lambda: banquet.client.get("dashboard/combined"))
    finally:
        event.remove(engine, "before_cursor_execute", begin)
        event.remove(engine, "after_cursor_execute", end)

    plans = {}
    with banquet.owner.connect() as connection:
        for key, (statement, arguments) in explain_inputs.items():
            plan = connection.exec_driver_sql(
                "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + statement,
                arguments,
            ).scalar_one()[0]
            plans[key] = {
                "nodes": _plan_summary(plan["Plan"]),
                "execution_ms": plan["Execution Time"],
            }
    assert set(explain_inputs) == {
        "hall_availability",
        "calendar",
        "banquet_search",
        "banquet_collections",
        "banquet_balances",
    }
    record_property(
        "b07_performance",
        json.dumps(
            {
                "measurements": measurements,
                "postgresql_backend_count": len(pids),
                "drafts": 360,
                "plans": plans,
            }
        ),
    )
