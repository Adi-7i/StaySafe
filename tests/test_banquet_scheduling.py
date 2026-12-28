"""B03 interval contracts and scheduling authorization without a database."""

import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from tests.conftest import make_actor, override_db_dependency

from stayeasy.api.deps import get_current_actor
from stayeasy.core.constants import StaffRole
from stayeasy.core.database import get_db
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.banquet.allocation_schemas import AvailabilityQuery, MaintenanceCreate
from stayeasy.modules.banquet.scheduling import build_schedule


def test_royal_hall_buffer_boundaries() -> None:
    day = datetime(2030, 1, 1, tzinfo=UTC)
    a = build_schedule(day.replace(hour=9), day.replace(hour=14), 30, 60)
    b = build_schedule(day.replace(hour=18), day.replace(hour=23), 60, 30)
    assert a.effective_start == day.replace(hour=8, minute=30)
    assert a.effective_end == day.replace(hour=15)
    assert b.effective_start == day.replace(hour=17)
    assert b.effective_end == day.replace(hour=23, minute=30)
    assert a.effective_range.bounds == "[)"
    assert not a.effective_range.overlaps(b.effective_range)
    assert not a.effective_range.overlaps(
        build_schedule(day.replace(hour=15), day.replace(hour=16)).effective_range
    )
    assert a.effective_range.overlaps(
        build_schedule(day.replace(hour=14, minute=30), day.replace(hour=16)).effective_range
    )


def test_overnight_multi_day_and_dst_fold_use_elapsed_time() -> None:
    zone = ZoneInfo("America/New_York")
    repeated = datetime(2030, 11, 3, 1, 30, tzinfo=zone)
    folded = build_schedule(repeated, repeated.replace(fold=1), 30, 20)
    assert folded.end_at - folded.start_at == timedelta(hours=1)
    assert folded.effective_end - folded.effective_start == timedelta(minutes=110)
    overnight = build_schedule(
        datetime(2030, 1, 1, 23, tzinfo=zone), datetime(2030, 1, 4, 1, tzinfo=zone), 20, 5
    )
    assert overnight.end_at - overnight.start_at == timedelta(hours=50)
    assert overnight.effective_end - overnight.effective_start == timedelta(hours=50, minutes=25)


@pytest.mark.parametrize(
    ("start", "end", "buffer"),
    [
        ("2030-01-01T09:00:00", "2030-01-01T10:00:00Z", 0),
        ("2030-01-01T09:00:00-00:00", "2030-01-01T10:00:00Z", 0),
        ("2030-02-30T09:00:00Z", "2030-03-01T10:00:00Z", 0),
        ("2030-01-01T09:00:00Z", "2030-01-01T09:00:00Z", 0),
        ("2030-01-01T09:00:00Z", "2030-01-01T08:00:00Z", 0),
        ("2030-01-01T09:00:00Z", "2030-01-01T10:00:00Z", -1),
        ("2030-01-01T09:00:00Z", "2030-01-01T10:00:00Z", 10_081),
        ("2030-01-01T09:00:00Z", "2030-02-02T10:00:00Z", 0),
        ("0001-01-01T00:00:00Z", "0001-01-01T00:01:00Z", 1),
        (1234567890, "2030-01-01T10:00:00Z", 0),
    ],
)
def test_invalid_or_unbounded_queries(start: object, end: str, buffer: int) -> None:
    with pytest.raises(ValidationError):
        AvailabilityQuery.model_validate(
            {"start_at": start, "end_at": end, "setup_minutes": buffer}
        )


def test_maintenance_offsets_are_canonical() -> None:
    payload = MaintenanceCreate.model_validate(
        {
            "start_at": "2030-02-01T12:30:00+05:30",
            "end_at": "2030-02-01T08:00:00Z",
            "reason": "Synthetic service",
        }
    )
    assert payload.start_at == datetime(2030, 2, 1, 7, tzinfo=UTC)


def test_scheduling_requires_backend_permissions(client: TestClient) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_db] = override_db_dependency
    prefix = "/api/v1/banquet"
    maintenance = f"{prefix}/maintenance/{uuid.uuid4()}"
    creation = f"{prefix}/halls/{uuid.uuid4()}/maintenance"
    intervals = {"start_at": "2030-01-01T09:00:00Z", "end_at": "2030-01-01T10:00:00Z"}
    draft = intervals | {"reason": "Inspection"}
    assert client.get(f"{prefix}/availability", params=intervals).status_code == 401

    receptionist = make_actor(StaffRole.RECEPTIONIST)
    app.dependency_overrides[get_current_actor] = lambda: receptionist
    for response in (
        client.post(creation, json=draft, headers={"Idempotency-Key": "blocked"}),
        client.patch(maintenance, json=draft, headers={"Idempotency-Key": "blocked"}),
        client.get(f"{prefix}/allocations/{uuid.uuid4()}/history"),
    ):
        assert response.status_code == 403
    invalid = client.get(
        f"{prefix}/availability", params=intervals | {"end_at": intervals["start_at"]}
    )
    assert invalid.status_code == 422

    denied = make_actor(StaffRole.ADMIN, denied_permissions={Permission.BANQUET_AVAILABILITY_READ})
    app.dependency_overrides[get_current_actor] = lambda: denied
    assert client.get(f"{prefix}/availability", params=intervals).status_code == 403
