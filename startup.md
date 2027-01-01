# StayEasy setup and operations

Run project commands from the checkout root, where `pyproject.toml` and `uv.lock` live. Sections 1–8 prepare a new checkout, 9 is one-time account provisioning, 10 is operator recovery, and 16 is the repeatable startup procedure. The verification notes refer to the A05 exercise on Ubuntu with the existing remote PostgreSQL service.

> **Current development database.** Alembic upgraded `StaySafe.public` from `0008_phase10_reporting` to `0015_admin_bootstrap`. The owner waived backup and restore verification for this cutover after confirming development use. Preflight found no application or customer records and no conflicting transactions. The existing `.env` connections and database account were used. Production still requires verified PostgreSQL TLS, separate restricted serving and migration roles, and tested backup and recovery. Phase 12 remains on standby.

## Contents

1. [System requirements](#01-system-requirements)
2. [Clone the repository](#02-clone-the-repository)
3. [Install uv and Python](#03-install-uv-and-python)
4. [Create the virtual environment](#04-create-the-virtual-environment)
5. [Install locked dependencies](#05-install-locked-dependencies)
6. [Configure the environment](#06-configure-the-environment)
7. [Verify remote PostgreSQL](#07-verify-remote-postgresql)
8. [Review and apply migrations](#08-review-and-apply-migrations)
9. [Create the first administrator](#09-create-the-first-administrator)
10. [Recover the administrator password](#10-recover-the-administrator-password)
11. [Start the development server](#11-start-the-development-server)
12. [Sign in and create staff](#12-sign-in-and-create-staff)
13. [Room, banquet and staff workflows](#13-room-banquet-and-staff-workflows)
14. [Testing and quality checks](#14-testing-and-quality-checks)
15. [Production-compatible runtime](#15-production-compatible-runtime)
16. [Routine startup](#16-routine-startup)
17. [Update the backend](#17-update-the-backend)
18. [Troubleshooting](#18-troubleshooting)
19. [Command reference](#19-command-reference)
20. [Completion checklists](#20-completion-checklists)

## 01 System requirements

A05 used Ubuntu 26.04.1 LTS, Git 2.53.0, uv 0.14.0 and project Python 3.13.18. Use Ubuntu's system Python for operating-system tools and a uv-managed Python 3.13 for StayEasy. Allow disk space for the checkout, uv cache and virtual environment. Integration tests need network access to the existing PostgreSQL host and available database connection slots. A production memory and connection budget remains a Phase 12 decision.

In any terminal, check OS and tools. On a fresh Ubuntu workstation with permission to install packages, the standard package recipe below supplies Git, HTTPS downloads and CA certificates. Package installation was documented from the Ubuntu workflow and the A05 workstation already had these tools. An approved DBA host may need a PostgreSQL client compatible with the server for backup and restore. The application uses psycopg and requires no local PostgreSQL server.

```bash
cat /etc/os-release
git --version
curl --version
sudo apt update
sudo apt install git curl ca-certificates
```

## 02 Clone the repository

From the parent directory for the checkout, use approved private GitHub access. The URL matches the existing checkout. Private authentication and a fresh clone were outside the A05 verification. Keep tokens in the approved credential helper.

```bash
git clone https://github.com/Adi-7i/StaySafe.git
cd StaySafe
test -f pyproject.toml && test -f uv.lock
```

Once both files are present, install or verify uv. If GitHub denies access, have the repo owner verify your account access and repository URL.

## 03 Install uv and Python

If uv is absent, use the [official uv installation procedure](https://docs.astral.sh/uv/getting-started/installation/). The standalone installer was documented but not executed in A05. Download it, inspect it locally and run it only after review. Open a new shell or follow the installer's PATH instructions.

```bash
curl --fail --silent --show-error --location https://astral.sh/uv/install.sh --output /tmp/stayeasy-uv-install.sh
less /tmp/stayeasy-uv-install.sh
sh /tmp/stayeasy-uv-install.sh
```

From the checkout root, select 3.13. The install and lookup below were exercised. A successful lookup prints the managed interpreter path.

```bash
uv --version
uv python install 3.13
uv python find 3.13
```

## 04 Create the virtual environment

On a new checkout, create `.venv` with the managed interpreter. `uv run` selects the project environment and does not need shell activation. If an environment exists, verify the version before replacing or repairing it. This step affects the local environment only.

```bash
uv venv --python 3.13
.venv/bin/python --version
```

## 05 Install locked dependencies

`pyproject.toml` declares dependencies and development tooling. `uv.lock` records the reviewed resolution. Both synchronization modes passed in clean environments. Choose the mode for the checkout. Full development uses the default dev group, and the production-compatible runtime uses `--no-dev`. An offline install requires a complete local download cache and an available interpreter.

```bash
uv sync --locked
uv sync --locked --no-dev
uv run --locked python --version
```

A lock mismatch calls for the matching checkout or a reviewed lock change. Once synchronization succeeds, configure the service.

## 06 Configure the environment

Create `.env` only if it is absent and restrict it to its owner. Use the approved secret source and keep `.env` out of Git. Process environment values can override the file. Restart processes after changes. The default application display name is StayEasy API, the API prefix is `/api/v1`, and the package version comes from `pyproject.toml`.

```bash
test -f .env || (umask 077; cp .env.example .env)
chmod 600 .env
```

Each variable below uses the `STAYEASY_` prefix. The development column shows a default or safe example. For the authorized development installation, retain the existing `.env` and approved database account. In production, scope the serving, migration and account-operator environments separately.

| Variable suffix | Purpose | Development | Production and security |
| --- | --- | --- | --- |
| `ENV` | Environment | `development` | `production` for serving |
| `DEBUG` | Debug responses | `false` | Must be `false` |
| `APP_NAME` | Display name | `StayEasy API` | Optional |
| `API_V1_PREFIX` | Versioned route prefix | `/api/v1` | Change only with client coordination |
| `LOG_LEVEL` | Minimum log level | `INFO` | Apply approved log retention and access |
| `LOG_JSON` | Structured logs | `true` | Keep structured logs |
| `DOCS_ENABLED` | Swagger, ReDoc and schema | Unset enables development docs | Unset disables production docs |
| `ALLOWED_HOSTS` | Comma-separated trusted hostnames | Optional | Explicit names required, such as `api.example.invalid` |
| `CORS_ORIGINS` | Comma-separated browser origins | Empty | List only approved HTTPS origins |
| `CORS_ALLOW_CREDENTIALS` | Browser credential allowance | `true` | Wildcard origins are rejected with credentials |
| `TRUST_PROXY_HEADERS` | Process trusted forwarded headers | `false` | Enable only for an approved proxy chain |
| `TRUSTED_PROXY_IPS` | Comma-separated approved proxy peers | Empty | Required when trusting proxy headers |
| `DATABASE_BOOTSTRAP_URL` | Legacy database provisioning configuration | Leave blank | Forbidden in the production runtime |
| `DATABASE_URL` | PostgreSQL URL used by the app and the administrator CLI | Needed for readiness and database workflows | Use the restricted serving role for the app and the approved credential in the separate operator environment, both with verified TLS |
| `DATABASE_MIGRATION_URL` | Alembic operator PostgreSQL URL | Needed for existing-schema migrations | Keep out of the serving process |
| `TEST_DATABASE_URL` | Legacy dedicated-test URL | Leave blank for isolated fixtures | Leave blank |
| `TEST_DATABASE_MIGRATION_URL` | Legacy dedicated-test migration URL | Leave blank for isolated fixtures | Leave blank |
| `DB_ECHO` | SQL echo | `false` | Must be `false` |
| `DB_SSLMODE` | Default client TLS mode | Prefer `verify-full` with the approved CA. Use a verified secure path before transferring sensitive data | Effective mode must be `verify-full` |
| `DB_POOL_SIZE` | Persistent pool per process | `5` | Budget against usable PostgreSQL slots |
| `DB_MAX_OVERFLOW` | Extra connections per process | `10` | Budget it together with pool size and worker count |
| `DB_POOL_TIMEOUT` | Checkout timeout in seconds | `10` | Coordinate with the request time budget |
| `DB_POOL_RECYCLE` | Pool connection age in seconds | `1800` | Coordinate with infrastructure limits |
| `DB_CONNECT_TIMEOUT` | Connection timeout in seconds | `5` | Set for the verified network |
| `DB_STATEMENT_TIMEOUT_MS` | Statement timeout in milliseconds | `3000` | Confirm the approved query budget |
| `DEV_DATABASE_NAME` | Expected ordinary database for dev and test fixtures | Set to the approved name, `StaySafe` here | Keep operator target expectations explicit |
| `TEST_DATABASE_NAME` | Legacy test name and separation check | `stayeasy_test` | Keep distinct from the ordinary name |
| `HOTEL_TIMEZONE` | Property's local report and schedule zone | `UTC` | Set the approved IANA zone, such as `Asia/Kolkata` |
| `DEFAULT_CURRENCY` | Default operating currency | `INR` | Use the approved currency |
| `SESSION_TTL_MINUTES` | Lifetime of a new session | `480` | Apply the approved session policy |
| `ALLOW_MULTI_ROOM_BOOKINGS` | Enables optional multi-room booking | `false` | Enable only with business approval |
| `ARGON2_TIME_COST` | Password hashing time cost | `3` | Review against the authentication budget |
| `ARGON2_MEMORY_COST_KIB` | Hashing memory cost in KiB | `65536` | Account for concurrent authentication |
| `ARGON2_PARALLELISM` | Hashing parallelism | `4` | Review CPU use under load |
| `PASSWORD_MIN_LENGTH` | Minimum accepted password length | `12` | Apply approved limits |
| `PASSWORD_MAX_LENGTH` | Maximum accepted password length | `256` | Apply approved limits |
| `LOGIN_MAX_ATTEMPTS` | Failed-attempt threshold | `5` | Preserve account throttling |
| `LOGIN_WINDOW_MINUTES` | Attempt window | `15` | Apply approved limits |
| `LOGIN_THROTTLE_MINUTES` | Throttle period | `15` | Apply approved limits |

## 07 Verify remote PostgreSQL

Keep the PostgreSQL URLs already configured in `.env` for this development installation. `DATABASE_URL` serves the app and administrator CLI. `DATABASE_MIGRATION_URL` selects the Alembic connection, and both may use the current authorized development account. For a TLS-enabled endpoint, a safe example format is `postgresql+psycopg://USER:ENCODED_PASSWORD@db.example.invalid:5432/DATABASE?sslmode=verify-full`. Provision the trusted CA through the approved secret mechanism. `sslmode=verify-full` enforces certificate and hostname verification. Run identity checks through an approved read-only client for each configured connection. [PostgreSQL TLS documentation](https://www.postgresql.org/docs/current/libpq-ssl.html)

```sql
SELECT current_database(), current_user, current_schemas(false);
SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid();
```

Confirm `StaySafe.public`, the effective privileges and the existing `btree_gist` extension. Review aggregate row counts and writer activity. If any live production or customer data is present, pause and confirm how the database may be used with the owner. Keep actual URLs out of command lines and logs. Use the same configured remote database for approved synthetic test schemas, as described in section 14. For production, also verify the restricted serving role, independent migration role, protected-history grants and TLS on both connections.

## 08 Review and apply migrations

From the root with the authorized migration environment loaded, inspect the current ordinary revision and the locked migration chain. The default Alembic target is the configured ordinary schema. The offline SQL command reviews the previously applied range without connecting or writing.

```bash
uv run --locked alembic current
uv run --locked alembic heads
uv run --locked alembic history
uv run --locked alembic history -r 0008_phase10_reporting:head
uv run --locked alembic upgrade 0008_phase10_reporting:0015_admin_bootstrap --sql
```

> **Future schema changes.** Verify the intended target, confirm writer drain and record source integrity evidence. Require a secure pre-migration backup and tested restore unless the owner explicitly authorizes a development-only exception. Production requires both.

The VPS operator procedure records the earlier backup, restore and SSH workflow for source revision `0008_phase10_reporting`. [VPS backup, restore and tunnel commands](docs/V1.1_Backup_and_Recovery_Plan.md#staysafe-development-vps-procedure)

These are the commands used for the completed upgrade. For the current installation, `current` already reports the head. Run an upgrade only for a pending authorized range.

```bash
uv run --locked alembic upgrade 0015_admin_bootstrap
uv run --locked alembic current
uv run --locked alembic heads
```

Expect `0015_admin_bootstrap (head)`. Check schema constraints, preserved records and balances, audit history and readiness before resuming writers. If migration fails, keep writers paused, verify the committed revision and integrity, and coordinate recovery with the database operator. The migration report records rehearsal coverage and the live gate. [Migration report](docs/V1.1.1_Database_Migration_Report.md)

## 09 Create the first administrator

The upgraded development schema passed the read-only bootstrap preflight. The administrator slot is available for the owner. Use a secure interactive terminal in the checkout. This development installation uses the existing `STAYEASY_DATABASE_URL` from `.env`. The CLI checks the target, required privileges and durable initialization state.

```bash
uv run stayeasy admin bootstrap
```

The following example uses fictional identity information. Bracketed password descriptions represent hidden prompts.

```text
StayEasy Administrator Provisioning
Configuration, database, revision and privileges verified.
Target development database 'StaySafe', schema 'public'.
Administrator slot available.
Assigned role: admin
Email: initial@example.invalid
Full name: Initial Operator
Password: [hidden input]
Confirm password: [hidden input]
Confirm administrator creation? [y/N]: y
Administrator created successfully. Status: ACTIVE.
```

Verify the printed target before confirming. Choose a unique password meeting the configured length and CLI policy. Success returns 0 and saves the account, role, initialization record and audit atomically. A confirmation mismatch lets you start the workflow again. Exit 7 requires migration review, and 9 or 10 means the administrator slot is already used. If login is the issue after initialization, use recovery for the existing administrator. Disabled accounts require approved incident handling. [Operator guide and exit codes](docs/V1.1.1_Admin_Bootstrap_Operator_Guide.md)

The registered command was verified in an isolated schema on the same database with hidden input, an Argon2id password hash, the administrator role, a successful API login, and a durable marker and audit entry. A second invocation returned exit 10. The demonstration schema was removed.

## 10 Recover the administrator password

An authorized terminal operator can select a previously initialized administrator by exact UUID or login email. Verify environment, database, schema, account identifier and status before entering and confirming the hidden password.

```bash
uv run stayeasy admin reset-password
```

Successful output reports `Administrator password recovered. Sessions revoked: N.` and returns 0. Recovery replaces the credential and revokes existing sessions in one transaction. Account status, roles and historical identity remain as recorded. The isolated demonstration verified that the prior token and password were rejected, the replacement password worked, and the audit recorded the revocation. If the CLI reports an inconsistent initialization, a failed target lookup or a disabled account requiring access, use the authorized operator escalation path. [Recovery guide and exit codes](docs/V1.1.1_Admin_Recovery_Operator_Guide.md)

## 11 Start the development server

Use development settings and an approved database connection. The verified command runs from the root and reloads Python changes in `src`. App events go to the terminal as configured. Ctrl+C stops the server gracefully.

```bash
uv run --locked uvicorn stayeasy.main:app --host 127.0.0.1 --port 8000 \
  --no-proxy-headers --no-access-log --reload --reload-dir src
```

Open `http://127.0.0.1:8000/` in your browser. With documentation enabled, it redirects to Swagger UI at `/docs`. From a second terminal, check the service and documentation.

```bash
curl --fail --show-error http://127.0.0.1:8000/api/v1/health/live
curl --fail --show-error http://127.0.0.1:8000/api/v1/health/ready
curl --fail --show-error --output /dev/null http://127.0.0.1:8000/docs
curl --fail --show-error --output /dev/null http://127.0.0.1:8000/redoc
curl --fail --show-error --output /dev/null http://127.0.0.1:8000/openapi.json
```

Liveness confirms that the app responds. Readiness confirms database connectivity, while section 8 verifies migration compatibility. Root aliases `/health/live` and `/health/ready` are also available. A05 exercised startup on a spare loopback port. Stop at section 18 if readiness fails.

### Check the API in Postman

1. With liveness and readiness passing, import the [collection](postman/StayEasy_V1.1.1.postman_collection.json) and [development environment](postman/StayEasy_Development.postman_environment.json) into the existing Postman client.
2. Select **StayEasy Development** and verify `http://127.0.0.1:8000` and `/api/v1`. Run **A — Read-Only API Smoke Test**. For the authenticated requests, complete section 9 if needed, then enter the credentials locally and send **Sign in as administrator**.
3. For account, room, banquet, security and payment workflows that write data, start and verify the isolated server described in the [Postman usage guide](postman/POSTMAN_GUIDE.md). Run one ordered workflow at a time and clear local credentials afterward.

## 12 Sign in and create staff

After both health checks succeed, open Swagger at `http://127.0.0.1:8000/docs` when docs are enabled. Use an approved client to submit `POST /api/v1/auth/login` and put the returned session token in the `Authorization: Bearer` header for `GET /api/v1/auth/me`. Verify the account, role and effective permissions. The following bodies show the implemented fields. Replace placeholders only in the secure client.

```json
{"email":"initial@example.invalid","password":"<enter privately>"}
```

```json
{"email":"manager@example.invalid","full_name":"Example Manager","password":"<enter privately>","role":"manager"}
```

Send the second body to `POST /api/v1/staff` as the administrator. Use the corresponding approved `receptionist` role for the front-desk account. Give each staff member their initial credential through the approved private channel, and verify that each can sign in and exercise only the approved routes. [API contract](docs/openapi.json) · [Account permission matrix](docs/V1.1.1_Account_Permission_Matrix.md)

## 13 Room, banquet and staff workflows

All paths below use the default `/api/v1` prefix. Check the OpenAPI contract for required permissions, fields and status preconditions.

- **Rooms.** Configure `/property`, room types and `/rooms`. Read `/availability/rooms`, create or match a guest in `/guests`, then create and confirm the reservation. Use `/bookings/{booking_id}/check-in`, the supported `change-room` action when transferring, and the booking payment and balance routes. Use `check-out` when permitted and reconcile the balance and receipts through the booking and collections or outstanding-balance reports. Multi-room booking requires the approved configuration.
- **Banquet.** Configure `/banquet/halls` with layouts, rates, operating hours, maintenance and closures. Check `/banquet/availability` with setup and cleanup buffers. Match or create a customer via `/banquet/customers`, create a provisional booking, then confirm it to secure capacity. Record approved advances or partial payments and agreed charges on the booking. Use its reschedule, extend or change-hall action when needed. Start and complete the event with the dedicated actions. Review remaining balance, authorised corrections and receipt history, then use `/banquet/calendar` and the banquet reports.
- **Staff.** Use `POST /staff` for account creation and `PATCH /staff/{staff_id}` for supported profile edits. Use the dedicated `roles`, `deactivate`, `activate`, `reset-password` and `revoke-sessions` actions for account changes. Protected changes revoke affected sessions according to the account contract. Verify fresh sign-in after reactivation and share credentials through the approved private channel.

[API integration guide](docs/V1.1_API_Integration_Guide.md)

## 14 Testing and quality checks

Use the locked dev environment. Run unit and HTTP tests locally. PostgreSQL tests need the configured remote endpoint, `btree_gist`, synthetic-only records, and approval for the fixture owner to create unique schemas in the existing database. The test harness guards database identity and schema ownership before setup and teardown. Run shared database suites with controlled concurrency to leave room for ordinary connections.

```bash
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy .
uv run --locked pre-commit run --all-files
uv run --locked python scripts/export_openapi.py --check
uv run --locked pytest -m 'not postgres'
uv run --locked pytest -m postgres
uv run --locked pytest -m postgres -k 'concurrent or race or compet or simultaneous'
uv run --locked pytest
```

A zero exit status confirms the selected check. Review any skipped cases and database cleanup. For an intentional API contract change, use `uv run --locked python scripts/export_openapi.py` to rewrite the checked-in schema before running the export check. [A05 results and verification limits](docs/V1.1.1_Final_Regression_Report.md)

## 15 Production-compatible runtime

Use a dedicated environment synchronized with `uv sync --locked --no-dev`. Set production config, explicit hostnames, least-privilege runtime credentials and verified PostgreSQL TLS. Complete the approved schema upgrade and terminal provisioning with distinct operator access. Keep docs and debug off. Use the application's structured logs with supervised collection.

```bash
uv run --locked --no-dev uvicorn stayeasy.main:app --host 127.0.0.1 --port 8000 \
  --no-proxy-headers --no-access-log --workers 1 --timeout-graceful-shutdown 30
```

Wait for the application startup message, then check liveness and readiness using an allowed Host in the probe. Drain traffic and send SIGTERM through the approved supervisor for a graceful stop. A05 verified this runtime shape, liveness, disabled docs and shutdown in a runtime-only loopback environment. The test intentionally left database access unconfigured and readiness returned 503. Live HTTPS ingress, proxy trust, process supervision, approved worker and timeout sizing, and external monitoring are pending Phase 12. [Phase 12 preparation](docs/Phase_12_Preparation_Checklist.md)

## 16 Routine startup

Enter the existing checkout and review the approved environment. Run `uv sync --locked` if dependencies changed and `uv run --locked alembic -x target=dev current` from the operator environment if the revision is uncertain. Start the applicable server from section 11 or 15, then check health. Routine startup uses the existing interpreter, virtual environment, database and administrator. Alembic and account writes are explicit operator actions.

## 17 Update the backend

From the checkout, run `git status --short` and `git fetch origin`. Review the intended commits, environment template and migrations before an approved `git pull --ff-only` on the correct branch. Synchronize the locked environment and run section 14 checks. Stop on local changes that conflict with the update or if the branch cannot fast-forward.

For a code-only update, confirm schema compatibility before restarting and probing health. For a schema change, review the exact range, verify backup recoverability, confirm authorization, pause and drain writers, and follow section 8. Reconcile room and banquet records, balances, audit history and administrator state, then carry out approved smoke checks. Keep the write pause on failure and use the approved retry, forward-fix or restore decision after verifying the committed revision.

## 18 Troubleshooting

| Symptom | Safe check and resolution | Escalate when |
| --- | --- | --- |
| uv missing or Python unavailable | Run `uv --version` and `uv python find 3.13`. Verify PATH and managed Python installation | Downloads are restricted or 3.13 is unavailable for the host |
| Wrong Python or damaged virtual environment | Run `uv run --locked python --version` from the root. Confirm the interpreter and repair the checkout's environment | uv selects an unexpected external environment |
| Lock or sync fails | Run `git status --short`, confirm the right checkout, review the lock or network error | A dependency change or approved registry access is required |
| Missing or invalid settings | Confirm `.env` is present and mode 600. Compare setting names to `.env.example` without printing secrets | The approved secrets or target values are unavailable |
| PostgreSQL timeout or DNS failure | Verify the approved host resolves and the route is reachable from the app network | Connection is refused or the network route needs changes |
| PostgreSQL TLS failure | Check CA trust, endpoint hostname and negotiated TLS in section 7 | The certificate, server settings or trust chain need DBA intervention |
| Database auth or privilege failure | Verify approved role and target with the DBA and compare effective grants | Role rotation, privilege changes or ownership review is needed |
| Revision mismatch or pending upgrade | Compare Alembic `current`, `heads` and `history` | Source revision differs from the approved range or any gate remains open |
| Bootstrap reports an initialized admin | Check the CLI outcome and authorized initialization history. Use recovery for eligible existing access | All administrators are inactive or records are inconsistent |
| Bootstrap fails or passwords mismatch | Verify preflight and hidden input; rerun after correcting a mismatch. Investigate transaction errors before retry | Target, revision, permissions or commit result are uncertain |
| Recovery fails | Verify the exact approved administrator and target database. Check exit code in the operator guide | Identity history or account status needs incident handling |
| Staff login rejected, session revoked or account inactive | Confirm the account and status through the admin interface. Sign in again when eligible | An approved activation or authorized password reset is required |
| Port in use or Uvicorn fails to start | Check the listener with `ss -ltn`. Check the root, settings and environment and use an approved free port | An existing deployment owns the listener |
| Readiness returns 503 | Check sanitized logs, database reachability, authentication and shared connection slots | The approved connection fails or the service reports slot exhaustion |
| Test schema permission or cleanup failure | Confirm intended owner, target, extension and run-owned schema. Retain fixture identity for DBA reconciliation | Fixture ownership or provenance cannot be independently verified |

## 19 Command reference

| Task | Command or section |
| --- | --- |
| Checkout and environment template | `git clone https://github.com/Adi-7i/StaySafe.git` and section 6 |
| Python and environment | `uv python install 3.13`, `uv python find 3.13`, `uv venv --python 3.13` |
| Locked dependencies | `uv sync --locked` or `uv sync --locked --no-dev` |
| Database and revision | Section 7 identity and TLS queries, `uv run --locked alembic -x target=dev current` |
| Review and migrate | `uv run --locked alembic heads`, `uv run --locked alembic history`, section 8 gate and approved command |
| First administrator | `uv run stayeasy admin bootstrap` |
| Administrator recovery | `uv run stayeasy admin reset-password` |
| App runtime | Section 11 development and section 15 production commands |
| Tests and quality | Section 14 commands |
| API schema | `uv run --locked python scripts/export_openapi.py --check` |
| Routine operations | Section 16 startup and section 17 update |

## 20 Completion checklists

**First-time developer setup**

- [ ] Checkout, managed Python 3.13, uv, virtual environment and locked dependencies verified.
- [ ] Approved environment and remote database access verified.
- [ ] Required migrations applied through the authorized database procedure.
- [ ] First administrator manually provisioned where applicable.
- [ ] Development server, liveness and readiness verified.

**Existing installation**

- [ ] Configuration and locked dependencies verified.
- [ ] Database reachable and revision compatible.
- [ ] Server started and both health checks pass.

**Production readiness**

- [ ] Production config, secrets, verified database TLS and restricted runtime grants approved.
- [ ] Backup restore tested, writers drained and approved upgrade completed.
- [ ] Runtime, post-migration data checks, health and staff access verified.
- [ ] HTTPS ingress, supervision, monitoring, sizing and all outstanding release items approved in Phase 12.
