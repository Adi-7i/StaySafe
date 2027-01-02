# StayEasy Architecture Overview (Phase 01 + Phase 02)

StayEasy is an API-first **single-hotel modular monolith** backend developed by Cynerza Systems Private Limited using Python 3.13, FastAPI, Pydantic v2, synchronous SQLAlchemy 2.x, `psycopg` 3, and Alembic against a **self-hosted remote PostgreSQL server**.

## 1. Module Boundaries

```text
src/stayeasy/
├── main.py              # App factory (create_app), lifespan hooks, middleware, ASGI entry point
├── db_models.py         # Central ORM model registry for Alembic metadata discovery
├── core/                # Reusable cross-cutting architecture (Phase 02)
│   ├── config.py        # Typed Pydantic Settings with strict production validators
│   ├── constants.py     # Shared domain StrEnums
│   ├── database.py      # Lazy sync SQLAlchemy Engine/Session manager & bounded readiness probe
│   ├── exceptions.py    # Domain errors & centralized safe FastAPI exception handlers
│   ├── logging.py       # JSON formatter, correlation ID filter, recursive secret/URL redaction
│   ├── middleware.py    # Outermost RequestContextMiddleware (X-Correlation-ID + safe access log)
│   ├── money.py         # Exact Decimal validator (rejects float/bool)
│   ├── pagination.py    # Shared PageParams / PageResponse[T]
│   ├── schemas.py       # Reusable OpenAPI ErrorResponse / ErrorDetail & COMMON_ERROR_RESPONSES
│   ├── security.py      # scrypt password hashing, opaque token hashing, ID masking
│   └── time.py          # UTC timestamps & half-open [start_date, end_date) interval helpers
├── api/
│   ├── deps.py          # Shared DbSession, CurrentActor, require_permissions(...)
│   └── v1/router.py     # Aggregated /api/v1 router (future /api/v2 can sit alongside)
└── modules/
    ├── health/          # Liveness (/api/v1/health/live) & Readiness (/api/v1/health/ready)
    ├── accounts/        # Staff accounts, roles, granular permissions, DB-backed sessions
    ├── audit/           # Transactional audit log model, redaction, query API
    ├── hotel/           # Single hotel config, floors, room types, rooms, operational states
    ├── guests/          # Guest profiles & permission-gated ID masking
    ├── bookings/        # Reservations, walk-ins, room allocations, stays
    ├── availability/    # Date-based availability separate from operational state & dashboard
    ├── payments/        # Immutable Decimal ledger & idempotency records
    └── reports/         # Daily check-in/out, collections, balances, occupancy summaries
```

### Layering Rules
- **Routers (`router.py`)**: HTTP parsing, permission dependencies, status codes, response serialization.
- **Services (`service.py`)**: Business rules, explicit transaction boundaries (`session.commit()`), transactional audit writes (`record_audit()` without committing).
- **Models (`models.py`)**: SQLAlchemy 2.x ORM definitions and database constraints.
- **Pure rules (`rules.py`, `balance.py`, `idempotency.py`)**: Side-effect-free helpers directly unit-testable without a database.

## 2. Application Lifecycle & Lazy Database Initialization

1. `create_app(settings=None, database_manager=None)` builds the FastAPI app, configures JSON logging, registers literal secret strings (e.g., `STAYEASY_DATABASE_URL`) for proactive redaction, attaches middleware, registers global exception handlers, and mounts `/api/v1` (plus root `/health/*` aliases for backward compatibility).
2. `lifespan(app)` emits `application_started` without opening a PostgreSQL connection or running Alembic migrations.
3. On shutdown, `app.state.db_manager.dispose()` cleanly disposes any lazily initialized SQLAlchemy connection pool.
4. `get_db()` yields a synchronous `Session`, rolls back on unhandled exceptions, and always closes the session in `finally`. Services own explicit `commit()` calls.

## 3. API Versioning, Health & OpenAPI

- Canonical API prefix: `/api/v1` (configurable via `STAYEASY_API_V1_PREFIX`).
- Health endpoints:
  - `GET /api/v1/health/live` (and root alias `/health/live`): process liveness only, never requires PostgreSQL.
  - `GET /api/v1/health/ready` (and root alias `/health/ready`): lightweight bounded `SELECT 1` check with PostgreSQL `connect_timeout` and `statement_timeout`. Returns `503` with safe detail when unconfigured or unreachable.
- OpenAPI (`/openapi.json`, `/docs`, `/redoc`): enabled automatically in `development`, `test`, and `staging`; disabled by default in `production` unless `STAYEASY_DOCS_ENABLED=true`. Common `ErrorResponse` payloads are documented across `/api/v1`.

## 4. Error Contract, Logging & Correlation IDs

All handled and unhandled errors return:

```json
{
  "error": {
    "code": "room_allocation_conflict",
    "message": "The requested room is already allocated for overlapping dates.",
    "correlation_id": "req-abc_123"
  }
}
```

- PostgreSQL SQLSTATE codes (`23P01`, `23505`, `23503`, `23514`) map to safe domain HTTP codes without exposing SQL or constraint internals. Deadlocks, serialization failures and lock timeouts return `409 concurrent_update`. A cancelled statement returns `503 database_statement_timeout`, a full server returns `503 database_connections_exhausted`, and an unreachable database returns `503 database_unavailable`. Out-of-range values return `400 invalid_value`.
- `RequestContextMiddleware` validates incoming `X-Correlation-ID` / `X-Request-ID` (`^[A-Za-z0-9._-]{1,64}$`) or generates a UUIDv4, stores it in a `ContextVar` (isolated across concurrent async tasks and threads), echoes it in the response header, and resets the token in `finally`.
- `JsonLogFormatter` emits `timestamp`, `level`, `logger`, `event`, `message`, and `correlation_id`. Request/response bodies, cookies, authorization headers, query strings, passwords, tokens, and PostgreSQL URLs are redacted.

## 5. Environment-Specific Security & Reverse Proxy Expectations

- **Production validation (`STAYEASY_ENV=production`)** rejects:
  - `STAYEASY_DEBUG=true`
  - `STAYEASY_DB_ECHO=true`
  - Empty or wildcard (`*`) `STAYEASY_ALLOWED_HOSTS`
  - Wildcard (`*`) `STAYEASY_CORS_ORIGINS` when `STAYEASY_CORS_ALLOW_CREDENTIALS=true`
  - `STAYEASY_TRUST_PROXY_HEADERS=true` without explicit `STAYEASY_TRUSTED_PROXY_IPS`
- **HTTPS expectations:** In production, terminate TLS at a trusted reverse proxy (e.g., Nginx / cloud load balancer) forwarding to Uvicorn over a private loopback/VPC interface, enforce HSTS and HTTPS redirects at the proxy layer, and only enable forwarded-header trust for explicit proxy IP addresses.

## 6. Remote Self-Hosted PostgreSQL Rules

- StayEasy targets the user's self-hosted remote PostgreSQL server via `STAYEASY_DATABASE_URL` stored only in the local `.env` or runtime environment.
- No local PostgreSQL installation, Docker Compose database, or SQLite substitute is used.
- Migrations (`alembic upgrade head`) are never run automatically on startup and require explicit authorization against the target development/test database.
- `pytest -m postgres` requires a dedicated test database (`STAYEASY_TEST_DATABASE_URL`) — never production data.


## V1.1 banquet configuration

The banquet module owns halls, layouts, rates and event types and shares staff authorization, property configuration, database sessions and audit records. See the [V1.1 architecture and integration report](banquet-v1.1.md).
