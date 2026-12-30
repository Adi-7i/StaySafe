# StayEasy Backend

API-first single-hotel modular monolith backend for **StayEasy**, developed by Cynerza Systems Private Limited.

- [V1.1 banquet architecture and implementation report](docs/banquet-v1.1.md)
- [V1.1 banquet availability and scheduling](docs/banquet-scheduling.md)
- [V1.1 banquet customers and event bookings](docs/banquet-booking.md)
- Architecture guide: [docs/architecture.md](docs/architecture.md)
- Database engineering guide: [docs/database.md](docs/database.md)
- Authentication, RBAC & Staff guide: [docs/authentication.md](docs/authentication.md)
- Property & Room Management guide: [docs/property_and_rooms.md](docs/property_and_rooms.md)
- Guest Management guide: [docs/guests.md](docs/guests.md)
- Reservation & Availability Engine guide: [docs/reservations.md](docs/reservations.md)
- Check-in, Stay & Check-out Lifecycle guide: [docs/stays.md](docs/stays.md)
- Payment Management guide: [docs/payments.md](docs/payments.md)
- Banquet financial architecture and API: [docs/banquet-financials.md](docs/banquet-financials.md)
- [Banquet calendar, reporting and combined dashboard](docs/banquet-reporting.md)
- [V1.1 engineering validation](docs/banquet-engineering-validation.md)

## Implementation and release status

The backend covers the original room operations and the V1.1 banquet module. The Python package and OpenAPI report **0.1.0**, with API compatibility under `/api/v1/`. The ordinary PostgreSQL schema is at `0008_phase10_reporting` and the V1.1 chain targets `0014_banquet_reporting`. Phase 12 is on standby.

- [Engineering handover and readiness verdict](docs/V1.1_Engineering_Handover.md)
- [API integration guide](docs/V1.1_API_Integration_Guide.md) and [OpenAPI JSON](docs/openapi.json)
- [Database migration runbook](docs/V1.1_Database_Migration_Runbook.md) and [backup and recovery plan](docs/V1.1_Backup_and_Recovery_Plan.md)
- [Release notes](docs/V1.1_Release_Notes.md) and [known issues](docs/V1.1_Known_Issues_and_Risk_Register.md)

## Technology Stack

- **Python:** 3.13 (managed via `uv`; Ubuntu system Python untouched)
- **API Framework:** FastAPI (OpenAPI / Swagger UI at `/docs` outside production)
- **Validation & Settings:** Pydantic v2 & `pydantic-settings`
- **ORM / Driver:** Synchronous SQLAlchemy 2.x + `psycopg[binary]` 3.x
- **Database:** Existing self-hosted PostgreSQL database with disposable schemas for integration tests
- **Migrations:** Alembic (manual execution with the configured migrator)
- **Quality & Testing:** pytest, Ruff, Mypy (`strict = true`), pre-commit configuration

## Setup & Commands

```bash
# Confirm toolchain & locked dependencies
uv --version
python3.13 --version
uv sync --locked

# Use the existing .env for the authorized PostgreSQL database.

# Preview offline PostgreSQL DDL
uv run alembic upgrade head --sql

# Run API locally (liveness works without PostgreSQL)
uv run uvicorn stayeasy.main:app --reload

# Quality & tests
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pre-commit run --all-files
uv run python scripts/export_openapi.py --check
uv run pytest
uv run pytest -m postgres   # Uses STAYEASY_DATABASE_URL from .env in isolated schemas
```

Use the existing protected `.env` and configure `STAYEASY_DATABASE_URL` for the runtime login and `STAYEASY_DATABASE_MIGRATION_URL` for the scoped migrator. Confirm `btree_gist` is already installed on the authorized database. Use the [runbook](docs/V1.1_Database_Migration_Runbook.md) for ordinary migrations after a verified backup, confirmed write pause and explicit authorization. Application startup performs no DDL.

Production remains gated by database role separation, verified TLS and recoverability. Banquet pricing uses manually agreed totals. Open business and capacity limits are tracked in the [risk register](docs/V1.1_Known_Issues_and_Risk_Register.md).

## Health, Versioning & OpenAPI

- `GET /api/v1/health/live` (and root alias `/health/live`) — Process liveness; does **not** require PostgreSQL.
- `GET /api/v1/health/ready` (and root alias `/health/ready`) — Bounded `SELECT 1` database check; returns `503` when unconfigured or unreachable without exposing credentials.
- OpenAPI docs: `/docs`, `/redoc`, `/openapi.json` (enabled outside `production`; disabled by default in `production`).

## Security & Database Separation Highlights

- The application uses `STAYEASY_DATABASE_URL`. Ordinary application migrations use `STAYEASY_DATABASE_MIGRATION_URL`. PostgreSQL integration tests use the same database with disposable schemas and the authorized migration identity when configured separately.
- Bootstrap URL is forbidden in `production`; TLS is enforced in `production`.
- SQLAlchemy runs with `hide_parameters=True`, `pool_pre_ping=True`, `pool_recycle=1800`, `connect_timeout=5`, and `statement_timeout=3000ms`.
- All DB passwords/URLs are stored as `SecretStr` and proactively redacted from logs and error envelopes.

## Phase 11 validation

Phases 01–10 provide the backend modules and APIs. The independent Phase 11 report records which behaviors were verified, which defects were remediated, and the remaining release gates.

- [Phase 11 final validation](docs/phase11-final-validation.md)
- [Dashboard, search and reporting](docs/dashboard_and_reporting.md)

PostgreSQL tests use the existing `STAYEASY_DATABASE_URL` from `.env`. The identity that owns the disposable schemas needs `CREATE` on that database. The database must already have `btree_gist`. See the [database guide](docs/database.md) for the isolation checks and test commands.
