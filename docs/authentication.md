# StayEasy authentication, authorization and staff management

## 1. Architecture Overview

- **Authentication mechanism:** Opaque cryptographically random bearer tokens (`secrets.token_urlsafe(32)`, >= 256 bits) backed by server-side PostgreSQL sessions (`staff_sessions`). Only SHA-256 digests (`token_hash`) are stored — raw tokens are returned once on login and never persisted or logged.
- The application's credential lifecycle uses opaque sessions only.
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
- Password changes, staff password resets, operator administrator recovery, deactivation, and changed role assignments revoke earlier sessions atomically. Reactivated staff must sign in again. [Session revocation guarantees](V1.1.1_Session_Revocation_Guarantees.md)
- Expired session rows can be pruned via `cleanup_expired_sessions(db)` (indexed on `expires_at`).

## 4. Normalized RBAC & Permission Catalog

Tables added in migration `0002_phase04_auth_rbac`:
- `roles` (`admin`, `manager`, `receptionist`)
- `permissions` (canonical permission codes and implementation flags)
- `role_permissions` (role -> permission mapping)
- `staff_roles` (staff -> role mapping; supports multi-role assignment)
- `staff_permission_overrides` (explicit per-user `allow` / `deny` overrides)
- `login_attempts` (SHA-256 `identifier_hash` + `source_ip_key` sliding-window throttling)

Authorization always reads live RBAC state from PostgreSQL on every request (no stale claims cached in tokens), applying **deny-by-default** enforcement through FastAPI dependencies (`require_permissions`, `require_any_permission`, `require_roles`).

### Operational roles and staff management

- **Administrator (`admin`):** Full catalog including `staff.*`, `roles.read`, `roles.manage`, `audit.read`, `hotel.manage`. (Does **not** grant PostgreSQL superuser or DDL privileges.)
- **Manager (`manager`):** Reception operations, approved audit and reporting, room management, sensitive guest reads, and approved operational and financial overrides. Staff administrative routes additionally require the administrator role.
- **Receptionist (`receptionist`):** `rooms.read`, `rooms.state_update`, `guests.read`, `guests.manage`, `bookings.read/create/manage/cancel`, `stays.check_in/check_out/extend/room_change`, `payments.read`, `payments.record`, `dashboard.read`.

### Safeguards Against Privilege Escalation

- Users cannot modify their own roles, permission overrides, or active/deactivated status.
- Administrative account operations require the administrator role and the applicable granular grant. Staff profile updates accept `full_name`. All administrator accounts and the administrator role map are protected from ordinary security and lifecycle changes.
- Per-user denies take precedence. New allows require an approved and configured role grant. An account role change removes allows that fall outside the destination role entitlements. Account-related audit target families also require administrator role and `staff.read`. [Account permission matrix](V1.1.1_Account_Permission_Matrix.md)

## 5. Administrator terminal operations

An authorized operator runs `uv run stayeasy admin bootstrap` from an interactive terminal after the compatible migration. The command verifies eligibility, prompts for a hidden confirmed password and commits the staff record, canonical role, singleton initialization evidence and audit in one transaction. Refer to the [operator guide](V1.1.1_Admin_Bootstrap_Operator_Guide.md).

Run `uv run stayeasy admin reset-password` to recover an existing administrator credential. The command verifies recorded initialization, preserves status and revokes sessions in the recovery transaction. [Recovery operator guide](V1.1.1_Admin_Recovery_Operator_Guide.md)

Use HTTPS to submit staff credentials. Give initial or replacement passwords to the intended recipient privately in person or through an approved protected channel.

## 6. Login Abuse Protection & Security Audit

- PostgreSQL-backed sliding-window throttling (`login_max_attempts=5`, `login_window_minutes=15`, `login_throttle_minutes=15`) returns `429 login_throttled` with `Retry-After` header. Never causes permanent account lockout; resets on successful login.
- Client IP uses direct peer address by default; `X-Forwarded-For` is ignored unless `STAYEASY_TRUST_PROXY_HEADERS=true` AND peer IP is listed in `STAYEASY_TRUSTED_PROXY_IPS`.
- Recorded events include `auth.login_succeeded`, `auth.login_failed`, `auth.login_throttled`, `auth.logout`, `auth.password_changed`, `auth.password_reset`, `auth.sessions_revoked`, `auth.admin_bootstrapped`, `auth.admin_password_reset`, `auth.access_denied`, `staff.created`, `staff.updated`, `staff.activated`, `staff.deactivated`, `rbac.staff_roles_updated`, `rbac.permission_override_set`, and `rbac.role_permissions_updated`.
- Audit and routine logs omit password and token material. PostgreSQL stores the Argon2id credential hash and bearer-token digest in their dedicated account and session records.

## 7. Known Limitations & Pending Decisions

- **Database topology discrepancy:** Per user instruction, Phase 04 runs inside the single remote PostgreSQL database **`"StaySafe"`** using `appuser` (`rolcreaterole=False`). Separate scoped migrator and runtime roles remain a release gate. Tests use disposable schemas on the authorized database.
- **TLS on remote PostgreSQL:** Currently disabled on the VPS server (`ssl_active: False`); enable TLS and rotate credentials before production.
- **Internet-facing rate limiting:** Application-level PostgreSQL throttling is a strong baseline, but reverse-proxy/WAF rate limiting and bot protection are recommended before public exposure.
- **Pending business confirmation:** Exceptional administrator reactivation, mandatory first-login password change, and any alternate credential delivery workflow.
