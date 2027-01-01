"""Check the exported contract and protect authorization and error documentation."""

import json
from pathlib import Path

from fastapi import FastAPI

from stayeasy.core.config import Settings
from stayeasy.main import create_app

ARTIFACT = Path(__file__).resolve().parents[1] / "docs" / "openapi.json"


def test_published_contract_matches_generated_operations(test_settings: Settings) -> None:
    app = create_app(test_settings)
    spec = app.openapi()
    assert spec == json.loads(ARTIFACT.read_text(encoding="utf-8"))
    public = {
        ("/api/v1/health/live", "get"),
        ("/api/v1/health/ready", "get"),
        ("/api/v1/auth/login", "post"),
    }
    seen = set()
    for path, operations in spec["paths"].items():
        assert path.startswith("/api/v1/")
        for method, operation in operations.items():
            assert operation["summary"] and operation["description"] and operation["tags"]
            operation_id = operation["operationId"]
            assert operation_id not in seen
            seen.add(operation_id)
            is_public = (path, method) in public
            access = operation["x-stayeasy-access"]
            assert bool(operation.get("security")) is not is_public
            assert access["authentication"] == ("public" if is_public else "bearer")
            response = operation["responses"]["500"]["content"]["application/json"]
            assert response["schema"]["$ref"] == "#/components/schemas/ErrorResponse"
            assert response["example"]["error"]["code"] == "internal_error"


def test_permission_documentation_and_statuses_match_handlers(test_settings: Settings) -> None:
    app = create_app(test_settings)
    spec = app.openapi()
    paths = spec["paths"]
    assert paths["/api/v1/banquet/calendar"]["get"]["x-stayeasy-access"]["requirements"] == [
        {"mode": "all_permissions", "values": ["banquet.calendar.read", "banquet.bookings.read"]}
    ]
    assert paths["/api/v1/dashboard/combined"]["get"]["x-stayeasy-access"]["default_roles"] == [
        "admin"
    ]
    readiness = paths["/api/v1/health/ready"]["get"]["responses"]["503"]
    assert readiness["content"]["application/json"]["schema"]["$ref"].endswith("/ReadinessResponse")
    throttle = paths["/api/v1/auth/login"]["post"]["responses"]["429"]
    assert "Retry-After" in throttle["headers"]
    assert throttle["content"]["application/json"]["example"]["error"]["code"] == "login_throttled"
    room_create = paths["/api/v1/reservations"]["post"]["responses"]
    assert room_create["200"]["content"] == room_create["201"]["content"]
    assert "X-Idempotency-Replayed" in room_create["200"]["headers"]
    banquet_create = paths["/api/v1/banquet/bookings"]["post"]["responses"]
    assert "200" not in banquet_create

    # Compare with FastAPI's unmodified operation IDs, including the legacy aliases.
    app.openapi_schema = None
    generated = FastAPI.openapi(app)
    assert all(
        op["operationId"] == generated["paths"][path][method]["operationId"]
        for path, operations in paths.items()
        for method, op in operations.items()
    )
