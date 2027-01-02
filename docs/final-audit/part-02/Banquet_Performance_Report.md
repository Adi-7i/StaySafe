# Banquet performance report

> **Method: source review only.** At the owner's instruction, nothing was run in this audit: no application, tests, database, linters or Postman. "Reviewed" means the code was read and no defect was left unfixed. It does not mean the operation was tested.

**No measurements were taken.** Latency, query time, connection time and failure rates are unknown for the current code.

## Earlier measurements

The project's [B07 performance report](../../banquet-performance.md) recorded these medians against the remote VPS. They predate this branch and come from one or two requests each.

| Operation | Median response | SQL statements |
| --- | ---: | ---: |
| Banquet confirmation | 6.4 s | 16 |
| Payment recording | 4.4 s | 11 |
| Calendar | 3.4 s | 5 |
| Banquet dashboard | 2.9 s | 6 |
| Banquet search | 2.8 s | 5 |
| Hall availability | 2.6 s | 5 |
| Combined dashboard | 7.2 s | 20 |

PostgreSQL itself took under 2 ms for the reporting queries measured. Most of the time was network round trips, so response time depends mainly on the number of statements.

## Findings by reading

- No N+1 queries were found in the banquet list, calendar or report endpoints.
- P02-01 adds one SQL statement to booking changes for callers with financial access, roughly 0.5 s per change at the earlier round-trip cost.
- The same change reduces `GET /banquet/bookings/{booking_id}` by up to two statements.

## Earlier 503 responses

The Part 01 audit on the `Banqute` branch (`7d1bc4c`) recorded two different failures:

- **Readiness** returned 503 after 5.0 s, which fits the old 5-second connection limit.
- **Staff creation** returned 503 after about 30 s because PostgreSQL cancelled a statement (SQLSTATE 57014). The reason for the cancellation is not known.

The Part 01 changes on this branch raise the connection limit and improve error codes. They address the first failure, not the second. Both remain unproven, and the staff-creation failure is still open.
