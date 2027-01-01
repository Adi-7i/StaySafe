# StayEasy B07 security assessment

The assessment covers application authorization and privacy, locked dependencies, local source analysis, and the configured PostgreSQL transport and runtime privileges. Tests use the authorized application and run-owned schemas. Synthetic data is used throughout.

## Application controls

Staff authentication uses opaque sessions with stored token digests and Argon2id password hashes. The audit reruns authorization tests for active, disabled, expired and revoked sessions, along with last-active-administrator and concurrent failed-login invariants. PostgreSQL-backed roles exercise both room and banquet grants. Combined reporting checks each domain independently. Customer contact filters require a dedicated permission. Calendar disclosure is limited to a display identity where authorized. Transactions, audit metadata, notes and customer contacts are kept out of ordinary calendar data.

Source review checked parameter binding in search and report filters. Request schemas bound date windows, pagination, hall filters, report grouping and rolling horizons. B06 accepts protected search terms in a request body. Request logs include method, safe route information and correlation ID, and use the existing sensitive-field redaction. The existing application security tests cover consistent errors, log redaction, production configuration and authentication limits.

The B07 audit tightened the financial permission gates in two legacy room reports and reproduced a separate mixed-currency reporting defect. The corrections and remaining database controls are documented in the [defect and release register](banquet-defect-register.md).

## Tooling evidence

| Check | Result |
| --- | --- |
| OSV exact-lock dependency query | 56 registry package versions, 56 matching result slots, zero returned advisories and zero pagination tokens. The request included only public package names, ecosystem and locked versions. [OSV batch API](https://google.github.io/osv.dev/post-v1-querybatch/) |
| Ruff security lint and Bandit | Ruff's configured security rules passed. Bandit 1.9.4 reported one low-severity match on the password-reset permission identifier. Source review classified it as a permission label. |
| detect-secrets 1.5.0 | The local scan found 19 candidate matches in 10 files, including the environment template, the permission catalog and synthetic test fixtures. Source review found placeholder or test values in those locations. The live `.env`, Git internals, virtual environment and caches were excluded. The environment file is outside the Git index and its filesystem mode is 0600. |

## Live deployment limitations

StaySafe PostgreSQL 19.0 reported server SSL off and a session with TLS and GSS encryption both absent. The configured runtime and migration connections use the same identity. That identity owns the ordinary audit and payment tables and retains elevated operations on them. PostgreSQL confirmed append-only behavior for SQL mutations in fixture schemas. A separate denied-write and denied-DDL check remains blocked pending restricted runtime provisioning.

The ordinary schema is at revision `0008_phase10_reporting`, and the reporting head was exercised only in isolated schemas. The transport, account separation and ordinary-schema migration are release prerequisites. Proxy topology, production credentials management and peak-load acceptance are deployment checks outside the test evidence.
