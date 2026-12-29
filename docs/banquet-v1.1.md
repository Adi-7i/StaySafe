# StayEasy V1.1 banquet management

## B01 backend assessment

The existing backend is a Python 3.13 FastAPI modular monolith under `src/stayeasy`. The versioned router is assembled in `api/v1/router.py`, the application lifespan defers database connections, and `db_models.py` imports the shared SQLAlchemy metadata for Alembic. Modules expose typed schemas, routers and synchronous services. The locked environment keeps PostgreSQL, psycopg 3, Alembic, pytest, Ruff, Mypy and the existing pre-commit configuration.

| Area | Integration |
| --- | --- |
| Authentication and RBAC | The bearer dependency resolves live staff sessions, role permissions and per-user overrides. Banquet uses dedicated permission codes and additive migration seeding. |
| Property, floors and rooms | Reuse the singleton `Hotel` and support an optional same-property `Floor`. Room types, room states and room rates continue to belong to the room domain. |
| Guests | Reuse person-level `Guest` identities for individual customers and named booking contacts in B04. Stay and room assignment data already lives on separate entities. |
| Reservations, availability and stays | The existing allocation exclusion uses room IDs and date ranges. Banquet needs hall IDs and timestamp ranges. Occupants and stay lifecycle remain room concepts. |
| Payments | Room receipts and adjustments require a room booking and may reference a stay. Room charge snapshots are stored on bookings and allocations. Payments are append-only receipts and linked refund or reversal records. |
| Transactions, logging and audit | Reuse the shared session and unit of work, correlation middleware, safe error envelopes and append-only `audit_logs` table. Audit targets and snapshots can identify banquet entities. |
| Regression coverage | The suite includes auth and permissions, room inventory, guests, reservation and stay concurrency, financial idempotency, append-only ledgers, and dashboard/reporting. Live fixtures validate their database, namespace and ownership before handing out connections. |

The main integration points are the [versioned router](../src/stayeasy/api/v1/router.py), [database session and unit of work](../src/stayeasy/core/database.py), [ORM model registry](../src/stayeasy/db_models.py), [live staff authorization](../src/stayeasy/modules/accounts/service.py), and [audit writer](../src/stayeasy/modules/audit/service.py).

The repository started with one Alembic head at `0009_phase11_ledger_audit_guard`. A read-only VPS check returned ordinary revision `0008_phase10_reporting`. Revision 0009 creates the statement-level update, delete and truncate guards for room receipts, financial adjustments and the shared audit table. The banquet revision must follow it.

### Starting environment and ordinary schema

| Check | Observed result |
| --- | --- |
| Toolchain and lock | Python 3.13.18 and uv 0.14.0. Locked sync resolved 57 packages and checked 55 installed packages. |
| Initial local checks | Ruff lint and format passed. Mypy checked 111 source files. The original suite collected 119 tests. |
| Application startup and OpenAPI | The original suite exercises the lazy lifespan, versioned liveness route and OpenAPI contract. |
| Remote catalog | PostgreSQL 19.0 on the existing `StaySafe` database, with `btree_gist` 1.9. The ordinary schema was at `0008_phase10_reporting`. |
| Runtime and migration identities | Both configured URLs used the same database identity. That identity owns the ordinary audit table and has effective UPDATE, DELETE and TRUNCATE rights. |
| Transport | The server reported TLS off. The observed session used neither TLS nor GSS encryption. |
| Ordinary audit guard | The ordinary shared audit table lacked the revision 0009 guard. |

The baseline suite ran from a snapshot of the starting source and migration tree, using the same locked environment and existing configured PostgreSQL database. All test writes went to run-owned schemas.

The full baseline collected 119 cases. Pytest reported **117 passed, one failed, one skipped and four additional teardown errors** in 29 minutes 15 seconds. The checkout and transfer race returned 200 for checkout and 503 for transfer. The four teardown errors followed passing test bodies in the advance booking and settlement, walk-in and transfer, cancellation and financial history, and bounded performance cases. PostgreSQL closed the catalog connection before the old fixture could drop each schema. The role check skipped because both configured accounts use the same identity. A focused rerun of the checkout and transfer race on the starting source passed. Guarded cleanup removed all four baseline schemas identified by the teardown traces.

### B04 customer strategy

`Guest` represents a person. A name is required, contact details are optional and can be shared by distinct people. The internal normalized phone and duplicate detection assist search without merging people based on phone or email. Identification data is optional and managed under separate sensitive and identity permissions, with masked identification references. B04 should leave that data outside banquet responses and audit snapshots.

Use the existing person ID for an individual customer or an organizational booking contact. Add a property-scoped organization for bookings made by an organization, with a primary person contact and optional alternate person contacts. Preserve the authorized booking contact details as booking snapshots for operational history. Use same-property references, permissions appropriate to banquet staff, and explicit rules for archived contacts and contact edits. Organizations and person-to-organization relationships are new B04 records.

### B05 financial strategy

Use a dedicated banquet ledger with an explicit, required banquet booking foreign key and append-only receipt and adjustment records. Use the chosen currency and agreed rate and charge snapshots from that booking. Keep receipts, discounts and adjustments separate from the charge and use explicit links back to the original receipt for refunds and reversals. Reuse rounding and Decimal primitives, signed-balance arithmetic after confirming its inputs, and the shared audit writer with banquet-specific target types.

The current idempotency records enforce uniqueness on `(scope, key)` and store a request hash and result. The room service uses operation-specific scopes and binds the request hash and recovery to a room booking or receipt. B05 can reuse the generic storage and hash matching with banquet operation scopes and the banquet booking and receipt identifiers in the canonical payload. Validate references against the banquet ledger before returning a replay. Serialize financial mutations on the banquet booking and install append-only guards on the new ledger. Settle refunds and reversals under approved banquet policies.

### B03 scheduling design

Use a banquet booking and a separate hall allocation. One hall per booking is the proposed initial direction. Store timezone-aware event start and end, the property IANA timezone used to interpret local input, and buffer snapshots. Store or generate the effective interval from start minus setup and end plus cleanup. Use a half-open `tstzrange` so adjacent effective intervals can meet. Validate local time offsets around daylight-saving transitions and accept overnight and multi-day intervals without splitting at midnight.

Represent dated maintenance blocks in the same allocation relation with an explicit kind and ownership, so one exclusion constraint protects events against maintenance as well as other events. Use GiST exclusion with hall ID equality and effective interval overlap for only the allocation states that block time. The existing `btree_gist` extension supports GiST equality for UUIDs. The live catalog reported version 1.9. The room migration already schema-qualifies its operator class in isolated tests. Reuse that pattern and validate prerequisites with the migrator before running B03 migrations. Keep the allocation's ownership references and row checks explicit. [PostgreSQL range constraints](https://www.postgresql.org/docs/current/rangetypes.html), [btree_gist operator classes and privileges](https://www.postgresql.org/docs/current/btree-gist.html).

Confirmation, rescheduling, hall changes and extensions should update the allocation in the same transaction as booking state and history. Lock relevant hall rows in a consistent order and let the exclusion constraint resolve races. Decide how deactivation or immediate operational maintenance interacts with future confirmed events before exposing booking writes. B02 hall lifecycle methods are the integration points for those checks.

### Proposed booking relationships

```mermaid
erDiagram
    HOTELS ||--o{ BANQUET_BOOKINGS : owns
    EVENT_TYPES o|--o{ BANQUET_BOOKINGS : categorizes
    GUESTS ||--o{ BANQUET_BOOKINGS : primary_contact
    ORGANIZATIONS o|--o{ BANQUET_BOOKINGS : customer
    BANQUET_BOOKINGS ||--o{ BANQUET_BOOKING_CONTACTS : includes
    GUESTS ||--o{ BANQUET_BOOKING_CONTACTS : identifies
    BANQUET_HALLS ||--o{ BANQUET_ALLOCATIONS : schedules
    BANQUET_BOOKINGS o|--o{ BANQUET_ALLOCATIONS : allocates
    BANQUET_BOOKINGS ||--o{ BANQUET_LEDGER_ENTRIES : accounts_for
```

A booking can retain earlier allocations for history. A maintenance allocation has its own kind and hall ownership. Each booking stores its agreed commercial terms and contact snapshots at confirmation or the approved revision point.

### Business decision register

| Decision | Status and proposed direction |
| --- | --- |
| Hourly, session and full-day pricing | B02 stores all three bases. Decide later how each is selected and calculated. |
| Minimum chargeable duration and rounding | Pending for B03/B04 pricing. |
| Session boundaries and full-day boundaries | Pending. Define them in property-local time and specify overnight treatment. |
| Setup and cleanup defaults | Propose configurable defaults with per-booking snapshots. Default quantities and overrides are pending. |
| Charging for buffers | Pending. Separate the charge interval from the blocking interval. |
| Provisional blocking and expiry | Non-blocking provisional bookings were approved in B04. Expiry rules remain pending. |
| Cancellation and rescheduling | Pending notice periods, fees, deadlines and approving roles. |
| Capacity overrides | Pending whether any override is allowed and by whom. B02 enforces hall limits across layouts. |
| Maintenance blocking | Propose dated blocks in the authoritative allocation relation. Decide how to handle existing confirmed bookings and current hall condition. |
| Overnight and multi-day events | Propose support. Confirm pricing and operational handover policies. |
| Payment due dates and event completion with outstanding balances | Optional agreed dates and separate completion were approved in B05. Broader receivables policy is pending. |
| Discounts, refunds and reversals | B05 supports authorized fixed discounts, completed refunds against available receipts and whole unrefunded reversals with reasons. See [the B05 policy register](banquet-financials.md#policy-register-and-b06-integration). |
| Individual and organizational customers | Propose person reuse, organizations with a primary booking contact, and optional alternate contacts. Confirm required contact fields and snapshots. |

### Roadmap and release gates

1. B01 assesses the baseline and establishes domain design and dependencies.
2. B02 provides hall, layout, rate, and event type configuration, permissions, history and additive migrations.
3. B03 implements dated maintenance, effective intervals, availability and exclusion constraints. [B03 scheduling and B04 integration](banquet-scheduling.md)
4. B04 implements customer integration, reservation and event lifecycle, and agreed-rate snapshots. [B04 booking report](banquet-booking.md)
5. B05 implements banquet receipts, adjustments, balances and settlement reporting.
6. Deliver the approved calendar and banquet reporting scope, then verify the V1.1 extension independently before resuming Phase 12.

Phase 11 records the ordinary migration backup and write-pause gate, restricted runtime-role provisioning, production TLS, and outstanding production-scale performance acceptance. The final Phase 11 follow-up approved room-transfer option A and checkout settlement option C, with focused live coverage. The older room financial register still tracks extension pricing, credit settlement, discount and refund approvals, partial reversals, and post-cancellation and post-checkout handling. No-show grace periods and overdue-stay procedures are also open. Remote cold setup, booking-write round trips and outstanding-balance report materialization remain performance concerns. The Phase 11 follow-up recorded median wall times of 9.52 seconds for reservation creation and 6.10 seconds for dashboard overview in the seven-operation synthetic sample. See the [release gates](phase11-release-gates.md), [database cutover](phase11-database-cutover.md) and [performance results](phase11-performance.md), [pending room financial policies](payments.md#8-pending-business-decisions), and [room workflow matrix](phase11-verification-matrix.md).

## B02 configuration

The banquet module uses the same router, schema, service and model layout as the room modules. The configured hotel owns all four master tables. A hall can reference an existing floor, with a composite foreign key enforcing the same hotel even for writes outside the API.

```mermaid
erDiagram
    HOTELS ||--o{ BANQUET_HALLS : owns
    FLOORS o|--o{ BANQUET_HALLS : locates
    HOTELS ||--o{ EVENT_TYPES : configures
    BANQUET_HALLS ||--o{ BANQUET_HALL_LAYOUTS : supports
    BANQUET_HALLS ||--o{ BANQUET_HALL_RATES : configures
    STAFF_USERS ||--o{ AUDIT_LOGS : acts
```

### Hall configuration and lifecycle

- Codes are normalized to uppercase and unique within the hotel. Names, locations, descriptions and optional classification labels are bounded. A supplied property ID must match the configured property. Physical location is required and floor assignment is optional.
- Guest capacity is a positive integer. Optional floor area is positive and measured in square metres. Layouts use configurable case-insensitive names and positive maximum capacities. PostgreSQL checks each layout against a copy of the hall limit that is maintained by a cascading foreign key. Lower layout limits before lowering the hall limit.
- The climate classification uses `ac` or `non_ac`. Facilities are a list of up to 24 unique, nonblank labels with up to 80 characters each. A hall can list descriptions such as Stage, Parking or Projector.
- A new hall is inactive and `ready`. Activation and current operational condition are independent. Condition accepts `ready` or `maintenance`. Staff can configure an active hall that is undergoing maintenance. B03 will derive date-specific availability from its allocations and define how confirmed events interact with hall status changes.
- Edits and lifecycle changes require a reason. Repeating a state change or a patch with the same values leaves the existing timestamp and audit history intact. Repeating a create with the same unique code returns a conflict.

### Hall rates and event types

Rate bases are `hourly`, `session` and `full_day`. Pass amounts as exact decimal strings with up to two decimal places. Rates default to the property's current currency. One active rate per hall and basis is enforced by a partial unique index. Rate edits take effect immediately, with `effective_from` recording when the configuration changed. A staff member can deactivate a rate and add a replacement, or edit it and recover the prior values through history. Charging basis is fixed for a row. Session length, minimum charge, pricing boundaries, and agreed booking rates are later-stage concerns.

An active rate must match the property currency at the database level. Deactivate active banquet rates before changing the property currency. Inactive rows keep their original denomination. To reuse an inactive row in a different currency, supply the new currency and a new amount in the same patch. Existing room currency and pricing workflows operate normally when the hotel has no active banquet rates.

Event types are property-scoped categories with configurable names and normalized unique codes. They start active and can be deactivated and reactivated by authorized staff. Staff use the activation flag to retire categories while retaining their identity and history.

### Permission matrix

| Permission | Admin | Manager | Receptionist |
| --- | --- | --- | --- |
| `banquet.halls.read` and layout reads | Yes | Yes | Yes |
| `banquet.halls.create` | Yes | By explicit grant | By explicit grant |
| `banquet.halls.update` and layout writes | Yes | By explicit grant | By explicit grant |
| `banquet.halls.activate` and `banquet.halls.deactivate` | Yes | By explicit grant | By explicit grant |
| `banquet.halls.maintenance.manage` | Yes | By explicit grant | By explicit grant |
| `banquet.rates.read` | Yes | Yes | Yes |
| `banquet.rates.manage` | Yes | By explicit grant | By explicit grant |
| `banquet.event_types.read` | Yes | Yes | Yes |
| `banquet.event_types.manage` | Yes | By explicit grant | By explicit grant |
| `banquet.history.read` | Yes | Yes | By explicit grant |

Role and per-user override administration stays with the existing staff RBAC workflow. Migration 0010 adds the listed permissions and role links. Personal denials take precedence. Hall history also requires hall read, and its rate entries require rate read. Event type history also requires event type read. Global audit listing applies the same banquet target permissions in addition to its existing audit permission.

### API and history

All routes below are under `/api/v1/banquet`. They use the standard bearer authentication, validation error envelopes and correlation IDs. Create routes return HTTP 201. Reads and other successful writes return HTTP 200. Duplicate scoped codes, duplicate active rates and capacity reductions blocked by layouts return HTTP 409.

| Route | Methods |
| --- | --- |
| `/halls` | GET, POST |
| `/halls/{hall_id}` | GET, PATCH |
| `/halls/{hall_id}/activate` and `/halls/{hall_id}/deactivate` | POST |
| `/halls/{hall_id}/operational-condition` | PATCH |
| `/halls/{hall_id}/layouts` | GET, POST |
| `/halls/{hall_id}/layouts/{layout_id}` | PATCH |
| `/halls/{hall_id}/rates` | GET, POST |
| `/halls/{hall_id}/rates/{rate_id}` | PATCH |
| `/halls/{hall_id}/history` | GET |
| `/event-types` | GET, POST |
| `/event-types/{event_type_id}` | GET, PATCH |
| `/event-types/{event_type_id}/history` | GET |

Hall listing accepts `name`, `code`, `floor_id`, `location`, `min_capacity`, `climate_type`, `is_active`, `operational_condition` and `charging_basis`. Name and location are case-insensitive literal substrings. The charging-basis filter considers active rate configurations and requires rate-read permission. Event types accept `name`, `code` and `is_active`. Rates accept `charging_basis` and `is_active`. Lists support `limit` from 1 to 100 and a zero-based `offset`, with a default page size of 50. Halls, layouts and event types sort by name and ID. Rate results sort by basis, effective time descending and ID. History sorts by occurrence time and ID descending.

The service writes a shared audit entry in the transaction that changes each hall, layout, rate or event type. The hall history includes its layout changes and authorized rate changes. Records show the changed entity and property, actor, action, previous and new configuration, reason where supplied, timestamp and request correlation ID. Shared revision 0009 makes the audit table append-only. The rate history includes the amount, currency, basis, effective time and activation state.

### Migration and recovery procedure for later authorization

1. Confirm the database and intended schema with the configured migration identity. Record the ordinary Alembic revision and check ownership or permissions for schema DDL, changes to `hotels` and `floors`, permission seed inserts, and the 0009 ledger and audit guard if it is pending. Use the Phase 11 cutover procedure for the recoverable backup, restore rehearsal and write pause. [Phase 11 cutover procedure](phase11-database-cutover.md).
2. Review the offline delta with `uv run alembic upgrade 0008_phase10_reporting:0010_banquet_configuration --sql` when the starting revision is 0008. If 0009 is already present, review only the 0009 to 0010 delta. Revision 0010 creates four tables and their indexes, adds supporting unique keys to `floors` and `hotels`, and seeds only banquet permissions. The table constraints and indexes use native PostgreSQL features.
3. With separate ordinary-schema authorization and writers paused, run `uv run alembic upgrade 0010_banquet_configuration` using `STAYEASY_DATABASE_MIGRATION_URL`. Verify `alembic current`, the audit triggers, the new constraints, and the seeded roles. Migration 0009 must appear before 0010 in the chain.
4. If using a separately provisioned runtime role, verify scoped SELECT, INSERT and UPDATE rights on the four new configuration tables. Keep DELETE, TRUNCATE and DDL outside its privileges. Verify inherited grants and allow the existing shared audit SELECT and INSERT only. Reuse the existing Phase 11 role procedure and keep schema ownership with the migrator.
5. For a failed transactional upgrade, confirm the resulting revision and object state before retrying or restarting writers. For rollback of an empty B02 installation, review `uv run alembic downgrade 0010_banquet_configuration:0009_phase11_ledger_audit_guard --sql` and execute the downgrade only after approval. The downgrade refuses a populated B02 configuration. If configuration has been recorded, use a reviewed forward correction or a separately authorized, verified backup recovery that accounts for subsequent room and banquet writes.


### Verification commands

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pre-commit validate-config
uv run pytest -ra
uv run pytest -ra tests/test_banquet_api.py tests/test_postgres_banquet.py
uv run pytest -ra -m postgres -k connectivity_version_and_schema
```

The PostgreSQL suite uses the run-owned schema fixture and synthetic configuration and staff data. Run the connectivity test to exercise the final upgrade online. The fixture uses the separately configured migrator when available and checks the active schema before returning a connection. Cleanup retries an invalidated connection and revalidates identity before any restricted drop. See the [database guide](database.md#8-real-postgresql-integration-tests).

### Banquet verification evidence


The first post-change regression run collected 146 cases. When its remaining workers stopped reporting results, 140 tests had passed, the separate-role check had skipped, three room tests had failed during setup, and two cases had no result. The setup errors were a PostgreSQL connection timeout, a network-unreachable connection, and an HTTP 503 during room fixture setup. All five affected room cases passed on a focused rerun, including the concurrent checkout, transfer, payment, administration and room deactivation checks and the bounded performance benchmark. Across the two post-change runs, **145 distinct cases passed and one skipped**. The skipped restricted-runtime check remains blocked pending a separate database identity.

- The 27 focused test bodies passed, including 23 database-free tests and four live PostgreSQL tests. The first focused suite reported one teardown error when the VPS closed the catalog connection. The two direct PostgreSQL cases passed again using the current cleanup code, and the identified leftover schema was removed through guarded cleanup.
- The existing connectivity case passed with Alembic applying revisions 0009 and 0010 online in a disposable schema.
- A live Alembic comparison found no structural diffs for the four banquet tables and verified the supporting unique keys on hotels and floors. Alembic warned that it cannot modify the generated active-currency default automatically. The database test exercised the generated column through the active-rate currency foreign key.
- An empty disposable schema completed the downgrade to 0009 and upgrade back to 0010. The final read-only catalog check found zero remaining fixture schemas. The ordinary schema remained at 0008 and had no banquet tables.
- Locked sync, Ruff lint and format, Mypy, pre-commit configuration validation and Git whitespace checks passed. The application startup and generated OpenAPI checks covered the protected banquet endpoints.

### Prerequisites for B03

- Decide which booking states block time, provisional expiry, buffer defaults and how deactivation or maintenance should interact with confirmed allocations.
- Confirm acceptance rules for local timestamps, overnight events, multi-day events, and hall changes. Keep buffer and timezone snapshots with the booking or allocation.
- Reuse the migrated hall identity and property references. Validate B03 allocation constraints and conflict handling in isolated PostgreSQL schemas, including simultaneous bookings, adjacent intervals and competing maintenance writes.
- Carry forward the ordinary-schema migration, runtime-role, TLS and performance release gates into the V1.1 rollout review.
