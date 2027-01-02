# Part 01 final engineering report

**NOT READY — BLOCKING APPLICATION ISSUES REMAIN**

## A. Executive summary

Ordinary Uvicorn startup succeeded and readiness timed out. Over loopback, a guarded PostgreSQL fixture returned 200 for administrator login and profile on retry. PostgreSQL then cancelled a statement during staff creation and the API returned 503. Neither the full account lifecycle nor the room booking, occupancy and payment workflows completed. The code now prevents reactivation under inactive room inventory and removes redundant profile data loading.

## B. Initial baseline

The untouched source was commit 2b0801d. The application reports 0.1.0, with Python 3.13.18 and uv 0.14.0. The untouched test inventory had 331 cases. The untouched local test run passed 192 cases. The selected PostgreSQL baseline stopped at the profile assertion after terminal bootstrap and login. The exported OpenAPI contract matched its checked-in artifact.

## C. Authentication verification

The installed commands verified bootstrap and password recovery in a real pseudoterminal. The guarded fixture confirmed the durable initialization marker, duplicate-bootstrap rejection, concealed password input, Argon2id password replacement, one revoked session and matching audit records. Subsequent API checks rejected the prior bearer token and password and accepted the replacement password. The test schema was removed. The broader PostgreSQL run also passed a shared expired- and revoked-session case. [Authentication audit](Authentication_Security_Audit.md)

## D. Account lifecycle verification

Real loopback HTTP verified administrator sign-in and current profile. Manager creation returned 503 with SQLSTATE 57014. The run did not reach receptionist creation, authentication with the two staff roles or the dependent account lifecycle operations.

## E. Security and permission matrix

The actual FastAPI route graph passed 112 missing-session, 57 wrong-default-role and one public validation check in-process. Role denials used synthetic actors. [Permission matrix](Account_Permission_Matrix.md)

## F. Room management verification

Local cases reproduced and then passed both parent activation guards. Creation, reassignment, activation and parent deactivation use coordinated PostgreSQL row locks. The local regression suite also exercises room, reservation, stay and shared banquet behavior. It does not establish a complete remote room lifecycle. [Room management audit](Room_Management_API_Audit.md)

## G. Complete API coverage

| Evidence | Operations covered | Operations without this evidence | Share of 113 |
| --- | ---: | ---: | ---: |
| OpenAPI and Postman representation | 113 | 0 | 100% |
| In-process defensive route execution | 113 | 0 | 100% |
| At least one fresh loopback HTTP response | 3 | 110 | 2.7% |
| Successful fresh loopback HTTP response | 2 | 111 | 1.8% |

The per-endpoint matrix records database and concurrency evidence separately. [Endpoint coverage matrix](API_Endpoint_Coverage_Matrix.md)

## H. End-to-end workflow results

Across ordinary smoke tests and both isolated runs, the evidence records 14 actual loopback HTTP responses. The initial fixture returned 503 at the profile endpoint. The five-request retry advanced through the profile and ended at staff creation. The required booking, transfer, extension, cancellation and settlement steps were not reached. [Workflow results](End_to_End_Workflow_Verification.md)

## I. PostgreSQL concurrency results

The broader PostgreSQL attempt started before the final profile change and stopped after two failures, leaving 134 of its 140 selected cases without results. The room-number race reached the insert on one of the two expected backend sessions. The dedicated parent-state integration test passed on the corrected tree for both floor and room-type deactivation. [Concurrency report](PostgreSQL_Concurrency_Report.md)

## J. Financial reconciliation results

Local tests passed for monetary validation and ledger behavior. Fresh loopback calls did not reach payment or checkout. The dedicated booking-to-settlement integration test did not complete. The final test table records its result. The fixture returned HTTP 503 during property configuration, before reservation and payment requests. [Financial verification](Financial_Integrity_Verification.md)

## K. Performance results

Ordinary readiness failed in 5.0 s. The corrected fixture returned administrator profile in 13.0 s and PostgreSQL cancelled a statement during staff creation at about 30.1 s. These are individual observations. [Performance results](Performance_and_Reliability_Report.md)

## L. Defects discovered and fixed

Six findings received changes, comprising three medium and three low findings. Zero critical or high findings were confirmed. The inventory guard and profile snapshot have fresh local regressions. The remote staff-creation error, incomplete workflow verification and unexecuted native Runner remain open. [Defect register](Defect_Remediation_Register.md)

## M. Final test statistics

| Run | Result |
| --- | --- |
| Untouched local execution | 192 passed, 0 failed, 0 errors, 0 skipped (192 recorded) |
| Untouched PostgreSQL subset | 0 passed, 1 failed, 0 errors, 0 skipped (1 recorded) |
| Final local execution | 195 passed, 0 failed, 0 errors, 0 skipped (195 recorded) |
| Broader PostgreSQL regression attempt | 4 passed, 2 failed, 0 errors, 0 skipped (6 recorded) |
| Dedicated room inventory race | 1 passed, 0 failed, 0 errors, 0 skipped (1 recorded) |
| Dedicated booking-to-settlement case | 0 passed, 0 failed, 1 error, 0 skipped (1 recorded) |
| PostgreSQL integration cases with passing race assertions | 1 |

The final source collected 335 cases, including 140 PostgreSQL selections. Ruff lint and formatting, mypy, OpenAPI export and the offline locked dependency sync check passed. The installed pre-commit wrapper had no initialized hook cache. Its configured Ruff and mypy checks ran directly with the installed tools.

- Initial PostgreSQL baseline · test_terminal_bootstrap_login_audit_and_repeat · failed · Profile error body lacked the roles field. Independent HTTP check reproduced a 503.
- Broader PostgreSQL attempt · test_booked_allocation_and_audit_rollback_when_lifecycle_write_fails[start] · failed · HTTP 503 at expected successful setup response.
- Broader PostgreSQL attempt · test_concurrent_room_number_creation_preserves_unique_property_inventory · failed · One of two expected PostgreSQL sessions reached the insert.
- Dedicated booking-to-settlement case · test_advance_booking_settlement_checkout_and_reports[api-inventory] · error · HTTP 503 at expected successful setup response.

## N. Database and migration status

A fresh read-only application connection reached StaySafe.public at 0015_admin_bootstrap on PostgreSQL 19.0 with btree_gist 1.9. The available Alembic head matches. That session used an account with effective ownership of the audit table. PostgreSQL SSL and WAL archiving were off. Other handshakes timed out. Automated writes used only fresh guarded fixture schemas. The audit applied no ordinary migration. Selected fixture retries used a process-local 18-second connection timeout.

## O. Postman collection status

All 404 local Postman v3 request files resolved to one profile each after 195 filename aliases were applied. Both JavaScript scripts parsed and passed alias lookup checks. The native Postman Runner was unavailable. The v3 collection files are workspace-local under the existing Git ignore rule. [Postman guide](../../../postman/POSTMAN_GUIDE.md)

## P. Remaining production requirements

Production still requires verified database TLS, independently restricted runtime credentials and a tested backup and recovery procedure. [PostgreSQL TLS](https://www.postgresql.org/docs/current/libpq-ssl.html)

## Q. Readiness for Part 02

Progression requires consistent database readiness, a completed staff lifecycle, and fresh room reservation, occupancy, transfer, settlement and reporting verification. Part 02 and Phase 12 remain on standby. [Phase 12 checklist](../../Phase_12_Preparation_Checklist.md)
