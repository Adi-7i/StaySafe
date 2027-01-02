# End-to-end workflow verification

A real Uvicorn server on a spare loopback port served five ordinary read-only requests. Browser root returned 307, Swagger returned 200, liveness returned 200, readiness returned 503, and OpenAPI returned 200.

The separate Uvicorn fixture used the usual PostgreSQL test-schema guard and a synthetic administrator. It executed the following requests.

| Operation | HTTP result |
| --- | --- |
| Liveness | 200 |
| Readiness | 200 |
| Administrator login | 200 |
| Current administrator profile | 503, database_unavailable |

The last request logged PostgreSQL SQLSTATE 57014. The initial HTTP workflow stopped before manager and receptionist creation. Room booking, transfer, extension, cancellation, financial settlement, account security and concurrent operations on the live fixture were therefore incomplete in that run. Earlier Postman workflow results are historical. Fresh TestClient, terminal and PostgreSQL outcomes are recorded separately in the [engineering report](Part_01_Final_Engineering_Report.md).

| Required live workflow | Outcome |
| --- | --- |
| 01 Initial administration | Synthetic administrator sign-in and profile succeeded on retry. Manager creation returned 503 with PostgreSQL SQLSTATE 57014. Receptionist creation was not reached. |
| 02 Complete hotel room booking | Not reached after initial administration stopped. |
| 03 Room transfer | Not reached. |
| 04 Stay extension | Not reached. |
| 05 Reservation cancellation | Not reached. |
| 06 Financial lifecycle | Not reached. |
| 07 Account security | Administrator authentication observed. The separate guarded terminal and TestClient run verified administrator recovery and old-session rejection. The remainder of the staff lifecycle and the two staff role sign-ins were unverified over loopback HTTP. |
| 08 Concurrent hotel operations | No simultaneous Uvicorn requests completed. The PostgreSQL integration race results are recorded separately. |

## Corrected profile retry

| Scenario | HTTP status |
| --- | --- |
| liveness | 200 |
| readiness | 200 |
| administrator login | 200 |
| administrator session | 200 |
| create manager | 503 |

The create-manager request returned database_unavailable. PostgreSQL cancelled the statement with SQLSTATE 57014.

