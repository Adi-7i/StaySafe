"""Run-owned PostgreSQL schemas on the application connection from .env."""

import io
import uuid
from argparse import Namespace
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from time import sleep
from typing import Any, cast

from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from psycopg import OperationalError
from sqlalchemy import Connection, Engine, create_engine, event, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.schema import CreateSchema, DropSchema

from stayeasy.core.config import Settings, normalize_psycopg_url
from stayeasy.core.database import build_postgres_connect_args
from stayeasy.core.db_guards import assert_owned_test_schema
from stayeasy.db_models import Base

_ENV = dotenv_values(Path(__file__).resolve().parents[1] / ".env")
APP_DATABASE_URL = _ENV.get("STAYEASY_DATABASE_URL")
MIGRATION_DATABASE_URL = _ENV.get("STAYEASY_DATABASE_MIGRATION_URL")


@dataclass(frozen=True)
class SchemaConnections:
    owner: Engine
    runtime: Engine


def _grant_runtime_access(connection: Connection, schema: str, runtime_role: str) -> None:
    quote = connection.dialect.identifier_preparer.quote_identifier
    namespace, role = quote(schema), quote(runtime_role)
    connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA {namespace} TO {role}")
    insert_only = {
        "admin_bootstrap_state",
        "audit_logs",
        "banquet_financial_accounts",
        "banquet_financial_entries",
        "financial_adjustments",
        "idempotency_records",
        "payments",
        "room_operational_condition_history",
    }
    mutable = set(Base.metadata.tables) - insert_only - {"permissions", "roles"}
    deletable = {
        "booking_occupants",
        "login_attempts",
        "role_permissions",
        "staff_permission_overrides",
        "staff_roles",
        "staff_sessions",
    }
    for privilege, tables in (
        ("SELECT", set(Base.metadata.tables)),
        ("INSERT", mutable | insert_only),
        ("UPDATE", mutable),
        ("DELETE", deletable),
    ):
        targets = ", ".join(f"{namespace}.{quote(table)}" for table in sorted(tables))
        connection.exec_driver_sql(f"GRANT {privilege} ON {targets} TO {role}")
    # PostgreSQL row locks on the role record require UPDATE on a column.
    connection.exec_driver_sql(f"GRANT UPDATE (updated_at) ON {namespace}.roles TO {role}")


def make_test_engine(url: str, *, search_path: str, pool_size: int = 3) -> Engine:
    normalized = normalize_psycopg_url(url)
    settings = Settings()
    statement_timeout = max(12000, settings.db_statement_timeout_ms)
    options = build_postgres_connect_args(
        normalized,
        connect_timeout=settings.db_connect_timeout,
        statement_timeout_ms=statement_timeout,
        sslmode=settings.db_sslmode,
    )
    options["options"] = (
        f"-c search_path={search_path} -c statement_timeout={statement_timeout}"
        f" -c lock_timeout={statement_timeout // 2}"
    )
    engine = create_engine(
        normalized,
        connect_args=options,
        hide_parameters=True,
        pool_size=pool_size,
        max_overflow=0,
        pool_timeout=3 if pool_size > 1 else 1,
    )

    @event.listens_for(engine, "do_connect")
    def connect(dialect: Any, _record: Any, args: list[Any], kwargs: dict[str, Any]) -> Any:
        for attempt in range(3):
            try:
                return dialect.connect(*args, **kwargs)
            except OperationalError as exc:
                # Retry a lost handshake, before a session can run any statement.
                if attempt == 2 or "server closed the connection unexpectedly" not in str(exc):
                    raise
                sleep(0.25 * (attempt + 1))

    return engine


def _verify_database(connection: Connection, database: str) -> None:
    if connection.scalar(text("SELECT current_database()")) != database:
        raise RuntimeError("Connected PostgreSQL database does not match STAYEASY_DATABASE_URL.")


def _drop_run_schema(
    connection: Connection, *, database: str, schema: str, schema_oid: int
) -> None:
    # RESTRICT rejects any dependency from another namespace instead of deleting it.
    quote = connection.dialect.identifier_preparer.quote_identifier
    namespace = quote(schema)
    connection.exec_driver_sql(f"SET LOCAL search_path TO {namespace}")
    assert_owned_test_schema(connection, database=database, schema=schema, schema_oid=schema_oid)
    tables = connection.scalars(
        text(
            "SELECT relname FROM pg_catalog.pg_class "
            "WHERE relnamespace = :oid AND relkind IN ('r', 'p')"
        ),
        {"oid": schema_oid},
    ).all()
    if tables:
        qualified = ", ".join(f"{namespace}.{quote(name)}" for name in tables)
        connection.exec_driver_sql(f"DROP TABLE {qualified} RESTRICT")
    functions = (
        "reject_append_only_mutation",
        "protect_banquet_allocation_update",
        "protect_banquet_booking_update",
        "check_banquet_booking_allocation",
        "validate_banquet_financial_entry",
    )
    targets = ", ".join(f"{namespace}.{function}()" for function in functions)
    connection.exec_driver_sql(f"DROP FUNCTION IF EXISTS {targets} RESTRICT")
    connection.execute(DropSchema(schema))


def _cleanup_run_schema(engine: Engine, *, database: str, schema: str, schema_oid: int) -> None:
    for attempt in range(3):
        try:
            with engine.begin() as connection:
                if not connection.scalar(
                    text(
                        "SELECT EXISTS (SELECT FROM pg_catalog.pg_namespace WHERE nspname = :name)"
                    ),
                    {"name": schema},
                ):
                    # Creation may have rolled back, or a lost cleanup commit may have succeeded.
                    return
                _drop_run_schema(
                    connection, database=database, schema=schema, schema_oid=schema_oid
                )
            return
        except DBAPIError as exc:
            if not exc.connection_invalidated or attempt == 2:
                raise


def configure_isolated_engine(
    engine: Engine, *, database: str, schema: str, schema_oid: int, runtime_role: str | None = None
) -> None:
    """Revalidate the live namespace at each logical connection checkout."""

    @event.listens_for(engine, "engine_connect")
    def check_namespace(connection: Connection) -> None:
        try:
            assert_owned_test_schema(
                connection,
                database=database,
                schema=schema,
                schema_oid=schema_oid,
                runtime_role=runtime_role,
            )
        finally:
            connection.rollback()


def run_isolated_migration_sql(connection: Connection, cfg: Config, target: str) -> None:
    """Render through the guarded Alembic test target and execute as a single transaction batch."""
    output = io.StringIO()
    cfg.output_buffer = output
    command.upgrade(cfg, target, sql=True)
    driver = connection.connection.driver_connection
    if driver is None:
        raise RuntimeError("Isolated migration needs an open psycopg connection.")
    with driver.cursor() as cursor:
        cursor.execute(output.getvalue(), prepare=False)


@contextmanager
def isolated_postgres(
    url: str,
    *,
    migration_url: str | None = None,
    online_migration: bool = False,
    empty: bool = False,
) -> Iterator[SchemaConnections]:
    parsed = make_url(url)
    database = parsed.database
    if not database or {"dbname", "database", "service"} & parsed.query.keys():
        raise RuntimeError("The application URL must identify an unambiguous PostgreSQL database.")
    configured_owner = make_url(migration_url) if migration_url else parsed
    separate = configured_owner.username != parsed.username
    owner_url = migration_url if (separate or empty) and migration_url else url
    if (configured_owner.host, configured_owner.port or 5432, configured_owner.database) != (
        parsed.host,
        parsed.port or 5432,
        database,
    ) or {"dbname", "database", "service"} & configured_owner.query.keys():
        raise RuntimeError("The configured migration role must use the same PostgreSQL endpoint.")
    runtime_role = parsed.username if separate else None
    if separate and not runtime_role:
        raise RuntimeError("The test runtime URL must specify a PostgreSQL role.")
    schema = f"phase11_{uuid.uuid4().hex}"
    catalog_engine = make_test_engine(owner_url, search_path="pg_catalog", pool_size=1)
    isolated = make_test_engine(owner_url, search_path=schema)
    runtime = make_test_engine(url, search_path=schema) if runtime_role and not empty else isolated
    schema_oid: int | None = None
    try:
        with catalog_engine.begin() as connection:
            _verify_database(connection, database)
            if not connection.scalar(
                text("SELECT has_database_privilege(current_database(), 'CREATE')")
            ):
                raise RuntimeError("The configured test schema owner needs CREATE on the database.")
            connection.execute(CreateSchema(schema))
            schema_oid = cast(
                int,
                connection.execute(
                    text("SELECT oid FROM pg_catalog.pg_namespace WHERE nspname = :schema"),
                    {"schema": schema},
                ).scalar_one(),
            )
        configure_isolated_engine(isolated, database=database, schema=schema, schema_oid=schema_oid)
        if empty:
            yield SchemaConnections(owner=isolated, runtime=isolated)
            return
        with isolated.begin() as connection:
            cfg = Config("alembic.ini")
            cfg.cmd_opts = Namespace(x=["target=test"])
            cfg.attributes.update(
                connection=connection,
                version_table_schema=schema,
                test_database=database,
                test_schema_oid=schema_oid,
            )
            target = "0008_phase10_reporting" if online_migration else "head"
            run_isolated_migration_sql(connection, cfg, target)
            if online_migration:
                command.upgrade(cfg, "head")
            assert set(Base.metadata.tables).issubset(
                inspect(connection).get_table_names(schema=schema)
            )
            if runtime_role is not None:
                _grant_runtime_access(connection, schema, runtime_role)
        if runtime_role is not None:
            configure_isolated_engine(
                runtime,
                database=database,
                schema=schema,
                schema_oid=schema_oid,
                runtime_role=runtime_role,
            )
        yield SchemaConnections(owner=isolated, runtime=runtime)
    finally:
        if runtime is not isolated:
            runtime.dispose()
        isolated.dispose()
        try:
            if schema_oid is not None:
                _cleanup_run_schema(
                    catalog_engine, database=database, schema=schema, schema_oid=schema_oid
                )
        finally:
            catalog_engine.dispose()
