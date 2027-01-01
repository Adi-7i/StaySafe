# StayEasy V1.1.1 Postman guide

The collection covers the versioned StayEasy backend and provides separate requests for FastAPI documentation and health aliases. Select a workflow folder for a sequential run. The canonical module folders are for individual exploration because cancellation, completion, refunds and reversals can require different records and starting states.

## 1. Start and check the development API

From the repository root, use the existing environment and database configuration.

```bash
uv run --locked uvicorn stayeasy.main:app --host 127.0.0.1 --port 8000 \
  --no-proxy-headers --no-access-log --reload --reload-dir src
```

```bash
curl --fail --show-error http://127.0.0.1:8000/api/v1/health/live
curl --fail --show-error http://127.0.0.1:8000/api/v1/health/ready
```

Check `uv run alembic current` if you are unsure of the ordinary revision. First provisioning requires `0015_admin_bootstrap` and a private terminal. Run the following command once if the target is still uninitialized. For recovery of an existing administrator, the separate terminal command is `uv run stayeasy admin reset-password`.

```bash
uv run stayeasy admin bootstrap
```

## 2. Import the collection and set up sign-in

1. Open the existing Postman desktop application and choose **Import**. Import the [collection](StayEasy_V1.1.1.postman_collection.json) and [development environment](StayEasy_Development.postman_environment.json). The Postman web app can reach loopback through an already configured Desktop Agent. The Cloud Agent cannot reach your local API. Use an approved local workspace and keep the populated environment private. [Postman Agent documentation](https://learning.postman.com/docs/getting-started/basics/about-postman-agent/)
2. Select **StayEasy Development**. Confirm `base_url=http://127.0.0.1:8000` and `api_prefix=/api/v1`. Keep `execution_mode=development` and `allow_mutations=false` for the ordinary API.
3. Fill `admin_username` with the login email and enter `admin_password` locally. Run **01 — Authentication & Sessions → Sign in as administrator**. The script captures the opaque Bearer token in `admin_access_token` after validating the response. Run **Verify administrator session** or open **A — Read-Only API Smoke Test**. The two public health requests work before login. The authenticated smoke requests skip until a token is available.
4. Sign in as a manager or receptionist with the corresponding local `*_username` and `*_password` variables when available. The matching login and identity requests use separate tokens. The request description lists the actual default roles and permissions. A custom role grant can affect the outcome. Staff creation is an administrator operation on `/api/v1/staff`. To exercise it with synthetic accounts, use the fixture procedure below and run workflow B or the guarded individual staff-creation request.
5. For an individual module request, satisfy its description and inspect its populated path variables and query examples. Creation requests capture their returned IDs. Read-only calls on the ordinary API can also use a locally supplied ID from that environment. Optional filters are disabled until you select them in **Params**. Array filters use one query parameter per value. List pagination uses `limit` and zero-based `offset` where documented.

An administrator provisions staff with `POST /api/v1/staff` and a local administrator Bearer session. The request takes `email`, `full_name`, `password` and a `role` of `manager` or `receptionist`. Give the initial password to the authorized recipient privately. Workflow B supplies disposable credentials and creates both roles through this same request.

The [production environment template](StayEasy_Production.postman_environment.json) starts with a placeholder HTTPS origin. Use it only against an approved deployment. Its production mode blocks automated mutation scenarios. It is suitable for authorized reads and explicitly sent authentication requests. Keep TLS verification enabled.

The [sample data](StayEasy_API_Test_Data.example.json) is a JSON array for **Runner → Data**, with optional reference values and no credentials. The workflows generate their own dates, identifiers and synthetic staff credentials. A data file is optional.

## 3. Start an isolated API for writes

Keep the ordinary API at port 8000 for read-only checks. In another terminal at the checkout root, launch the fixture HTTP server. It uses the configured PostgreSQL database, creates a run-owned schema at the installed migration head, and binds the application to that schema. An existing database owner able to create fixture schemas and the existing `btree_gist` extension are required. The address is loopback and only the run’s fixture identifier is accepted alongside normal API authorization. The runner removes the schema on a normal Ctrl+C shutdown.

```bash
uv run --locked --no-sync python -m scripts.run_postman_fixture
```

1. Enter a new password for the disposable fixture administrator at the hidden prompt. Keep it separate from the ordinary administrator password. When Uvicorn is listening, duplicate the development environment and name it **StayEasy Isolated Fixture**.
2. In that duplicate, set `base_url=http://127.0.0.1:8011`, `api_prefix=/api/v1`, `execution_mode=isolated` and `allow_mutations=true`. Copy the runner’s `fixture_id` and `admin_username`, and enter the disposable password as `admin_password`. Clear any authentication values copied from the ordinary environment.
3. To send individual writes, start with **00 — Health & System → Verify isolated backend and start a synthetic run**, then sign in as fixture administrator. The Runner folders B–F already include these steps. The guard checks the live fixture origin and identifier before guarded requests. A Postman variable does not configure the application database. The fixture server provides the actual isolation, and backend authorization still applies.
4. In Collection Runner, select one workflow and one iteration. Keep its given order. Enable **Stop run if an error occurs** if the setting is available. Select **Run** and inspect failed, skipped and passed assertions. A failed workflow response or missing capture stops subsequent work. Fix the prerequisite and start a clean fixture for a deterministic rerun. Each room workflow uses a distinct fixture floor number, and bookings and receipts are stateful. Avoid rerunning an entire module folder or reusing the same business record for mutually exclusive branches. [Postman Runner scripting](https://learning.postman.com/docs/tests-and-scripts/write-scripts/postman-sandbox-reference/pm-execution/)
5. Use the operating dates generated by the workflow. Room check-in uses the property’s current date in `Asia/Kolkata`, while the canonical future reservation examples use a future date range. The banquet lifecycle uses offset-aware UTC timestamps around the current instant so event start is within the permitted interval. Run that folder in order without long pauses. Canonical banquet booking and finance examples use a separate future interval.

| Runner folder | Sequence and key assertions |
| --- | --- |
| A — Read-Only API Smoke Test | Liveness, PostgreSQL readiness and optional administrator identity, roles and permissions. |
| B — Staff Account Lifecycle | Create disposable manager and receptionist, update the profile, replace roles, check permission and session changes, deactivate and reactivate, reset and change the synthetic password, explicitly revoke sessions and inspect audit records. |
| E2E — Hotel Room Management | Workflow C. Configure inventory, create a guest and reservation, test conflicts and amendments, check in, transfer, record partial and final payment, check out and reconcile. |
| E2E — Banquet Management | Workflow D. Configure the hall and rate, activate the hall, and create the event type and customer. Record a provisional advance, confirm, test overlaps, reschedule, start and complete the event, and verify balance, utilisation and history. |
| E — Security Regression | Separate manager and receptionist sessions exercise allowed reads and denied writes, protected administrator state, malformed IDs, date and pagination validation, revoked sessions and disabled staff. |
| F — Financial Regression | Independently creates room and banquet data for an original payment, exact replay, changed-payload rejection, separate refunds and reversals, charges, discounts, due date, settlement and reconciliation. A separate banquet booking exercises cancellation. |

Amounts are transmitted as decimal strings when supported and compared in integer minor units. Room receipts use `room_payment_id`. Banquet receipts use `banquet_payment_id` from `entry.id`. An eligible receipt must exist before correction. Keep an exact request and the same key for an idempotency replay. F supplies stable replay keys. For a manual retry of a canonical request, set `retry_idempotency_key` to the same key and clear it before sending a different operation or payload. Where the app requires idempotency, the collection sends the documented header automatically.

Banquet completion returns the event lifecycle state with the `financial_settlement` field at its default `unknown` value. The booking detail enriches settlement for an authorized caller, and the balance endpoint returns the authoritative ledger balance. Workflow D asserts `completed` on the completion response and checks settlement separately on those reads.

## 4. Troubleshoot and finish

| Symptom | What to check |
| --- | --- |
| Connection refused or incorrect base URL | Confirm Uvicorn is running and the selected environment uses the actual address and `/api/v1` prefix. Use port 8011 for the temporary fixture. The development root opens Swagger. |
| HTTP 401 or invalid session | Check the selected role, token and credentials. Sign in again after password, account status or role changes, logout or revocation. The API has no refresh-token flow. |
| HTTP 403 | Check the request’s required role and grants. Staff provisioning requires an administrator. Financial corrections can require a manager or administrator. An isolate-proof rejection means the fixture identifier or port does not match. |
| HTTP 404 | Check the API prefix, path, scoped ID and chosen environment. A newly migrated fixture also needs property and inventory setup for connected business resources. |
| HTTP 409 | Check for a booking conflict, unsupported lifecycle transition, unsettled account, duplicate business key or idempotency key reused with a changed payload. Read `error.code` for the actual cause. |
| HTTP 422 | Inspect `error.details` for the affected fields. Verify UUIDs, date bounds, pagination, monetary precision and required headers. |
| HTTP 500 or 503 | Check readiness and the backend log entry for the response’s `X-Correlation-ID`. Confirm the intended database revision and capacity. Keep credentials and full response traffic out of shared logs. |
| Missing variable or skipped request | Verify environment selection, run the isolated fixture check and sign in with the required role. Run the creation request that captures the needed ID. Runner may skip A's authenticated requests without a token. |
| Pending migrations | Compare `uv run alembic current` and `uv run alembic heads`. Follow the existing approved migration procedure for the target. Collection requests do not migrate the database. |
| Financial replay differs | Compare the actor, target, body and original `Idempotency-Key`. Preserve an exact retry instead of issuing another receipt. Inspect original and correction records using the separate room and banquet history endpoints. |

Inspect failed assertions by request name and note the exact response status and error code. Use the role-specific logout request to revoke used sessions. Clear local password, token and fixture ID values before exporting anything. Use Ctrl+C for the fixture server and confirm normal shutdown. The workflow leaves the ordinary schema and its financial history alone.

## Verification record

The JSON exports passed structural checks and the official Postman v2.1 collection schema. Contract validation matched all 184 versioned operations and checked 167 positive request body examples, role and variable references, and workflow ordering. The pre-request and response scripts parsed with Node.js. [Postman v2.1 schema](https://schema.postman.com/collection/json/v2.1.0/draft-07/collection.json)

All six ordered workflows passed through HTTP using a local verification harness. It evaluated the exported scripts with local Postman API adapters. The ordinary server was exercised only for read-only health, documentation and an unauthenticated denial. Mutating workflows ran against isolated PostgreSQL fixture schemas, which were removed afterward. The final evidence covers 194 distinct request scenarios across 76 versioned operations and separately validates 281 observed response bodies against the collected schemas. Native Postman Collection Runner execution remains pending.

[API coverage matrix](API_Coverage_Matrix.md) · [StayEasy startup guide](../startup.md) · [Current OpenAPI contract](../docs/openapi.json)
