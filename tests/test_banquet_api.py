"""Banquet schema and HTTP authorization tests without a database."""

import uuid
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from tests.conftest import make_actor, override_db_dependency

from stayeasy.api.deps import get_current_actor
from stayeasy.core.constants import StaffRole
from stayeasy.core.database import get_db
from stayeasy.modules.accounts.permissions import Permission
from stayeasy.modules.banquet.schemas import HallCreate, HallPatch, RateCreate

HALL = {
    "code": " GRAND-01 ",
    "name": " Grand Hall ",
    "location": "East wing",
    "climate_type": "ac",
    "max_capacity": 120,
    "facilities": [" Stage ", "Lighting"],
}


def test_banquet_input_normalization_and_decimal() -> None:
    hall = HallCreate.model_validate(HALL)
    assert (hall.code, hall.name, hall.facilities) == (
        "GRAND-01",
        "Grand Hall",
        ["Stage", "Lighting"],
    )
    assert HallPatch(reason="Suite moved", floor_id=None).model_fields_set == {"reason", "floor_id"}
    rate = RateCreate.model_validate(
        {"charging_basis": "full_day", "amount": "9999999999.99", "currency_code": " inr "}
    )
    assert rate.amount == Decimal("9999999999.99")
    assert rate.currency_code == "INR"


@pytest.mark.parametrize(
    "overrides",
    [
        {"max_capacity": 0},
        {"max_capacity": True},
        {"floor_area_sqm": "0"},
        {"floor_area_sqm": "NaN"},
        {"floor_area_sqm": "12.345"},
        {"code": "with space"},
        {"name": "   "},
        {"description": "NUL\x00"},
        {"climate_type": "heating"},
        {"facilities": ["stage", "STAGE"]},
        {"facilities": [" "]},
        {"facilities": ["A" * 81]},
        {"facilities": [str(n) for n in range(25)]},
        {"operational_condition": "ready"},
    ],
)
def test_reject_invalid_hall_input(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        HallCreate.model_validate(HALL | overrides)


@pytest.mark.parametrize("amount", [0.1, True, "-0.01", "0.001", "NaN", "10000000000.00"])
def test_reject_invalid_rate_amount(amount: object) -> None:
    with pytest.raises(ValidationError):
        RateCreate.model_validate({"charging_basis": "hourly", "amount": amount})


def test_banquet_openapi_and_unauthenticated_routes(client: TestClient) -> None:
    prefix = "/api/v1/banquet"
    assert client.get(f"{prefix}/halls").status_code == 401
    paths = client.get("/openapi.json").json()["paths"]
    assert len([path for path in paths if path.startswith(prefix)]) == 45
    assert paths[f"{prefix}/halls/{{hall_id}}/rates"]["post"]["security"]
    assert "201" in paths[f"{prefix}/halls"]["post"]["responses"]
    assert "422" in paths[f"{prefix}/halls"]["get"]["responses"]
    assert client.get("/api/v1/health/live").status_code == 200


def test_banquet_permission_checks_and_query_validation(client: TestClient) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_db] = override_db_dependency
    receptionist = make_actor(StaffRole.RECEPTIONIST)
    app.dependency_overrides[get_current_actor] = lambda: receptionist
    hall_path = f"/api/v1/banquet/halls/{uuid.uuid4()}"
    response = client.post(
        f"{hall_path}/rates", json={"charging_basis": "session", "amount": "10.00"}
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "insufficient_permissions"
    assert client.post(f"{hall_path}/deactivate", json={"reason": "closed"}).status_code == 403
    assert client.get(f"{hall_path}/history").status_code == 403
    assert client.post("/api/v1/banquet/event-types", json={"name": "Meeting"}).status_code == 403

    no_rate_access = make_actor(
        StaffRole.RECEPTIONIST, denied_permissions={Permission.BANQUET_RATES_READ}
    )
    app.dependency_overrides[get_current_actor] = lambda: no_rate_access
    halls = "/api/v1/banquet/halls"
    assert client.get(f"{halls}?charging_basis=hourly").status_code == 403
    for query in ("limit=0", "offset=-1", "name=%00", "min_capacity=0", "climate_type=other"):
        assert client.get(f"{halls}?{query}").status_code == 422
