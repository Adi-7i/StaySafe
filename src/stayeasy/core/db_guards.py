"""Identity checks for dedicated databases and isolated test namespaces."""

import re

from sqlalchemy import Connection, Engine, text
from sqlalchemy.engine import make_url

STAYEASY_DEV_DB_MARKER = "StayEasy single-hotel PMS development database"
STAYEASY_TEST_DB_MARKER = "StayEasy single-hotel PMS test database"
ISOLATED_SCHEMA_NAME = re.compile(r"phase11_[a-f0-9]{32}")


def assert_ordinary_schema(connection: Connection, *, database: str) -> None:
    """Require the intended PostgreSQL database and exclusive ordinary namespace."""
    actual = connection.execute(
        text("SELECT current_database(), current_schema(), current_schemas(false)")
    ).one()
    if tuple(actual) != (database, "public", ["public"]):
        raise RuntimeError(
            "The PostgreSQL connection must resolve the configured database and only public."
        )


def assert_owned_test_schema(
    connection: Connection,
    *,
    database: str,
    schema: str,
    schema_oid: int,
    runtime_role: str | None = None,
) -> None:
    """Check the live database, exclusive search path, owner and run-created OID."""
    if not ISOLATED_SCHEMA_NAME.fullmatch(schema):
        raise RuntimeError("Invalid isolated test schema name.")
    actual = connection.execute(
        text(
            "SELECT current_database(), current_schema(), current_schemas(false), n.oid, "
            "pg_get_userbyid(n.nspowner), current_user "
            "FROM pg_catalog.pg_namespace n WHERE n.nspname = :schema"
        ),
        {"schema": schema},
    ).one_or_none()
    if actual is None or tuple(actual[:4]) != (database, schema, [schema], schema_oid):
        raise RuntimeError("Test connection does not exclusively resolve the run-owned schema.")
    owner, actor = actual[4:]
    if (runtime_role is None and owner != actor) or (
        runtime_role is not None and (actor != runtime_role or owner == actor)
    ):
        raise RuntimeError("Test connection has the wrong PostgreSQL role.")


def assert_test_url_targets_expected_db(
    url: str,
    *,
    expected_test_db: str = "stayeasy_test",
    forbidden_db: str = "stayeasy",
) -> str:
    """Validate a test database URL before connecting.

    Refuses the development database, maintenance databases, or any unexpected
    database name. Never includes credentials in raised errors.
    """
    parsed = make_url(url)
    if {"dbname", "database", "service"} & parsed.query.keys():
        raise RuntimeError("Test database URLs cannot override the database through query options.")
    db_name = parsed.database or ""
    if db_name == forbidden_db:
        raise RuntimeError(f"Refusing to run tests against development database {forbidden_db!r}.")
    if db_name != expected_test_db:
        raise RuntimeError(f"Test database URL must target {expected_test_db!r}, got {db_name!r}.")
    return db_name


def assert_live_engine_is_test_db(
    engine: Engine,
    *,
    expected_test_db: str = "stayeasy_test",
) -> None:
    """Verify the connected PostgreSQL database identity and StayEasy marker."""
    with engine.connect() as conn:
        assert_live_connection_is_test_db(conn, expected_test_db=expected_test_db)


def assert_live_connection_is_test_db(
    connection: Connection, *, expected_test_db: str = "stayeasy_test"
) -> None:
    current_db, comment = connection.execute(
        text(
            "SELECT current_database(), shobj_description(oid, 'pg_database') "
            "FROM pg_database WHERE datname = current_database()"
        )
    ).one()
    if current_db != expected_test_db:
        raise RuntimeError(
            f"Live connection targets {current_db!r}, expected {expected_test_db!r}."
        )
    if comment is not None and "stayeasy" not in comment.lower():
        raise RuntimeError(
            f"Database {current_db!r} comment does not match StayEasy ownership marker."
        )
