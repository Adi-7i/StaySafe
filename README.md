# StayEasy Backend

API-first single-hotel management backend developed by **Cynerza Systems Private Limited**.

![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-%3E%3D0.115-009688?style=flat-square&logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-psycopg%203-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![SQLAlchemy 2.x](https://img.shields.io/badge/SQLAlchemy-2.x%20sync-D71F00?style=flat-square)

StayEasy is a modular monolith backend built on FastAPI, synchronous SQLAlchemy 2.x, and PostgreSQL (`psycopg` 3). It provides versioned REST APIs under `/api/v1` for room operations, guest profiles, reservations, stays, banquet hall configuration and event scheduling, append-only financial ledgers, operational and financial reporting, dashboards, role-based access control, audit logging, and terminal-only administrator provisioning and recovery.

> **Release and Readiness Status**
> Documentation milestone: **V1.1.1** · Python package and OpenAPI version: **`0.1.0`** · Migration head: **`0015_admin_bootstrap`** · Production verdict: **`NOT READY — BLOCKING ISSUES REMAIN`** (see [Project Status and Roadmap](#project-status-and-roadmap)).

---

## Contents

- [Project Overview](#project-overview)
- [Core Capabilities](#core-capabilities)
- [System Architecture](#system-architecture)
- [Technology Stack](#technology-stack)
- [Repository Structure](#repository-structure)
- [Getting Started](#getting-started)
- [Environment Configuration](#environment-configuration)
- [Database and Migrations](#database-and-migrations)
- [Administrator Provisioning and Access Control](#administrator-provisioning-and-access-control)
- [API Documentation](#api-documentation)
- [Testing and Quality Assurance](#testing-and-quality-assurance)
- [Security and Engineering Practices](#security-and-engineering-practices)
- [Project Status and Roadmap](#project-status-and-roadmap)
- [Ownership and Licensing](#ownership-and-licensing)

---

## Project Overview

StayEasy targets single-property hospitality operations where room inventory and banquet halls share one PostgreSQL database, property configuration, staff directory, RBAC policy, and audit trail. The backend is intentionally structured as an API-first modular monolith:

- **Single-hotel boundary:** A singleton constraint on `hotels` (`singleton_key IS TRUE`) enforces single-property scope in PostgreSQL rather than multi-tenant partitioning.
- **Database-enforced invariants:** Critical scheduling, occupancy, uniqueness, currency format, and append-only ledger rules are backed by PostgreSQL constraints, GiST exclusion constraints, partial unique indexes, and triggers—not application checks alone.
- **Operational separation:** Planned reservations and physical occupancy are modeled separately for both rooms and banquet halls. Room operational condition (`ready`, `cleaning`, `maintenance`) is independent of date availability.
- **Explicit financial provenance:** Room and banquet financial ledgers store exact fixed-precision `Decimal` values (`NUMERIC(12, 2)`) and record staff-entered manual entries (`manual_record`). There is no integrated payment gateway, card processor, or automated settlement engine.
- **Fail-closed administration:** Initial administrator creation and administrator password recovery are exposed exclusively through an interactive terminal CLI (`stayeasy`), never over HTTP or during application startup.

For step-by-step local setup and operational runbooks, refer to [startup.md](startup.md) and the [documentation index](#reference-documentation).

---

## Core Capabilities

### Identity, Staff Administration, RBAC, and Audit

- Opaque bearer session authentication backed by SHA-256 token digests in `staff_sessions`, with live database verification of account status, expiry, revocation, and permissions on every request.
- Argon2id password hashing with configurable cost parameters, automatic rehashing when parameters change, legacy `scrypt$` verification with upgrade-on-login, and dummy verification on unknown accounts.
- PostgreSQL-backed bounded login throttling (`login_attempts`) keyed by SHA-256 identifier hash and client IP, returning HTTP `429` with `Retry-After`.
- Three canonical roles (`admin`, `manager`, `receptionist`) mapped to **110** implemented granular `resource.action` permissions, plus per-user `allow`/`deny` overrides (deny takes precedence).
- Administrator-managed staff lifecycle under `/api/v1/staff` for `manager` and `receptionist` accounts (list, create, display-name update, activate, deactivate, password reset, session revocation, role replacement, permission overrides).
- Self-service password change (`POST /api/v1/auth/change-password`) requiring the current password and revoking all existing sessions.
- Transactional audit recording (`audit_logs`) with recursive sensitive-key redaction, request correlation IDs, and target-permission-filtered queries (`GET /api/v1/audit-logs`).

### Property, Rooms, and Guests

- Single-hotel property profile management (`/api/v1/property` and `/api/v1/hotel`), floors, room types (`ac` / `non_ac` climate classification and rate-permission-gated base rates), and room inventory.
- Room lifecycle guards blocking deactivation during active stays or allocations, floor deactivation when active rooms remain, and operational condition changes while occupied.
- Append-only operational condition history (`room_operational_condition_history`) and combined room history views, plus floor-wise inventory overviews (`/api/v1/rooms/overview/by-floor`).
- Reusable guest profiles with normalized search fields, non-blocking duplicate candidate detection (no auto-merging), body-based search (`POST /api/v1/guests/search`), archive/reactivate (no deletion), permission-gated sensitive field access with auditing, and masked-only guest identification references (no document uploads, OCR, or external KYC).

### Room Reservations, Stays, and Operations

- Reservation lifecycle (`pending`, `confirmed`, `checked_in`, `checked_out`, `cancelled`, `no_show`) under `/api/v1/reservations` (plus compatibility aliases under `/api/v1/bookings`), with agreed rate snapshots, occupant lists, and pre-check-in amendment/cancellation.
- Half-open hotel-local date intervals `[check_in_date, check_out_date)` allowing same-day checkout and check-in, enforced by a PostgreSQL GiST exclusion constraint on `room_allocations`.
- Reservation check-in, atomic walk-in check-in, stay extension (adds `extra_nights * extension_rate` to `expected_amount`), and room transfer (splits allocation history when effective after start date, preserves agreed pricing, sets the vacated room to `cleaning`).
- Checkout balance verification through a payment port (`SqlAlchemyPaymentBalanceProvider`). Unsettled positive balances block checkout unless authorized with `override_balance_check=true`, permission `stays.force_check_out`, `manager`/`admin` role, and a nonblank `override_reason`.
- Live front-desk operational views under `/api/v1/operations/{arrivals,departures,in-house,occupancy}` and room availability queries under `/api/v1/availability`.

### Room Payments and Financial Ledger

- Append-only room ledger (`payments` and `financial_adjustments`) recording manual `cash`, `upi`, and `card` entries with unique references (`PAY-`, `REF-`, `REV-`, `DSC-`, `ADJ-`).
- Advance, partial, and full receipts; linked partial or full refunds; whole unrefunded receipt reversals (partial reversals are rejected); fixed discounts bounded by net payable; and positive charge adjustments.
- Derived settlement states (`unpaid`, `partially_paid`, `paid`, `overpaid`) where negative outstanding represents customer credit and is never silently clamped.
- Chronological ledger history and read-only booking financial reconciliation (`GET /api/v1/reservations/{booking_id}/reconcile`).

### Banquet Configuration and Scheduling

- Property-scoped banquet halls (with optional same-property floor reference, bounded facilities array, independent `is_active` and operational condition, and configurable local operating hours), layouts with case-insensitive unique names per hall and capacity cascade checks, rates (`hourly`, `session`, `full_day` with one active rate per hall and basis matching property currency), and event types.
- Timestamp-based availability search (explicit ISO 8601 offsets, max 31-day window) incorporating operating hours, setup/cleanup buffers, dated maintenance blocks, active allocations, and physical overrun/cleanup occupancy.
- Effective interval blocking via persisted generated `tstzrange` column (`effective_range`) and GiST exclusion constraint on `banquet_allocations`.
- Dated maintenance block management (create, inspect, update, cancel/release) with full allocation audit history.

### Banquet Bookings and Customers

- Banquet customer profiles for individuals (standalone or 1:1 linked to an existing hotel `guest_id`) and organizations, with contact fields gated by `banquet.customers.contacts.read`. Audit events record changed field names only, never contact values.
- Event bookings (`BQT-<year>-<HEX32>`) sharing UUID identity with `banquet_reservations`, storing an immutable `contact_snapshot` JSONB object at creation.
- Provisional (non-blocking) creation, atomic confirmation with rate snapshotting, amendment, reschedule, pre-event hall change (requiring destination rate or `retain_agreed_rate`), pre-event or in-progress extension (optionally posting an additional charge or adjustment atomically), commencement (`start`), completion (`complete` with computed `cleanup_until` and conflict reporting), and cancellation.
- Database trigger enforcement of the booking state graph (`provisional -> confirmed | cancelled`, `confirmed -> in_progress | cancelled`, `in_progress -> completed`) and single active `in_progress` event per hall.

### Banquet Financial Ledger

- Dedicated append-only financial accounts (`banquet_financial_accounts`) and identity-sequenced entries (`banquet_financial_entries`) created lazily on first financial write.
- Supported entry kinds: `hall_charge` (manual agreed total, posted once), `additional_charge` (`unit_price * quantity`), fixed approved `discount` (snapshots `payable_before` and `payable_after`), signed linked `charge_adjustment`, `payment` (`cash`, `upi`, `card`, `bank_transfer`; receipt reference `BPR-<HEX32>`; optional deduplicated `external_reference`), linked completed `refund`, whole unrefunded receipt `reversal`, and append-only `due_date` set/clear entries.
- Explicit `"unknown"` settlement status until a `hall_charge` is posted—even if an advance payment has already been recorded. Overpayment is rejected once the agreed total is known.
- Free-form notes are omitted on banquet payments; reference, reason, and description fields screen out credential-like terms and long digit sequences.
- Chronological audit-backed reconciliation (`GET /api/v1/banquet/bookings/{booking_id}/reconciliation`).

### Dashboards, Search, and Reporting

- **Room dashboards and search:** `/api/v1/dashboard/{summary,overview,floors,availability,occupancy}`, gated financial metrics (`dashboard.financial.read`), and permission-filtered body-based `POST /api/v1/search` and `POST /api/v1/search/reservations`.
- **Room reports:** `/api/v1/reports/{daily,pending-balances,occupancy,check-ins,check-outs,reservations,collections,outstanding-balances}` (date ranges up to 366 days, interpreted in the hotel's local timezone).
- **Banquet calendar, dashboard, search, and reports:** `/api/v1/banquet/calendar`, `/api/v1/banquet/dashboard/{overview,halls,upcoming-events,financial}`, `POST /api/v1/banquet/search`, customer booking history, booking reports (6 timestamp axes by 4 groupings), utilisation reports computed with PostgreSQL `tstzrange` clipping and `range_agg` (`tstzmultirange`), currency-grouped collections, and outstanding balances (separating receivables, credits, and unknown totals, with local `overdue` evaluation).
- **Combined hotel dashboard:** `GET /api/v1/dashboard/combined` evaluates room and banquet operational and financial permissions independently and aggregates totals by currency without mixing currencies.

---

## System Architecture

StayEasy is implemented as a layered modular monolith with explicit separation between HTTP transport, domain services, ORM persistence, and shared cross-cutting infrastructure.

### Request Lifecycle and Module Boundaries

```mermaid
flowchart TB
    Client["API Clients / Swagger UI / Postman"] --> ReqCtx["RequestContextMiddleware (Correlation ID + Safe Access Log)"]
    ReqCtx --> Guards["TrustedHostMiddleware & CORSMiddleware (when configured)"]
    Guards --> Err["Global Exception Handlers (Sanitized ErrorResponse)"]
    Err --> Router["FastAPI Routers (/api/v1/* and /health/* aliases)"]

    Router --> Auth["Auth & RBAC Dependencies (Bearer Check Before DB Checkout)"]
    Auth --> Deps["Request-Scoped SQLAlchemy Session (get_db)"]
    Deps --> Services["Domain Services & Business Rules"]
    Services --> UoW["unit_of_work() + Row Locking + Idempotency + record_audit()"]
    UoW --> ORM["SQLAlchemy 2.x ORM Models (src/stayeasy/db_models.py)"]
    ORM --> PG[("PostgreSQL (psycopg 3)\nGiST Exclusions, Partial Unique Indexes,\nCHECK Constraints, Append-Only Triggers")]

    CLI["Terminal CLI (stayeasy admin *)"] --> Target["Target, Revision & Privilege Preflight"]
    Target --> Services
```

- **Auth-before-DB ordering:** Protected routers under `src/stayeasy/api/v1/router.py` attach `Depends(get_current_actor)`, which validates the `Bearer` header (`require_bearer_token`) before checking out a PostgreSQL session. Unauthenticated requests return `401` even when the database is unconfigured.
- **Lazy engine initialization:** `DatabaseManager` does not connect to PostgreSQL on module import or during FastAPI `lifespan` startup. Migrations never run at startup.
- **Single-transaction writes:** Services own explicit commit boundaries via `unit_of_work(session)`. Audit rows (`record_audit`) and idempotency records flush into the same transaction so business mutations, ledger entries, idempotency markers, and audit events commit or roll back atomically.
- **OpenAPI contract enrichment:** `install_openapi_contract()` (`src/stayeasy/api/openapi.py`) derives `x-stayeasy-access` metadata, role notes, pagination/header descriptions, and error examples directly from the live FastAPI route dependencies.
- **Centralized model metadata:** `src/stayeasy/db_models.py` imports all ORM models so Alembic inspects the full schema metadata consistently.

---

## Technology Stack

Versions reflect constraints declared in [pyproject.toml](pyproject.toml) (locked via [uv.lock](uv.lock)).

| Layer | Technology | Declared Constraint | Responsibility |
| --- | --- | --- | --- |
| Runtime | CPython | `>=3.13,<3.14` (`.python-version`: `3.13`) | Application execution environment |
| Packaging & Env | `uv` + `hatchling` | Locked via `uv.lock` | Reproducible dependency resolution, virtualenvs, wheel build |
| Web Framework | FastAPI | `>=0.115` | Routing, dependency injection, OpenAPI 3 generation |
| ASGI Server | Uvicorn (`standard`) | `>=0.34` | Local development and production-compatible ASGI serving |
| Validation & Config | Pydantic v2 + `pydantic-settings` | `>=2.10` / `>=2.7` | Request/response schemas, `SecretStr`, typed env validation |
| ORM & Core SQL | SQLAlchemy (synchronous) | `>=2.0.36` | Unit-of-work transactions, ORM mapping, range/CTE queries |
| PostgreSQL Driver | `psycopg[binary]` | `>=3.2` | Synchronous PostgreSQL 3.x driver with explicit timeouts/TLS |
| Migrations | Alembic | `>=1.14` | Manual, linear, guarded schema revision management |
| Password Hashing | `argon2-cffi` | `>=25.1.0` | Argon2id hashing, verification, parameter rehash checks |
| Testing | pytest + `httpx` | `>=8.3` / `>=0.28` | Unit, HTTP contract, and isolated PostgreSQL test suites |
| Linting & Formatting | Ruff | `>=0.9` | Static checks (`E,F,I,N,W,UP,B,C4,SIM,ASYNC,S,T20,RUF`) & formatting |
| Type Checking | Mypy (`pydantic.mypy`) | `>=1.14` | Strict static type checking (`strict = true`) |
| Git Hooks | pre-commit | `>=4.0` | Configured Ruff and frozen Mypy hooks |

---

## Repository Structure

```text
.
├── alembic.ini                      # Alembic configuration pointing to migrations/
├── pyproject.toml                   # Project metadata, deps, CLI script, Ruff/Mypy/pytest config
├── uv.lock                          # Locked dependency graph
├── .env.example                     # Safe placeholder environment template (no secrets)
├── .pre-commit-config.yaml          # Ruff and frozen Mypy pre-commit hooks
├── .python-version                  # Pinned Python minor version (3.13)
├── startup.md                       # Detailed setup, startup, DB operations & testing guide
├── src/
│   └── stayeasy/
│       ├── main.py                  # FastAPI app factory, lifespan, middleware, root /docs redirect
│       ├── cli.py                   # Terminal-only CLI (stayeasy admin bootstrap | reset-password)
│       ├── db_models.py             # Central ORM model registry for Alembic metadata
│       ├── api/
│       │   ├── deps.py              # DbSession, Bearer auth, deny-by-default RBAC dependencies
│       │   ├── openapi.py           # Live dependency-driven OpenAPI enrichment
│       │   └── v1/router.py         # Aggregated /api/v1 router (16 tags)
│       ├── core/                    # Config, DB engine/pooling, DB guards, bootstrap helper,
│       │                            # exceptions, JSON logging/redaction, middleware, money, time, security
│       └── modules/
│           ├── accounts/            # Auth, staff lifecycle, RBAC catalog, throttling, admin bootstrap/recovery
│           ├── audit/               # Transactional audit log writer, redaction & filtered reader
│           ├── availability/        # Room availability queries & polling dashboard summary
│           ├── banquet/             # Hall config, scheduling, customers, bookings, financials
│           │   └── reporting/       # Banquet calendar, dashboards, search & reporting
│           ├── bookings/            # Room reservations & legacy booking compatibility aliases
│           ├── dashboard/           # Room dashboards, global search & combined hotel dashboard
│           ├── guests/              # Guest profiles, duplicate detection & masked ID references
│           ├── health/              # /health/live and /health/ready probes
│           ├── hotel/               # Singleton property, floors, room types, rooms & condition history
│           ├── payments/            # Room append-only ledger, balances, refunds/reversals & reconciliation
│           ├── reports/             # Operational and financial room reports
│           └── stays/               # Check-in, walk-in, extension, room transfer, checkout & operations
├── migrations/
│   ├── env.py                       # Guarded Alembic online/offline env (dev & isolated test targets)
│   ├── rbac_seed.py                 # Idempotent SQL helper for RBAC seeding in migrations
│   └── versions/                    # 15 linear migrations (0001_phase01_initial_schema .. 0015_admin_bootstrap)
├── scripts/
│   ├── bootstrap_admin.py           # Compatibility wrapper invoking stayeasy admin bootstrap
│   ├── bootstrap_db.py              # Optional non-production DB/role bootstrap CLI (dev/test setup)
│   ├── export_openapi.py            # Export or --check docs/openapi.json without DB access
│   ├── run_postman_fixture.py       # Loopback test server backed by a disposable PostgreSQL schema
│   └── verify_staysafe_vps_backup.sh # Historical VPS backup/restore verification script (0008 revision)
├── tests/
│   ├── conftest.py                  # Unit and HTTP-layer fixtures (DummySession, FakeDatabaseManager)
│   ├── postgres_schema.py           # Isolated run-owned phase11_<hex> PostgreSQL schema manager
│   └── test_*.py                    # 32 test modules (unit, HTTP, CLI, migrations, PG & concurrency)
├── docs/
│   ├── openapi.json                 # Checked-in OpenAPI 3 specification artifact
│   └── *.md                         # Architecture, domain, migration, audit & release reports
└── postman/                         # V1.1.1 Postman collection, environments, guide & coverage matrix
```

---

## Getting Started

### Prerequisites

- **Python 3.13** (`requires-python = ">=3.13,<3.14"`).
- **`uv`** for locked environment and dependency management.
- **PostgreSQL** with the **`btree_gist`** extension installed for protected endpoints, migrations, and PostgreSQL integration tests. (Liveness checks and non-PostgreSQL unit tests do not require a database connection.)

### 1. Install Dependencies

Development environment (includes pytest, `httpx`, Ruff, Mypy, and pre-commit):

```bash
uv sync --locked
```

Production-compatible dependency set (excludes development tools):

```bash
uv sync --locked --no-dev
```

### 2. Create Local Environment File

```bash
test -f .env || (umask 077; cp .env.example .env)
chmod 600 .env
```

Populate the authorized database URLs and runtime settings in `.env` without committing the file. `.env` and `.env.*` (except `.env.example`) are ignored by Git.

### 3. Start the Application

Normal startup does **not** run database migrations or open eager database connections.

**Local loopback development server (with auto-reload on `src/`):**

```bash
uv run --locked uvicorn stayeasy.main:app --host 127.0.0.1 --port 8000 \
  --no-proxy-headers --no-access-log --reload --reload-dir src
```

**Production-compatible single-worker invocation (without dev dependencies or reload):**

```bash
uv run --locked --no-dev uvicorn stayeasy.main:app --host 127.0.0.1 --port 8000 \
  --no-proxy-headers --no-access-log --workers 1 --timeout-graceful-shutdown 30
```

### 4. Verify Process Health

```bash
curl --fail --show-error http://127.0.0.1:8000/api/v1/health/live
curl --fail --show-error http://127.0.0.1:8000/api/v1/health/ready
```

When documentation is enabled (default outside `production`), `GET /` redirects to Swagger UI at `http://127.0.0.1:8000/docs`. `/api/v1/health/ready` returns `503` if PostgreSQL is unconfigured or unreachable, without exposing credentials.

---

## Environment Configuration

Settings are loaded via `pydantic-settings` in [src/stayeasy/core/config.py](src/stayeasy/core/config.py) using the `STAYEASY_` prefix and `.env`. Safe placeholders live in [.env.example](.env.example). Never commit `.env` or paste real credentials into documentation, logs, or chat.

### Application, API, and Security

| Variable | Type / Values | Default (Code) | Notes / Constraints |
| --- | --- | --- | --- |
| `STAYEASY_ENV` | `development` \| `staging` \| `production` \| `test` | `development` | Enables strict production validation when set to `production` |
| `STAYEASY_DEBUG` | `bool` | `false` | Must be `false` in `production` |
| `STAYEASY_APP_NAME` | `str` | `"StayEasy API"` | OpenAPI title and liveness service name |
| `STAYEASY_LOG_LEVEL` | `DEBUG` \| `INFO` \| `WARNING` \| `ERROR` \| `CRITICAL` | `INFO` | Root log level |
| `STAYEASY_LOG_JSON` | `bool` | `true` | Emit structured JSON logs with redaction |
| `STAYEASY_API_V1_PREFIX` | `str` | `/api/v1` | Must start with `/` |
| `STAYEASY_DOCS_ENABLED` | `bool` \| unset | `None` | When unset, enabled outside `production` and disabled in `production` |
| `STAYEASY_ALLOWED_HOSTS` | Comma-separated hosts | `""` | Required in `production`; empty or wildcard `*` rejected |
| `STAYEASY_CORS_ORIGINS` | Comma-separated origins | `""` | Wildcard `*` rejected when `CORS_ALLOW_CREDENTIALS=true` |
| `STAYEASY_CORS_ALLOW_CREDENTIALS` | `bool` | `true` | Enables credentialed CORS responses |
| `STAYEASY_TRUST_PROXY_HEADERS` | `bool` | `false` | Only enable behind an explicit reverse proxy |
| `STAYEASY_TRUSTED_PROXY_IPS` | Comma-separated IPs | `""` | Required when `STAYEASY_TRUST_PROXY_HEADERS=true` |

### Database Connections and Pooling

All URL variables are stored as `SecretStr`, proactively registered for log redaction, and accept `postgresql+psycopg://USER:ENCODED_PASSWORD@HOST:5432/DATABASE` (plain `postgresql://` is normalized to `postgresql+psycopg://`).

| Variable | Purpose | Default / Example | Required |
| --- | --- | --- | --- |
| `STAYEASY_DATABASE_URL` | Application runtime connection and admin CLI target | Empty (placeholder) | Required for protected APIs, `/health/ready`, and admin CLI |
| `STAYEASY_DATABASE_MIGRATION_URL` | Dedicated Alembic migrator connection | Empty (placeholder) | Required for `alembic upgrade` (keep separate from runtime) |
| `STAYEASY_DATABASE_BOOTSTRAP_URL` | Optional dev/test DB provisioning (`scripts/bootstrap_db.py`) | Empty (placeholder) | **Forbidden in `production`**; never used by app startup or Alembic |
| `STAYEASY_TEST_DATABASE_URL` | Legacy separate test runtime DB URL (optional) | Empty | Must differ from `STAYEASY_DATABASE_URL` if set |
| `STAYEASY_TEST_DATABASE_MIGRATION_URL` | Legacy separate test migration DB URL (optional) | Empty | Must differ from `STAYEASY_DATABASE_URL` if set |
| `STAYEASY_DEV_DATABASE_NAME` | Target DB name for optional bootstrap tooling | Code: `stayeasy` (`.env.example`: `StaySafe`) | Must differ from `TEST_DATABASE_NAME` |
| `STAYEASY_TEST_DATABASE_NAME` | Test DB name for optional bootstrap tooling | `stayeasy_test` | Must differ from `DEV_DATABASE_NAME` |
| `STAYEASY_DB_SSLMODE` | `disable` \| `allow` \| `prefer` \| `require` \| `verify-ca` \| `verify-full` | `None` | In `production`, effective SSL mode must be `verify-full` |
| `STAYEASY_DB_ECHO` | `bool` | `false` | Must be `false` in `production` |
| `STAYEASY_DB_POOL_SIZE` | `int` (`1..50`) | `5` | SQLAlchemy pool size |
| `STAYEASY_DB_MAX_OVERFLOW` | `int` (`0..100`) | `10` | Pool overflow allowance |
| `STAYEASY_DB_POOL_TIMEOUT` | `int` seconds (`1..120`) | `10` | Pool checkout timeout |
| `STAYEASY_DB_POOL_RECYCLE` | `int` seconds (`60..86400`) | `1800` | Connection recycle interval |
| `STAYEASY_DB_CONNECT_TIMEOUT` | `int` seconds (`1..60`) | `5` | `psycopg` TCP/handshake timeout |
| `STAYEASY_DB_STATEMENT_TIMEOUT_MS` | `int` ms (`250..60000`) | `3000` | Server-side `statement_timeout` (`min 30000ms` during Alembic runs) |

> **Production TLS rule:** `Settings` validates `(url_ssl or db_sslmode) == "verify-full"` for both `STAYEASY_DATABASE_URL` and `STAYEASY_DATABASE_MIGRATION_URL` in `production`. A weaker `sslmode` embedded in the URL cannot be overridden upward by `STAYEASY_DB_SSLMODE`. When `verify-full` is active, `build_postgres_connect_args` sets `gssencmode=disable` so libpq does not negotiate GSS encryption instead.

### Policy, Argon2id, and Login Throttling Defaults

These settings carry provisional defaults pending final business sign-off where noted in code:

| Variable | Default | Bounds | Purpose |
| --- | --- | --- | --- |
| `STAYEASY_HOTEL_TIMEZONE` | `UTC` | Valid IANA zone | Local timezone for room dates, report boundaries, and overdue checks |
| `STAYEASY_DEFAULT_CURRENCY` | `INR` | 3-letter ISO 4217 | Default currency configuration |
| `STAYEASY_SESSION_TTL_MINUTES` | `480` | `5..43200` | Staff bearer session TTL (8 hours default) |
| `STAYEASY_ALLOW_MULTI_ROOM_BOOKINGS` | `false` | `bool` | Policy flag recorded in booking audit (single active room/stay enforced in DB) |
| `STAYEASY_ARGON2_TIME_COST` | `3` | `1..20` | Argon2id iteration cost |
| `STAYEASY_ARGON2_MEMORY_COST_KIB` | `65536` | `8192..1048576` | Argon2id memory cost (64 MiB default) |
| `STAYEASY_ARGON2_PARALLELISM` | `4` | `1..16` | Argon2id parallelism |
| `STAYEASY_PASSWORD_MIN_LENGTH` | `12` | `8..64` | Minimum passphrase length |
| `STAYEASY_PASSWORD_MAX_LENGTH` | `256` | `32..1024` | Maximum password length |
| `STAYEASY_LOGIN_MAX_ATTEMPTS` | `5` | `1..100` | Failed attempts before cooldown |
| `STAYEASY_LOGIN_WINDOW_MINUTES` | `15` | `1..1440` | Sliding failure window |
| `STAYEASY_LOGIN_THROTTLE_MINUTES` | `15` | `1..1440` | Cooldown duration (`429` + `Retry-After`) |

---

## Database and Migrations

StayEasy uses synchronous **SQLAlchemy 2.x** with **`psycopg` 3** and **Alembic**. Schema creation and evolution are strictly manual, operator-authorized steps separated from normal API startup.

### Schema Overview

The linear 15-revision migration chain produces **35 application tables** (36 ordinary tables including `alembic_version`):

| Revision | Scope | Key Additions |
| --- | --- | --- |
| `0001_phase01_initial_schema` | Core PMS foundation | 15 base tables, `btree_gist` extension, `room_allocations` GiST exclusion constraint |
| `0002_phase04_auth_rbac` | Auth & RBAC | `roles`, `permissions`, `role_permissions`, `staff_roles`, `login_attempts`; base role/permission seeds |
| `0003_phase05_property_rooms` | Property & rooms | `room_operational_condition_history`, climate types, address & deactivation fields |
| `0004_phase06_guests` | Guest profiles | `guest_identification_references`, normalization & archival fields |
| `0005_phase07_reservations` | Reservations | Booking currency, external reference, confirmation/cancellation actor timestamps |
| `0006_phase08_stays` | Stays & assignments | `stay_room_assignments` with partial unique indexes for active room and active stay |
| `0007_phase09_payments` | Room ledger | `financial_adjustments`, receipt refs, `manual_record` provenance, currency & `stay_id` |
| `0008_phase10_reporting` | Room reporting | Reporting indexes and dashboard/search/report permissions |
| `0009_phase11_ledger_audit_guard` | Append-only guard | `reject_append_only_mutation()` trigger function on `payments`, `financial_adjustments`, `audit_logs` |
| `0010_banquet_configuration` | Banquet config | `banquet_halls`, `banquet_hall_layouts`, `banquet_hall_rates`, `event_types` |
| `0011_banquet_scheduling` | Banquet scheduling | `banquet_reservations`, `banquet_allocations` with persisted `effective_range` GiST exclusion |
| `0012_banquet_bookings` | Banquet bookings | `banquet_customers`, `banquet_bookings`, immutable contact snapshot, deferred projection trigger |
| `0013_banquet_financials` | Banquet ledger | `banquet_financial_accounts`, `banquet_financial_entries`, validation trigger, `REVOKE` from `PUBLIC` |
| `0014_banquet_reporting` | Banquet reporting | Operating-hour columns, reporting indexes, calendar/dashboard/combined-dashboard permissions |
| `0015_admin_bootstrap` | Admin init marker | `admin_bootstrap_state` singleton marker with legacy reconciliation, `REVOKE` from `PUBLIC`, append-only trigger |

### Migration Commands

Always distinguish read-only inspection from schema mutations. Migrations use `STAYEASY_DATABASE_MIGRATION_URL` (never `STAYEASY_DATABASE_BOOTSTRAP_URL`). Before connecting online for ordinary migrations, [migrations/env.py](migrations/env.py) runs a read-only `assert_ordinary_schema` preflight confirming the connection resolves the configured database and exclusively the `public` schema.

**Read-only inspection and offline SQL rendering:**

```bash
uv run --locked alembic current
uv run --locked alembic -x target=dev current
uv run --locked alembic heads
uv run --locked alembic history -r 0008_phase10_reporting:head
uv run --locked alembic upgrade 0008_phase10_reporting:0015_admin_bootstrap --sql
```

**Authorized online migration (operator-controlled maintenance step only):**

```bash
uv run --locked alembic upgrade 0015_admin_bootstrap
```

Before running any online upgrade in a shared or production environment, confirm writer drain, a verified encrypted backup, and a tested restore. See [docs/V1.1_Database_Migration_Runbook.md](docs/V1.1_Database_Migration_Runbook.md) and [docs/V1.1.1_Database_Migration_Report.md](docs/V1.1.1_Database_Migration_Report.md).

### Data Integrity and Transaction Strategy

- **Overlap prevention:** `room_allocations.ex_room_allocations_no_active_overlap` (`daterange(start_date, end_date, '[)')`) and `banquet_allocations.ex_banquet_allocations_hall_blocking` (persisted `effective_range` `tstzrange`) use PostgreSQL `EXCLUDE USING gist` via `btree_gist`.
- **Single-active invariants:** Partial unique indexes enforce at most one active `stay_room_assignments` row per room and per stay, at most one active banquet rate per hall and charging basis, at most one `in_progress` banquet booking per hall, and singleton `hall_charge` and whole-receipt `reversal` entries.
- **Cross-table booking projection:** Deferred constraint trigger `check_banquet_booking_allocation()` (`DEFERRABLE INITIALLY DEFERRED`) validates alignment between `banquet_bookings` and `banquet_allocations` at commit time.
- **Append-only protections:** Statement-level trigger `reject_append_only_mutation()` (`SQLSTATE 42501`) blocks `UPDATE`, `DELETE`, and `TRUNCATE` on `payments`, `financial_adjustments`, `audit_logs`, `banquet_financial_accounts`, `banquet_financial_entries`, and `admin_bootstrap_state`, and blocks `DELETE`/`TRUNCATE` on `banquet_allocations`, `banquet_bookings`, and `banquet_customers`. Row-level update triggers guard immutable fields and allowed state transitions on banquet allocations and bookings.
- **Least-privilege boundary:** Runtime PostgreSQL roles should hold DML-only privileges (no DDL, no ownership, and no `UPDATE`/`DELETE`/`TRUNCATE` on protected tables), because schema owners or superusers can drop or disable triggers. In development, `StaySafe.public` currently uses a single owner role under a documented waiver; full role separation remains an open production gate.
- **Optional non-production bootstrap script:** [scripts/bootstrap_db.py](scripts/bootstrap_db.py) idempotently provisions separate dev/test databases and least-privilege roles when `STAYEASY_DATABASE_BOOTSTRAP_URL` is configured outside `production`.

---

## Administrator Provisioning and Access Control

### Terminal-Only Boundary

Administrator creation and password recovery live exclusively in [src/stayeasy/cli.py](src/stayeasy/cli.py) (`stayeasy = "stayeasy.cli:main"`). They:

- Require an interactive terminal (`stdin`, `stdout`, and `stderr` must satisfy `isatty()`).
- Read passwords solely via `getpass.getpass` (warnings are elevated to errors). Password CLI flags, piped stdin, and environment password variables are rejected.
- Are never invoked by FastAPI startup or any HTTP endpoint.
- Validate the live database name, exclusive `public` schema, exact migration revision (`0015_admin_bootstrap`), required grants, TLS state (required in `production`), canonical `admin` role, and append-only triggers on `audit_logs` and `admin_bootstrap_state` in a read-only preflight before prompting.
- Record the invoking OS numeric UID (`os.getuid()`) in the transactional audit record.

### One-Time Initial Administrator Bootstrap

```bash
uv sync --locked
uv run stayeasy admin bootstrap
```

([scripts/bootstrap_admin.py](scripts/bootstrap_admin.py) is a compatibility wrapper for the same command.)

The operator enters the staff email and full name, enters and confirms the hidden password, reviews the displayed target environment/database/schema, and confirms `[y/N]` (accepts `y` or `yes`). On confirmation, the command atomically creates the `admin` account, writes the singleton `admin_bootstrap_state` marker (`source = 'terminal'`), and inserts an `auth.admin_bootstrapped` audit row. Any existing administrator account (including inactive accounts) or prior initialization evidence causes a refusal.

See [docs/V1.1.1_Admin_Bootstrap_Operator_Guide.md](docs/V1.1.1_Admin_Bootstrap_Operator_Guide.md).

### Administrator Password Recovery

```bash
uv run stayeasy admin reset-password
```

Requires durable initialization evidence from `admin_bootstrap_state`. The operator identifies an existing administrator by UUID or unique normalized email, reviews account status (inactive accounts remain inactive; recovery does not reactivate them), enters and confirms the new hidden password, and confirms `[y/N]` (`y` or `yes`). The transaction replaces the password hash, revokes all unrevoked sessions for that administrator, preserves identity/role/status, and records `auth.admin_password_reset`.

See [docs/V1.1.1_Admin_Recovery_Operator_Guide.md](docs/V1.1.1_Admin_Recovery_Operator_Guide.md).

### Administrator CLI Exit Codes

Defined in `Exit` inside [src/stayeasy/cli.py](src/stayeasy/cli.py):

| Code | Name | Meaning |
| --- | --- | --- |
| `0` | `SUCCESS` | Operation committed successfully |
| `2` | `INPUT` | Invalid arguments/input, password policy failure, mismatch, or duplicate email |
| `3` | `CANCELLED` | Operator declined confirmation or input ended (`EOF`) |
| `4` | `TERMINAL` | Non-interactive stream or hidden password input unavailable |
| `5` | `CONFIGURATION` | Invalid settings, ambiguous database URL target, or failed production TLS check |
| `6` | `DATABASE` | Connection or read-only preflight failure |
| `7` | `MIGRATIONS` | Wrong revision, missing objects, missing canonical role, or missing append-only guards |
| `8` | `PRIVILEGES` | Missing PostgreSQL grants or `SQLSTATE 42501` |
| `9` | `ADMIN_EXISTS` | Bootstrap only: an administrator account already exists (including inactive) |
| `10` | `INITIALIZED` | Bootstrap only: durable initialization marker already exists |
| `11` | `CONCURRENT` | State changed after confirmation or concurrent transaction conflict (`40001`/`40P01`/`55P03`) |
| `12` | `TRANSACTION` | Unexpected commit/database failure — inspect account and audit state before retrying |
| `13` | `INCONSISTENT` | Initialization marker and audit evidence are inconsistent |
| `14` | `RECOVERY_TARGET` | Recovery only: target account not found, not an administrator, or inconsistent |
| `130` | `INTERRUPTED` | Interrupted by operator (`KeyboardInterrupt`) — verify state if after confirmation |

### Roles and Staff Account Lifecycle

| Role | Responsibility | Scope Summary |
| --- | --- | --- |
| `admin` | Administrator | Full 110-permission catalog, staff lifecycle, RBAC management, and security audit visibility |
| `manager` | Manager | Front-desk & banquet operations, approvals/overrides, refunds/reversals/discounts/adjustments, reporting, read-only staff/roles/audit views |
| `receptionist` | Receptionist | Rooms, guest profiles and masked IDs, reservations, check-in/out, extensions/room moves, banquet booking/start/complete, manual receipts, basic operational views |

- The baseline matrix in [src/stayeasy/modules/accounts/permissions.py](src/stayeasy/modules/accounts/permissions.py) is documented as a conservative development baseline pending final business confirmation. See [docs/V1.1.1_Account_Permission_Matrix.md](docs/V1.1.1_Account_Permission_Matrix.md).
- Administrators manage only `manager` and `receptionist` accounts through `/api/v1/staff`. `PATCH /api/v1/staff/{staff_id}` updates `full_name` only; role, status, password, override, and session actions use dedicated routes.
- **Session revocation:** Changing a password, deactivating an account, changing roles, or calling revoke-sessions revokes all active bearer sessions in PostgreSQL. Reactivated staff must sign in again with valid credentials. There is no refresh-token subsystem. Revocation is a **request-admission guarantee**: requests already admitted before revocation may complete under their resolved context. See [docs/V1.1.1_Session_Revocation_Guarantees.md](docs/V1.1.1_Session_Revocation_Guarantees.md).

---

## API Documentation

- **Versioned base path:** `/api/v1` (root aliases `/health/live` and `/health/ready` are preserved outside the OpenAPI schema).
- **Interactive docs (enabled outside `production`):** `/docs` (Swagger UI; `GET /` redirects here), `/redoc`, and `/openapi.json`.
- **Checked-in specification:** [docs/openapi.json](docs/openapi.json) (`0.1.0`, **184 operations** across **153 unique paths** and **16 tags**). Validate drift or regenerate without connecting to PostgreSQL:

  ```bash
  uv run --locked python scripts/export_openapi.py --check
  uv run --locked python scripts/export_openapi.py
  ```

- **Standard headers:** `X-Correlation-ID` (propagated or generated UUID on every response), `WWW-Authenticate: Bearer` on `401`, `Retry-After` on `429` login throttling, `Idempotency-Key` on idempotent mutations, and `X-Idempotency-Replayed: true` on room-domain replays.
- **Consistent error envelope:** `{ "error": { "code": "...", "message": "...", "correlation_id": "...", "details": ... } }` (`details` optional).

### Endpoint Inventory by OpenAPI Tag

| OpenAPI Tag | Operations | Representative Endpoints |
| --- | ---: | --- |
| Health | 2 | `GET /api/v1/health/live`, `GET /api/v1/health/ready` |
| Authentication & Staff | 17 | `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`, `POST /api/v1/auth/change-password`, `GET/POST /api/v1/staff`, `PUT /api/v1/staff/{staff_id}/roles`, `GET /api/v1/roles`, `GET /api/v1/permissions` |
| Audit | 1 | `GET /api/v1/audit-logs` |
| Property & Rooms | 22 | `GET/PATCH /api/v1/property`, `PUT /api/v1/hotel`, `GET/POST /api/v1/floors`, `GET/POST /api/v1/room-types`, `GET/POST /api/v1/rooms`, `PATCH /api/v1/rooms/{room_id}/operational-condition`, `GET /api/v1/rooms/overview/by-floor` |
| Guests | 10 | `GET/POST /api/v1/guests`, `POST /api/v1/guests/search`, `POST /api/v1/guests/{guest_id}/archive`, `GET/POST /api/v1/guests/{guest_id}/identification` |
| Reservations & Bookings | 19 | `GET/POST /api/v1/reservations`, `PATCH /api/v1/reservations/{booking_id}`, `POST /api/v1/reservations/{booking_id}/{confirm,cancel}`, `GET /api/v1/bookings` (legacy aliases) |
| Stays & Operations | 12 | `POST /api/v1/reservations/{booking_id}/check-in`, `POST /api/v1/stays/walk-in`, `POST /api/v1/stays/{stay_id}/{extend,transfer-room,check-out}`, `GET /api/v1/operations/{arrivals,departures,in-house,occupancy}` |
| Availability & Dashboard | 4 | `GET /api/v1/availability`, `GET /api/v1/availability/{rooms,summary}`, `GET /api/v1/dashboard/summary` |
| Payments | 13 | `POST /api/v1/reservations/{booking_id}/payments`, `POST /api/v1/payments/{payment_id}/{refund,reverse}`, `POST /api/v1/reservations/{booking_id}/{discounts,adjustments}`, `GET /api/v1/reservations/{booking_id}/reconcile` |
| Reports | 8 | `GET /api/v1/reports/{daily,occupancy,check-ins,check-outs,reservations,collections,outstanding-balances,pending-balances}` |
| Dashboard & Search | 7 | `GET /api/v1/dashboard/{overview,floors,availability,occupancy,combined}`, `POST /api/v1/search`, `POST /api/v1/search/reservations` |
| Banquet | 19 | `GET/POST /api/v1/banquet/halls`, `.../halls/{hall_id}/{layouts,rates,history,operational-condition,activate,deactivate}`, `GET/POST /api/v1/banquet/event-types` |
| Banquet scheduling | 8 | `GET /api/v1/banquet/availability`, `GET /api/v1/banquet/halls/{hall_id}/allocations`, `GET/POST /api/v1/banquet/halls/{hall_id}/maintenance`, `PATCH /api/v1/banquet/maintenance/{allocation_id}` |
| Banquet bookings and customers | 18 | `GET/POST /api/v1/banquet/customers`, `GET/POST /api/v1/banquet/bookings`, `POST /api/v1/banquet/bookings/{booking_id}/{confirm,reschedule,change-hall,extend,start,complete,cancel}` |
| Banquet financials | 14 | `POST /api/v1/banquet/bookings/{booking_id}/{hall-charge,charges,discounts,adjustments,due-date,payments}`, `POST /api/v1/banquet/payments/{payment_id}/{refund,reverse}`, `GET /api/v1/banquet/bookings/{booking_id}/{balance,reconciliation}` |
| Banquet reporting | 10 | `GET /api/v1/banquet/calendar`, `GET /api/v1/banquet/dashboard/{overview,halls,upcoming-events,financial}`, `POST /api/v1/banquet/search`, `GET /api/v1/banquet/reports/{bookings,utilisation,collections,outstanding-balances}` |

### Integration Guides and Postman Artifacts

- [docs/V1.1_API_Integration_Guide.md](docs/V1.1_API_Integration_Guide.md) — Request conventions, auth flow, idempotency, and error handling.
- [postman/StayEasy_V1.1.1.postman_collection.json](postman/StayEasy_V1.1.1.postman_collection.json) — 184/184 versioned operations represented across 6 ordered workflows (A–F).
- [postman/StayEasy_Development.postman_environment.json](postman/StayEasy_Development.postman_environment.json) · [postman/StayEasy_Production.postman_environment.json](postman/StayEasy_Production.postman_environment.json) · [postman/POSTMAN_GUIDE.md](postman/POSTMAN_GUIDE.md) · [postman/API_Coverage_Matrix.md](postman/API_Coverage_Matrix.md).
- For isolated write testing via Postman, [scripts/run_postman_fixture.py](scripts/run_postman_fixture.py) (`uv run --locked python -m scripts.run_postman_fixture`) serves the API on loopback port `8011` backed by a disposable PostgreSQL schema guarded by an `X-StayEasy-Fixture` header.

> **Verification note:** [postman/API_Coverage_Matrix.md](postman/API_Coverage_Matrix.md) records all 184 operations and 12 infrastructure requests as `Static only` for live Postman execution; pytest coverage should not be conflated with live Postman runs.

---

## Testing and Quality Assurance

The repository contains **32 test modules** under `tests/`: unit, HTTP, configuration, architecture, OpenAPI contract, and CLI tests (`not postgres`), plus PostgreSQL-backed suites marked with `pytest.mark.postgres` (9 module-level files plus 7 decorated tests in `tests/test_b07_audit.py`).

PostgreSQL integration tests use [tests/postgres_schema.py](tests/postgres_schema.py) to create and drop a run-owned schema named `phase11_<uuid>` inside the database configured in `STAYEASY_DATABASE_URL` (using `STAYEASY_DATABASE_MIGRATION_URL` when separate). The schema owner requires `CREATE` privilege on that database, and `btree_gist` must already be installed.

### Supported Commands

```bash
# Unit, HTTP, architecture, OpenAPI contract, and CLI tests (no PostgreSQL required)
uv run --locked pytest -m 'not postgres'

# PostgreSQL-backed integration and migration tests (uses disposable phase11_<uuid> schemas)
uv run --locked pytest -m postgres

# PostgreSQL concurrency and race-condition tests only
uv run --locked pytest -m postgres -k 'concurrent or race or compet or simultaneous'

# Full test suite
uv run --locked pytest

# Static analysis, formatting, strict typing, OpenAPI drift, and pre-commit
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy .
uv run --locked python scripts/export_openapi.py --check
uv run --locked pre-commit run --all-files
```

`pyproject.toml` configures Ruff (`target-version = "py313"`, `line-length = 100`), Mypy (`strict = true`, `plugins = ["pydantic.mypy"]`, `packages = ["stayeasy"]`), and pytest (`addopts = "-ra --strict-markers"`). `.pre-commit-config.yaml` runs `ruff` (`--fix`), `ruff-format`, and local `uv run --frozen mypy`.

### Verification Status

No tests, linters, type checks, or database commands were executed while producing this README. The figures below are **recorded historical results** from repository validation reports, not fresh runs:

| Report | Milestone / Scope | Recorded Result | Environment Notes |
| --- | --- | --- | --- |
| [docs/phase11-final-validation.md](docs/phase11-final-validation.md) | Phase 11 validation | 118 collected: 117 passed, 0 failed, 1 skipped (762.74 s) | PostgreSQL 19.0; sole skip requires separate restricted runtime DB role |
| [docs/phase11-release-gates.md](docs/phase11-release-gates.md) | Phase 11 release-gates retry | 118 passed, 0 failed, 1 skipped (1127.73 s) | PostgreSQL 19.0; elevated connect/statement timeouts |
| [docs/banquet-engineering-validation.md](docs/banquet-engineering-validation.md) | Banquet B06/B07 acceptance | 260 distinct: 259 passed, 0 failed, 1 skipped | Resumed after one interrupted run; all 17 affected cases re-verified |
| [docs/V1.1.1_Final_Regression_Report.md](docs/V1.1.1_Final_Regression_Report.md) | V1.1.1 A05 final regression | 330 collected: 329 passed, 0 failed, 1 skipped | CPython 3.13.18, PostgreSQL 19.0; 191 unit/HTTP pass, 138/139 PG pass, 57 concurrency pass |
| [docs/V1.1.1_Final_Regression_Report.md](docs/V1.1.1_Final_Regression_Report.md) | Cutover check (2027-01-01) | 25 admin CLI unit cases + PTY bootstrap/recovery in isolated fixture | Reused the 329-pass A05 baseline |

The sole skipped test (`test_runtime_cannot_modify_shared_schema_when_separate_role_is_available`) requires a separate restricted runtime PostgreSQL login that is not yet configured in the development environment. [docs/V1.1.1_Security_Risk_Register.md](docs/V1.1.1_Security_Risk_Register.md) also records an OSV query showing 0 known matches across the 56 locked PyPI package versions at that check (native libraries and OS/VPS packages are not covered).

---

## Security and Engineering Practices

### Implemented Controls

- **Authentication and authorization:** Deny-by-default RBAC dependencies resolve live roles, permissions, and per-user overrides (`deny` overrides `allow`) on every protected request. Access denials emit structured warnings and attempt transactional audit logging without masking `403` responses.
- **Password and credential handling:** Argon2id hashing (with legacy `scrypt$` verification and rehash flag), dummy verification on unknown emails, passphrase policy validation, `SecretStr` config fields, and bounded PostgreSQL-backed login throttling.
- **Session lifecycle:** 256-bit URL-safe opaque tokens generated via `secrets.token_urlsafe(32)`; only SHA-256 digests are persisted in `staff_sessions`.
- **Database integrity and least privilege:** Exclusion constraints, partial unique indexes, CHECK constraints, foreign keys, deferred cross-table projection checks, `REVOKE UPDATE, DELETE, TRUNCATE ... FROM PUBLIC` on banquet ledger and bootstrap marker tables, and append-only triggers. (Separate runtime/migrator PostgreSQL roles remain an open production gate.)
- **Idempotency:** Backed by `idempotency_records` (`UNIQUE (scope, key)`) storing canonical SHA-256 request hashes inside the same transaction as the business mutation. Conflicting payloads return `409`.

| Characteristic | Room Operations (Reservations, Stays, Payments) | Banquet Operations (B03–B05 Writes) |
| --- | --- | --- |
| `Idempotency-Key` header | Optional (`max 128` chars) | Required (`1..128` printable ASCII chars) |
| Scope | Operation-only (e.g., `payment:record`) | Actor-scoped (`banquet:<op>:<actor_id>`) |
| Replay response | Returns stored payload with `X-Idempotency-Replayed: true` (`200` on `201` routes) | Returns stored payload with route status code (no replay header) |
| Coverage gap | Legacy `/bookings/{id}/*` wrappers and booking PATCH/confirm/cancel have no header | B02 configuration writes have no header |

- **Concurrency protection:** Explicit lock ordering prevents deadlocks and double-booking races: room mutations lock `bookings` before `rooms` in sorted UUID order; payment offsets resolve `booking_id` and lock `bookings` before re-reading the original payment; banquet mutations lock `banquet_bookings`, allocations, and `banquet_halls` in UUID order (backed by GiST exclusions and the financial validation trigger's `FOR UPDATE` lock).
- **Auditability and privacy:** `record_audit()` writes in the caller's transaction, propagates `correlation_id`, and recursively redacts keys containing sensitive fragments (`password`, `secret`, `token`, `authorization`, `cookie`, `credential`, `database_url`, `dsn`, `api_key`, `id_reference`, `document_number`, `card_number`, `cvv`). Guest and banquet customer mutations log changed field names only. Guest IDs store masked strings only.
- **Evidence provenance:** Manual payment entries explicitly record `manual_record` source provenance; banquet bookings preserve immutable `contact_snapshot` and rate agreement snapshots; discounts record `payable_before` and `payable_after`; exact `Decimal` serialization prevents float coercion in banquet JSON totals.
- **Structured logging and fault tolerance:** `RequestContextMiddleware` logs route templates (never raw path parameters, query strings, bodies, cookies, or authorization headers) with correlation IDs. SQLAlchemy uses `hide_parameters=True`, `pool_pre_ping=True`, `pool_recycle`, `connect_timeout`, and server-side `statement_timeout`. Global exception handlers map PostgreSQL SQLSTATE codes (`23P01`, `23505`, `23503`, `23514`, `23502`, `42501`) and connection errors to sanitized JSON envelopes.

### Engineering Principles

The codebase is organized around 12 engineering principles—implemented where noted above and treated as ongoing review commitments across future phases:

1. **SOLID** — modular domain boundaries and protocol-backed dependencies (e.g., `stays/payment_port.py`).
2. **DRY** — shared `core/` primitives (`money`, `time`, `pagination`, `exceptions`, `database`) and RBAC seeding helper (`migrations/rbac_seed.py`).
3. **KISS** — synchronous SQLAlchemy/psycopg 3 modular monolith without unnecessary brokers, caches, or microservices.
4. **Separation of Concerns** — HTTP routers, business rules/services, ORM models, schemas, and migrations remain distinct.
5. **Type Safety** — strict Mypy (`strict = true`), Pydantic v2 validation, and `StrEnum` domain values.
6. **Least Privilege** — deny-by-default RBAC, terminal-only admin CLI, and separated runtime/migrator DB role design (full DB role separation still open in deployed environments).
7. **Idempotency** — transactional `idempotency_records` on room and banquet financial/workflow writes.
8. **Observability** — correlation IDs, structured redacted JSON logs, and liveness/readiness probes.
9. **Auditability** — atomic, append-only `audit_logs` with target-gated retrieval.
10. **Fault Tolerance** — lazy DB init, bounded timeouts, `pool_pre_ping`, sanitized error handling, and rollback-on-error sessions.
11. **Data Integrity** — exact `Decimal` arithmetic, half-open ranges, GiST exclusions, partial unique indexes, CHECK constraints, and triggers.
12. **Evidence Provenance** — immutable ledger entries, `manual_record` markers, and snapshotted rates/contacts/discounts.

---

## Project Status and Roadmap

### Current Status

- **Implemented milestone:** **V1.1.1** (Phases 01–10 room PMS, Phase 11 hardening, V1.1 banquet modules B01–B08, and V1.1.1 terminal admin bootstrap/recovery, staff lifecycle, and A05 audit fixes).
- **Development schema record:** Per [docs/V1.1.1_Database_Migration_Report.md](docs/V1.1.1_Database_Migration_Report.md), `StaySafe.public` was upgraded on 2027-01-01 UTC from `0008_phase10_reporting` to **`0015_admin_bootstrap`** under a one-time development owner waiver (36 ordinary tables: `alembic_version`, the 3 seeded RBAC catalog tables, and 32 empty application data tables; first administrator bootstrap remains a manual owner action).
- **Phase 12 status:** **On standby** ([docs/Phase_12_Preparation_Checklist.md](docs/Phase_12_Preparation_Checklist.md): 5 of 15 items checked, 10 open).
- **Deployment artifacts:** Containerfiles, CI/CD pipelines, systemd units, and reverse-proxy configurations are not present in this repository and remain outside the current codebase (deferred to Phase 12 / operations).

### Production Release Gates (Open)

Per [docs/V1.1.1_Engineering_Handover.md](docs/V1.1.1_Engineering_Handover.md) and [docs/V1.1.1_Security_Risk_Register.md](docs/V1.1.1_Security_Risk_Register.md), production deployment remains **`NOT READY — BLOCKING ISSUES REMAIN`** until these gates close:

| Priority | Open Gate | Summary |
| --- | --- | --- |
| High | Separate PostgreSQL roles | Runtime and migration connections currently share a single DB owner account in development; provision restricted DML-only runtime role and rerun the skipped isolation test |
| High | Authenticated PostgreSQL TLS | Enforce `sslmode=verify-full` with trusted CA and hostname verification on both runtime and migration connections (currently unencrypted in dev) |
| High | Verified backup and restore | Only a one-time dev waiver exists for `0008` -> `0015`; production requires encrypted backups, checksum verification, tested restore drill, and measured RTO/RPO |
| Medium | Capacity and operational envelope | Shared VPS PostgreSQL limit (30 slots, 3 reserved) caused exhaustion under overlapping test runs; establish pool/worker budgets, HTTPS ingress, proxy trust, supervision, secrets, and monitoring |
| Medium | Operational & credential policies | Approve password delivery, mandatory first-login rotation, additional/promoted admin procedures, and inactive-admin reactivation policy |

### Known Limitations and Pending Business Decisions

- **No payment gateway or automated payouts:** All room and banquet financial records are staff-entered manual entries (`manual_record`). Partial reversals are disabled in both ledgers.
- **Manual banquet pricing:** `hall_charge` and `additional_charge` accept manually agreed totals; automated duration, minimum-charge, rounding, session/full-day boundary, buffer, and extension pricing engines are not implemented.
- **No automated background jobs:** Provisional banquet bookings do not auto-expire; no automated room no-show job exists.
- **No document uploads or guest merging:** Guest IDs store masked strings only; duplicate detection is advisory.
- **Reporting constraints:** Room `reports/service.py` filters by property currency and loads matching bookings in Python for pending/outstanding reports (unlike set-based CTEs in `payments/reporting.py` and `banquet/reporting/finance.py`). Reporting reflects live balances rather than historical as-of snapshots, and banquet utilisation cannot reconstruct prior amended operating schedules.
- **Pending business policies:** Minimum chargeable duration, rate rounding, buffer defaults/billing, cancellation/rescheduling fees, capacity overrides, maintenance vs. confirmed events, customer credit outside a booking, percentage discounts, extension pricing, overdue-stay rules, and data retention policies remain documented as pending in the banquet and Phase 11 reports.
- **Historical doc note:** A few earlier reports (`docs/V1.1.1_A05_Independent_Security_Audit.md`, `docs/phase11-final-validation.md`, `docs/banquet-v1.1.md`, `docs/V1.1_Backup_and_Recovery_Plan.md`) and [scripts/verify_staysafe_vps_backup.sh](scripts/verify_staysafe_vps_backup.sh) reflect the earlier `0008_phase10_reporting` snapshot prior to the 2027-01-01 development cutover. Additionally, `pyproject.toml` and `src/stayeasy/__init__.py` retain legacy `(Phase 01)` descriptive text alongside version `0.1.0`.

### Reference Documentation

| Area | Documents |
| --- | --- |
| Setup & operations | [startup.md](startup.md) |
| Architecture & database | [docs/architecture.md](docs/architecture.md) · [docs/database.md](docs/database.md) |
| Room PMS modules | [docs/authentication.md](docs/authentication.md) · [docs/property_and_rooms.md](docs/property_and_rooms.md) · [docs/guests.md](docs/guests.md) · [docs/reservations.md](docs/reservations.md) · [docs/stays.md](docs/stays.md) · [docs/payments.md](docs/payments.md) · [docs/dashboard_and_reporting.md](docs/dashboard_and_reporting.md) |
| Banquet V1.1 modules | [docs/banquet-v1.1.md](docs/banquet-v1.1.md) · [docs/banquet-scheduling.md](docs/banquet-scheduling.md) · [docs/banquet-booking.md](docs/banquet-booking.md) · [docs/banquet-financials.md](docs/banquet-financials.md) · [docs/banquet-reporting.md](docs/banquet-reporting.md) · [docs/banquet-engineering-validation.md](docs/banquet-engineering-validation.md) |
| V1.1.1 security & ops | [docs/V1.1.1_Engineering_Handover.md](docs/V1.1.1_Engineering_Handover.md) · [docs/V1.1.1_Release_Notes.md](docs/V1.1.1_Release_Notes.md) · [docs/V1.1.1_Security_Risk_Register.md](docs/V1.1.1_Security_Risk_Register.md) · [docs/V1.1.1_Database_Migration_Report.md](docs/V1.1.1_Database_Migration_Report.md) · [docs/V1.1.1_Final_Regression_Report.md](docs/V1.1.1_Final_Regression_Report.md) |
| Admin CLI & access control | [docs/V1.1.1_Admin_Bootstrap_Operator_Guide.md](docs/V1.1.1_Admin_Bootstrap_Operator_Guide.md) · [docs/V1.1.1_Admin_Recovery_Operator_Guide.md](docs/V1.1.1_Admin_Recovery_Operator_Guide.md) · [docs/V1.1.1_Account_Permission_Matrix.md](docs/V1.1.1_Account_Permission_Matrix.md) · [docs/V1.1.1_Session_Revocation_Guarantees.md](docs/V1.1.1_Session_Revocation_Guarantees.md) |
| API, backup & Phase 12 | [docs/V1.1_API_Integration_Guide.md](docs/V1.1_API_Integration_Guide.md) · [docs/V1.1_Database_Migration_Runbook.md](docs/V1.1_Database_Migration_Runbook.md) · [docs/V1.1_Backup_and_Recovery_Plan.md](docs/V1.1_Backup_and_Recovery_Plan.md) · [docs/Phase_12_Preparation_Checklist.md](docs/Phase_12_Preparation_Checklist.md) |
| Phase 11 validation | [docs/phase11-final-validation.md](docs/phase11-final-validation.md) · [docs/phase11-release-gates.md](docs/phase11-release-gates.md) |

---

## Ownership and Licensing

- **Developer / Organization:** **Cynerza Systems Private Limited** (attributed in [pyproject.toml](pyproject.toml) and [src/stayeasy/main.py](src/stayeasy/main.py)).
- **License and contribution policy:** No `LICENSE`, copyright notice file, or `CONTRIBUTING.md` is currently present in the repository, and no `license` field is declared in `pyproject.toml`. Usage, redistribution, and contribution terms should be confirmed directly with the repository owners.
