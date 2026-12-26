# StayEasy Phase 11 release gate closure

**NOT READY — BLOCKING ISSUES REMAIN**

The previous Phase 11 baseline was **117 passed, 0 failed, 1 skipped**. The following results cover the final remediation request and the newly approved financial policies.

| Blocker | Original condition and root cause | Correction performed | Verification evidence | Status |
|---|---|---|---|---|
| Ordinary schema revision 0009 | `StaySafe.public` lacked the ledger and audit triggers at revision 0008. | Reviewed and rendered the transactional Alembic delta. Prepared the bounded lock, backup and recovery procedure. | Both configured connections reported `0008_phase10_reporting`, no guard function or triggers, and exact protected-table counts of zero at the time of the probe. No current backup or restore evidence and no mechanism to pause deployed writers were available in the workspace. | **Blocked.** Conditional approval obtained. Ordinary revision 0008 remains in place. |
| Restricted runtime role | Both URLs authenticate as `appuser`, database and protected-table owner with `CREATEDB` and without `CREATEROLE`. | Prepared scoped administrator grants, separated migration and runtime fixtures when credentials are available, and removed the payment row lock that required ledger UPDATE authority. Booking locks still serialize financial mutations. | Live catalog verified the configured role. A restricted login was absent from the project role inventory. Denial checks target only isolated schemas when a separate runtime role is available. | **Blocked.** Administrator provisioning and restricted-role verification required. |
| PostgreSQL TLS | PostgreSQL reported `ssl=off` and `pg_stat_ssl.ssl=false` for both connections. The URLs identify the server by IP. | Production now requires `sslmode=verify-full` in both connection paths. The client disables GSS preference for verified TLS. Prepared the server certificate, trust and reload instructions. | Live catalog established unencrypted transport. Local settings checks cover weak and repeated SSL modes. | **Blocked.** VPS operator must configure server TLS and provide a trusted certificate matching the configured address. |
| Active room-transfer pricing | A transfer rate override could change the allocation’s rate while leaving the reservation total unchanged. | Implemented approved option A. An active transfer retains the booking’s agreed rate and uses the existing financial adjustment flows for separately approved changes. | The live walk-in regression rejected repricing, preserved rate snapshots, recorded a separate discount and settled the resulting balance. | **Implemented and focused test passed.** |
| Checkout settlement | An old global flag and override path could allow checkout without a confirmed, documented obligation. | Implemented approved option C. A confirmed positive amount requires a manager or administrator with explicit approval permission and reason. Checkout records amount, identities and timestamp in the same transaction and preserves the receivable. | The live positive-balance case rejected an empty approval, recorded the manager’s decision and kept the ledger empty. Local policy tests cover missing permission and unavailable balances. | **Implemented and verified.** |
| API latency | The prior dashboard median was 7.16 s in the original seven-operation benchmark. Authentication used several sequential lookups. | Joined the active staff record with the session and role chain and loaded overrides separately. | In the follow-up A/B profile, median dashboard wall time moved from 6.71 s to 5.19 s, with 19 to 14 SQL executions, one pool checkout and zero new connections per sample. | **Measured improvement.** Slow cold connections and production-scale capacity remain open. |

## Verification

| Command or evidence | Result |
|---|---|
| `uv sync --locked`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .` | Passed with the writable uv cache. |
| `uv run pre-commit validate-config`, pinned Ruff 0.11 lint and format, `uv run --frozen mypy` | Passed directly. |
| `uv run pytest -ra --tb=short` | Initial run had 91 local passes and 28 PostgreSQL setup errors at the default connect timeout. |
| `uv run pytest -ra -vv -m postgres -k 'connectivity_version or walk_in_extension or unsettled_checkout or cancellation_release' --tb=short` | With longer timeouts, 3 passed. The earlier migration setup connection closed unexpectedly. |
| `uv run pytest -ra -n 3 --tb=short --junitxml=/tmp/stayeasy-gate-live.xml` | **118 passed, 0 failed, 1 skipped** in 1127.73 s. This included 27 PostgreSQL passes. The restricted runtime check was the sole skip. |
| `uv run pytest -ra -m 'not postgres'` | 91 passed after the production TLS argument change. |

The longer runs used `STAYEASY_DB_CONNECT_TIMEOUT=35` and `STAYEASY_DB_STATEMENT_TIMEOUT_MS=40000` for testing only. The full retry used a temporary installation of pytest-xdist. The full retry passed isolated online revision 0009, reservation and occupancy concurrency, payment idempotency, refund/reversal and financial reconciliation, append-only enforcement, session isolation, dashboard accuracy, reporting permissions and both approved policies. A fixture class was subsequently renamed to remove its pytest collection warning. The locked Starlette/httpx deprecation remains.

The role, SSL and migration checks used the configured database name and inspected metadata. This session made no changes to the ordinary schema or connection credentials. The final catalog query confirmed zero fixture schemas, revision 0008 in the ordinary schema, an unencrypted session and zero rows in the three protected ordinary tables. The running server reported the `ssl` setting as reloadable (`sighup`).

The ordinary deployment still needs a verified recoverable backup and a write pause, plus administrator access for scoped roles and TLS. The runbook lists the exact database commands and recovery paths. [Database cutover procedure](phase11-database-cutover.md).

[Approved policies](phase11-postgres-policy.md) · [Performance measurements](phase11-performance.md) · [Previous validation baseline](phase11-final-validation.md)
