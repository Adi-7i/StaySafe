# StayEasy V1.1 B06 and B07 engineering validation

**B06 reporting implementation verified.**

**B07 engineering validation completed with environment blockers.**

**NOT READY — BLOCKING ISSUES REMAIN**

The unchanged B05 revision `d426509` collected 235 tests. It passed 234 with no failures and one skip for the unconfigured separate runtime role. The local quality baseline passed. Engineering validation used the configured StaySafe database, disposable namespaces and synthetic data.

B06 delivers local-day, weekly, monthly and custom calendars, hall schedules and approved operating hours, operational and financial dashboards, booking search and customer history, booking and utilisation reports, collection activity, current outstanding balances and a combined hotel view. The [reporting guide](banquet-reporting.md) defines the clocks, interval and financial semantics, permissions and implementation. The focused B06 run passed 12 tests, with a later daylight-saving boundary regression added during B07.

B07 covered the room and banquet source workflows, deployed migration catalog status, authorized and denied endpoint behavior, financial reconciliation, failure rollback, actual PostgreSQL contention, and bounded reporting performance. The [requirement matrix](banquet-verification-matrix.md), [defect register](banquet-defect-register.md), [security assessment](banquet-security-assessment.md) and [performance report](banquet-performance.md) preserve the supporting evidence.

## Final verification

| Suite | Distinct cases | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: | ---: |
| Unchanged B05 baseline | 235 | 234 | 0 | 1 |
| B06 and B07 acceptance | 260 | 259 | 0 | 1 |

The final full run reported 242 passes, one failure and one skip before interruption. Sixteen cases had no result. The resumed run verified all 17 outstanding cases, including the adjacent-slot race that initially reported a failure. The final case list reconciles to collection with no missing or additional tests. The interrupted worker did not publish a traceback for its adjacent-slot result. Earlier baseline and implementation runs also passed that scenario. An intermediate room reservation attempt returned HTTP 503 for one request in the different-rooms case. That case passed in the unchanged baseline and the final acceptance run.

All 25 added cases passed, covering 13 B06 API and PostgreSQL cases, 11 B07 cases and the independent reporting benchmark. The suite exercised complete room and banquet workflows, PostgreSQL exclusion and occupancy constraints, independent financial races, payment idempotency, audit evidence, failure rollback and mixed-currency reconciliation. The only skip was the independently restricted runtime role check. The runtime and migration identity are shared on the configured server.

`uv sync --locked`, Ruff lint and formatting, strict Mypy, pre-commit configuration validation and the whitespace check passed. Offline Alembic and real isolated PostgreSQL migration checks reached `0014_banquet_reporting`. A guarded downgrade and re-upgrade preserved the existing records in a default-hours fixture, and the populated safeguard refused a downgrade that would discard configured hours.

The final read-only catalog check confirmed zero disposable fixture schemas and ordinary revision `0008_phase10_reporting`. Interrupted test cleanup recovered three verified synthetic fixture schemas and one empty migrated fixture by exact namespace and PostgreSQL OID. The live PostgreSQL timezone comparison also confirmed the corrected spring-forward opening interval.

The B07 audit corrected four confirmed defects in legacy room authorization, room currency aggregation, banquet daylight-saving operating boundaries and the legacy room business-date default. No unresolved P0 finding was observed in the verified scope. The live privilege model, transport and ordinary-schema migration remain blocking items.

Key changes are the [banquet reporting services](../src/stayeasy/modules/banquet/reporting), [hall operating hours](../src/stayeasy/modules/banquet/operating_hours.py), [combined dashboard](../src/stayeasy/modules/dashboard/combined.py), [room report corrections](../src/stayeasy/modules/reports), [reporting migration](../migrations/versions/0014_banquet_reporting.py), and the [integration](../tests/test_postgres_banquet_reporting.py), [audit](../tests/test_b07_audit.py) and [bounded performance](../tests/test_b07_performance.py) tests.

## Release decisions

- Room transfer preserves the agreed rate unless an approved override or charge policy applies. Room checkout uses the approved settlement and manager override workflow. Room credit handling, some extension pricing and receivable procedures remain open.
- Provisional banquet bookings remain non-blocking. Staff can record eligible advances. Manually agreed hall totals and recorded additional charges support all rate bases. Fixed discounts, completed receipt-linked refunds, whole unrefunded reversals and optional due dates follow the B05 decisions. Completion retains any known outstanding amount.
- B06 applies the approved full local-day default through configurable hall fields. Reporting subtracts scheduled maintenance and recorded administrative closures. Historical hours unavailable in the current projection produce an unavailable denominator.
- Minimum chargeable duration, rate rounding, session and full-day billing definitions, buffer billing, automatic hall-change and extension pricing, cancellation charges, percentage discount policy, partial reversals, customer credit outside a booking and guest/customer data retention remain pending.

## B08 prerequisites

The ordinary schema remains on `0008_phase10_reporting`. Approve the ordinary migration separately using an independently verified recovery plan. Provision and verify a restricted runtime identity, configure authenticated encrypted PostgreSQL transport, and repeat the skipped privilege control on the intended configuration. Address unresolved business policies required for the intended release scope. The bounded performance samples should be compared with deployment latency and capacity requirements during the authorized release process.
