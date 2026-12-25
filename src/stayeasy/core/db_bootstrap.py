"""Idempotent, least-privilege remote PostgreSQL bootstrap and verification.

Creates dedicated StayEasy databases (``stayeasy`` and ``stayeasy_test``) and
project-specific roles without exposing passwords or URLs in logs/output:

- ``stayeasy_migrator`` / ``stayeasy_runtime`` (development)
- ``stayeasy_test_migrator`` / ``stayeasy_test_runtime`` (isolated test DB)

Never installs local PostgreSQL, never drops databases, and never resets data.
"""

from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import SQLAlchemyError

from stayeasy.core.config import Settings, normalize_psycopg_url
from stayeasy.core.db_guards import STAYEASY_DEV_DB_MARKER, STAYEASY_TEST_DB_MARKER

_SAFE_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")

DEV_MIGRATOR_ROLE = "stayeasy_migrator"
DEV_RUNTIME_ROLE = "stayeasy_runtime"
TEST_MIGRATOR_ROLE = "stayeasy_test_migrator"
TEST_RUNTIME_ROLE = "stayeasy_test_runtime"


def _validate_ident(identifier: str) -> str:
    if not _SAFE_IDENT.match(identifier):
        raise ValueError(f"Unsafe PostgreSQL identifier: {identifier!r}")
    return identifier


def _quote_ident(identifier: str) -> str:
    return f'"{_validate_ident(identifier)}"'


def _quote_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def build_maintenance_url(raw_url: str, *, maintenance_db: str = "postgres") -> str:
    """Return a psycopg 3 URL targeting the maintenance DB on the same endpoint."""
    normalized = normalize_psycopg_url(raw_url)
    parsed = make_url(normalized)
    return parsed.set(database=maintenance_db).render_as_string(hide_password=False)


def build_role_url(base_url: str, *, username: str, password: str, database: str) -> str:
    """Build a safely percent-encoded psycopg 3 URL preserving host/port/TLS query params."""
    normalized = normalize_psycopg_url(base_url)
    parsed = make_url(normalized)
    updated: URL = parsed.set(username=username, password=password, database=database)
    return updated.render_as_string(hide_password=False)


def _generate_role_password() -> str:
    # URL-safe high-entropy secret (>= 256 bits) suitable for PostgreSQL role passwords.
    return secrets.token_urlsafe(32)


def update_env_file(env_path: Path, updates: dict[str, str]) -> None:
    """Atomically update or append keys in ``.env`` with restrictive ``0600`` mode.

    Preserves comments, blank lines, and all unrelated keys. Never prints values.
    """
    existing_lines: list[str] = []
    if env_path.exists():
        existing_lines = env_path.read_text(encoding="utf-8").splitlines()

    remaining = dict(updates)
    new_lines: list[str] = []
    for line in existing_lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in remaining:
                new_lines.append(f"{key}={remaining.pop(key)}")
                continue
        new_lines.append(line)

    if remaining:
        if new_lines and new_lines[-1].strip() != "":
            new_lines.append("")
        for key, value in remaining.items():
            new_lines.append(f"{key}={value}")

    content = "\n".join(new_lines) + "\n"
    tmp_path = env_path.with_suffix(".env.tmp")
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, env_path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


@dataclass(slots=True)
class BootstrapCapabilities:
    server_version: str
    current_user: str
    is_superuser: bool
    can_create_db: bool
    can_create_role: bool


@dataclass(slots=True)
class RoleCheckResult:
    role: str
    is_superuser: bool
    can_create_db: bool
    can_create_role: bool
    can_create_in_public: bool
    can_connect_target: bool
    can_connect_other_stayeasy_db: bool


@dataclass(slots=True)
class BootstrapReport:
    server_version: str = ""
    capabilities: BootstrapCapabilities | None = None
    actions: list[str] = field(default_factory=list)
    missing_privileges: list[str] = field(default_factory=list)
    admin_sql_hints: list[str] = field(default_factory=list)
    role_checks: list[RoleCheckResult] = field(default_factory=list)
    btree_gist_status: dict[str, str] = field(default_factory=dict)
    completed: bool = False


def _connect_autocommit(url: str, settings: Settings) -> Engine:
    connect_args: dict[str, object] = {"connect_timeout": settings.db_connect_timeout}
    parsed = make_url(url)
    if settings.db_sslmode and "sslmode" not in parsed.query:
        connect_args["sslmode"] = settings.db_sslmode
    return create_engine(
        normalize_psycopg_url(url),
        isolation_level="AUTOCOMMIT",
        hide_parameters=True,
        connect_args=connect_args,
    )


def _inspect_capabilities(engine: Engine) -> BootstrapCapabilities:
    with engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT
                    current_setting('server_version'),
                    current_user,
                    rolsuper,
                    rolcreatedb,
                    rolcreaterole
                FROM pg_roles
                WHERE rolname = current_user
                """
            )
        ).one()
    return BootstrapCapabilities(
        server_version=str(row[0]),
        current_user=str(row[1]),
        is_superuser=bool(row[2]),
        can_create_db=bool(row[3] or row[2]),
        can_create_role=bool(row[4] or row[2]),
    )


def _database_exists(engine: Engine, db_name: str) -> tuple[bool, str | None]:
    with engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT d.datname, shobj_description(d.oid, 'pg_database')
                FROM pg_database d
                WHERE d.datname = :db_name
                """
            ),
            {"db_name": db_name},
        ).one_or_none()
    if row is None:
        return False, None
    return True, str(row[1]) if row[1] is not None else None


def _role_exists(engine: Engine, role_name: str) -> bool:
    with engine.connect() as conn:
        found = conn.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :role_name"),
            {"role_name": role_name},
        ).scalar_one_or_none()
    return found is not None


def _verify_existing_db_ownership(
    base_url: str,
    settings: Settings,
    *,
    db_name: str,
    comment: str | None,
) -> None:
    """Confirm an already-existing database belongs to StayEasy before touching it."""
    if comment is not None and "stayeasy" in comment.lower():
        return
    target_url = make_url(normalize_psycopg_url(base_url)).set(database=db_name)
    probe = _connect_autocommit(target_url.render_as_string(hide_password=False), settings)
    try:
        with probe.connect() as conn:
            tables = set(
                conn.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                ).scalars()
            )
    finally:
        probe.dispose()
    if not tables:
        # Empty newly created DB: safe to adopt and stamp with StayEasy marker.
        return
    if "alembic_version" in tables and ("hotels" in tables or "staff_users" in tables):
        return
    raise RuntimeError(
        f"Existing database {db_name!r} does not appear to belong to StayEasy "
        f"(found unrecognized public tables). Refusing to modify it."
    )


def _extract_existing_password(raw_url: str | None, expected_user: str) -> str | None:
    if not raw_url:
        return None
    parsed = make_url(normalize_psycopg_url(raw_url))
    if parsed.username == expected_user and parsed.password:
        return parsed.password
    return None


def _ensure_role(
    engine: Engine,
    *,
    role_name: str,
    existing_url: str | None,
    report: BootstrapReport,
) -> str:
    """Create a least-privilege LOGIN role if missing; preserve existing credentials."""
    existing_pw = _extract_existing_password(existing_url, role_name)
    role_present = _role_exists(engine, role_name)
    quoted_role = _quote_ident(role_name)

    if role_present:
        if existing_pw is None:
            raise RuntimeError(
                f"Role {role_name!r} already exists on PostgreSQL, but its matching URL is not "
                "configured in .env. Refusing to rotate its password automatically."
            )
        report.actions.append(f"role_exists:{role_name}")
        return existing_pw

    password = existing_pw or _generate_role_password()
    with engine.connect() as conn:
        conn.execute(
            text(
                f"CREATE ROLE {quoted_role} WITH LOGIN NOSUPERUSER NOCREATEDB "
                f"NOCREATEROLE NOREPLICATION NOINHERIT PASSWORD {_quote_literal(password)}"
            )
        )
    report.actions.append(f"role_created:{role_name}")
    return password


def _ensure_database_and_grants(
    maint_engine: Engine,
    base_url: str,
    settings: Settings,
    *,
    db_name: str,
    marker: str,
    migrator_role: str,
    runtime_role: str,
    report: BootstrapReport,
) -> None:
    exists, comment = _database_exists(maint_engine, db_name)
    q_db = _quote_ident(db_name)
    q_migrator = _quote_ident(migrator_role)
    q_runtime = _quote_ident(runtime_role)

    if not exists:
        with maint_engine.connect() as conn:
            conn.execute(text(f"CREATE DATABASE {q_db} OWNER {q_migrator}"))
            conn.execute(text(f"COMMENT ON DATABASE {q_db} IS {_quote_literal(marker)}"))
        report.actions.append(f"database_created:{db_name}")
    else:
        _verify_existing_db_ownership(base_url, settings, db_name=db_name, comment=comment)
        with maint_engine.connect() as conn:
            if comment is None:
                conn.execute(text(f"COMMENT ON DATABASE {q_db} IS {_quote_literal(marker)}"))
        report.actions.append(f"database_verified:{db_name}")

    with maint_engine.connect() as conn:
        conn.execute(text(f"REVOKE ALL ON DATABASE {q_db} FROM PUBLIC"))
        conn.execute(
            text(f"GRANT CONNECT, TEMPORARY ON DATABASE {q_db} TO {q_migrator}, {q_runtime}")
        )

    db_url = make_url(normalize_psycopg_url(base_url)).set(database=db_name)
    db_engine = _connect_autocommit(db_url.render_as_string(hide_password=False), settings)
    try:
        with db_engine.connect() as conn:
            conn.execute(text("REVOKE CREATE ON SCHEMA public FROM PUBLIC"))
            conn.execute(text(f"ALTER SCHEMA public OWNER TO {q_migrator}"))
            conn.execute(text(f"GRANT USAGE, CREATE ON SCHEMA public TO {q_migrator}"))
            conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {q_runtime}"))
            conn.execute(
                text(
                    f"ALTER DEFAULT PRIVILEGES FOR ROLE {q_migrator} IN SCHEMA public "
                    f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {q_runtime}"
                )
            )
            conn.execute(
                text(
                    f"ALTER DEFAULT PRIVILEGES FOR ROLE {q_migrator} IN SCHEMA public "
                    f"GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO {q_runtime}"
                )
            )
            # Also grant on any existing tables/sequences (idempotent repeat runs).
            conn.execute(
                text(
                    f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public "
                    f"TO {q_runtime}"
                )
            )
            conn.execute(
                text(
                    f"GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO {q_runtime}"
                )
            )

            ext_available = conn.execute(
                text(
                    "SELECT available_version FROM pg_available_extensions "
                    "WHERE name = 'btree_gist'"
                )
            ).scalar_one_or_none()
            if ext_available is None:
                report.btree_gist_status[db_name] = "unavailable"
                report.missing_privileges.append(f"{db_name}: btree_gist extension not installed")
            else:
                try:
                    conn.execute(text("CREATE EXTENSION IF NOT EXISTS btree_gist"))
                    report.btree_gist_status[db_name] = "enabled"
                except SQLAlchemyError:
                    report.btree_gist_status[db_name] = "permission_denied"
                    report.missing_privileges.append(
                        f"{db_name}: permission denied for CREATE EXTENSION btree_gist"
                    )
                    report.admin_sql_hints.append(
                        f"\\c {db_name}\nCREATE EXTENSION IF NOT EXISTS btree_gist;"
                    )
    finally:
        db_engine.dispose()


def _verify_role_effective_privileges(
    maint_engine: Engine,
    *,
    role_name: str,
    target_db: str,
    other_db: str,
) -> RoleCheckResult:
    with maint_engine.connect() as conn:
        row: Any = conn.execute(
            text(
                """
                SELECT
                    rolsuper,
                    rolcreatedb,
                    rolcreaterole,
                    has_database_privilege(:role_name, :target_db, 'CONNECT'),
                    has_database_privilege(:role_name, :other_db, 'CONNECT')
                FROM pg_roles
                WHERE rolname = :role_name
                """
            ),
            {"role_name": role_name, "target_db": target_db, "other_db": other_db},
        ).one()
    return RoleCheckResult(
        role=role_name,
        is_superuser=bool(row[0]),
        can_create_db=bool(row[1]),
        can_create_role=bool(row[2]),
        can_create_in_public=False,  # Checked per target database below.
        can_connect_target=bool(row[3]),
        can_connect_other_stayeasy_db=bool(row[4]),
    )


def _check_schema_create_priv(
    base_url: str,
    settings: Settings,
    *,
    db_name: str,
    role_name: str,
) -> bool:
    db_url = make_url(normalize_psycopg_url(base_url)).set(database=db_name)
    eng = _connect_autocommit(db_url.render_as_string(hide_password=False), settings)
    try:
        with eng.connect() as conn:
            return bool(
                conn.execute(
                    text("SELECT has_schema_privilege(:role_name, 'public', 'CREATE')"),
                    {"role_name": role_name},
                ).scalar_one()
            )
    finally:
        eng.dispose()


def bootstrap_databases(
    settings: Settings,
    *,
    env_path: Path | None = Path(".env"),
    write_env: bool = True,
) -> BootstrapReport:
    """Idempotently provision ``stayeasy``, ``stayeasy_test``, and least-privilege roles."""
    report = BootstrapReport()
    bootstrap_url = settings.database_bootstrap_url_value
    if not bootstrap_url:
        raise RuntimeError("STAYEASY_DATABASE_BOOTSTRAP_URL is not configured.")

    maint_url = build_maintenance_url(bootstrap_url, maintenance_db="postgres")
    maint_engine = _connect_autocommit(maint_url, settings)
    try:
        caps = _inspect_capabilities(maint_engine)
        report.server_version = caps.server_version
        report.capabilities = caps

        if not caps.can_create_db:
            report.missing_privileges.append("CREATEDB privilege required on bootstrap account")
            report.admin_sql_hints.append(
                f"CREATE DATABASE {settings.dev_database_name};\n"
                f"CREATE DATABASE {settings.test_database_name};"
            )
        if not caps.can_create_role:
            report.missing_privileges.append("CREATEROLE privilege required on bootstrap account")
            report.admin_sql_hints.append(
                "\n".join(
                    f"CREATE ROLE {role} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;"
                    for role in (
                        DEV_MIGRATOR_ROLE,
                        DEV_RUNTIME_ROLE,
                        TEST_MIGRATOR_ROLE,
                        TEST_RUNTIME_ROLE,
                    )
                )
            )
        if report.missing_privileges:
            return report

        dev_mig_pw = _ensure_role(
            maint_engine,
            role_name=DEV_MIGRATOR_ROLE,
            existing_url=settings.database_migration_url_value,
            report=report,
        )
        dev_run_pw = _ensure_role(
            maint_engine,
            role_name=DEV_RUNTIME_ROLE,
            existing_url=settings.database_url_value,
            report=report,
        )
        test_mig_pw = _ensure_role(
            maint_engine,
            role_name=TEST_MIGRATOR_ROLE,
            existing_url=settings.test_database_migration_url_value,
            report=report,
        )
        test_run_pw = _ensure_role(
            maint_engine,
            role_name=TEST_RUNTIME_ROLE,
            existing_url=settings.test_database_url_value,
            report=report,
        )

        _ensure_database_and_grants(
            maint_engine,
            bootstrap_url,
            settings,
            db_name=settings.dev_database_name,
            marker=STAYEASY_DEV_DB_MARKER,
            migrator_role=DEV_MIGRATOR_ROLE,
            runtime_role=DEV_RUNTIME_ROLE,
            report=report,
        )
        _ensure_database_and_grants(
            maint_engine,
            bootstrap_url,
            settings,
            db_name=settings.test_database_name,
            marker=STAYEASY_TEST_DB_MARKER,
            migrator_role=TEST_MIGRATOR_ROLE,
            runtime_role=TEST_RUNTIME_ROLE,
            report=report,
        )

        for role_name, target_db, other_db in (
            (DEV_MIGRATOR_ROLE, settings.dev_database_name, settings.test_database_name),
            (DEV_RUNTIME_ROLE, settings.dev_database_name, settings.test_database_name),
            (TEST_MIGRATOR_ROLE, settings.test_database_name, settings.dev_database_name),
            (TEST_RUNTIME_ROLE, settings.test_database_name, settings.dev_database_name),
        ):
            chk = _verify_role_effective_privileges(
                maint_engine,
                role_name=role_name,
                target_db=target_db,
                other_db=other_db,
            )
            chk.can_create_in_public = _check_schema_create_priv(
                bootstrap_url,
                settings,
                db_name=target_db,
                role_name=role_name,
            )
            report.role_checks.append(chk)

        if write_env and env_path is not None:
            env_updates = {
                "STAYEASY_DATABASE_MIGRATION_URL": build_role_url(
                    bootstrap_url,
                    username=DEV_MIGRATOR_ROLE,
                    password=dev_mig_pw,
                    database=settings.dev_database_name,
                ),
                "STAYEASY_DATABASE_URL": build_role_url(
                    bootstrap_url,
                    username=DEV_RUNTIME_ROLE,
                    password=dev_run_pw,
                    database=settings.dev_database_name,
                ),
                "STAYEASY_TEST_DATABASE_MIGRATION_URL": build_role_url(
                    bootstrap_url,
                    username=TEST_MIGRATOR_ROLE,
                    password=test_mig_pw,
                    database=settings.test_database_name,
                ),
                "STAYEASY_TEST_DATABASE_URL": build_role_url(
                    bootstrap_url,
                    username=TEST_RUNTIME_ROLE,
                    password=test_run_pw,
                    database=settings.test_database_name,
                ),
            }
            update_env_file(env_path, env_updates)
            report.actions.append("env_updated_securely")

        report.completed = True
        return report
    finally:
        maint_engine.dispose()
