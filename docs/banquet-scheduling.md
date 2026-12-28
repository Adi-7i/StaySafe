# StayEasy V1.1 B03 banquet scheduling

B03 adds timestamp-based hall scheduling to StayEasy's banquet domain. The existing room-night engine keeps its date ranges and separate exclusion constraint. Hall inventory, layouts, rates and event categories continue to use the B02 APIs. [B01 and B02 integration report](banquet-v1.1.md)

## Data model and effective intervals

```mermaid
erDiagram
    HOTELS ||--o{ BANQUET_RESERVATIONS : owns
    HOTELS ||--o{ BANQUET_HALLS : owns
    BANQUET_HALLS ||--o{ BANQUET_ALLOCATIONS : schedules
    BANQUET_HALL_LAYOUTS o|--o{ BANQUET_ALLOCATIONS : seats
    BANQUET_RESERVATIONS o|--o{ BANQUET_ALLOCATIONS : owns
    STAFF_USERS ||--o{ BANQUET_ALLOCATIONS : changes
```

`banquet_reservations` is the property-scoped owner that B04 will extend with booking data and lifecycle. A reservation allocation requires that owner and a positive guest count. Its optional layout must belong to the same hall. One blocking allocation per reservation is allowed. A maintenance block has its own allocation ID, reason and optional note. It has zero buffers and no reservation, guest count or layout. Both categories share the same hall exclusion constraint.

Inputs use ISO 8601 timestamps with an explicit UTC offset or `Z`. An offset identifies the intended instant even during repeated local hours. Convert wall-clock input in the hotel's IANA timezone before submitting it, reject nonexistent local times during conversion, and resolve a repeated local hour to its intended offset. The API rejects naive timestamps, unknown offsets and numeric epochs. PostgreSQL stores timezone-aware instants. Allocation responses express instants in UTC. Availability responses include the property timezone and display the requested effective interval in that zone.

A planned event has a strictly positive duration. Setup and cleanup are non-negative whole elapsed minutes. PostgreSQL generates the effective `tstzrange` from `start_at - setup_minutes` and `end_at + cleanup_minutes` using UTC arithmetic. The range is stored with an inclusive start and exclusive end. The API takes only the planned interval and buffers. These rules support overnight and multi-day events and keep buffers consistent across daylight-saving changes.

For a 09:00–14:00 event with 30 minutes for setup and 60 minutes for cleanup, the hall is blocked from 08:30 through 15:00, exclusive. A second event with an effective start of 14:30 conflicts. A second event with an effective start of 15:00 can coexist.

`released_at IS NULL` is the blocking predicate. A release records time, actor and reason and preserves the original row and interval. PostgreSQL guards the allocation's category and owner, rejects changes to released rows, and rejects allocation DELETE and TRUNCATE. The append-only shared audit table holds the before and after values for edits. [PostgreSQL range constraints](https://www.postgresql.org/docs/current/rangetypes.html#RANGETYPES-CONSTRAINT) · [PostgreSQL generated columns](https://www.postgresql.org/docs/current/ddl-generated-columns.html)

## Availability and maintenance semantics

Availability applies an indexed `NOT EXISTS` overlap check to the requested effective interval. Released rows are excluded from the overlap check. Eligible inventory is active, has enough capacity for the requested guest count, and supports the requested layout when supplied. A dated maintenance block excludes the hall for its exact effective interval, even when the hall's current condition is `ready`.

Current `maintenance` has an unknown end unless staff represent a dated interval separately. Default availability excludes this uncertain inventory. Set `include_uncertain=true` to see otherwise matching, conflict-free candidates with eligibility `maintenance_end_unknown`. Reservation writes require the hall's current condition to be `ready`. Staff can record dated maintenance on an inactive hall and manage the current condition independently from dated blocks.

The availability query evaluates the page and total in one PostgreSQL statement. Each subsequent write revalidates its hall and layout and relies on the database to enforce exclusion. PostgreSQL uses `btree_gist` for hall UUID equality and the native range GiST operator class for `&&`. The migration references the already installed extension through its actual schema. [PostgreSQL btree_gist](https://www.postgresql.org/docs/current/btree-gist.html)

## API and permissions

All routes below use the `/api/v1/banquet` prefix. Availability and interval listings require `start_at` and `end_at`. The effective query window is capped at 31 elapsed days. All pages use the existing `limit` and `offset` contract. Availability sorts by hall name and UUID, allocation listings by effective start and UUID, and history by occurrence time descending and UUID descending.

| Method and endpoint | Behavior | Permission |
| --- | --- | --- |
| GET `/availability` | Query eligible halls by dates, optional `setup_minutes`, `cleanup_minutes`, `guest_count`, `layout_name`, `hall_id`, `location`, `climate_type` or `include_uncertain` | `banquet.availability.read` |
| GET `/halls/{hall_id}/allocations` | Read bounded intervals with category and timing | `banquet.allocations.read` |
| GET `/halls/{hall_id}/maintenance` | Read dated maintenance blocks and allowed details | `banquet.maintenance.read` |
| POST `/halls/{hall_id}/maintenance` | Create a dated block with start, end, reason and optional note | `banquet.maintenance.manage` |
| GET `/maintenance/{allocation_id}` | Read one maintenance block | `banquet.maintenance.read` |
| PATCH `/maintenance/{allocation_id}` | Edit a blocking interval, `maintenance_reason` or `note`. Supply an audit `reason` | `banquet.maintenance.manage` |
| POST `/maintenance/{allocation_id}/cancel` | Release a blocking maintenance interval with a reason | `banquet.maintenance.manage` |
| GET `/allocations/{allocation_id}/history` | Read before and after values, actor, subject, reason and correlation ID | `banquet.allocations.read` and `banquet.allocation_history.read`. Maintenance history also requires `banquet.maintenance.read` |

Receptionists can search availability and read blocked intervals. Managers can also read maintenance and allocation history and can manage dated maintenance after an explicit grant. Administrators have the B03 permissions by default. Released details and `include_released=true` also require allocation-history permission. Existing personal denies take precedence. The global audit route applies the scheduling history and relevant resource-read permissions.

The maintenance POST and PATCH endpoints require an `Idempotency-Key` of up to 128 visible ASCII characters. The actor and operation scope the key. The canonical payload includes the target UUID and normalizes timestamps to UTC. A successful response and its idempotency record commit with the allocation and audit row. The same key and payload replay that response. A changed payload returns `409 idempotency_key_reused`. A new key cannot release the same row twice.

A matching PostgreSQL exclusion violation produces HTTP 409 with code `banquet_allocation_conflict` and the request correlation ID. Validation failures, denied permissions, unknown references and unrelated database failures keep their own error contracts. General availability and blocked-interval responses omit reservation references, maintenance notes and personal or financial data.

## Transactions and B04 integration

The public maintenance writes own one unit of work. Internal `create_reservation_allocation`, `modify_reservation_allocation` and `release_allocation` flush and audit inside the caller's transaction. The caller rolls back a failed mutation or uses a savepoint when it must continue the larger transaction. A failed move leaves the previous allocation and its history intact.

An existing allocation is locked before the affected hall rows. Hall rows are always acquired in UUID order. B02 deactivation and capacity or layout reductions take those same hall locks and reject changes that would violate a current or future blocking reservation. Dated maintenance continues to function independently of inventory activation. Changing the current operational condition preserves existing reservations and can make future scheduling eligibility uncertain.

B04 must create the reservation owner in the same transaction as confirmation, or lock its existing owner before changing an allocation. It must authorize the booking operation, supply the expected guest count and any layout, and handle a conflict by rolling back the booking changes. B04 owns booking state transitions, customer and contact references, and agreed commercial snapshots. Persist the booking transition, allocation history and idempotency result atomically. Allocation history keeps stable reservation and hall references across moves and releases.

B04 now implements the booking and actual occupancy integration. [B04 event lifecycle](banquet-booking.md)

## Decisions still open

- Default setup and cleanup durations and whether buffers are chargeable. Omitted buffers contribute zero elapsed minutes. The technical input limit is seven days per buffer.
- Commercial minimum and maximum event durations, overnight or multi-day restrictions, and grace periods. B03 accepts positive timestamp intervals and bounds searches separately.
- Whether provisional bookings may block, their expiry, and confirmation requirements. B03 creates blocking allocations only when explicitly called with an existing reservation owner.
- How dated maintenance and current maintenance should interact with accepted reservations and future eligibility. Staff can record an explicit block and resolve conflicting reservations through the approved B04 workflow.
- Capacity override eligibility, activation and deactivation approval thresholds, whether past maintenance can be edited, and event completion release policy.

## Migration and verification

Revision `0011_banquet_scheduling` follows `0010_banquet_configuration`, which follows the shared audit protections at `0009_phase11_ledger_audit_guard`. The ordinary schema was observed at `0008_phase10_reporting`. The later authorized migration sequence is 0009, 0010, then 0011. Use the configured migrator with ownership or DDL rights on the relevant objects, INSERT rights for permission seed rows, and USAGE on the installed extension schema. Revision 0011 uses the existing extension and adds scoped grants to the rollout checklist. For B03 grant a restricted runtime SELECT, INSERT and UPDATE on `banquet_allocations`, SELECT on `banquet_reservations`, and the existing append-only audit and idempotency privileges. Add reservation write grants with B04 when its booking operations need them. Keep DDL and deletion with the migrator.

Review the upgrade with `uv run alembic upgrade 0008_phase10_reporting:0011_banquet_scheduling --sql`. Follow the existing backup, writer pause and recovery steps for any later ordinary-schema authorization. The 0011 downgrade succeeds for an empty scheduling installation and refuses populated tables. [Database testing and recovery guide](database.md) · [B02 ordinary-schema migration procedure](banquet-v1.1.md#migration-and-recovery-procedure-for-later-authorization)

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -ra
uv run pytest -ra tests/test_banquet_scheduling.py tests/test_postgres_banquet_scheduling.py
```

The PostgreSQL tests use synthetic records and run-owned schemas in the existing VPS database. Every session checks its database and schema identity, including concurrent worker sessions. Schema cleanup confines restricted drops to the run-owned namespace.

### Verification evidence

The unchanged B02 baseline collected 146 cases and reported **145 passed and one skipped**. The configured URLs use the same database identity, so the test that requires a separate restricted runtime role skipped. The catalog reported PostgreSQL 19.0 and `btree_gist` 1.9. An isolated online migration reached `0011_banquet_scheduling`.

A catalog probe verified the stored range and the valid partial GiST exclusion. The populated downgrade guard refused rollback and preserved the revision. After rolling back the synthetic row, the empty fixture downgraded to 0010 and upgraded back to 0011.

A representative PostgreSQL `EXPLAIN (ANALYZE, BUFFERS)` sampled the availability predicate on 24 synthetic halls with 1,152 allocations. The plan used `ex_banquet_allocations_hall_blocking` and `ix_banquet_halls_hotel_name_id`. PostgreSQL reported 0.064 ms of server execution for that plan. This sample measures the server query on the fixture dataset. API and network latency require their own measurements.

The initial focused run passed 24 tests and found two failures. The allocation service now flushes new rows in the caller's transaction before taking its hall locks. The direct foreign-key test now uses an interval without a pre-existing overlap so it reaches the intended constraints. The follow-up edge run passed all six cases, including concurrent direct writes, release and reallocation, hall configuration races, and audit rollback.

The full `uv run pytest -ra` run used four temporary pytest workers. Its progress log recorded 172 passes and one skip before interruption. The two unreported cases, the bounded room benchmark and endpoint authorization, passed in a fresh run. Across both runs, **174 distinct cases passed and one skipped**, with all 29 B03 cases and the applicable B02 and room regressions passing. The restricted-runtime check remains blocked pending a separate configured identity.


The bounded room benchmark issued the same SQL statement counts on every baseline and post-change sample. The counts were 7 for room availability, 22 for reservation creation, 5 for guest search, 14 for dashboard overview, 9 for payment recording, 6 for collections reporting and 7 for outstanding balances.

Locked sync, Ruff lint and formatting, Mypy, pre-commit configuration validation and Git whitespace checks passed. The read-only final catalog check confirmed zero fixture schemas and ordinary revision `0008_phase10_reporting`. The existing TLS and restricted-runtime release gates remain open.
