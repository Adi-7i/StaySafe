# StayEasy Property & Room Management (Phase 05)

## 1. Data Model & Single-Property Invariant

All entities live in [models.py](file:///home/lucifer/Desktop/StaySafe/src/stayeasy/modules/hotel/models.py) and share `UUID` v4 primary keys and timezone-aware UTC timestamps:

- **`hotels` (single property):** Enforced at the database level via `singleton_key BOOLEAN NOT NULL UNIQUE DEFAULT TRUE CHECK (singleton_key IS TRUE)` and `CHECK (currency_code ~ '^[A-Z]{3}$')`. Includes structured address (`address`, `city`, `state`, `country`, `postal_code`), contact info, timezone, currency, and provisional check-in/out times. No fictional hotel data is seeded.
- **`floors`:** `hotel_id` FK (`RESTRICT`), unique `floor_number` (supports basements `-10..-1`, ground `0`, upper floors `1..200`), `name`, `display_order` (indexed), `description`, `is_active`. Deactivating a floor with active rooms is blocked (`409 floor_has_active_rooms`); rooms are never cascade-deleted.
- **`room_types`:** `hotel_id` FK (`RESTRICT`), unique uppercase `code`, `name`, `description`, authoritative `climate_type` (`ac` | `non_ac`), `max_occupancy >= 1`, `base_rate NUMERIC(12, 2) >= 0`, `is_active`. Deactivating a room type with active rooms is blocked (`409 room_type_has_active_rooms`).
- **`rooms`:** `hotel_id` FK (`RESTRICT`), unique string `room_number` (supports `"101"`, `"G-01"`, `"PENT-A"`), `floor_id` FK (`RESTRICT`), `room_type_id` FK (`RESTRICT`), optional `capacity_override` (`>= 1`), optional `base_rate_override` (`NUMERIC(12, 2) >= 0`), `is_active`, `operational_state` (`ready` | `cleaning` | `maintenance`), `notes`, and deactivation attribution (`deactivated_at`, `deactivated_by_id`, `deactivation_reason`).
  - `climate_type` is derived from `room_type` (single authoritative source, avoiding duplicate conflicting flags).
  - `effective_base_rate` returns `base_rate_override` when present, otherwise `room_type.base_rate`; `rate_source` reports `"room_override"` vs `"room_type"`.
- **`room_operational_condition_history`:** Append-only history of operational condition transitions (`from_condition`, `to_condition`, `reason`, `changed_by_id`, `correlation_id`, `occurred_at`). General property/floor/room-type/room configuration history reuses immutable `audit_logs` in the same transaction.

## 2. Three Strictly Separate Room Status Concepts

1. **Inventory activation (`rooms.is_active`):** `true` (active inventory) / `false` (deactivated without deleting history).
2. **Operational condition (`rooms.operational_state`):** `ready` / `cleaning` / `maintenance`.
3. **Reservation & occupancy state (`AVAILABLE` / `RESERVED` / `OCCUPIED`):** Never stored as a mutable column on `rooms`. Always derived from `room_allocations` and `stays`. The floor-wise overview (`/api/v1/rooms/overview/by-floor`) intentionally omits reservation/occupancy counts rather than fabricating them.

## 3. Operational Condition Transitions (Provisional Policy)

Defined in [rules.py](file:///home/lucifer/Desktop/StaySafe/src/stayeasy/modules/hotel/rules.py):
- `ready` -> `cleaning` | `maintenance`
- `cleaning` -> `ready` | `maintenance`
- `maintenance` -> `cleaning` | `ready` *(cleaning recommended before returning to service; pending business confirmation)*
- Same-state transitions are rejected (`409 invalid_operational_transition`).

Each transition writes both `room_operational_condition_history` and `audit_logs` atomically inside one transaction.

## 4. Deactivation Guards

- **Room deactivation (`POST /api/v1/rooms/{room_id}/deactivate`):** Checks `room_allocations` for active (`reserved` / `occupied`) allocations and blocks deactivation (`409 room_has_active_allocations`). Always soft-deactivates with reason, actor, and timestamp.
- **Floor / room-type deactivation:** Blocked when active rooms still reference them (`409 floor_has_active_rooms` / `409 room_type_has_active_rooms`).

## 5. Granular Permissions (Phase 05 Updates)

Added in migration `0003_phase05_property_rooms`:
- `rooms.rates_manage` — granted to `admin` only (required when creating room types, changing `room_type.base_rate`, or setting/changing `room.base_rate_override`).
- `rooms.history_read` — granted to `admin` and `manager` (NOT `receptionist`).
- Existing Phase 05 permissions (`hotel.manage`, `rooms.read`, `rooms.manage`, `rooms.state_update`) marked `is_implemented = true`.

## 6. Versioned REST API Endpoints (`/api/v1/`)

- Property: `GET /property` (alias `/hotel`), `PATCH /property`, `PUT /hotel`
- Floors: `GET /floors`, `POST /floors`, `GET /floors/{floor_id}`, `PATCH /floors/{floor_id}`
- Room types: `GET /room-types`, `POST /room-types`, `GET /room-types/{room_type_id}`, `PATCH /room-types/{room_type_id}`
- Rooms: `GET /rooms` (paginated, filterable by `floor_id`, `room_type_id`, `climate_type`, `is_active`, `operational_state`, `q`; sortable by `room_number`, `floor_number`, `created_at`), `POST /rooms`, `GET /rooms/{room_id}`, `PATCH /rooms/{room_id}`, `POST /rooms/{room_id}/activate`, `POST /rooms/{room_id}/deactivate`, `PATCH /rooms/{room_id}/operational-condition` (alias `/state`), `GET /rooms/{room_id}/history`
- Floor-wise overview: `GET /rooms/overview/by-floor` (2 eager-loaded queries, zero N+1)

## 7. Pending Decisions

- Whether `maintenance` -> `ready` should require an intermediate `cleaning` step.
- Whether `manager` should receive `rooms.rates_manage`.
- Standard property timezone, currency code, and check-in/checkout cutoff times.
