# StayEasy B07 bounded performance measurements

Measurements use the configured StaySafe VPS and isolated schemas with synthetic data. SQL counts include authorization, connection/namespace checks when captured by the engine hooks, and business statements. DBAPI time includes network round trips. PostgreSQL execution times from `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` cover work on the server. Timings are a site-specific sample. End-to-end time includes connection handling and serialization.

## Unchanged B05 baseline

The existing room benchmark measured three sequential requests per operation with a 24-booking synthetic history and pre-existing room inventory. Median timings and statement counts were:

| Operation | Median wall ms | Statements | Median DBAPI ms |
| --- | ---: | ---: | ---: |
| Room availability | 3,127.41 | 7 | 2,525.85 |
| Reservation creation | 8,689.44 | 22 | 7,547.33 |
| Guest search | 2,543.08 | 5 | 1,973.25 |
| Room dashboard | 5,119.57 | 14 | 4,490.51 |
| Room payment recording | 3,691.20 | 9 | 3,040.50 |
| Room collections | 2,851.04 | 6 | 2,270.29 |
| Room outstanding balances | 3,045.85 | 7 | 2,454.85 |

Baseline PostgreSQL execution was 0.039 ms for the room allocation predicate, 0.039 ms for the guest search and 0.064 ms for the payment time-window aggregation. The allocation used a bitmap index scan. PostgreSQL chose sequential scans for the small guest and payment fixtures. Request wall time was much larger than server work in the measured steps.

## B06 query construction

The calendar and search project the response fields and page stable keys with one count and page snapshot. Hall schedules fetch halls and calendar rows in bounded grouped queries. PostgreSQL unions clipped ranges per selected hall. The outstanding and collection pages aggregate in the database and share the same snapshot as their counts. B06 added booking timestamp and collection-time indexes. Current balances reuse one account aggregate per eligible booking. The combined view aggregates room and banquet accounts by currency before returning domain totals.

A separate guarded fixture measured one cold connection and three subsequent pool checkouts. Cold connection plus namespace verification took 2,373.10 ms. Warm checkout plus namespace verification had a 924.25 ms median. Serializing a typed one-entry, 939-byte calendar payload had a 0.0205 ms median across 30 local repetitions. These observations separate fixture connection and small-payload serialization costs from measured report query work.

## Integrated B07 sample

The banquet sample used 360 provisional records across three halls, an authorized booking confirmation, two recorded receipts and one room check-in. The data set was created inside a disposable PostgreSQL schema. Measurements use two requests per recurring operation and one request for each lifecycle write. The captured serial requests reused one PostgreSQL backend.

| Operation | Requests | Median wall ms | Statements | Median DBAPI ms |
| --- | ---: | ---: | ---: | ---: |
| Room check-in | 1 | 12,936.39 | 33 | 11,596.36 |
| Banquet confirmation | 1 | 6,373.06 | 16 | 5,532.05 |
| Banquet receipt recording | 2 | 4,385.69 | 11 | 3,754.21 |
| Hall availability | 2 | 2,597.39 | 5 | 2,010.90 |
| Calendar | 2 | 3,407.66 | 5 | 2,552.19 |
| Banquet search | 2 | 2,845.13 | 5 | 2,084.59 |
| Banquet dashboard | 2 | 2,944.57 | 6 | 2,356.21 |
| Banquet collections | 2 | 2,595.79 | 5 | 1,980.15 |
| Banquet outstanding balances | 2 | 2,600.91 | 5 | 1,968.64 |
| Utilisation | 2 | 3,224.32 | 7 | 2,592.79 |
| Combined dashboard | 2 | 7,157.77 | 20 | 6,449.93 |

| Actual reporting query | PostgreSQL execution ms | Observed access |
| --- | ---: | --- |
| Hall availability | 0.152 | Hall inventory index and GiST blocking allocation index |
| Calendar | 0.318 | GiST effective-range branch, booking scan and bounded sort |
| Banquet search | 0.834 | Filtered booking scan and bounded sort on the synthetic population |
| Banquet collections | 0.156 | Collection-time index and booking/account lookup indexes |
| Banquet outstanding balances | 1.648 | Account and booking joins, grouped ledger totals and bounded page |

The integrated room test retained the baseline statement counts for availability, creation, search, dashboard, receipt, collections and outstanding report. Their median wall times were 3,465.76 ms, 9,195.36 ms, 2,874.15 ms, 5,527.34 ms, 4,102.81 ms, 3,109.36 ms and 3,393.55 ms respectively. These are remote request samples with changing connection conditions.

The sample found substantial remote round-trip cost in room writes and the combined overview. B06 collection and outstanding totals now share the page statement, and the benchmark observed five statements per request including the other counted query work. The legacy daily collections correction also groups payments in PostgreSQL. The remaining measurements record latency for the current deployment conditions and synthetic scale. Production capacity and latency acceptance remain open.
