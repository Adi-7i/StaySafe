"""Phase 02 core application architecture verification tests."""

import asyncio
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Literal
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy.exc import OperationalError

from stayeasy.core.config import Settings
from stayeasy.core.database import DatabaseManager, get_db
from stayeasy.core.logging import (
    JsonLogFormatter,
    clear_sensitive_values,
    correlation_id_var,
    register_sensitive_values,
)
from stayeasy.core.middleware import CORRELATION_HEADER
from stayeasy.main import create_app


class _TrackingManager(DatabaseManager):
    """Spy DatabaseManager verifying lifecycle never connects at startup."""

    def __init__(
        self,
        state: Literal["ok", "unconfigured", "unavailable"] = "unconfigured",
    ) -> None:
        super().__init__(settings=Settings(env="test", database_url=None))
        self.state = state
        self.dispose_calls = 0
        self.readiness_calls = 0

    def check_readiness(self) -> tuple[Literal["ok", "unconfigured", "unavailable"], str]:
        self.readiness_calls += 1
        if self.state == "ok":
            return "ok", "Database connection healthy."
        if self.state == "unavailable":
            return "unavailable", "Unable to reach the configured database."
        return "unconfigured", "Database URL is not configured."

    def dispose(self) -> None:
        self.dispose_calls += 1
        super().dispose()


def test_lifespan_starts_without_db_and_disposes_on_shutdown(test_settings: Settings) -> None:
    manager = _TrackingManager(state="unconfigured")
    app = create_app(test_settings, database_manager=manager)
    assert manager.has_engine is False
    assert manager.dispose_calls == 0

    with TestClient(app) as client:
        assert manager.has_engine is False
        assert manager.readiness_calls == 0
        live = client.get("/api/v1/health/live")
        assert live.status_code == 200
        assert live.json()["status"] == "ok"

    assert manager.dispose_calls == 1


def test_versioned_and_root_health_endpoints(test_settings: Settings) -> None:
    manager = _TrackingManager(state="unavailable")
    app = create_app(test_settings, database_manager=manager)

    with TestClient(app) as client:
        # Liveness stays healthy even when DB is unavailable
        assert client.get("/api/v1/health/live").status_code == 200
        assert client.get("/health/live").status_code == 200

        # Readiness returns 503 with safe message
        ready_v1 = client.get("/api/v1/health/ready")
        assert ready_v1.status_code == 503
        assert ready_v1.json() == {
            "status": "degraded",
            "database": "unavailable",
            "detail": "Unable to reach the configured database.",
        }
        assert client.get("/health/ready").status_code == 503

    manager_ok = _TrackingManager(state="ok")
    app_ok = create_app(test_settings, database_manager=manager_ok)
    with TestClient(app_ok) as client:
        ok_resp = client.get("/api/v1/health/ready")
        assert ok_resp.status_code == 200
        assert ok_resp.json()["database"] == "ok"


def test_openapi_error_contract_and_production_docs_toggle(test_settings: Settings) -> None:
    dev_app = create_app(test_settings)
    with TestClient(dev_app) as client:
        schema = client.get("/openapi.json")
        assert schema.status_code == 200
        doc = schema.json()
        assert "ErrorResponse" in doc["components"]["schemas"]
        assert "/api/v1/health/live" in doc["paths"]
        assert "/api/v1/health/ready" in doc["paths"]
        assert client.get("/docs").status_code == 200

    prod_settings = Settings(
        _env_file=None,
        env="production",
        debug=False,
        db_echo=False,
        allowed_hosts="api.stayeasy.example.com",
    )
    assert prod_settings.effective_docs_enabled is False
    prod_app = create_app(prod_settings)
    with TestClient(prod_app) as client:
        valid_host = {"Host": "api.stayeasy.example.com"}
        assert client.get("/", headers=valid_host, follow_redirects=False).status_code == 404
        assert client.get("/openapi.json", headers=valid_host).status_code == 404
        assert client.get("/docs", headers=valid_host).status_code == 404
        assert client.get("/redoc", headers=valid_host).status_code == 404
        live = client.get("/api/v1/health/live", headers=valid_host)
        assert live.status_code == 200
        bad_host = client.get(
            "/api/v1/health/live",
            headers={"Host": "evil.example.com"},
        )
        assert bad_host.status_code == 400
        assert CORRELATION_HEADER in bad_host.headers


def test_production_security_settings_reject_unsafe_defaults() -> None:
    with pytest.raises(ValidationError, match="debug must be false"):
        Settings(env="production", debug=True, allowed_hosts="api.example.com")

    with pytest.raises(ValidationError, match="db_echo must be false"):
        Settings(env="production", db_echo=True, allowed_hosts="api.example.com")

    with pytest.raises(ValidationError, match="allowed_hosts"):
        Settings(env="production", allowed_hosts="")

    with pytest.raises(ValidationError, match="allowed_hosts"):
        Settings(env="production", allowed_hosts="*")

    with pytest.raises(ValidationError, match="Wildcard CORS"):
        Settings(env="development", cors_origins="*", cors_allow_credentials=True)

    with pytest.raises(ValidationError, match="trusted_proxy_ips"):
        Settings(env="development", trust_proxy_headers=True, trusted_proxy_ips="")

    # Wildcard CORS is allowed only when credentials are explicitly disabled
    ok = Settings(env="development", cors_origins="*", cors_allow_credentials=False)
    assert ok.cors_origins_list == ["*"]


def test_json_log_redaction_strips_secrets_and_db_urls() -> None:
    clear_sensitive_values()
    secret_dsn = "postgresql+psycopg://stay_user:SuperSecretPass99@db.internal:5432/stayeasy_dev"
    register_sensitive_values([secret_dsn])
    try:
        token = correlation_id_var.set("cid-test-redact")
        formatter = JsonLogFormatter()
        record = logging.LogRecord(
            name="stayeasy.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="Connecting with %s and Bearer abc.def.ghi password=my_pw",
            args=(secret_dsn,),
            exc_info=None,
        )
        record.event = "db_connect_attempt"
        record.authorization = "Bearer raw-header-token"
        record.nested = {"cookie": "sid=xyz", "safe": "ok", "database_url": secret_dsn}
        record.correlation_id = correlation_id_var.get()
        formatted = formatter.format(record)
        parsed = json.loads(formatted)

        assert parsed["event"] == "db_connect_attempt"
        assert parsed["correlation_id"] == "cid-test-redact"
        assert "SuperSecretPass99" not in formatted
        assert "abc.def.ghi" not in formatted
        assert "my_pw" not in formatted
        assert "raw-header-token" not in formatted
        assert "sid=xyz" not in formatted
        assert parsed["authorization"] == "[REDACTED]"
        assert parsed["nested"]["cookie"] == "[REDACTED]"
        assert parsed["nested"]["database_url"] == "[REDACTED]"
        assert parsed["nested"]["safe"] == "ok"
    finally:
        correlation_id_var.reset(token)
        clear_sensitive_values()


def test_correlation_ids_isolated_under_concurrency(test_settings: Settings) -> None:
    app = create_app(test_settings)

    async def _run_async_batch() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:

            async def _fetch(idx: int) -> tuple[str, str]:
                cid = f"async-req-{idx:03d}"
                resp = await ac.get("/api/v1/health/live", headers={CORRELATION_HEADER: cid})
                assert resp.status_code == 200
                return cid, resp.headers[CORRELATION_HEADER]

            results = await asyncio.gather(*(_fetch(i) for i in range(25)))
            for expected, actual in results:
                assert actual == expected

    asyncio.run(_run_async_batch())

    with TestClient(app) as client:

        def _sync_fetch(idx: int) -> tuple[str, str]:
            cid = f"sync-req-{idx:03d}"
            resp = client.get("/api/v1/health/live", headers={CORRELATION_HEADER: cid})
            assert resp.status_code == 200
            return cid, resp.headers[CORRELATION_HEADER]

        with ThreadPoolExecutor(max_workers=8) as pool:
            for expected, actual in pool.map(_sync_fetch, range(25)):
                assert actual == expected


def test_get_db_rolls_back_and_closes_session_on_error() -> None:
    fake_session = MagicMock()
    fake_factory = MagicMock(return_value=fake_session)

    app = create_app(Settings(env="test", database_url=None))
    with patch.object(app.state.db_manager, "get_session_factory", return_value=fake_factory):
        gen = get_db(Request({"type": "http", "app": app}))
        yielded = next(gen)
        assert yielded is fake_session
        with pytest.raises(RuntimeError, match="boom"):
            gen.throw(RuntimeError("boom"))

    fake_session.rollback.assert_called_once()
    fake_session.close.assert_called_once()


def test_database_manager_bounded_postgres_connect_args_and_safe_failure() -> None:
    settings = Settings(
        env="test",
        database_url=SecretStr("postgresql+psycopg://u:TopSecretPass@192.0.2.1:5432/db"),
        db_connect_timeout=4,
        db_statement_timeout_ms=2500,
    )
    manager = DatabaseManager(settings=settings)
    with patch("stayeasy.core.database.create_engine") as mock_create:
        mock_engine = MagicMock()
        mock_engine.connect.side_effect = OperationalError(
            "SELECT 1", {}, RuntimeError("TopSecretPass")
        )
        mock_create.return_value = mock_engine

        state, detail = manager.check_readiness()
        assert state == "unavailable"
        assert "TopSecretPass" not in detail
        _, kwargs = mock_create.call_args
        assert kwargs["connect_args"]["connect_timeout"] == 4
        assert "statement_timeout=2500" in kwargs["connect_args"]["options"]
