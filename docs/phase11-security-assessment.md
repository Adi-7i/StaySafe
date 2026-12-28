# Phase 11 security assessment

> The initial Phase 11 assessment below predates the approved same-database PostgreSQL run. The final validation report records the current execution evidence.

## Live PostgreSQL observations

The application connection reached `StaySafe` as `appuser`. PostgreSQL reported `CREATEDB`, CREATE on `public`, and ownership of the ordinary payment, adjustment and audit tables. It reported no superuser or role-creation privilege. The ordinary application schema was on revision 0008. The new append-only revision was tested in fixture schemas. The connection observed by the catalog probe did not use TLS.

Schema isolation checks the active path for ordinary name resolution. The owner account still has rights to explicitly qualified application objects. Those rights and the unencrypted transport are deployment blockers. A distinct restricted-runtime privilege test is blocked because the application account is also the isolated schema owner. The audit left role configuration and ordinary data untouched. [PostgreSQL schema and search path semantics](https://www.postgresql.org/docs/19/ddl-schemas.html).

## Initial Phase 11 evidence

The assessment covered StayEasy routes, service-layer checks, PostgreSQL migration source, and locked dependencies. HTTP negative cases used the local test application and synthetic identifiers. Current authorization evidence covers the dependency layer. The two missing `stayeasy_test` URLs prevent verification of persisted sessions, RBAC grants, role privileges and catalog controls.

## Authorization and session coverage

| Surface | Gate or behavior checked | Verification |
|---|---|---|
| `/auth/me`, `/auth/logout`, `/auth/change-password` | Authenticated active session; password change/logout revocation | Unit and route checks. Live logout/disabled-account fixture collected; expiry/reset remain to be demonstrated with actual records. |
| `/staff/*`, `/roles/*` | Separate staff read, create, update, activate, deactivate, reset and revoke grants; role management separate | Source map and negative HTTP checks. Two profile-update permission checks verified. Two-active-admin competing mutations collected. |
| `/hotel`, `/property`, `/rooms/*`, `/floors/*`, `/room-types/*` | Inventory, configuration, rates, operational state and history grants | Route checks verified in part with synthetic actors. Live authority and persistence blocked. |
| `/guests/*` | Guest read/create/update/archive, identity permissions, sensitive read, dedicated booking history | Masking and history denial exercised. Live role assignments, scoped data and history remain unverified. |
| `/reservations/*`, `/bookings/*`, `/stays/*`, `/operations/*` | Booking lifecycle, rate override, check-in/out, extension, transfer, forced checkout and history | Route/source and policy tests. Live negative identifier and cross-module tests blocked. Single-property design intentionally shares operational records among users with the relevant grant. |
| Payment, refund, reversal, discount, adjustment and reconciliation routes | Payment read/record/history and separate correction/reconciliation permissions | HTTP policy tests and role map. Live corrections and reconciliation blocked. |
| `/dashboard/*`, `/search*`, `/reports/*` | Entity-specific search grants, dedicated financial dashboard/report permissions, restricted checkout financial fields | Denials verified with synthetic roles and an explicit missing occupancy grant. Real query visibility and report totals blocked. |
| `/audit/*` | Restricted audit reads; transactional append-only history | Source and offline trigger SQL verified. Live denial and privileges blocked. |

Bootstrap is CLI-only. Login uses an Argon2id password hash and server-side opaque sessions with stored digests. Unit tests exercised hashing, verification, rehash detection and digest behavior. The dedicated session tests still need PostgreSQL. The throttling key is identifier plus source IP and the first concurrent insert now uses a PostgreSQL upsert whose race test remains blocked. Source IP handling also depends on which address the ASGI server supplies and which proxy replaces incoming forwarding headers. Proxy topology and trusted hops remain unverified.

Parameterized ORM queries cover operational and report filters. The review included raw SQL in migrations, database bootstrap and advisory-lock use. The fixture’s generated schema and role identifiers come from a server-quoted role name and a generated hex suffix. Write schemas select permitted fields through explicit assignments. Many request models ignore extra JSON keys. Rejecting ignored extras across the API would change compatibility and was left for a contract decision. Functional and object-level authorization received defensive review and contract-level checks. Live negative record-access, query plans, input-volume boundaries and permission checks against persisted accounts remain blocked. [OWASP API Security Top 10](https://api-security.owasp.org/editions/2023/en/0x11-t10/).

Production settings reject debug mode, SQL echo, wildcard hosts and non-TLS runtime URLs. Docs default to disabled in production. Certificate and hostname verification, proxy header handling, and ASGI/proxy access and error logs require a deployed configuration audit. Runtime settings currently accept `sslmode=require`, which can provide transport encryption without checking both server certificate and hostname. [PostgreSQL libpq TLS documentation](https://www.postgresql.org/docs/19/libpq-ssl.html).

## Privacy and auditability

- ID references are masked at ingest and again when serializing restricted views as applicable. Raw ID files and biometric data are outside scope. Contact details are part of operational staff profiles; guest search and dashboard response contents still warrant live role verification.
- Audit writes are flushed within business transactions. Staff, inventory, guest, reservation, stay and financial changes have actor and timestamp fields, with coverage varying by action. Failed authorization writes are best effort and preserve the denial even if logging fails.
- Revision `0009` adds PostgreSQL mutation guards. Actual table ownership, inherited privileges, `ALTER TABLE` capability and server execution are release blockers. Free-text notes and external reference values remain subject to operational data handling rules.
- Structured and plain application log redaction were tested for synthetic values. The tracked working tree scan excluded the live `.env`, generated caches and Git history. `.env` mode was `0600` and it was absent from the index.

## Dependency and source tooling

| Check | Command or source | Result |
|---|---|---|
| Locked dependency inventory | `UV_CACHE_DIR=/tmp/stayeasy-uv uv export --locked --format requirements.txt --no-hashes --no-emit-project -o /tmp/stayeasy-p11-locked.txt` and direct parsing of `uv.lock` | Inventory includes 56 registry package/version pairs across platform and development variants. |
| Public advisories | `curl --silent --show-error --fail --max-time 15 --header 'Content-Type: application/json' --data-binary @/tmp/stayeasy-p11-osv-input.json --output /tmp/stayeasy-p11-osv-output.json https://api.osv.dev/v1/querybatch` | 56 responses, zero matched advisories, zero pagination tokens. Only ecosystem, package names and locked versions left the machine. No dependency update was justified by this response. [OSV batch query documentation](https://google.github.io/osv.dev/post-v1-querybatch/). |
| pip-audit | `uvx --from pip-audit pip-audit --disable-pip --no-deps -r /tmp/stayeasy-p11-locked.txt` | Sandbox DNS blocked tool retrieval. The exact-version OSV batch above supplied alternative advisory coverage. Native library and server advisories require separate deployed-version inventory. |
| Bandit 1.9.4 | `/tmp/stayeasy-scan-venv/bin/bandit -r src scripts migrations -f json -o /tmp/stayeasy-p11-bandit-results.json` | Initial scan flagged five application assertions and one permission constant. Assertions were replaced with explicit handling. Final scan left one low-severity B105 match on the name/value of the password-reset permission. It is a permission identifier. Bandit uses a nonzero exit when findings are present. |
| detect-secrets 1.5.0 | Working-tree scan below | Flagged eight files during source review. Matches were environment template placeholders, synthetic security-test fixtures and a permission name. Scanner output was kept in temporary storage. |

```bash
/tmp/stayeasy-scan-venv/bin/detect-secrets scan --all-files --exclude-files '(^|/)(\.git|\.venv|\.mypy_cache|\.pytest_cache|\.ruff_cache|__pycache__)(/|$)|(^|/)\.env$|(^|/)uv\.lock$' .
```
