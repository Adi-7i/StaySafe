"""Safety guards ensuring test operations never touch dev or unrelated databases."""

from sqlalchemy import Engine, text
from sqlalchemy.engine import make_url

STAYEASY_DEV_DB_MARKER = "StayEasy single-hotel PMS development database"
STAYEASY_TEST_DB_MARKER = "StayEasy single-hotel PMS test database"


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
        current_db = conn.execute(text("SELECT current_database()")).scalar_one()
        if current_db != expected_test_db:
            raise RuntimeError(
                f"Live connection targets {current_db!r}, expected {expected_test_db!r}."
            )
        comment = conn.execute(
            text(
                "SELECT shobj_description(oid, 'pg_database') "
                "FROM pg_database WHERE datname = current_database()"
            )
        ).scalar_one_or_none()
        if comment is not None and "stayeasy" not in comment.lower():
            raise RuntimeError(
                f"Database {current_db!r} comment does not match StayEasy ownership marker."
            )
