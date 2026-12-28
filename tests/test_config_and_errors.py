"""Configuration validation and uniform error-handling tests."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy.exc import IntegrityError, OperationalError

from stayeasy.core.config import Settings
from stayeasy.core.exceptions import ConflictError
from stayeasy.main import create_app


class _FakePgError(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__("SENSITIVE_SQL_DETAILS_MUST_NOT_LEAK")
        self.sqlstate = sqlstate


def test_settings_validates_timezone_and_prefix() -> None:
    cfg = Settings(
        hotel_timezone="Asia/Kolkata",
        api_v1_prefix="/api/v1/",
        cors_origins="https://a.example.com, https://b.example.com ",
        database_url=SecretStr("postgresql+psycopg://user:supersecret@host:5432/db"),
    )
    assert cfg.api_v1_prefix == "/api/v1"
    assert cfg.cors_origins_list == ["https://a.example.com", "https://b.example.com"]
    assert cfg.has_database_url is True
    assert "supersecret" not in repr(cfg)

    with pytest.raises(ValidationError):
        Settings(hotel_timezone="Not/A_Timezone")

    with pytest.raises(ValidationError):
        Settings(api_v1_prefix="api/v1")


def _app_with_fault_routes(test_settings: Settings) -> FastAPI:
    app = create_app(test_settings)

    @app.get("/_test/conflict")
    def raise_conflict() -> None:
        raise ConflictError("Already exists.", code="duplicate_item")

    @app.get("/_test/pg/{sqlstate}")
    def raise_pg(sqlstate: str) -> None:
        raise IntegrityError("INSERT secret", {}, _FakePgError(sqlstate))

    @app.get("/_test/db-down")
    def raise_db_down() -> None:
        raise OperationalError("SELECT 1", {}, RuntimeError("password=secret"))

    @app.get("/_test/boom")
    def raise_boom() -> None:
        raise RuntimeError("INTERNAL_SECRET_TRACE")

    return app


def test_error_envelopes_hide_secrets_and_map_pg_codes(test_settings: Settings) -> None:
    app = _app_with_fault_routes(test_settings)
    with TestClient(app, raise_server_exceptions=False) as client:
        r_conflict = client.get("/_test/conflict")
        assert r_conflict.status_code == 409
        assert r_conflict.json()["error"]["code"] == "duplicate_item"

        r_excl = client.get("/_test/pg/23P01")
        assert r_excl.status_code == 409
        assert r_excl.json()["error"]["code"] == "room_allocation_conflict"
        assert "SENSITIVE_SQL_DETAILS" not in r_excl.text

        r_unique = client.get("/_test/pg/23505")
        assert r_unique.status_code == 409
        assert r_unique.json()["error"]["code"] == "duplicate_record"

        r_fk = client.get("/_test/pg/23503")
        assert r_fk.status_code == 409
        assert r_fk.json()["error"]["code"] == "reference_conflict"

        r_ck = client.get("/_test/pg/23514")
        assert r_ck.status_code == 400
        assert r_ck.json()["error"]["code"] == "constraint_violation"

        r_down = client.get("/_test/db-down")
        assert r_down.status_code == 503
        assert r_down.json()["error"]["code"] == "database_unavailable"
        assert "secret" not in r_down.text.lower()

        r_boom = client.get("/_test/boom")
        assert r_boom.status_code == 500
        assert r_boom.json()["error"]["code"] == "internal_error"
        assert "INTERNAL_SECRET_TRACE" not in r_boom.text


def test_orm_mappers_configure_and_metadata_loaded() -> None:
    from sqlalchemy.orm import configure_mappers

    from stayeasy.db_models import Base

    configure_mappers()
    expected_tables = {
        "staff_users",
        "roles",
        "permissions",
        "role_permissions",
        "staff_roles",
        "staff_permission_overrides",
        "staff_sessions",
        "login_attempts",
        "audit_logs",
        "hotels",
        "floors",
        "room_types",
        "rooms",
        "room_operational_condition_history",
        "guests",
        "guest_identification_references",
        "bookings",
        "booking_occupants",
        "room_allocations",
        "stays",
        "payments",
        "idempotency_records",
    }
    assert expected_tables.issubset(Base.metadata.tables.keys())
