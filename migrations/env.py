"""Alembic migration environment reading migration URLs from typed settings.

Supports:
- Default (dev): ``alembic upgrade head`` -> ``STAYEASY_DATABASE_MIGRATION_URL``
- Test target:   ``alembic -x target=test upgrade head`` -> ``STAYEASY_TEST_DATABASE_MIGRATION_URL``

Never uses ``STAYEASY_DATABASE_BOOTSTRAP_URL`` and never logs credentials.
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from stayeasy.core.config import Settings, get_settings, normalize_psycopg_url
from stayeasy.core.database import build_postgres_connect_args
from stayeasy.core.db_guards import (
    assert_live_engine_is_test_db,
    assert_test_url_targets_expected_db,
)
from stayeasy.db_models import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _resolve_target() -> str:
    x_args = context.get_x_argument(as_dictionary=True)
    target = str(x_args.get("target", "dev")).strip().lower()
    if target not in ("dev", "test"):
        raise RuntimeError(f"Unsupported Alembic target {target!r}; use 'dev' or 'test'.")
    return target


def _get_migration_url(settings: Settings, target: str) -> str:
    if target == "test":
        url = settings.test_database_migration_url_value
        if not url:
            raise RuntimeError(
                "STAYEASY_TEST_DATABASE_MIGRATION_URL is not configured. "
                "Set it in .env before running test migrations."
            )
        assert_test_url_targets_expected_db(
            url,
            expected_test_db=settings.test_database_name,
            forbidden_db=settings.dev_database_name,
        )
        return normalize_psycopg_url(url)

    url = settings.database_migration_url_value
    if not url:
        raise RuntimeError(
            "STAYEASY_DATABASE_MIGRATION_URL is not configured. "
            "Use the dedicated migrator account (never the bootstrap account)."
        )
    return normalize_psycopg_url(url)


def run_migrations_offline() -> None:
    """Emit PostgreSQL SQL scripts without opening a live database connection."""
    settings = get_settings()
    target = _resolve_target()
    configured_url = (
        settings.test_database_migration_url_value
        if target == "test"
        else settings.database_migration_url_value
    )
    url = (
        normalize_psycopg_url(configured_url)
        if configured_url
        else "postgresql+psycopg://localhost/stayeasy"
    )
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations against the authorized remote PostgreSQL database."""
    settings = get_settings()
    target = _resolve_target()
    url = _get_migration_url(settings, target)
    connect_args = build_postgres_connect_args(
        url,
        connect_timeout=settings.db_connect_timeout,
        statement_timeout_ms=max(settings.db_statement_timeout_ms, 30000),
        sslmode=settings.db_sslmode,
    )
    connectable = create_engine(
        url,
        poolclass=pool.NullPool,
        hide_parameters=True,
        connect_args=connect_args,
    )
    try:
        if target == "test":
            assert_live_engine_is_test_db(
                connectable,
                expected_test_db=settings.test_database_name,
            )
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                compare_server_default=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
