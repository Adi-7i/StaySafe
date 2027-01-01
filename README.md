# StayEasy Backend

API-first single-hotel modular monolith backend for **StayEasy**, developed by Cynerza Systems Private Limited.

**Getting started** · [Installation, startup, database operations and testing](startup.md)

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

V1.1.1 covers room and banquet operations, financial reporting and administrator-managed staff accounts. The Python package and OpenAPI report **0.1.0**, with API compatibility under `/api/v1/`. The development schema `StaySafe.public` reached the repository head, `0015_admin_bootstrap`. Phase 12 is on standby.

- [V1.1.1 engineering handover and readiness verdict](docs/V1.1.1_Engineering_Handover.md)
- [API integration guide](docs/V1.1_API_Integration_Guide.md) and [OpenAPI JSON](docs/openapi.json)
- [Current database migration report](docs/V1.1.1_Database_Migration_Report.md) and [backup and recovery plan](docs/V1.1_Backup_and_Recovery_Plan.md)
- [V1.1.1 release notes](docs/V1.1.1_Release_Notes.md) and [risk register](docs/V1.1.1_Security_Risk_Register.md)

## Technology Stack

- **Python:** 3.13 (managed via `uv`; Ubuntu system Python untouched)
- **API Framework:** FastAPI (OpenAPI / Swagger UI at `/docs` outside production)
- **Validation & Settings:** Pydantic v2 & `pydantic-settings`
- **ORM / Driver:** Synchronous SQLAlchemy 2.x + `psycopg[binary]` 3.x
- **Database:** Existing self-hosted PostgreSQL database with disposable schemas for integration tests
- **Migrations:** Alembic (manual execution with the configured migrator)
- **Quality & Testing:** pytest, Ruff, Mypy (`strict = true`), pre-commit configuration

## Local development

Use the [startup guide](startup.md) to configure the project and the authorized PostgreSQL connection before using protected endpoints. From a configured checkout, start loopback development with the following commands.

```bash
uv sync --locked
uv run --locked uvicorn stayeasy.main:app --host 127.0.0.1 --port 8000 \
  --no-proxy-headers --no-access-log --reload --reload-dir src
```

Open `http://127.0.0.1:8000/` to reach Swagger UI when documentation is enabled.

The normal application startup checks process health and opens database connections as needed. Schema changes are separately authorized operator steps with confirmed writer drain. Production also requires a verified backup and restore. PostgreSQL tests use isolated schemas in the authorized database. [Testing and quality checks](startup.md#14-testing-and-quality-checks)

Production remains gated by database role separation, verified TLS, and recoverability. Banquet pricing uses manually agreed totals. [Current risk register](docs/V1.1.1_Security_Risk_Register.md)

## Initial administrator

After the authorized ordinary-schema migration through `0015_admin_bootstrap`, an authorized backend operator can run the one-time bootstrap.

```bash
uv sync --locked
uv run stayeasy admin bootstrap
```

Use a secure interactive terminal with the intended `STAYEASY_DATABASE_URL` and verified database access. The command checks the live database, schema, migration, privileges and administrator status before prompts. Enter the staff email and full name, confirm the hidden password, and review the displayed target before approving creation. Existing administrator accounts, including inactive accounts, and prior initialization evidence cause a refusal. Passwords must be entered at the terminal. Use the existing login API after a successful result.

The development database is at the bootstrap revision. See the [operator guide](docs/V1.1.1_Admin_Bootstrap_Operator_Guide.md) for exit codes and troubleshooting, and the [migration report](docs/V1.1.1_Database_Migration_Report.md#operational-gate) for the cutover record and production requirements.

## Administrator password recovery

An authorized server operator can recover an existing administrator after the authorized ordinary migration and recorded initialization.

```bash
uv run stayeasy admin reset-password
```

Use a private terminal with the intended database configuration. Select the account by UUID or unique login email, verify the displayed account and environment, enter the new password twice, then confirm. The transaction preserves identity, role, and account status, and revokes prior sessions. When a failure occurs around commit, check the account and audit evidence before retrying. [Recovery procedure and exit codes](docs/V1.1.1_Admin_Recovery_Operator_Guide.md)

## Staff account lifecycle

Administrators with the relevant grants can list, create, and manage managers and receptionists under `/api/v1/staff`. Profile changes accept only `full_name`. Use the dedicated role, status, and password operations over HTTPS. Give initial or replacement passwords privately to the authorized recipient. Staff can change their own password from an active session using their current password.

Changing a password, deactivating an account, or changing its assigned roles invalidates earlier sessions. Reactivated staff sign in again with their existing valid credentials. [Account permission matrix](docs/V1.1.1_Account_Permission_Matrix.md) · [Session guarantees](docs/V1.1.1_Session_Revocation_Guarantees.md) · [Integration guide](docs/V1.1_API_Integration_Guide.md)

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
