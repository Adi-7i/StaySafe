# PostgreSQL concurrency and integrity

The configured application connection reached StaySafe.public at 0015_admin_bootstrap during a fresh read-only check. PostgreSQL reported 19.0 and btree_gist 1.9. Other connection and query attempts timed out. The suite uses run-owned schemas and verifies the schema OID, owner and search path. Fixture creation, migration, rollback and cleanup remained within that boundary.

The reviewed safeguards include a GiST exclusion constraint for active room allocation intervals, partial uniqueness for active physical assignments, transactional receipt idempotency and append-only financial and audit guards. The dedicated P01-01 PostgreSQL integration test passed. It ran two races through FastAPI's test client, one for floor deactivation and one for room-type deactivation. Each produced one HTTP 200 and one HTTP 409, with persisted state consistent with the winning operation.

The broader run passed the shared expired- and revoked-session integration case. It also passed three banquet lifecycle rollback cases. A fourth rollback case received HTTP 503 during setup. The room-number race observed one of two expected PostgreSQL backend sessions reach the insert, which left the simultaneous-writer assertion incomplete. This result does not identify what stopped the second request. The stop limit prevented fresh execution of the remaining reservation overlap, check-in, payment retry and settlement cases in that run.

Fresh baseline and final outcomes are in the [engineering report](Part_01_Final_Engineering_Report.md). [Historical migration and rollback evidence](../../V1.1.1_Database_Migration_Report.md) · [PostgreSQL constraints](https://www.postgresql.org/docs/current/ddl-constraints.html)

## Dedicated booking-to-settlement integration test

The dedicated booking-to-settlement integration test did not complete. The final test table records its result. The fixture returned HTTP 503 during property configuration, before reservation and payment requests.
