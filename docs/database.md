# StayEasy Database Engineering Guide (Phase 03)

StayEasy uses **synchronous SQLAlchemy 2.x** with **psycopg 3** and **Alembic** against the user's **self-hosted remote PostgreSQL server** (no local PostgreSQL installation, no Docker database, and no SQLite substitute).

## 1. PostgreSQL connection configuration

| Env var | Use |
| --- | --- |
| `STAYEASY_DATABASE_URL` | Application runtime and PostgreSQL integration tests in per-case schemas |
| `STAYEASY_DATABASE_MIGRATION_URL` | Ordinary application schema migrations |
| `STAYEASY_DATABASE_BOOTSTRAP_URL` | Optional setup tool for new deployments |

- `STAYEASY_DATABASE_BOOTSTRAP_URL` is used **only** by `scripts/bootstrap_db.py` to provision missing databases and project roles. It is forbidden in `production` runtime environments and never used by the API or Alembic.
- All connection URLs use `SecretStr` (redacted from `repr()`, validation errors, and JSON logs) and enforce `postgresql+psycopg://` (plain `postgresql://` is normalized to synchronous `postgresql+psycopg://`).
- Passwords with special characters must be percent-encoded (handled automatically by `build_role_url()`).
- Remote TLS: set `?sslmode=require` (or `verify-ca` / `verify-full`) in the URL or set `STAYEASY_DB_SSLMODE`. Production requires verify-full for the runtime and migration URLs.

## 2. Least-Privilege Roles

| Role | Privileges | Restrictions |
| --- | --- | --- |
| Bootstrap account (user-supplied) | `CREATEDB` + `CREATEROLE` (or DBA) | Never used by runtime API or Alembic |
| `stayeasy_migrator` | Owns `stayeasy` & `public` schema; `USAGE, CREATE`; manages tables, constraints, indexes, `alembic_version` | `NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION` |
| `stayeasy_runtime` | `CONNECT` on `stayeasy`; `USAGE` on `public`; `SELECT, INSERT, UPDATE, DELETE` on tables; `USAGE, SELECT, UPDATE` on sequences | Cannot run DDL, drop/alter tables, or create databases or roles |

> **PostgreSQL 16+ note for non-superuser bootstrap accounts:** If the bootstrap user has `CREATEROLE` without `SUPERUSER`, PostgreSQL may require `GRANT stayeasy_migrator TO <bootstrap_user>;` (and same for `stayeasy_test_migrator`) to execute `ALTER DEFAULT PRIVILEGES FOR ROLE ...`. If `btree_gist` creation requires superuser on your server, run `\c stayeasy` and `CREATE EXTENSION IF NOT EXISTS btree_gist;` (and same for `stayeasy_test`) once as a DBA.

## 3. Optional bootstrap for new deployments

1. Copy `.env.example` to `.env` locally (mode `0600`) and set `STAYEASY_DATABASE_BOOTSTRAP_URL`. Do **not** paste credentials in chat.
2. Run:

```bash
uv run python scripts/bootstrap_db.py
```

The optional script includes legacy dedicated-test provisioning. The current integration suite requires only the configured application database. The script:
- Connects to maintenance DB `postgres` on the same host/port/TLS parameters using `AUTOCOMMIT` (required for `CREATE DATABASE`).
- Checks PostgreSQL server version and account privileges.
- Verifies ownership markers (`pg_database` comment) if a database already exists — refuses to modify unrecognized databases.
- Creates missing `stayeasy`, `stayeasy_test`, and the 4 least-privilege roles with CSPRNG passwords written **only** to `.env` (`0600`).
- Verifies effective privileges and `btree_gist` availability.

## 4. Connection Pooling & Process Budgeting

Conservative single-hotel defaults in [config.py](file:///home/lucifer/Desktop/StaySafe/src/stayeasy/core/config.py):

| Setting | Default | Purpose |
| --- | --- | --- |
| `STAYEASY_DB_POOL_SIZE` | `5` | Persistent pooled connections per worker process |
| `STAYEASY_DB_MAX_OVERFLOW` | `5` | Burst connections allowed above `pool_size` |
| `STAYEASY_DB_POOL_TIMEOUT` | `10` s | Wait time before controlled `503 database_pool_exhausted` |
| `STAYEASY_DB_POOL_RECYCLE` | `1800` s | Recycles idle connections before remote firewall/NAT drops |
| `STAYEASY_DB_CONNECT_TIMEOUT` | `20` s | Bounded TCP/TLS/login handshake. It takes several round trips, so a high-latency link can need `35` |
| `STAYEASY_DB_STATEMENT_TIMEOUT_MS` | `3000` ms | Bounded query time (protects readiness probes) |
| `pool_pre_ping` | `True` | Tests checked-out connections before use |
| `hide_parameters` | `True` | Keeps bound SQL params out of SQLAlchemy error strings |

**Total max connections formula:** `worker_processes × (pool_size + max_overflow)`. With 2 workers and defaults (`5 + 5`), peak connections = `20`. The shared VPS was observed with 30 slots and three reserved, so keep the total below 27 there, including test runs and operator sessions. Re-evaluate before increasing worker counts; PgBouncer is unnecessary at single-hotel scale unless connection demand grows significantly.

## 5. Session & Transaction Strategy

- One synchronous SQLAlchemy `Session` per HTTP request via `get_db()` (no globally shared mutable session; no connection opened at import or startup).
- Services own explicit transaction boundaries via `session.commit()` or `unit_of_work(session)`.
- Related writes (for example, booking + room allocation + transactional audit record) share the same `Session` so they commit or roll back atomically.
- Any unhandled exception rolls back before closing the session and returning the connection to the pool.
- Database engine resources are disposed cleanly in FastAPI's `lifespan` shutdown hook.
- Non-idempotent writes are never retried automatically.

## 6. Schema Engineering Standards

- **Primary Keys:** UUID v4 (`UUIDPrimaryKeyMixin`) consistently across all tables — safe for external API references without revealing sequential business volumes, portable, and ready for future extensibility.
- **Single-Property Ownership:** `hotels` enforces a database-level singleton (`singleton_key IS TRUE` + `UNIQUE`). Core hotel-owned tables (`floors`, `room_types`, `rooms`, `guests`, `bookings`, `payments`) carry `hotel_id NOT NULL REFERENCES hotels(id) ON DELETE RESTRICT` with indexes, preventing orphaned or inconsistent property references without premature multi-tenancy complexity.
- **Foreign Keys & Deletion:** Operational and financial history tables (`guests`, `rooms`, `bookings`, `payments`, `hotels`) use `ON DELETE RESTRICT`; audit actor references use `ON DELETE SET NULL`.
- **Constraints & Naming:** Consistent `MetaData(naming_convention=...)` (`pk_`, `fk_`, `uq_`, `ck_`, `ix_`). PostgreSQL `CHECK` constraints enforce positive capacities, non-negative rates, `check_out_date > check_in_date`, positive payment amounts, ISO-4217 3-letter uppercase `currency_code`, and `btree_gist` exclusion constraint `ex_room_allocations_no_active_overlap` on `[start_date, end_date)`.
- **Indexing:** Composite indexes target primary workloads (`bookings(check_in_date, check_out_date, status)`, `room_allocations(room_id, start_date, end_date)`, `payments(booking_id, occurred_at)`, `audit_logs(target_type, target_id)`). Redundant unique indexes duplicating `UNIQUE` constraints are omitted. Performance tuning beyond these baseline indexes will be measured with `EXPLAIN ANALYZE` once real data volumes exist.
- **Timestamps:** All operational timestamps use `DateTime(timezone=True)` stored in UTC (`TimestampMixin`). Stay windows use calendar `Date` with half-open `[check_in_date, check_out_date)` semantics. Hotel timezone conversion happens at application/report boundaries using `STAYEASY_HOTEL_TIMEZONE`.
- **Money:** Python `Decimal` + PostgreSQL `NUMERIC(12, 2)` (up to `9,999,999,999.99` — ample for single-hotel tariffs and ledger sums), `ROUND_HALF_UP`, rejecting `float`/`bool`/`NaN`/`Infinity` via `MoneyDecimal`. Refunds/reversals are stored as separate immutable positive rows typed `refund`/`reversal`. Default currency (`INR`) is provisional pending business confirmation.

## 7. Alembic Migration Commands

Migrations never run automatically during application startup and never use `Base.metadata.create_all()`.

```bash
# Offline SQL preview (no database required)
uv run alembic upgrade head --sql

# Apply migrations to dev DB (uses STAYEASY_DATABASE_MIGRATION_URL)
uv run alembic upgrade head

# Inspect current revision and heads
uv run alembic current
uv run alembic heads
```

For the V1.1 dependency sequence and ordinary-schema recovery procedure, see the [banquet migration guide](banquet-v1.1.md#migration-and-recovery-procedure-for-later-authorization).

See the [B03 scheduling migration](banquet-scheduling.md#migration-and-verification) for extension privileges and the 0011 recovery procedure.

See the [B04 booking migration](banquet-booking.md#migration-and-verification) for booking and occupancy constraints and the 0012 verification procedure.

## 8. Real PostgreSQL integration tests

```bash
uv run pytest -m postgres -ra
uv run pytest -m postgres -k bounded_operational_performance -s
```

The fixtures read `STAYEASY_DATABASE_URL` and `STAYEASY_DATABASE_MIGRATION_URL` directly from the project's `.env`. Both connections must target the same authorized database. When they use separate identities, the migrator creates the disposable schema and grants the runtime access only within it. The schema owner needs database-level `CREATE`, and the database already needs `btree_gist`. The fixtures leave server configuration and ordinary-schema grants outside their scope.

A test or its fixture group receives a schema named `phase11_<random UUID>`. The pool verifies the database, schema OID, schema owner and active search path before handing out a connection. Its search path contains only the fixture schema, with PostgreSQL’s implicit system catalog. Alembic tracks revisions within that schema and references the existing `btree_gist` UUID operator class by its qualified name. The connectivity case executes the latest revision online after installing the prerequisites as a batch. Other cases render the same revision chain with Alembic and execute it as a transaction-bound batch to reduce network round trips.

Cleanup again checks the database and run-owned schema identity. It drops the run’s tables and guard function with `RESTRICT`, then drops that empty schema. An unexpected external dependency makes cleanup fail with an error. Ordinary application tables remain outside the fixture’s search path.

The account that creates the fixture schemas has DDL rights there. The suite can verify its actual rights and the ordinary schema’s privilege metadata. A restricted-runtime DDL denial requires a separately authorized runtime role. The suite reports this as blocked when it only has the fixture owner. [PostgreSQL schema and search path semantics](https://www.postgresql.org/docs/19/ddl-schemas.html).

## 9. Backup & Recovery Requirements (VPS Operational Baseline)

Before storing real hotel data on the self-hosted VPS:
- Enable automated daily `pg_dump -Fc` backups of `stayeasy` to encrypted off-VPS storage (plus WAL archiving / PITR if required by RPO targets).
- Set explicit retention (e.g., 30 daily / 12 monthly) and run periodic restore drills into an isolated scratch database.
- Monitor disk usage, PostgreSQL connection count, failed auth attempts, and backup age.
- Restrict PostgreSQL network exposure (`pg_hba.conf` + firewall) to authorized application IPs only, with TLS enforced.

## 10. Known Limitations & Unresolved Decisions

- Ordinary schema migrations still require the configured migration account. The integration suite uses the existing application URL and applies migrations only in its fixture schemas.
- Provisional policy defaults pending confirmation: `STAYEASY_HOTEL_TIMEZONE=UTC`, `STAYEASY_DEFAULT_CURRENCY=INR`, single-room booking limit, checkout-with-balance guard, auth/session TTL, and role-permission matrix.
