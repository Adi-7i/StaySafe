"""Alembic migration environment reading migration URLs from typed settings.

Supports:
- Default (dev): ``alembic upgrade head`` -> ``STAYEASY_DATABASE_MIGRATION_URL``
- Test target: an active transaction in a run-owned schema supplied by pytest.

Never uses ``STAYEASY_DATABASE_BOOTSTRAP_URL`` and never logs credentials.
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import Connection, create_engine, pool, text
from sqlalchemy.engine import make_url

from stayeasy.core.config import Settings, get_settings, normalize_psycopg_url
from stayeasy.core.database import build_postgres_connect_args
from stayeasy.core.db_guards import assert_ordinary_schema, assert_owned_test_schema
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


def _get_migration_url(settings: Settings) -> str:
    url = settings.database_migration_url_value
    if not url:
        raise RuntimeError(
            "STAYEASY_DATABASE_MIGRATION_URL is not configured. "
            "Use the dedicated migrator account (never the bootstrap account)."
        )
    parsed = make_url(url)
    target_overrides = {"database", "dbname", "service", "host", "hostaddr", "port"}
    if (
        not parsed.database
        or not parsed.host
        or "," in parsed.host
        or (target_overrides & parsed.query.keys())
    ):
        raise RuntimeError("The migration URL must identify one explicit PostgreSQL target.")
    return normalize_psycopg_url(url)


def run_migrations_offline() -> None:
    """Emit PostgreSQL SQL scripts without opening a live database connection."""
    settings = get_settings()
    target = _resolve_target()
    if target == "test":
        supplied = config.attributes.get("connection")
        if supplied is None or not supplied.in_transaction():
            raise RuntimeError("Test migrations must run through the isolated PostgreSQL fixture.")
        schema = _verify_test_target(supplied)
        context.configure(
            dialect_name="postgresql",
            target_metadata=target_metadata,
            version_table_schema=schema,
            literal_binds=True,
            transactional_ddl=False,
            dialect_opts={"paramstyle": "named"},
        )
        context.run_migrations()
        return
    configured_url = settings.database_migration_url_value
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


def _verify_test_target(connection: Connection) -> str:
    schema: str = config.attributes["version_table_schema"]
    assert_owned_test_schema(
        connection,
        database=config.attributes["test_database"],
        schema=schema,
        schema_oid=config.attributes["test_schema_oid"],
    )
    extension_schema = connection.scalar(
        text(
            "SELECT n.nspname FROM pg_catalog.pg_extension e "
            "JOIN pg_catalog.pg_namespace n ON n.oid = e.extnamespace "
            "WHERE e.extname = 'btree_gist'"
        )
    )
    if extension_schema is None:
        raise RuntimeError("The connected database must already have the btree_gist extension.")
    config.attributes["test_btree_gist_schema"] = extension_schema
    return schema


def run_migrations_online() -> None:
    """Run migrations against the authorized remote PostgreSQL database."""
    settings = get_settings()
    target = _resolve_target()
    supplied = config.attributes.get("connection")
    if supplied is not None:
        if target != "test" or not supplied.in_transaction():
            raise RuntimeError("An external transaction is supported only for test migrations.")
        schema = _verify_test_target(supplied)
        context.configure(
            connection=supplied,
            target_metadata=target_metadata,
            version_table_schema=schema,
            compare_type=True,
            compare_server_default=True,
        )
        with context.begin_transaction():
            context.run_migrations()
        return
    if target == "test":
        raise RuntimeError("Test migrations must run through the isolated PostgreSQL fixture.")
    url = _get_migration_url(settings)
    database = make_url(url).database
    if database is None:
        raise RuntimeError("The migration database is not configured.")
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
        with connectable.connect() as connection:
            with connection.begin():
                connection.execute(text("SET TRANSACTION READ ONLY"))
                assert_ordinary_schema(connection, database=database)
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
