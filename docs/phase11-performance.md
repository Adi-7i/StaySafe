# Phase 11 performance report

## Test conditions

The test used the configured remote PostgreSQL 19.0 database and an isolated schema on the observed unencrypted connection. The local FastAPI app used the locked dependencies. The dataset contained three rooms, one synthetic guest, 24 historical bookings and 24 receipts before the sample. The workload created three additional reservations and three receipts while exercising seven endpoints. Each operation ran three times serially in one pytest worker, during the bounded three-worker regression run. All 21 sampled API requests returned the expected status.

Wall time includes API processing, authorization, checked-out connection guards and database round trips. The SQL column counts SQLAlchemy cursor executions for a request, including guard queries. Driver execution time includes network and database work around cursor execution. It is distinct from PostgreSQL server execution time and does not include every part of transaction management.

## API measurements

| Operation | Median wall time (ms) | Wall-time range (ms) | SQL calls per request | Median driver execution (ms) |
|---|---:|---:|---:|---:|
| Availability | 4,939.8 | 4,915.7–5,325.4 | 12 | 4,246.9 |
| Reservation creation | 10,752.0 | 10,381.3–10,854.7 | 27 | 9,426.2 |
| Guest search | 4,198.7 | 3,880.2–4,403.4 | 10 | 3,555.9 |
| Dashboard overview | 7,157.5 | 6,729.8–7,373.0 | 19 | 6,464.0 |
| Payment recording | 5,532.6 | 5,302.8–5,699.5 | 14 | 4,824.1 |
| Collection reporting | 4,592.6 | 4,454.9–4,960.6 | 11 | 3,985.3 |
| Outstanding balance reporting | 4,835.7 | 4,709.7–4,953.1 | 12 | 4,211.2 |

## PostgreSQL plans

`EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` was executed for three representative read queries after the sample.

| Query | Plan nodes | Server execution (ms) |
|---|---|---:|
| Allocation window | Bitmap Heap Scan → Bitmap Index Scan | 0.046 |
| Guest search | Limit → Seq Scan | 0.056 |
| Payment time window | Aggregate → Seq Scan | 0.094 |

These plans show a bitmap-index path for the sampled allocation window and sequential scans for guest substring search and the tiny payments aggregation. The plans cover representative SQL fragments. The full API latency reflects multiple statements over the remote connection. Reservation creation made 27 SQL calls per request, with a 10.75 s median wall time and 9.43 s median measured driver time. Dashboard overview made 19 calls with a 7.16 s median wall time.

The previous Phase 11 run had no connected performance baseline. This is the first measured remote baseline. The sample supports a query round-trip investigation, with reservation creation and dashboard overview as the primary candidates. The current outstanding-balance service also loads booking and ledger history before slicing its output. No hardware capacity, production throughput or full-size query plan was inferred from this dataset.

## Release-gate follow-up

The workspace initially timed out at the configured five-second PostgreSQL setup limit during the full regression. Bounded read-only probes with a longer connection timeout reached the development database. The cold SQLAlchemy checkouts took 27.91 s and 30.52 s, including connection setup and dialect initialization. Six warm `SELECT 1` executions ranged from 0.68 s to 2.62 s. This is the application-to-database round trip for a minimal SQL statement. The probe does not isolate TCP transit from database response time.

The staff resolver previously issued a session lookup and five relationship queries after fetching the staff record. It now joins session and active user, joins the role/permission chain, and loads overrides separately. Token expiry, revocation, active staff status and live authorization are checked on every authenticated request.

A same-schema A/B profile used a local TestClient and synthetic dashboard fixture. It alternated the previous and current resolver on two requests each. Both modes used an already warmed connection pool and the same PostgreSQL role, schema, actor, data and API endpoint. The pool reused an existing connection for all four requests. The test fixture’s schema guard query is included in the SQL count.

| Dashboard measurement | Prior resolver median | Current resolver median |
|---|---:|---:|
| Request wall time | 6,712.82 ms | 5,188.96 ms |
| SQL executions | 19 | 14 |
| Authentication span | 3,105.64 ms | 1,937.59 ms |
| SQL driver execution | 6,000.13 ms | 4,623.42 ms |
| SQLAlchemy transaction spans | 6,055.21 ms | 4,662.26 ms |
| Pool checkouts | 1 | 1 |
| New physical connections | 0 | 0 |
| FastAPI response serialization | 0.58 ms | 0.39 ms |

The median improved by 1.52 s (22.7%) in this sample. Transaction spans count time between SQLAlchemy transaction events, and driver time includes remote round trips. They overlap. The gap between wall and driver time also includes transaction control, request scheduling and application work. These results identify avoidable sequential database calls even with pool reuse. Cold connection setup is a separate bottleneck. Production network conditions, booking-write round trips and performance at higher data volumes remain unmeasured.


### Seven-operation regression benchmark after remediation

The full three-worker rerun exercised the earlier fixture workload, with three serial samples per endpoint. Counts include the per-checkout schema guard. The runs occurred at different times over the VPS link. The same-schema dashboard A/B profile above controls for that timing difference more closely.

| Operation | Earlier median wall (ms) | Current median wall (ms) | Earlier SQL calls | Current SQL calls |
|---|---:|---:|---:|---:|
| Availability | 4,939.8 | 3,721.4 | 12 | 7 |
| Reservation creation | 10,752.0 | 9,523.9 | 27 | 22 |
| Guest search | 4,198.7 | 2,969.3 | 10 | 5 |
| Dashboard overview | 7,157.5 | 6,097.5 | 19 | 14 |
| Payment recording | 5,532.6 | 4,211.7 | 14 | 9 |
| Collection reporting | 4,592.6 | 3,199.3 | 11 | 6 |
| Outstanding balance reporting | 4,835.7 | 3,834.4 | 12 | 7 |

The three plans were remeasured at 0.042 ms for the allocation window, 0.037 ms for guest search and 0.067 ms for the payment-time aggregation. These are small-data plan samples. Reservation creation still uses 22 SQL executions and had a 9.52 s median over this connection.
