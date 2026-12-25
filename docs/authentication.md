# StayEasy Authentication, Authorization & Staff Management (Phase 04)

## 1. Architecture Overview

- **Authentication mechanism:** Opaque cryptographically random bearer tokens (`secrets.token_urlsafe(32)`, >= 256 bits) backed by server-side PostgreSQL sessions (`staff_sessions`). Only SHA-256 digests (`token_hash`) are stored — raw tokens are returned once on login and never persisted or logged.
- **No JWT / refresh token infrastructure** is used in Phase 04.
- **HTTPS requirement:** TLS must be terminated at the reverse proxy in production before exposing login or bearer-token endpoints.

## 2. Password Hashing & Policy

- **Algorithm:** Argon2id via `argon2-cffi==25.1.0` (`Type.ID`), configurable via:
  - `STAYEASY_ARGON2_TIME_COST` (default `3`)
  - `STAYEASY_ARGON2_MEMORY_COST_KIB` (default `65536` = 64 MiB)
  - `STAYEASY_ARGON2_PARALLELISM` (default `4`)
- **Automatic rehashing:** On successful login, `verify_and_check_rehash()` upgrades both legacy Phase 01 `scrypt$` hashes and older Argon2id parameter hashes automatically inside the same transaction.
- **Password policy:** Minimum `12` chars (configurable via `STAYEASY_PASSWORD_MIN_LENGTH`), max `256` chars (passphrase-friendly, rejects oversized inputs), rejects whitespace-only, overly repetitive passwords, and passwords containing the email local part.
- **Timing / enumeration defense:** Unknown email logins perform a dummy Argon2id verification and return the exact same generic `401 invalid_credentials` response as wrong passwords or disabled accounts.

## 3. Session Lifecycle

- Sessions live in `staff_sessions` with `token_hash` (unique), `created_at`, `expires_at` (indexed), `last_used_at`, `revoked_at`, `revoked_by_id`, and `revocation_reason`.
- Fixed expiration defaults to `STAYEASY_SESSION_TTL_MINUTES=480` (8 hours; provisional pending business confirmation).
- Sessions are immediately rejected when expired, revoked, or linked to a disabled staff account.
- **Password change (`POST /api/v1/auth/change-password`)** and **admin password reset (`POST /api/v1/staff/{staff_id}/reset-password`)** revoke all active sessions for that user atomically.
- **Deactivation (`POST /api/v1/staff/{staff_id}/deactivate`)** immediately revokes all active sessions.
- Expired session rows can be pruned via `cleanup_expired_sessions(db)` (indexed on `expires_at`).

## 4. Normalized RBAC & Permission Catalog

Tables added in migration `0002_phase04_auth_rbac`:
- `roles` (`admin`, `manager`, `receptionist`)
- `permissions` (33 canonical `resource.action` entries with `is_implemented` flag)
- `role_permissions` (role -> permission mapping)
- `staff_roles` (staff -> role mapping; supports multi-role assignment)
- `staff_permission_overrides` (explicit per-user `allow` / `deny` overrides)
- `login_attempts` (SHA-256 `identifier_hash` + `source_ip_key` sliding-window throttling)

Authorization always reads live RBAC state from PostgreSQL on every request (no stale claims cached in tokens), applying **deny-by-default** enforcement through FastAPI dependencies (`require_permissions`, `require_any_permission`, `require_roles`).

### Proposed Baseline Role-Permission Matrix (Pending Business Confirmation)

- **Administrator (`admin`):** Full catalog including `staff.*`, `roles.read`, `roles.manage`, `audit.read`, `hotel.manage`. (Does **not** grant PostgreSQL superuser or DDL privileges.)
- **Manager (`manager`):** Reception operations + `staff.read`, `roles.read`, `audit.read`, `rooms.manage`, `guests.read_sensitive`, `bookings.override_rate`, `stays.force_check_out`, `payments.refund`, `payments.reverse`, `reports.read`. Cannot create/deactivate staff, reset passwords, manage roles, or modify hotel configuration.
- **Receptionist (`receptionist`):** `rooms.read`, `rooms.state_update`, `guests.read`, `guests.manage`, `bookings.read/create/manage/cancel`, `stays.check_in/check_out/extend/room_change`, `payments.read`, `payments.record`, `dashboard.read`.

### Safeguards Against Privilege Escalation

- Users cannot modify their own roles, permission overrides, or active/deactivated status.
- Non-`roles.manage` callers cannot assign the `admin` role or reset an admin's password.
- **Concurrency-safe last-administrator protection:** `SELECT ... FOR UPDATE` locks active admin rows inside PostgreSQL before deactivation, role demotion, or `admin` role removal.
- Removing `roles.manage` from the `admin` role is blocked (`admin_lockout_prevented`).

## 5. Initial Administrator Bootstrap (CLI Only)

No default admin credentials or fake staff accounts are ever seeded. Run:

```bash
# Option A: interactive TTY prompt (password hidden via getpass)
uv run python scripts/bootstrap_admin.py

# Option B: protected environment variables (never printed or audited)
STAYEASY_BOOTSTRAP_ADMIN_EMAIL=admin@example.com \
STAYEASY_BOOTSTRAP_ADMIN_NAME="Hotel Admin" \
STAYEASY_BOOTSTRAP_ADMIN_PASSWORD="..." \
uv run python scripts/bootstrap_admin.py
```

Protected by PostgreSQL transaction advisory lock (`pg_advisory_xact_lock`), preventing duplicate initial administrators even under concurrent invocations.

## 6. Login Abuse Protection & Security Audit

- PostgreSQL-backed sliding-window throttling (`login_max_attempts=5`, `login_window_minutes=15`, `login_throttle_minutes=15`) returns `429 login_throttled` with `Retry-After` header. Never causes permanent account lockout; resets on successful login.
- Client IP uses direct peer address by default; `X-Forwarded-For` is ignored unless `STAYEASY_TRUST_PROXY_HEADERS=true` AND peer IP is listed in `STAYEASY_TRUSTED_PROXY_IPS`.
- **Security events recorded in `audit_logs`:** `auth.login_succeeded`, `auth.login_failed`, `auth.login_throttled`, `auth.logout`, `auth.password_changed`, `auth.password_reset`, `auth.sessions_revoked`, `auth.bootstrap_admin_created`, `auth.access_denied`, `staff.created`, `staff.updated`, `staff.activated`, `staff.deactivated`, `rbac.staff_roles_updated`, `rbac.permission_override_set`, `rbac.role_permissions_updated`.
- Passwords, password hashes, raw bearer tokens, cookies, and authorization headers are never stored or logged and are recursively redacted by both `audit.service.sanitize_audit_payload()` and `core.logging.JsonLogFormatter`.

## 7. Known Limitations & Pending Decisions

- **Database topology discrepancy:** Per user instruction, Phase 04 runs inside the single remote PostgreSQL database **`"StaySafe"`** using `appuser` (`rolcreaterole=False`). Separate `stayeasy_migrator`/`stayeasy_runtime` roles and a separate `stayeasy_test` DB remain recommended before production.
- **TLS on remote PostgreSQL:** Currently disabled on the VPS server (`ssl_active: False`); enable TLS and rotate credentials before production.
- **Internet-facing rate limiting:** Application-level PostgreSQL throttling is a strong baseline, but reverse-proxy/WAF rate limiting and bot protection are recommended before public exposure.
- **Pending business confirmation:** Final session TTL, password policy rules, final role-permission matrix, and account-recovery flow.
