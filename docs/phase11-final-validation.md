# StayEasy Phase 11 independent engineering validation

**Cynerza Systems Private Limited**

**NOT READY — BLOCKING ISSUES REMAIN**

The subsequent remediation, approved policies and final regression are recorded in the [release gate report](phase11-release-gates.md).

## Initial condition

StayEasy is a FastAPI modular monolith with synchronous SQLAlchemy, psycopg and PostgreSQL. The untouched Phase 01–10 baseline collected 82 tests and returned **78 passed, 4 skipped**. The first Phase 11 remediation run collected 116 tests and returned **91 passed, 25 skipped**. At that point, the test harness required a separate database URL. The follow-up authorized use of the exact application connection in the project’s `.env` for isolated PostgreSQL schemas.

Phase 11 corrected database dependency selection, error correlation, money validation, reservation and staff concurrency, authorization and report accuracy. The follow-up removed the separate database requirement, qualified the existing GiST operator class for migrations, moved the administrator bootstrap lock to a row in the active schema, and fixed synthetic fixture ordering and required fields. The first approved live test reproduced PostgreSQL `NOT NULL` and foreign-key errors in its old seed data. The corrected test executed its commit, rollback and constraint assertions against the same server.

## Connection and isolation

| Item | Observed |
|---|---|
| Source | `STAYEASY_DATABASE_URL` in project `.env` |
| Database and PostgreSQL | `StaySafe` on PostgreSQL 19.0 |
| Connected role | `appuser` |
| Effective privileges | Database-level CREATE and CREATE in `public`. Role attributes `CREATEDB`, `NOSUPERUSER`, `NOCREATEROLE` |
| Transport | The observed PostgreSQL session used an unencrypted connection |
| Existing extension | `public.btree_gist` 1.9 |
| Ordinary application revision | `public.alembic_version` reported `0008_phase10_reporting` |

Each PostgreSQL case creates a UUID-named schema. SQLAlchemy checks the connected database, exact search path, namespace OID and owner before returning a connection. Alembic records revisions inside the fixture schema. The GiST operator class is schema-qualified so the existing extension stays usable without putting `public` on the test search path. The test application’s database manager and each independent racing session resolve the same fixture schema. Cleanup verifies its identity again and uses restricted drops inside that schema. The installed objects did not require extension creation, database DDL, role changes or grants. [PostgreSQL schema and search path semantics](https://www.postgresql.org/docs/19/ddl-schemas.html).

Online Alembic completed the chain through `0009_phase11_ledger_audit_guard` in an isolated schema. The final connectivity case installed revisions through 0008 in a batch and executed 0009 online. Other cases executed the Alembic-rendered chain inside a fixture transaction to reduce VPS round trips. A final read-only catalog check confirmed the ordinary schema remained on 0008, with no fixture schemas or other sessions for the test account left open. Applying 0009 there is a separate deployment action. The configured role owns the ordinary `payments`, `financial_adjustments` and `audit_logs` tables and has effective UPDATE, DELETE and TRUNCATE rights there. Fixture trigger results therefore cannot establish a least-privilege runtime role or ordinary-schema append-only protection.

## Verification results

The full run collected **118** cases and finished with **117 passed, 0 failed and 1 skipped** in 762.74 seconds. This includes **91 local cases and 26 applicable PostgreSQL cases**. The 25 former configuration skips have live coverage through the updated scenarios. The remaining skip is the restricted-runtime role test. The configured account is the fixture and ordinary-table owner, so this connection cannot demonstrate DDL denial for a separate runtime identity.

| Area | Live result |
|---|---|
| Migration and catalog | Isolated revision 0009, schema-local triggers, reservation foreign keys and primary key, idempotency uniqueness, active occupancy indexes, and an existing GiST operator class verified. |
| Database writes and isolation | Real connections and application readiness passed against generated namespaces. The direct test verified Decimal storage, timezone-aware timestamps, commit and rollback, foreign-key, check, NOT NULL and uniqueness violations, and overlapping GiST allocation rejection. Pool exhaustion was bounded. |
| Reservations and occupancy | Overlapping, adjacent and independent-room reservation races, competing amendments and cancellation, duplicate check-ins, competing transfers, stay extension, checkout and deactivation races passed with persisted-state assertions. Direct inserts verified both active occupancy unique indexes. |
| Staff and session integrity | Bootstrap, granular role permissions, logout/deactivation revocation, concurrent failed-login accounting and last-admin survival passed. Separate runtime-role verification stays blocked. |
| Financial and audit integrity | A keyed concurrent payment produced one receipt. Concurrent refunds, reversals, discounts and checkout settlement passed. Reconciliation and collection totals agreed with independently expected values. Update and delete probes were denied for the protected ledger and audit tables, and a populated receipt remained unchanged after the denied update. |
| Performance | Seven operations completed a bounded three-sample measurement. Median wall latency ranged from 4.20 s for guest search to 10.75 s for reservation creation. Server execution for the three representative read plans ranged from 0.046 ms to 0.094 ms on the measured dataset. |

See [PostgreSQL case results](phase11-postgres-results.md) for each executed or blocked case. The Starlette/httpx deprecation remains in the locked test stack. The full run also exposed a SQLAlchemy 2.1 row-unpacking deprecation in the login throttle; explicit unpacking removes that use. Both affected PostgreSQL authentication cases passed in a targeted rerun without the SQLAlchemy warning.


The [requirements matrix](phase11-verification-matrix.md), [defect register](phase11-defect-register.md), [security assessment](phase11-security-assessment.md) and [performance measurements](phase11-performance.md) provide the supporting evidence.

## Commands and verification limits

| Command | Result |
|---|---|
| `UV_CACHE_DIR=/tmp/stayeasy-uv uv sync --locked` | Passed. |
| `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .` | Passed with the writable uv cache. |
| `uv run pytest -ra -n 3 --tb=short -o junit_family=legacy --junitxml=/tmp/stayeasy-phase11-final-live.xml` | Passed with 117 passing and one restricted-role skip. Temp-only pytest-xdist 3.9.0 was enabled with `PYTHONPATH=/tmp/stayeasy-p11-parallel`. The project lock was unchanged. |
| `uv run pytest -m postgres -k 'advance_booking or constraints_transactions' --tb=short` | Earlier targeted live run passed both tests after seed correction. |
| `uv run pytest -m postgres -k 'staff_granular_permissions or concurrent_first_login_failures' -n 2 --tb=short -ra` | Both live cases passed after the SQLAlchemy row-unpacking correction. |
| `uv run alembic heads`, `uv run alembic upgrade head --sql` | One head at `0009_phase11_ledger_audit_guard`. pglast parsed 455 statements in the ordinary schema preview without applying it. |
| `uv run pre-commit validate-config`, Ruff 0.11.0 lint and format, `uv run --frozen mypy` | Passed. Git-dependent hook operations were deferred. |
| `bandit -r src scripts migrations` | One low-severity string match on the password-reset permission identifier. No scanner errors. The earlier exact-lock OSV batch returned zero matches across 56 registry packages. |

## Remaining release decisions

- Establish and verify separate runtime and migration responsibilities for the ordinary application schema. The observed owner account is too privileged for a restricted runtime, and the observed transport is unencrypted. Both are production release blockers.
- Schedule the ordinary application migration with separate authorization. Revision 0009 was applied only to fixture schemas.
- Approve the room-transfer pricing and checkout settlement rules. Equal-rate transfer, an authorized rate override, extension pricing, outstanding balances and unavailable balances affect different service branches. See the [policy options and implementation points](phase11-postgres-policy.md).
- The performance sample uses synthetic records and a fixed number of API requests. Production peak-load and capacity acceptance remain outside the evidence from this sample.
