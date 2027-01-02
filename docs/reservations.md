# StayEasy — Phase 07: Reservation & Availability Engine

This document describes the transaction-safe and concurrency-safe reservation, room allocation, and date-based availability architecture implemented in Phase 07.

## 1. Domain Separation

Reservations, physical room allocations, named occupants, and stays are stored in separate PostgreSQL tables so history and concurrency guarantees remain clean:

- **`bookings`** — Guest's booking agreement (`booking_reference`, `hotel_id`, `primary_guest_id`, `source`, `status`, `[check_in_date, check_out_date)`, `guest_count`, `agreed_nightly_rate`, `currency_code`, `expected_amount`, `external_reference`, `confirmed_at`/`confirmed_by_id`, `cancelled_at`/`cancelled_by_id`/`cancelled_reason`, `created_by_id`).
- **`room_allocations`** — Assignment of a physical room (`room_id`) for a half-open date interval `[start_date, end_date)` with `agreed_nightly_rate` and status (`reserved`, `occupied`, `released`, `cancelled`).
- **`booking_occupants`** — Guests participating in a specific booking context (`is_primary` marks the primary guest).
- **`stays`** — Actual physical check-in/check-out lifecycle record (full operational workflow owned by Phase 08).

Records are **never** permanently deleted through ordinary workflows; cancellations and room swaps transition status and preserve history.

## 2. Interval Semantics & Double-Booking Prevention

- Ordinary overnight reservations use half-open calendar-date intervals: **`[check_in_date, check_out_date)`**.
  - Adjacent reservations `[2027-01-10, 2027-01-12)` and `[2027-01-12, 2027-01-14)` do **not** overlap.
  - `check_out_date > check_in_date` is enforced in Pydantic schemas, service logic, and PostgreSQL `CHECK` constraints (`booking_valid_dates`, `allocation_valid_dates`).
- **Database-level double-booking gate:**
  - Extension: `btree_gist` (enabled in `"StaySafe"`).
  - Constraint: `ex_room_allocations_no_active_overlap` (`EXCLUDE USING gist`) on `room_allocations`:
    - `room_id WITH =`
    - `daterange(start_date, end_date, '[)') WITH &&`
    - Predicate: `WHERE (status IN ('reserved', 'occupied'))`
  - All enum columns use `str_enum_type()` (`values_callable=lambda cls: [m.value for m in cls]`) so PostgreSQL stores lowercase `.value` strings matching the partial constraint predicate.
  - Violations return SQLSTATE `23P01` (`exclusion_violation`), mapped centrally in `core/exceptions.py` to HTTP `409 Conflict` (`room_allocation_conflict`).

## 3. Transactions, Locking & Concurrency Strategy

- **Reservation creation (`_create_booking_tx`)** runs atomically in a single DB transaction:
  1. Verify primary guest exists and is not archived (`409 guest_archived`).
  2. Acquire `SELECT ... FOR UPDATE` on the target `rooms` row and verify `room.is_active`.
  3. Snapshot `currency_code` from `hotels.currency_code` (never trusted from client input).
  4. Validate occupants and room capacity via reusable `validate_booking_occupants()`.
  5. Resolve agreed nightly rate from `room.effective_base_rate` (or authorized override requiring `bookings.override_rate`).
  6. Perform application-level overlap check (complementing the GiST exclusion constraint).
  7. Insert `Booking` (`SE-YYYYMMDD-XXXXXXXX` via `secrets.token_hex(4)` + `UNIQUE` constraint), `BookingOccupant` rows, `RoomAllocation` (`reserved`), transactional `audit_logs` entry (`reservation.created`), and optional `idempotency_records` row, then commit.
- **Pre-check-in amendments (`amend_reservation`)** lock involved `rooms` rows in **deterministic sorted UUID order** to avoid deadlocks during concurrent swaps. Changing rooms releases the old allocation (`status = 'released'`, `released_at`, `release_reason`) before inserting the new allocation, preserving full allocation history.
  - Existing `agreed_nightly_rate` is preserved on amendment unless an authorized `nightly_rate_override` is explicitly provided.
  - Existing occupants must still fit a changed `guest_count`. An empty `occupants` list resets the list to the primary guest.
- **Cancellation (`cancel_booking`)** transitions the reservation to `cancelled`, records `cancelled_by_id`, `cancelled_at`, and `cancelled_reason`, sets active allocations to `cancelled` (immediately releasing the GiST slot), and records `reservation.cancelled` in `audit_logs`.
- **Walk-in source (`source = "walk_in"`)** reuses the exact same reservation engine and defaults to `auto_check_in = False` (`confirmed` / `reserved`), leaving actual occupancy transitions to Phase 08. Setting it to `True` also requires `stays.check_in`.

## 4. Retry Safety (Idempotency)

- `POST /api/v1/reservations` (and `/api/v1/bookings` alias) accepts an optional `Idempotency-Key` header (max 128 chars).
- Reuses `idempotency_records` with `scope = "reservation:create"` and canonical SHA-256 request hashing.
- Same key + identical payload: returns HTTP `200 OK` with `X-Idempotency-Replayed: true` and the original booking response.
- Same key + different payload: returns HTTP `409 Conflict` (`idempotency_key_reused`).
- Concurrent identical submissions that race past the initial lookup are safely reconciled after `IntegrityError` (`23505`) or `room_allocation_conflict` rollback by re-reading the winning transaction's committed `idempotency_records` entry.

## 5. Date-Based Availability Separation

- `GET /api/v1/availability/rooms` (and `/api/v1/availability` alias) filters active rooms on active room types by `floor_id`, `room_type_id`, `climate_type`, `min_capacity`, and optional `only_ready`.
- `operational_state` (`ready`, `cleaning`, `maintenance`) is returned independently from `is_date_available` so a room currently `cleaning` remains reservable for future dates unless blocked by an overlapping allocation.
- `GET /api/v1/availability/summary` aggregates total active, available, blocked, and ready-and-available counts by room type for the requested window.
- Availability results represent a point-in-time snapshot; every reservation write independently enforces constraints at commit time.
- Operational note: when the API runs over high-latency WAN links to a remote PostgreSQL server, locked transactions (`SELECT ... FOR UPDATE`) span multiple round-trips; set `STAYEASY_DB_STATEMENT_TIMEOUT_MS` above locked transaction duration during remote dev testing, and co-locate the API and PostgreSQL in the same region/VPC in production.

## 6. Permissions & API Endpoints

Implemented permissions (`is_implemented = true` in migration `0005_phase07_reservations`):

| Permission | Baseline Roles | Scope |
|---|---|---|
| `bookings.read` | Admin, Manager, Receptionist | List/get reservations, history, availability context |
| `bookings.create` | Admin, Manager, Receptionist | Create advance/direct/phone/walk-in reservations |
| `bookings.manage` | Admin, Manager, Receptionist | Confirm pending & amend pre-check-in reservations |
| `bookings.cancel` | Admin, Manager, Receptionist | Cancel reservations and release allocations |
| `bookings.override_rate` | Admin, Manager | Override nightly rate on creation or amendment |

Routes under `/api/v1/`:

- `GET /availability/rooms` (alias `GET /availability`)
- `GET /availability/summary`
- `GET /reservations` (alias `GET /bookings`) — filters: `status`, `source`, `guest_id`, `reference`, `from_date`, `to_date`, `limit`, `offset`
- `POST /reservations` (alias `POST /bookings`) — optional `Idempotency-Key` header
- `GET /reservations/{booking_id}` (alias `GET /bookings/{booking_id}`)
- `PATCH /reservations/{booking_id}`
- `POST /reservations/{booking_id}/confirm` (alias `POST /bookings/{booking_id}/confirm`)
- `POST /reservations/{booking_id}/cancel` (alias `POST /bookings/{booking_id}/cancel`)
- `GET /reservations/{booking_id}/history`

## 7. PostgreSQL `EXPLAIN` Observations (Remote PG 19.0)

Captured on `"StaySafe"` during Phase 07 live verification (small synthetic dataset of 9 bookings):

- **Availability overlap query** (`room_allocations` filtered by `status IN ('reserved', 'occupied')`, `start_date < ...`, `end_date > ...`):
  - Plan: `Bitmap Heap Scan` → `Bitmap Index Scan on ex_room_allocations_no_active_overlap` (partial GiST index matched via status predicate; `start_date`/`end_date` applied as heap filter).
  - Note: writing the range filter with `daterange(start_date, end_date, '[)') && daterange(:ci, :co, '[)')` can tighten the GiST index condition further once table size grows (no throughput speedup claimed without benchmarked scale data).
- **Booking list query** (`check_out_date > ... AND check_in_date < ... ORDER BY created_at DESC LIMIT 50`):
  - Plan: `Limit` → `Sort` → `Seq Scan on bookings` (expected for 12 estimated rows).

## 8. Pending Business Decisions

Before production rollout, confirm hotel policies for:

- Reservation holds (`PENDING`/`HOLD`), expiry timers, and `NO_SHOW` deadlines.
- Cancellation windows and fee/penalty rules.
- Whether rate changes automatically apply on room-type upgrades/downgrades during amendment.
- Same-day day-use/hourly bookings, early check-in, late checkout, and turnover buffers.
- Multi-room bookings under a single booking reference (`allow_multi_room_bookings`).
- Backdated reservation permissions.
- Children/extra-bed occupancy exceptions.
- Operational handling of rooms with future `maintenance` schedules.
- Confirm whether `bookings.cancel` (currently Receptionist+) and `bookings.override_rate` (currently Manager+) should be tightened in the production RBAC matrix.
