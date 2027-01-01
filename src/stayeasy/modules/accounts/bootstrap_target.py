"""Read-only target and privilege checks for administrator provisioning."""

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from stayeasy.modules.accounts.bootstrap import BootstrapCompatibilityError

BOOTSTRAP_REVISION = "0015_admin_bootstrap"


class BootstrapTargetError(Exception):
    """The configured target could not be unambiguously identified."""


class BootstrapPrivilegeError(Exception):
    """The connected PostgreSQL role lacks a required privilege."""


@dataclass(frozen=True)
class BootstrapTarget:
    database: str
    schema: str
    schema_oid: int
    session_role: str


def configured_database(url: str | None) -> str:
    if not url:
        raise BootstrapTargetError("Configure STAYEASY_DATABASE_URL for the application database.")
    parsed = make_url(url)
    overrides = {"dbname", "database", "service", "host", "hostaddr", "port", "user", "options"}
    if (
        not parsed.database
        or not parsed.host
        or "," in parsed.host
        or overrides.intersection(parsed.query)
    ):
        raise BootstrapTargetError(
            "The application database URL must identify a single explicit target."
        )
    return parsed.database


def verify_bootstrap_target(
    db: Session, *, database: str, schema: str, require_tls: bool, recovery: bool = False
) -> BootstrapTarget:
    """Confirm the live identity, compatible revision, tables, guards and effective grants."""
    target = db.execute(
        text(
            "SELECT current_database(), current_schema(), current_schemas(false), n.oid, "
            "current_user, COALESCE(s.ssl, false) FROM pg_catalog.pg_namespace n "
            "LEFT JOIN pg_catalog.pg_stat_ssl s ON s.pid = pg_backend_pid() "
            "WHERE n.nspname = :schema"
        ),
        {"schema": schema},
    ).one_or_none()
    if target is None or tuple(target[:3]) != (database, schema, [schema]):
        raise BootstrapTargetError(
            "Connected database or search path differs from the intended target."
        )
    _, _, _, oid, role, tls = target
    if require_tls and not tls:
        raise BootstrapTargetError(
            "The configured production database connection requires verified TLS."
        )

    relations = {
        row.relname: row
        for row in db.execute(
            text(
                """
                SELECT c.relname, c.oid,
                       pg_catalog.has_table_privilege(c.oid, 'SELECT') AS can_read,
                       pg_catalog.has_table_privilege(c.oid, 'INSERT') AS can_insert
                FROM pg_catalog.pg_class c
                WHERE c.relnamespace = :oid AND c.relkind = 'r'
                """
            ),
            {"oid": oid},
        )
    }
    version = relations.get("alembic_version")
    incompatibility = (
        f"Apply the authorized migration through {BOOTSTRAP_REVISION} before account operations."
    )
    if version is None:
        raise BootstrapCompatibilityError(incompatibility)
    if not version.can_read:
        raise BootstrapPrivilegeError("The PostgreSQL role cannot read the migration revision.")
    if db.scalars(text("SELECT version_num FROM alembic_version")).all() != [BOOTSTRAP_REVISION]:
        raise BootstrapCompatibilityError(incompatibility)

    read_tables = {
        "staff_users",
        "staff_roles",
        "audit_logs",
        "admin_bootstrap_state",
        "roles",
        "role_permissions",
        "permissions",
        "staff_sessions",
    }
    insert_tables = {"staff_users", "staff_roles", "audit_logs", "admin_bootstrap_state"}
    if recovery:
        read_tables.add("staff_permission_overrides")
        insert_tables = {"audit_logs"}
    if not read_tables <= relations.keys():
        raise BootstrapCompatibilityError(
            "The administrator provisioning database objects are missing."
        )
    role_can_lock = db.scalar(
        text("SELECT pg_catalog.has_any_column_privilege(CAST(:oid AS oid), 'UPDATE')"),
        {"oid": relations["roles"].oid},
    )
    if (
        not all(relations[name].can_read for name in read_tables)
        or not all(relations[name].can_insert for name in insert_tables)
        or not role_can_lock
    ):
        raise BootstrapPrivilegeError(
            "The PostgreSQL role lacks the required account or audit grants."
        )
    if recovery:
        updates = {
            "staff_users": ["password_hash", "password_changed_at", "updated_at"],
            "staff_sessions": ["revoked_at", "revoked_by_id", "revocation_reason"],
        }
        for relation, columns in updates.items():
            if not db.scalar(
                text(
                    "SELECT bool_and(pg_catalog.has_column_privilege("
                    "CAST(:oid AS oid), col, 'UPDATE')) "
                    "FROM unnest(CAST(:columns AS text[])) AS col"
                ),
                {"oid": relations[relation].oid, "columns": columns},
            ):
                raise BootstrapPrivilegeError("The PostgreSQL role lacks recovery update grants.")

    guards = set(
        db.scalars(
            text(
                """
                SELECT c.relname FROM pg_catalog.pg_trigger t
                JOIN pg_catalog.pg_class c ON c.oid = t.tgrelid
                JOIN pg_catalog.pg_proc p ON p.oid = t.tgfoid
                WHERE c.relnamespace = :oid AND p.pronamespace = :oid
                  AND c.relname IN ('audit_logs', 'admin_bootstrap_state')
                  AND t.tgname = 'protect_append_only_records'
                  -- Statement-level BEFORE UPDATE, DELETE and TRUNCATE.
                  AND t.tgenabled IN ('O', 'A') AND t.tgtype = 58
                  AND p.proname = 'reject_append_only_mutation'
                """
            ),
            {"oid": oid},
        )
    )
    if guards != {"audit_logs", "admin_bootstrap_state"}:
        raise BootstrapCompatibilityError(
            "Required initialization and audit guards are unavailable."
        )
    if not db.scalar(
        text(
            """
            SELECT EXISTS (
                SELECT FROM pg_catalog.pg_constraint c
                JOIN pg_catalog.pg_index i ON i.indexrelid = c.conindid
                JOIN pg_catalog.pg_attribute a ON a.attrelid = c.conrelid
                    AND a.attnum = c.conkey[1]
                WHERE c.conrelid = :marker_oid AND c.contype = 'u'
                  AND c.convalidated AND i.indisvalid
                  AND cardinality(c.conkey) = 1 AND a.attname = 'singleton_key'
            )
            """
        ),
        {"marker_oid": relations["admin_bootstrap_state"].oid},
    ):
        raise BootstrapCompatibilityError("The administrator initialization constraint is missing.")
    return BootstrapTarget(database, schema, oid, role)
