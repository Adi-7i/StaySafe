"""Database-independent unit tests for Phase 03 database engineering."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy.exc import IntegrityError, InterfaceError
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError

from stayeasy.core.config import Settings, normalize_psycopg_url
from stayeasy.core.database import (
    build_postgres_connect_args,
    create_stayeasy_engine,
    unit_of_work,
)
from stayeasy.core.db_bootstrap import (
    build_maintenance_url,
    build_role_url,
    update_env_file,
)
from stayeasy.core.db_guards import assert_test_url_targets_expected_db
from stayeasy.main import create_app


class _PgError(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__("SENSITIVE_DB_PAYLOAD_DO_NOT_LEAK")
        self.sqlstate = sqlstate


def test_config_validates_psycopg_urls_and_hides_special_passwords() -> None:
    special_url = "postgresql+psycopg://stay_user:p%40ss%3Aw%23rd@vps.example.com:5432/stayeasy?sslmode=require"
    cfg = Settings(
        _env_file=None,
        env="development",
        database_url=SecretStr(special_url),
        test_database_url=SecretStr(
            "postgresql+psycopg://test_u:Test%21Pass@vps.example.com:5432/stayeasy_test?sslmode=require"
        ),
        database_bootstrap_url=SecretStr(
            "postgresql://admin:Boot%40Secret@vps.example.com:5432/postgres?sslmode=require"
        ),
    )
    assert "p%40ss%3Aw%23rd" not in repr(cfg)
    assert "Test%21Pass" not in repr(cfg)
    assert "Boot%40Secret" not in repr(cfg)
    assert len(cfg.all_secret_database_urls) == 3
    assert normalize_psycopg_url("postgresql://u:p@h:5432/db").startswith("postgresql+psycopg://")

    # Reject SQLite, asyncpg, and missing host without echoing secrets
    for bad_url in (
        "sqlite:///local.db",
        "mysql+pymysql://u:TopSecret@host:3306/db",
        "postgresql+asyncpg://u:TopSecret@host:5432/db",
        "not-a-url-TopSecret",
    ):
        with pytest.raises(ValidationError) as exc_info:
            Settings(database_url=SecretStr(bad_url))
        assert "TopSecret" not in str(exc_info.value)

    # Reject dev & test pointing to the same database name
    with pytest.raises(ValidationError, match="must not target the same database"):
        Settings(
            database_url=SecretStr("postgresql+psycopg://u:p@h:5432/stayeasy"),
            test_database_url=SecretStr("postgresql+psycopg://u:p@h:5432/stayeasy"),
        )


def test_production_database_security_rules() -> None:
    # Bootstrap URL forbidden in production runtime
    with pytest.raises(ValidationError, match="database_bootstrap_url"):
        Settings(
            _env_file=None,
            env="production",
            allowed_hosts="api.example.com",
            database_bootstrap_url=SecretStr("postgresql+psycopg://u:p@h:5432/postgres"),
        )

    # Non-TLS DB URL rejected in production
    with pytest.raises(ValidationError, match="enforce TLS"):
        Settings(
            _env_file=None,
            env="production",
            allowed_hosts="api.example.com",
            database_url=SecretStr("postgresql+psycopg://u:p@h:5432/stayeasy"),
        )

    with pytest.raises(ValidationError, match="sslmode=verify-full"):
        Settings(
            _env_file=None,
            env="production",
            allowed_hosts="api.example.com",
            database_url=SecretStr("postgresql+psycopg://u:p@h:5432/stayeasy?sslmode=require"),
            db_sslmode="verify-full",
        )

    # TLS via db_sslmode satisfies production requirement
    ok = Settings(
        _env_file=None,
        env="production",
        allowed_hosts="api.example.com",
        database_url=SecretStr("postgresql+psycopg://u:p@h:5432/stayeasy"),
        db_sslmode="verify-full",
    )
    assert ok.db_sslmode == "verify-full"


def test_bootstrap_url_rewriting_and_env_file_update(tmp_path: Path) -> None:
    raw = "postgresql://boot:P%40ss%3A1@db.vps.local:5433/stayeasy?sslmode=require"
    maint = build_maintenance_url(raw)
    assert maint.startswith("postgresql+psycopg://")
    assert "/postgres?" in maint
    assert "sslmode=require" in maint

    role_url = build_role_url(
        raw,
        username="stayeasy_runtime",
        password="a@b:c/d?e=f",
        database="stayeasy",
    )
    assert "stayeasy_runtime:" in role_url
    assert "a%40b%3Ac%2Fd%3Fe%3Df" in role_url
    assert "sslmode=require" in role_url

    env_file = tmp_path / ".env"
    env_file.write_text("# comment\nSTAYEASY_ENV=development\nSTAYEASY_DATABASE_URL=\n")
    update_env_file(
        env_file,
        {
            "STAYEASY_DATABASE_URL": "postgresql+psycopg://r:pw@h:5432/stayeasy",
            "STAYEASY_TEST_DATABASE_URL": "postgresql+psycopg://t:pw@h:5432/stayeasy_test",
        },
    )
    text_out = env_file.read_text()
    assert "# comment" in text_out
    assert "STAYEASY_ENV=development" in text_out
    assert "STAYEASY_DATABASE_URL=postgresql+psycopg://r:pw@h:5432/stayeasy" in text_out
    assert "STAYEASY_TEST_DATABASE_URL=postgresql+psycopg://t:pw@h:5432/stayeasy_test" in text_out
    assert (env_file.stat().st_mode & 0o777) == 0o600


def test_test_database_identity_guard() -> None:
    assert (
        assert_test_url_targets_expected_db("postgresql+psycopg://test_u:pw@vps:5432/stayeasy_test")
        == "stayeasy_test"
    )
    with pytest.raises(RuntimeError, match="development database"):
        assert_test_url_targets_expected_db("postgresql+psycopg://u:pw@vps:5432/stayeasy")
    with pytest.raises(RuntimeError, match="must target"):
        assert_test_url_targets_expected_db("postgresql+psycopg://u:pw@vps:5432/postgres")


def test_unit_of_work_commit_and_rollback() -> None:
    session_ok = MagicMock()
    with unit_of_work(session_ok) as s:
        assert s is session_ok
    session_ok.commit.assert_called_once()
    session_ok.rollback.assert_not_called()

    session_fail = MagicMock()
    with pytest.raises(ValueError, match="step failed"), unit_of_work(session_fail):
        raise ValueError("step failed")
    session_fail.commit.assert_not_called()
    session_fail.rollback.assert_called_once()


def test_engine_pooling_and_hide_parameters() -> None:
    cfg = Settings(
        env="test",
        db_pool_size=4,
        db_max_overflow=6,
        db_pool_timeout=8,
        db_pool_recycle=900,
        db_connect_timeout=5,
        db_statement_timeout_ms=2500,
        db_sslmode="require",
    )
    url = "postgresql+psycopg://u:pw@192.0.2.1:5432/stayeasy"
    connect_args = build_postgres_connect_args(
        url,
        connect_timeout=5,
        statement_timeout_ms=2500,
        sslmode="require",
    )
    assert connect_args["sslmode"] == "require"
    assert "statement_timeout=2500" in str(connect_args["options"])
    verify_args = build_postgres_connect_args(
        f"{url}?sslmode=verify-full&gssencmode=prefer",
        connect_timeout=5,
        statement_timeout_ms=2500,
    )
    assert verify_args["gssencmode"] == "disable"

    with patch("stayeasy.core.database.create_engine") as mock_create:
        create_stayeasy_engine(url, cfg)
        _, kwargs = mock_create.call_args
        assert kwargs["hide_parameters"] is True
        assert kwargs["pool_pre_ping"] is True
        assert kwargs["pool_size"] == 4
        assert kwargs["max_overflow"] == 6
        assert kwargs["pool_timeout"] == 8
        assert kwargs["pool_recycle"] == 900


def test_database_error_handlers_pool_exhaustion_and_sqlstates(test_settings: Settings) -> None:
    app: FastAPI = create_app(test_settings)

    @app.get("/_test/pool-timeout")
    def _pool_timeout() -> None:
        raise SQLAlchemyTimeoutError("QueuePool limit SECRET")

    @app.get("/_test/interface-error")
    def _interface_error() -> None:
        raise InterfaceError("SELECT 1", {}, RuntimeError("password=SECRET"))

    @app.get("/_test/not-null")
    def _not_null() -> None:
        raise IntegrityError("INSERT", {}, _PgError("23502"))

    @app.get("/_test/perm-denied")
    def _perm_denied() -> None:
        from sqlalchemy.exc import ProgrammingError

        raise ProgrammingError("DROP TABLE", {}, _PgError("42501"))

    with TestClient(app, raise_server_exceptions=False) as client:
        r_pool = client.get("/_test/pool-timeout")
        assert r_pool.status_code == 503
        assert r_pool.json()["error"]["code"] == "database_pool_exhausted"
        assert "SECRET" not in r_pool.text

        r_iface = client.get("/_test/interface-error")
        assert r_iface.status_code == 503
        assert r_iface.json()["error"]["code"] == "database_unavailable"
        assert "SECRET" not in r_iface.text

        r_nn = client.get("/_test/not-null")
        assert r_nn.status_code == 400
        assert r_nn.json()["error"]["code"] == "missing_required_field"

        r_perm = client.get("/_test/perm-denied")
        assert r_perm.status_code == 500
        assert r_perm.json()["error"]["code"] == "database_permission_error"
        assert "SENSITIVE_DB_PAYLOAD" not in r_perm.text
