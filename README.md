# StayEasy — Phase 01, 02 & 03 Backend

API-first single-hotel modular monolith backend for **StayEasy**, developed by Cynerza Systems Private Limited.

- Architecture guide: [docs/architecture.md](docs/architecture.md)
- Database engineering guide: [docs/database.md](docs/database.md)
- Desktop clients guide: [docs/desktop-apps.md](docs/desktop-apps.md)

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

## Current Status & Blockers

- **Implemented & unit/HTTP verified:** Phase 01 domain foundation, Phase 02 core architecture, and Phase 03 database engineering code (config validation, pooling, `unit_of_work`, idempotent bootstrap script, test DB identity guard, single-property `hotel_id` FKs, sanitized DB error mapping, Alembic migration `0001`, PostgreSQL integration test suite).
- **Desktop clients added (see [docs/desktop-apps.md](docs/desktop-apps.md)):**
  - `desktop/` — Electron 35 + React 19 + TypeScript + Tailwind CSS v4 + HeroUI v3 app (`typecheck`, 12 Vitest tests, and `electron-vite build` verified).
  - `desktop-win/` — Native C# WinUI 3 unpackaged app (`.NET 10`, `StayEasy.Core` + `StayEasy.Desktop` + `StayEasy.Tests`). Scaffolded and ready; NuGet restore/build pending root CA trust in this shell (`NU1301: PartialChain`).
- **Blocked (requires local `.env` configuration):** Creating `stayeasy` and `stayeasy_test` on the user's VPS, configuring least-privilege roles, applying Alembic migrations live, and executing `pytest -m postgres`.
- **Deferred:** Git initialization and pre-commit hook installation.
- **Out of scope:** Billing, GST invoices, extra services, local/Docker PostgreSQL, SQLite, Redis/Celery/microservices, production deployment.
