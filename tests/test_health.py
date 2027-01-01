"""Liveness, readiness, correlation ID, and OpenAPI schema tests."""

from fastapi.testclient import TestClient
from tests.conftest import FakeDatabaseManager

from stayeasy.core.config import Settings
from stayeasy.core.middleware import CORRELATION_HEADER
from stayeasy.main import create_app
from stayeasy.modules.health.router import get_db_manager


def test_root_opens_swagger_when_docs_are_enabled(client: TestClient) -> None:
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/docs"
    assert client.get("/").status_code == 200
    assert client.head("/", follow_redirects=False).headers["location"] == "/docs"


def test_liveness_works_without_database(client: TestClient) -> None:
    response = client.get("/health/live")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"] == "0.1.0"
    assert body["environment"] == "test"
    assert CORRELATION_HEADER in response.headers


def test_correlation_id_propagation_and_sanitization(client: TestClient) -> None:
    valid_cid = "req-abc_123.456"
    resp = client.get("/health/live", headers={CORRELATION_HEADER: valid_cid})
    assert resp.headers[CORRELATION_HEADER] == valid_cid

    unsafe_cid = "bad\nid<script>"
    resp_unsafe = client.get("/health/live", headers={CORRELATION_HEADER: unsafe_cid})
    assert resp_unsafe.headers[CORRELATION_HEADER] != unsafe_cid
    assert len(resp_unsafe.headers[CORRELATION_HEADER]) == 36


def test_readiness_unconfigured_returns_503(test_settings: Settings) -> None:
    app = create_app(test_settings)
    app.dependency_overrides[get_db_manager] = lambda: FakeDatabaseManager(
        "unconfigured", "Database URL is not configured."
    )
    with TestClient(app) as client:
        response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {
        "status": "degraded",
        "database": "unconfigured",
        "detail": "Database URL is not configured.",
    }


def test_readiness_ok_returns_200(test_settings: Settings) -> None:
    app = create_app(test_settings)
    app.dependency_overrides[get_db_manager] = lambda: FakeDatabaseManager(
        "ok", "Database connection healthy."
    )
    with TestClient(app) as client:
        response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["database"] == "ok"


def test_openapi_exposes_phase01_routes(client: TestClient) -> None:
    response = client.get("/openapi.json")
    assert response.status_code == 200
    paths = set(response.json()["paths"].keys())
    assert "/" not in paths
    expected_paths = {
        "/api/v1/health/live",
        "/api/v1/health/ready",
        "/api/v1/auth/login",
        "/api/v1/auth/logout",
        "/api/v1/auth/me",
        "/api/v1/staff",
        "/api/v1/audit-logs",
        "/api/v1/hotel",
        "/api/v1/floors",
        "/api/v1/room-types",
        "/api/v1/rooms",
        "/api/v1/rooms/{room_id}/state",
        "/api/v1/guests",
        "/api/v1/guests/{guest_id}/bookings",
        "/api/v1/bookings",
        "/api/v1/bookings/{booking_id}/confirm",
        "/api/v1/bookings/{booking_id}/cancel",
        "/api/v1/bookings/{booking_id}/check-in",
        "/api/v1/bookings/{booking_id}/check-out",
        "/api/v1/bookings/{booking_id}/extend",
        "/api/v1/bookings/{booking_id}/change-room",
        "/api/v1/stays/arrivals",
        "/api/v1/stays/departures",
        "/api/v1/availability",
        "/api/v1/dashboard/summary",
        "/api/v1/payments",
        "/api/v1/payments/{payment_id}/refund",
        "/api/v1/payments/{payment_id}/reverse",
        "/api/v1/bookings/{booking_id}/balance",
        "/api/v1/reports/daily",
        "/api/v1/reports/pending-balances",
        "/api/v1/reports/occupancy",
    }
    missing = expected_paths - paths
    assert not missing, f"Missing routes in OpenAPI schema: {sorted(missing)}"
