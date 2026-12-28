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

# Run API locally (liveness works without PostgreSQL)
uv run uvicorn stayeasy.main:app --reload

# Quality & tests
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest
uv run pytest -m postgres   # Uses STAYEASY_DATABASE_URL from .env in isolated schemas
```

## Health, Versioning & OpenAPI

- `GET /api/v1/health/live` (and root alias `/health/live`) — Process liveness; does **not** require PostgreSQL.
- `GET /api/v1/health/ready` (and root alias `/health/ready`) — Bounded `SELECT 1` database check; returns `503` when unconfigured or unreachable without exposing credentials.
- OpenAPI docs: `/docs`, `/redoc`, `/openapi.json` (enabled outside `production`; disabled by default in `production`).

## Security & Database Separation Highlights

- The application uses `STAYEASY_DATABASE_URL`. Ordinary application migrations use `STAYEASY_DATABASE_MIGRATION_URL`. PostgreSQL integration tests reuse the application URL from `.env` and run migrations in their own schemas.
- Bootstrap URL is forbidden in `production`; TLS is enforced in `production`.
- SQLAlchemy runs with `hide_parameters=True`, `pool_pre_ping=True`, `pool_recycle=1800`, `connect_timeout=5`, and `statement_timeout=3000ms`.
- All DB passwords/URLs are stored as `SecretStr` and proactively redacted from logs and error envelopes.

## Phase 11 validation

Phases 01–10 provide the backend modules and APIs. The independent Phase 11 report records which behaviors were verified, which defects were remediated, and the remaining release gates.

- [Phase 11 final validation](docs/phase11-final-validation.md)
- [Dashboard, search and reporting](docs/dashboard_and_reporting.md)

PostgreSQL tests use the existing `STAYEASY_DATABASE_URL` from `.env`. The account needs `CREATE` on the connected database so pytest can create disposable schemas. The database must already have `btree_gist`. See the [database guide](docs/database.md) for the isolation checks and test commands.
