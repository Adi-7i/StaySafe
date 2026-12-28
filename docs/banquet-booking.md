# StayEasy V1.1 B04 event booking and customer lifecycle

B04 adds staff-managed banquet customers, booking agreements and event execution. It uses the existing B02 hall, layout, rate and event type records and B03's PostgreSQL allocation engine. [B01 and B02](banquet-v1.1.md) · [B03 scheduling](banquet-scheduling.md)

## Customers and contact history

A banquet customer belongs to the configured property. Individual customers can use a standalone contact profile or explicitly link to an existing guest. A linked customer reads the shared profile's current contact details and address. Each guest has at most one explicit banquet customer link. Staff update a linked primary contact through the guest workflow. An organization stores its own name, primary contact and optional alternate contact without a guest record.

The primary or alternate contact carries a name, normalized telephone number and optional email. An address is optional. Shared phone numbers and emails are allowed. Search and idempotent registration help staff reuse records. Each customer remains independently identifiable by UUID.

A booking stores a contact snapshot with the customer's organization name when applicable, primary and alternate names, telephone numbers and email. It captures that contact at creation or explicit customer reassignment while provisional. Confirmation preserves the booked contact. Customer profile changes leave prior agreements intact. The snapshot excludes addresses, identification data and documents.

Customer list responses carry only a display name, kind and IDs. Phone or email search and contact detail require the dedicated contact permission. Booking lists omit contact fields. Authorized staff read the booked contact through the contact endpoint. Audit records contain customer IDs and changed field names while contact values stay in their protected tables.

## Booking records and physical hall use

```mermaid
erDiagram
    GUESTS o|--o| BANQUET_CUSTOMERS : optionally_links
    BANQUET_CUSTOMERS ||--o{ BANQUET_BOOKINGS : makes
    BANQUET_RESERVATIONS ||--o| BANQUET_BOOKINGS : owns
    BANQUET_RESERVATIONS ||--o{ BANQUET_ALLOCATIONS : owns
    BANQUET_BOOKINGS o|--o| BANQUET_ALLOCATIONS : holds
    BANQUET_HALLS ||--o{ BANQUET_BOOKINGS : hosts
    EVENT_TYPES ||--o{ BANQUET_BOOKINGS : categorizes
    BANQUET_HALL_RATES o|--o{ BANQUET_BOOKINGS : supplies_rate
```

A booking uses the same UUID as its B03 owner. Its immutable reference uses `BQT-{UTC year}-{UUID in uppercase hexadecimal}`. PostgreSQL enforces uniqueness, and staff can search by exact reference. Source codes are configurable per booking, bounded to 32 letters, digits, underscores or hyphens and normalized to uppercase. An external reference is optional.

The booking stores the agreed planned schedule and the B03 allocation stores the effective blocking range. Property and ownership foreign keys verify the relationship. A deferred PostgreSQL check validates the final hall, layout, guest count, timestamps, buffers and release state at commit. The planned values stay available after commencement and completion. Actual start, finish and cleanup are recorded separately. A partial unique index on hall ID where the booking is in progress prevents two active events in the same hall.

```mermaid
stateDiagram-v2
    [*] --> Provisional
    [*] --> Confirmed
    Provisional --> Confirmed
    Provisional --> Cancelled
    Confirmed --> InProgress
    Confirmed --> Cancelled
    InProgress --> Completed
```

- **Provisional.** The approved policy leaves the hall unblocked until confirmation. A draft may coexist with another booking for that interval. Staff select the hall, capacity and planned times and may propose a rate.
- **Confirmation.** Direct creation and confirmation of a draft require confirmation permission. Confirmation revalidates the customer, active event type, hall, layout, capacity and selected active rate. The B03 exclusion constraint checks all effective reservation and maintenance intervals. The owner, booking, allocation, rate snapshot and audit rows commit together.
- **Pre-event amendments.** Rescheduling changes the planned interval or buffers. A hall move requires another hall and a destination layout selection or explicit null. On a confirmed move, staff explicitly choose an active destination rate or retain the agreed terms. Layout or guest-count changes revalidate capacity. Failed allocation changes preserve the previous agreement and blocking range.
- **Extension.** Authorized staff can extend a planned or active event. The end must increase and remain in the future. Existing cleanup buffers and rates carry forward. A conflicting interval returns HTTP 409.
- **Commencement.** Staff can start a confirmed event during its planned half-open event window. The hall must be active, ready, physically clear and covered by its blocking allocation. Starting early requires an approved schedule amendment before commencement.
- **Completion.** The approved policy allows operations to record physical completion while settlement is unknown. Cleanup lasts until the later of planned effective end and actual finish plus the agreed cleanup buffer. The response records the number of existing blocking allocations intersecting outstanding cleanup. Those allocations retain their original schedules and ownership. Staff can identify the affected blocks through the hall allocation endpoint by querying from actual finish through the cleanup deadline, then resolve them through authorized pre-event amendments.
- **Cancellation.** Provisional and confirmed bookings can be cancelled with a reason. Confirmed cancellation releases the allocation in the same transaction and retains the booking, contact and historical terms. Completed and cancelled bookings are protected from ordinary edits.

An event remains physically active until an authorized staff member completes it. Availability and new allocation writes account for active overruns and actual cleanup in addition to B03 planned ranges. Another event's start checks physical occupancy regardless of planned times. This protects an already-confirmed incoming event from starting during an overrun or cleanup. A hall move during an active event remains pending policy.

## Commercial boundary and B05

Confirmation snapshots the selected rate ID, charging basis, exact Decimal amount, currency, rate effective timestamp, agreement time and actor. This is the agreed unit rate. Subsequent hall rate edits leave it intact. An authorized explicit destination rate selection creates a new agreement snapshot and preserves previous values in the append-only booking audit.

The response exposes the booking lifecycle and reports financial settlement as `unknown`. B05 should reference the booking UUID through a dedicated banquet ledger. The booking and its previous commercial terms provide the source for charge calculation and approval. Define session and full-day boundaries, minimum billing, chargeable buffers, rounding, extension rates, cancellation charges, discounts and the receivables policy before deriving balances. Existing B04 data includes the agreed unit rate and planned schedule needed to apply those rules.

## Authorization and API

All paths below use `/api/v1/banquet`. Customer and booking lists use `limit` and `offset`. Booking lists sort by planned start and UUID and accept reference, event name, property-scoped customer name, hall, event type, status, source, a pair of offset timestamps or `upcoming=true`. Contact search requires contact permission. A bounded window uses the planned half-open event interval.

| Endpoint | Operations | Required permission |
| --- | --- | --- |
| `/customers` | GET, POST | `banquet.customers.read`, `banquet.customers.create` |
| `/customers/{id}` | GET, PATCH | `banquet.customers.read`, `banquet.customers.update` |
| `/customers/{id}/bookings` | GET | `banquet.customers.read` and `banquet.bookings.read` |
| `/bookings` | GET, POST | `banquet.bookings.read`, `banquet.bookings.create` |
| `/bookings/{id}` | GET, PATCH | `banquet.bookings.read`, `banquet.bookings.update` |
| `/bookings/{id}/contact` | GET | `banquet.bookings.read` and `banquet.customers.contacts.read` |
| `/bookings/{id}/confirm` | POST | `banquet.bookings.confirm` |
| `/bookings/{id}/reschedule` | POST | `banquet.bookings.reschedule` |
| `/bookings/{id}/change-hall` | POST | `banquet.bookings.change_hall` |
| `/bookings/{id}/extend` | POST | `banquet.bookings.extend` |
| `/bookings/{id}/start` | POST | `banquet.events.start` |
| `/bookings/{id}/complete` | POST | `banquet.events.complete` |
| `/bookings/{id}/cancel` | POST | `banquet.bookings.cancel` |
| `/bookings/{id}/history` | GET | `banquet.bookings.read` and `banquet.bookings.history.read` |

Receptionists can create and edit permitted profiles, read bookings, create provisional bookings and record event start and completion. Managers inherit those operations and can read protected contacts, confirm, amend, move, extend or cancel bookings, and read history. Administrators have all B04 permissions by default. An explicit grant can authorize a receptionist to confirm or read contacts. Linking a guest requires existing guest-read permission. Direct confirmed creation requires booking creation and confirmation permissions. The global audit route applies the B04 history permissions to booking and customer entries.

Creates return 201 and other successful operations return 200. All writes require an `Idempotency-Key` with up to 128 visible ASCII characters. Successful results persist transactionally with the operation. The actor, operation, target and canonical request govern replay. Incompatible key reuse returns 409. Expected state, allocation, occupancy and capacity conflicts use the existing error envelope and correlation ID.

## Locking and database safeguards

A booking edit locks its booking row before locking its existing allocation. B03 takes the affected hall rows in UUID order. Lifecycle writes share this order, including the competing cancellation and commencement paths. Customer and event type checks are scoped to the same property. Direct database writes still face the allocation exclusion constraint, the ownership projection check, the active-hall uniqueness index, immutable reference and protected terminal rows.

Audits and idempotency results use the existing append-only audit and shared request records. Booking audit events link the prior and resulting hall, allocation, commercial terms, lifecycle state and responsible staff. Free-text customer profile edits keep changed field names in audit without the submitted contact values.

## Remaining policy decisions

The user approved non-blocking provisional bookings and operational event completion while settlement is unknown. Remaining decisions include provisional expiry or future temporary holds, organization identification requirements, commercial minimum duration, default or chargeable buffers, early-start and grace windows, overrun response escalation, active hall moves, extension prices, cancellation fees and B05 handling once authoritative outstanding amounts are available. B04 uses the brief's name and mobile requirement, optional email and address, zero omitted buffers, positive durations and conservative physical clearance checks.

## Migration and verification

Revision `0012_banquet_bookings` follows 0011 scheduling, 0010 configuration and 0009 append-only protection. It adds two tables, supporting property keys, the active-hall index and scoped permissions. It preserves the existing B03 reservation owner and allocation table. The ordinary schema was observed at 0008. Later authorized migration follows the full dependency chain using the configured migrator and existing backup and write-pause procedure. A populated B04 schema rejects downgrade.

Use an authorized runtime role with SELECT, INSERT and UPDATE for customers and bookings and SELECT and INSERT for reservation owners. Protect lifecycle history and idempotency rows with their existing append-only privileges. The runtime needs shared Guest read for linking and contact lookup and the existing B02/B03 access for rates, event types and allocations. [Database and migration guide](database.md)

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -ra
uv run pytest -ra tests/test_banquet_booking_api.py tests/test_postgres_banquet_booking.py
```

The tests use synthetic data and independent sessions in run-owned schemas on the existing VPS database. The unchanged B03 baseline reported **174 passed and one skipped**. Revision 0012 applied online in an isolated schema. The configured migration and runtime URLs use the same identity, so the separate restricted-runtime privilege case remains an environment gate.


The 21 focused B04 cases passed. PostgreSQL verified the active-occupancy index and deferred booking–allocation ownership constraints. An isolated downgrade refused a populated schema, and an empty schema downgraded to 0011 and upgraded back to 0012.

An initial B03 regression check reached the new deferred projection trigger before the older truncate guard. The updated check drains deferred events, verifies the foreign-key rejection for a standalone truncate, and verifies the append-only guard when truncating both tables together. The targeted live rerun passed.

Locked dependency sync, Ruff lint and formatting, Mypy, and pre-commit configuration validation passed.

The full `uv run pytest -ra` execution reported 194 passes, one B03 direct-write assertion failure, and one skip. The revised B03 test passed on a fresh schema, and the added B04 invalid-reference and rollback case passed separately. Across the full run and targeted checks, **196 distinct tests passed and one skipped**, including all 22 B04 tests. The bounded room benchmark used the same SQL statement counts as the B03 baseline for each of its seven measured operations.

The final read-only VPS catalog check found **zero remaining fixture schemas**. The ordinary schema remained at `0008_phase10_reporting`. Separate runtime identity and TLS remain the existing release gates.
