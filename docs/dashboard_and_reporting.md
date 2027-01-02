# StayEasy — Phase 10: Dashboard, Search & Reporting

This document describes StayEasy's polling-friendly operational dashboard, floor-wise overview, permission-gated unified search, and authoritative operational/financial reports.

## 1. Architecture & Reuse

- **Dashboard & Search (`src/stayeasy/modules/dashboard/`)** — Read-only query services reusing:
  - `availability.service.get_availability_summary()` for `/api/v1/dashboard/availability`.
  - `stays.service.get_operations_occupancy()` for `/api/v1/dashboard/occupancy`.
  - `payments` & `financial_adjustments` tables for gated daily collection summaries.
- **Reports (`src/stayeasy/modules/reports/`)** — Read-only operational and financial reports reusing `payments.balance.calculate_balance()` so balances agree identically across reservations, stays, checkout, reconciliation, and reports.
- No CQRS, event sourcing, Elasticsearch, Redis, WebSockets, SSE, or materialized views are introduced; dashboards use ordinary REST API polling.

## 2. Room Status Separation & Occupancy Definitions

- Authoritative concepts remain strictly separate:
  - Inventory activation (`rooms.is_active`)
  - Operational condition (`rooms.operational_state`: `ready`, `cleaning`, `maintenance`)
  - Reservation availability (`room_allocations`)
  - Actual occupancy (`stay_room_assignments` where `status = 'active'`)
- **Display precedence rule** (for mutually exclusive dashboard buckets without mutating domain states):
  `occupied > reserved_not_occupied > maintenance > cleaning > ready_available`
- **Occupancy denominators** (zero denominators safely return `0.00%`):
  - Active inventory denominator: `occupied_rooms / active_rooms * 100`.
  - Ready inventory denominator: `occupied_rooms / (occupied_rooms + ready_unoccupied_rooms) * 100`.
  - Both numerator and denominator are returned alongside every percentage.

## 3. Centralized & Global Search

- `POST /api/v1/search` (body-based so search terms/PII never appear in URLs or proxy logs):
  - Returns only entity types permitted for the caller (`search.guests`, `search.reservations`, `search.stays`, `rooms.read`). Returns `403` if none of the requested entities are permitted.
  - Bounded `limit_per_entity` (`1..25`), parameterized SQL queries, no sensitive ID references.
- `POST /api/v1/search/reservations`:
  - Combines filters across booking reference (exact match prioritized), reservation/stay ID, guest name, room number (`EXISTS` subquery prevents join duplicates), source, arrival/departure ranges, booking status, and stay status with deterministic tie-breaker sorting (`Booking.id ASC`).

## 4. Operational & Financial Report Definitions

- All reports resolve `Hotel.timezone` and `Hotel.currency_code` from PostgreSQL (fallback to `Settings`), converting business dates to half-open UTC bounds `[start_utc, end_utc)`. Date ranges reject reversed windows and cap at `366` days.
- **`GET /api/v1/reports/occupancy`** — Counts nights held by reservations without a stay, plus booked nights of active and completed stays. An early checkout ends the count at the hotel-local checkout date, and a room transfer is counted once.
- **`GET /api/v1/reports/check-ins`** — Completed `stays` rows by `actual_check_in_at` (room transfers never inflate check-in counts).
- **`GET /api/v1/reports/check-outs`** — Completed `stays` rows by `actual_check_out_at`; settlement fields (`outstanding_balance`, `payment_status`) are populated **only** with `reports.outstanding.read` or `payments.read`. `balance_basis: current_live_balance` describes the financial calculation.
- **`GET /api/v1/reports/reservations`** — Clearly separates `created_in_period_count` (`bookings.created_at`) from `scheduled_arrivals_in_period_count` (`bookings.check_in_date`), with source, status, and room-type breakdowns.
- **`GET /api/v1/reports/collections`** — **Daily recorded collections** (NOT recognized revenue or bank settlement), organized by `payments.occurred_at`. Separates `gross_receipts` (`cash`, `upi`, `card`), `completed_refunds`, `payment_reversals`, and `net_recorded_collections`. Discounts are excluded.
- **`GET /api/v1/reports/outstanding-balances`** — **Current live balances** (`balance_basis = "current_live_balance"`, NOT historical as-of cutoffs) across `all`, `active_stays`, `future_reservations`, or `completed_stays`. Reuses `calculate_balance()` and exposes negative/overpayment credit separately (`total_overpaid_credit`).

## 5. Permissions Matrix

| Permission | Baseline Roles | Scope |
|---|---|---|
| `dashboard.read` | Admin, Manager, Receptionist | Overview, floors, availability, occupancy |
| `dashboard.financial.read` | Admin, Manager | Daily financial summary inside `/dashboard/overview` |
| `search.guests` | Admin, Manager, Receptionist | Guests inside global search |
| `search.reservations` | Admin, Manager, Receptionist | Reservations search & global search |
| `search.stays` | Admin, Manager, Receptionist | Stays inside global search |
| `reports.read` | Admin, Manager | Legacy `/daily` and `/pending-balances` |
| `reports.occupancy.read` | Admin, Manager | `/reports/occupancy` |
| `reports.arrivals.read` | Admin, Manager, Receptionist | `/reports/check-ins` |
| `reports.departures.read` | Admin, Manager, Receptionist | `/reports/check-outs` (financials gated) |
| `reports.reservations.read` | Admin, Manager | `/reports/reservations` |
| `reports.collections.read` | Admin, Manager | `/reports/collections` |
| `reports.outstanding.read` | Admin, Manager | `/reports/outstanding-balances` |

## 6. Migration & Indexes (`0008_phase10_reporting`)

Added justified non-duplicate B-tree indexes:

- `ix_bookings_created_at` on `bookings (created_at)`
- `ix_stays_actual_check_in_at` on `stays (actual_check_in_at)`
- `ix_stays_actual_check_out_at` on `stays (actual_check_out_at)`

## 7. Query Plans (`EXPLAIN ANALYZE` on Remote PG 19.0)

Measured directly on `"StaySafe"` during Phase 10 verification (tiny synthetic dataset: 2 bookings, 1 stay, 5 payment rows — `Seq Scan` is optimal for 1-page tables; re-evaluate with production row counts):

- `collections_agg` (`GROUP BY method, payment_type` over 1-day `occurred_at`): `HashAggregate` → `Seq Scan on payments`, planning `0.207 ms`, execution `0.058 ms` (1 shared buffer hit).
- `check_ins_window` (`ORDER BY actual_check_in_at DESC LIMIT 50`): `Limit` → `Sort` → `Seq Scan on stays`, planning `0.134 ms`, execution `0.036 ms` (4 shared buffer hits).
- `reservations_created` (`COUNT(id)` over 1-day `created_at`): `Aggregate` → `Seq Scan on bookings`, planning `0.206 ms`, execution `0.030 ms` (1 shared buffer hit).

## 8. Polling & Pending Reporting Decisions

- **Polling:** Clients should poll `/api/v1/dashboard/overview` and `/api/v1/dashboard/floors` using ordinary HTTPS GET intervals tuned to measured latency and desk load (no WebSockets/SSE/Redis).
- **Pending business decisions:**
  - Non-midnight hotel business-day cutoff (currently uses hotel-local midnight).
  - Final occupancy denominator policy (whether maintenance rooms should be excluded by default).
  - Collection attribution date basis (`occurred_at` vs future accounting date) and historical reversal restatement rules.
  - True historical as-of balance snapshots (currently live balances only).
  - Maximum allowed report date range (currently 366 days) and archived-guest visibility in operational reports.
