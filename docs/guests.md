# StayEasy Guest Management (Phase 06)

## 1. Architecture & Data Minimization

Guest profiles live in [models.py](file:///home/lucifer/Desktop/StaySafe/src/stayeasy/modules/guests/models.py) and represent **reusable people**, never bookings:
- **`guests`:** `id` (UUID v4), `hotel_id` FK (`RESTRICT`), `full_name`, `normalized_name` (indexed), optional `phone`, `phone_normalized` (indexed, **NOT unique** — shared/family contact numbers are allowed), optional `email` (indexed, **NOT unique**), optional `nationality`, optional `address`, `notes`, `is_archived` (indexed), `archived_at`, `archived_by_id`, `archive_reason`, legacy inline masked `id_type`/`id_reference`, timestamps.
- **`guest_identification_references`:** Privacy-minimized, **masked-only** references (`document_type`: `aadhaar`, `passport`, `national_id`, `driving_license`, `voter_id`, `other`; `masked_reference` e.g. `********9012`; `verification_status`: `unverified` | `verified` | `rejected`; `CHECK (verification_status <> 'verified' OR verified_at IS NOT NULL)`; `verified_at`, `verified_by_id`, `recorded_by_id`, `notes`).
- Raw identification numbers are masked immediately in `mask_document_reference()` before persisting. **ID-proof image uploads, OCR, passport scanning, biometrics, and external verification are intentionally NOT implemented.**

## 2. Contact Normalization & Duplicate Detection

Implemented in [rules.py](file:///home/lucifer/Desktop/StaySafe/src/stayeasy/modules/guests/rules.py):
- **Phone:** Supports Indian 10-digit / `0`-prefixed / `91`-prefixed numbers (normalized to `+91...`) and international `+` numbers (7–15 digits). Clearly separates missing (`None`/blank) from invalid formats.
- **Email:** Optional; lowercased and format-validated when provided.
- **Duplicate detection:** Runs on `POST /api/v1/guests` and returns non-blocking `duplicate_suggestions`:
  - `exact`: matching normalized name AND (phone OR email).
  - `possible`: matching normalized name, OR phone, OR email.
  - Profiles are **never auto-merged**.

## 3. Occupant & Capacity Validation Foundation

`validate_booking_occupants()` in [rules.py](file:///home/lucifer/Desktop/StaySafe/src/stayeasy/modules/guests/rules.py) is reused directly by `bookings/service.py`:
- Enforces `guest_count >= 1` and `guest_count <= room_capacity`.
- Prevents duplicate `guest_id` participation inside the same booking context.
- Ensures at most one `is_primary=True` occupant matching `primary_guest_id`.
- Policies for children, infants, extra beds, and occupancy overrides remain **pending business confirmation**.

## 4. Privacy, Search & Permissions

- **List/search responses (`GuestSummaryResponse`)** omit `id_reference`, `masked_reference`, and `address`.
- **Body-based search (`POST /api/v1/guests/search`)** keeps PII out of URLs and access logs.
- **Sensitive detail reads (`GET /api/v1/guests/{guest_id}`)** record `guest.sensitive_accessed` in `audit_logs` when callers with `guests.read_sensitive` access sensitive fields.
- **Audit safety:** Guest audit records log boolean presence flags (`has_phone`, `has_email`, `has_id_type`) or `changed_fields` / `reference_id` — never raw ID numbers or personal contact strings.

### Permissions (Migration `0004_phase06_guests`)

- `guests.read`, `guests.create`, `guests.update`, `guests.manage`, `guests.identity.read`, `guests.identity.manage` -> `admin`, `manager`, `receptionist`.
- `guests.archive`, `guests.reactivate`, `guests.history.read`, `guests.read_sensitive` -> `admin`, `manager`.
- Marking an ID reference `verified` or `rejected` requires `guests.read_sensitive` (receptionists can record `unverified` references only).

## 5. REST API Endpoints (`/api/v1/`)

- `GET /guests` (data-minimized paginated listing, filterable by `is_archived`)
- `POST /guests/search` (PII-safe body search by `guest_id`, `query`, `full_name`, `phone`, `email`)
- `POST /guests` (creates guest + returns non-blocking `duplicate_suggestions`)
- `GET /guests/{guest_id}` (permission-aware masking + sensitive-access audit)
- `PATCH /guests/{guest_id}`
- `POST /guests/{guest_id}/archive` & `POST /guests/{guest_id}/reactivate`
- `GET /guests/{guest_id}/identification`, `POST /guests/{guest_id}/identification`, `PATCH /guests/{guest_id}/identification/{reference_id}`

*(Note: Real booking history route `GET /api/v1/guests/{guest_id}/bookings` already exists in the `bookings` module backed by PostgreSQL; no fake history endpoints were added.)*

## 6. Pending Policies

- Data retention, deletion/anonymization, and personal-data correction workflows.
- Whether full ID numbers or ID-proof document scans will ever be required (requires separate storage, access control, encryption, and compliance review).
- Children/infant/extra-bed occupancy rules and guest identity merge/reconciliation workflow.
