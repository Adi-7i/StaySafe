# StayEasy — Phase 01, 02 & 03 Backend

API-first single-hotel modular monolith backend for **StayEasy**, developed by Cynerza Systems Private Limited.

- Architecture guide: [docs/architecture.md](docs/architecture.md)
- Database engineering guide: [docs/database.md](docs/database.md)
- Authentication, RBAC & Staff guide: [docs/authentication.md](docs/authentication.md)
- Property & Room Management guide: [docs/property_and_rooms.md](docs/property_and_rooms.md)
- Guest Management guide: [docs/guests.md](docs/guests.md)
- Reservation & Availability Engine guide: [docs/reservations.md](docs/reservations.md)
- Check-in, Stay & Check-out Lifecycle guide: [docs/stays.md](docs/stays.md)
- Payment Management guide: [docs/payments.md](docs/payments.md)

## Technology Stack

- **Python:** 3.13 (managed via `uv`; Ubuntu system Python untouched)
- **API Framework:** FastAPI (OpenAPI / Swagger UI at `/docs` outside production)
- **Validation & Settings:** Pydantic v2 & `pydantic-settings`
- **ORM / Driver:** Synchronous SQLAlchemy 2.x + `psycopg[binary]` 3.x
- **Database:** User's self-hosted remote PostgreSQL server (`stayeasy` and `stayeasy_test`; no local/Docker DB or SQLite substitute)
- **Migrations:** Alembic (manual execution with `stayeasy_migrator`; never runs on startup)
- **Quality & Testing:** pytest, Ruff, Mypy (`strict = true`), pre-commit config prepared (hooks deferred until Git is initialized)

## Setup & Commands

```bash
# Confirm toolchain & locked dependencies
uv --version
python3.13 --version
uv sync --locked

# Copy placeholders only — NEVER commit .env or paste real credentials in chat
cp .env.example .env
chmod 600 .env

# Configure STAYEASY_DATABASE_BOOTSTRAP_URL in local .env, then bootstrap
# remote databases ('stayeasy' & 'stayeasy_test') and least-privilege roles:
uv run python scripts/bootstrap_db.py

# Preview offline PostgreSQL DDL
uv run alembic upgrade head --sql

# Apply migrations explicitly once DB is authorized & bootstrapped
uv run alembic upgrade head
uv run alembic -x target=test upgrade head

# Run API locally (liveness works without PostgreSQL)
uv run uvicorn stayeasy.main:app --reload

# Quality & tests
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest
uv run pytest -m postgres   # Requires STAYEASY_TEST_DATABASE_URL targeting 'stayeasy_test'
```

## Health, Versioning & OpenAPI

- `GET /api/v1/health/live` (and root alias `/health/live`) — Process liveness; does **not** require PostgreSQL.
- `GET /api/v1/health/ready` (and root alias `/health/ready`) — Bounded `SELECT 1` database check; returns `503` when unconfigured or unreachable without exposing credentials.
- OpenAPI docs: `/docs`, `/redoc`, `/openapi.json` (enabled outside `production`; disabled by default in `production`).

## Security & Database Separation Highlights

- Distinct env URLs: `STAYEASY_DATABASE_BOOTSTRAP_URL`, `STAYEASY_DATABASE_URL`, `STAYEASY_DATABASE_MIGRATION_URL`, `STAYEASY_TEST_DATABASE_URL`, `STAYEASY_TEST_DATABASE_MIGRATION_URL`.
- Bootstrap URL is forbidden in `production`; dev and test URLs are validated to target distinct databases; TLS is enforced in `production`.
- SQLAlchemy runs with `hide_parameters=True`, `pool_pre_ping=True`, `pool_recycle=1800`, `connect_timeout=5`, and `statement_timeout=3000ms`.
- All DB passwords/URLs are stored as `SecretStr` and proactively redacted from logs and error envelopes.

## Current Status & Remaining Production Decisions

- **Implemented & live-verified against remote PostgreSQL 19.0 (`"StaySafe"`):**
  - Phase 01 (Environment & toolchain), Phase 02 (Core architecture), Phase 03 (Database engineering, migration chain through `0007_phase09_payments (head)`), Phase 04 (Auth, Argon2id, sessions, RBAC, staff management), Phase 05 (Property & room inventory), Phase 06 (Guest profiles, masked ID references, duplicate detection), Phase 07 (Reservation & Availability Engine with `btree_gist` exclusion constraint `ex_room_allocations_no_active_overlap`), Phase 08 (Check-in, Stay & Check-out Lifecycle with `stay_room_assignments` partial unique active-occupancy indexes), and Phase 09 (Payment Management with append-only `payments` & `financial_adjustments`, `ExactMoneyDecimal`, authoritative balance & derived status, discounts/adjustments, refunds/reversals, deterministic `Booking`→`Payment` locking, idempotency, reconciliation, and checkout integration).
- **Environment caveats (single-DB development setup):**
  - Per user instruction, development and live verification share one remote database (`"StaySafe"`) under `appuser` (no separate `stayeasy_test` DB, no separate `stayeasy_migrator`/`stayeasy_runtime` roles because `appuser` lacks `CREATEROLE`), and PostgreSQL TLS is currently disabled on the VPS.
  - `tests/test_postgres_integration.py` skips cleanly when `STAYEASY_TEST_DATABASE_URL` is unset.
  - Before production: enable PostgreSQL TLS, split migrator/runtime DB roles (including `REVOKE UPDATE, DELETE ON payments, financial_adjustments FROM stayeasy_runtime`), configure a dedicated test database, rotate credentials, and co-locate the API with PostgreSQL.
- **Deferred / out of scope:** Git initialization and pre-commit hooks, policy-gated `no-show` endpoint (`POST /reservations/{id}/no-show`), Phase 10 Dashboard/Search/Reporting expansion, online payment gateways/bank reconciliation, GST/tax invoicing/ERP, ID file uploads/OCR, frontend/desktop apps, local/Docker PostgreSQL, SQLite, Redis/Celery/microservices, and production deployment.
# StaySafe
