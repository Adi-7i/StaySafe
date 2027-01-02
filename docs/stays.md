# StayEasy — Phase 08: Check-in, Stay & Check-out Lifecycle

This document describes the operational stay lifecycle, database-enforced exclusive occupancy, transactional room transfers, checkout/cleaning workflow, payment integration boundary, and reception operations APIs introduced in Phase 08.

## 1. Four-Layer Domain Separation

StayEasy strictly separates:

1. **Inventory activation (`rooms.is_active`)** — Active or inactive room inventory.
2. **Operational condition (`rooms.operational_state`)** — Physical state: `ready`, `cleaning`, or `maintenance` (tracked in `room_operational_condition_history`).
3. **Reservation availability (`room_allocations`)** — Half-open `[start_date, end_date)` intervals guarded by PostgreSQL GiST exclusion constraint `ex_room_allocations_no_active_overlap`.
4. **Actual physical occupancy (`stays` + `stay_room_assignments`)** — Active stay records and sequential physical room assignments.

A reserved room is not necessarily occupied; an occupied room may carry a future reservation; an overdue guest remains physically occupied until explicit checkout; and a future reservation never terminates an active stay.

## 2. Database Schema & Occupancy Protection

Added in migration `0006_phase08_stays`:

- **`stays` hardening:**
  - `hotel_id` FK → `hotels.id` (`ON DELETE RESTRICT`, NOT NULL).
  - `booking_id` remains `UNIQUE NOT NULL` (a reservation cannot create duplicate stays).
  - `ck_stays_stay_valid_times`: `actual_check_out_at IS NULL OR actual_check_out_at >= actual_check_in_at`.
  - `ck_stays_stay_completed_timestamp`: `status = 'active' OR actual_check_out_at IS NOT NULL`.
- **`stay_room_assignments` table:**
  - Tracks `hotel_id`, `stay_id`, `room_id`, `allocation_id`, `status` (`active`, `transferred`, `ended`), `assigned_at`, `ended_at`, `assigned_by_id`, `ended_by_id`, `change_reason`.
  - `ck_stay_room_assignments_stay_assignment_valid_times`: `ended_at IS NULL OR ended_at >= assigned_at`.
  - `ck_stay_room_assignments_stay_assignment_ended_timestamp`: `status = 'active' OR ended_at IS NOT NULL`.
  - **Mandatory partial unique indexes:**
    - `uq_stay_room_assignments_active_room`: `UNIQUE (room_id) WHERE (status = 'active')` — prevents two active stays from occupying the same room simultaneously (`409 room_currently_occupied`).
    - `uq_stay_room_assignments_active_stay`: `UNIQUE (stay_id) WHERE (status = 'active')` — prevents a single-room stay from having two simultaneous active rooms (`409 stay_already_active`).
- **Room mutation race guards:** `deactivate_room()` and `update_room_operational_state()` now lock the `rooms` row (`SELECT ... FOR UPDATE`) and reject deactivating or moving an actively occupied room into `cleaning`/`maintenance` (`409 room_currently_occupied`).

## 3. Lifecycle Transitions & Workflows

- **Reservation-based check-in (`POST /api/v1/reservations/{booking_id}/check-in`):**
  - Requires `booking.status == confirmed`, matching hotel property, active & `ready` room, no active occupancy, active guest, and valid occupant/capacity count.
  - Atomically creates `Stay(active)` + `StayRoomAssignment(active)`, moves `Booking` → `checked_in` and `RoomAllocation` → `occupied`, and writes transactional `audit_logs` entries.
- **Walk-in check-in (`POST /api/v1/stays/walk-in`):**
  - Accepts exactly one of `primary_guest_id` or `new_guest` (reusing Phase 06 normalization & masking helpers inside the same transaction so failures roll back guest creation too).
  - Creates `Booking(source='walk_in', status='checked_in')`, `BookingOccupant`, `RoomAllocation(occupied)`, `Stay(active)`, `StayRoomAssignment(active)`, and audit records atomically.
- **Stay extension (`POST /api/v1/stays/{stay_id}/extend`):**
  - Validates active stay, strictly later departure, and future allocation conflicts (enforced by both app check and GiST constraint).
  - Preserves `agreed_nightly_rate` and records `original_nightly_rate`, `extension_rate`, `extra_nights`, and `reason` in audit history.
- **Room transfer (`POST /api/v1/stays/{stay_id}/transfer-room`):**
  - Locks `Stay` and `{old_room_id, new_room_id}` in **deterministic sorted UUID order** to prevent deadlocks.
  - Mid-stay transfer splits the old `RoomAllocation` (`end_date = effective_date`, `status = released`) and inserts a new `OCCUPIED` allocation for `[effective_date, old_end_date)`. Same-day transfer (`effective_date == alloc.start_date`) marks the old allocation `released` without altering `start_date`/`end_date`. Transfers past `alloc.end_date` are rejected with `400 invalid_transfer_date` (extend the stay first).
  - Closes old `StayRoomAssignment` as `transferred`, opens new `active` assignment, transitions vacated room to `cleaning` (with `RoomOperationalConditionHistory` record), and logs audit history atomically.
  - Checked-in transfers retain the booking's agreed accommodation rate. Submit any authorized charge adjustment or discount separately through the reservation financial endpoints. An override in the active transfer request returns `400 transfer_rate_override_not_allowed`.
- **Checkout (`POST /api/v1/stays/{stay_id}/check-out`):**
  - Evaluates balance via `PaymentBalanceProvider`, sets `Stay.status = completed` and `actual_check_out_at`, closes active `StayRoomAssignment` as `ended`, sets `Booking.status = checked_out`, releases active `RoomAllocation` (`released`), moves vacated room(s) to `cleaning` (never `ready`), and records `RoomOperationalConditionHistory` + audit entries atomically.
- Legacy `/api/v1/bookings/{id}/check-in`, `/check-out`, `/extend`, and `/change-room` routes delegate to the same transactional helpers in `stays/service.py`. Before check-in, `/change-room` moves the whole reservation, so `effective_date` must be the arrival date. An authorized rate override there reprices the booking.

## 4. Payment Integration Boundary

Defined in `src/stayeasy/modules/stays/payment_port.py`:

- `BalanceLookupResult(status="confirmed" | "unavailable", balance=BookingBalance | None, reason)`.
- `SqlAlchemyPaymentBalanceProvider` never returns a default zero balance when ledger queries fail (`SQLAlchemyError` → `status="unavailable", balance=None`).
- A confirmed balance at or below zero permits checkout. Any credit remains in the ledger.
- A positive balance requires `override_balance_check: true`, a nonblank `override_reason`, and a manager or administrator with `stays.force_check_out`.
- Checkout with unavailable balance verification returns `409 balance_verification_unavailable`.
- The checkout audit records the approving manager, responsible staff member, timestamp, reason, and confirmed outstanding amount in the same transaction. The authorized caller performs and approves the exception. A checkout exception preserves the receivable.

## 5. Idempotency

All five critical stay mutations reuse `idempotency_records` with canonical SHA-256 hashing and concurrent rollback-and-replay handling:

- `stay:check_in` — `POST /api/v1/reservations/{booking_id}/check-in`
- `stay:walk_in` — `POST /api/v1/stays/walk-in`
- `stay:extend` — `POST /api/v1/stays/{stay_id}/extend`
- `stay:transfer_room` — `POST /api/v1/stays/{stay_id}/transfer-room`
- `stay:check_out` — `POST /api/v1/stays/{stay_id}/check-out`

The path ID (`booking_id` or `stay_id`) is included in the canonical hash so reusing a key across different records yields `409 idempotency_key_reused`.

## 6. Permissions & API Endpoints

| Permission | Baseline Roles | Scope |
|---|---|---|
| `stays.read` | Admin, Manager, Receptionist | List/get stays and assignments |
| `stays.check_in` | Admin, Manager, Receptionist | Check in reservation or walk-in |
| `stays.check_out` | Admin, Manager, Receptionist | Check out active stay |
| `stays.extend` | Admin, Manager, Receptionist | Extend active stay |
| `stays.room_change` | Admin, Manager, Receptionist | Transfer active stay room |
| `stays.occupancy.read` | Admin, Manager, Receptionist | Arrivals, departures, in-house, occupancy |
| `stays.history.read` | Admin, Manager | Stay lifecycle audit & assignment trail |
| `stays.force_check_out` | Admin, Manager | Override balance check on checkout |
| `dashboard.read` | Admin, Manager, Receptionist | Dashboard summary |

Canonical routes under `/api/v1/`:

- `POST /reservations/{booking_id}/check-in`
- `POST /stays/walk-in`
- `GET /stays`, `GET /stays/{stay_id}`, `GET /stays/{stay_id}/history`
- `POST /stays/{stay_id}/extend`
- `POST /stays/{stay_id}/transfer-room`
- `POST /stays/{stay_id}/check-out`
- `GET /operations/arrivals`, `GET /operations/departures`, `GET /operations/in-house`, `GET /operations/occupancy`

## 7. Pending Business Decisions (Blocked / Deferred)

- **No-show workflow (`POST /reservations/{id}/no-show`):** Intentionally not exposed until no-show cutoffs, grace periods, and allocation-release rules are approved.
- Standard check-in/checkout times, early check-in, and late checkout fee/grace policies.
- Stay extension pricing rules.
- Early checkout handling of unused reserved dates (currently releases remaining allocation on checkout).
- Mandatory guest ID verification rules and children/extra-bed capacity exceptions.
