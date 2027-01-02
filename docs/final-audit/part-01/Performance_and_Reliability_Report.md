# Performance and reliability

| Scenario | Scope | Result | Samples | Min / median / p95 / max ms |
| --- | --- | --- | ---: | --- |
| Process liveness | Ordinary loopback Uvicorn | 200 | 1 | 17.6 |
| Database readiness | Ordinary loopback Uvicorn | 503 | 1 | 5024.1 |
| Process liveness | Isolated loopback Uvicorn | 200 | 1 | 35.322 |
| Database readiness | Isolated loopback Uvicorn | 200 | 1 | 5276.434 |
| Administrator login | Isolated loopback Uvicorn | 200 | 1 | 29341.375 |
| Current administrator profile | Isolated loopback Uvicorn, before query reduction | 503 | 1 | 46134.33 server request duration |

Each entry is a single observation. These timings include request work, connection checkout and the remote link where applicable. The profile 503 included PostgreSQL SQLSTATE 57014. Code inspection found that the profile handler reloaded an account and its grants after the authentication query had already fetched them. The correction removes that secondary read and keeps live session validation. The audit did not measure a representative post-fix latency distribution or independently time every database query and checkout. [Original bounded performance evidence](../../V1.1.1_Final_Regression_Report.md#bounded-performance-on-the-shared-vps)

## Corrected fixture request timing

| Scenario | Samples | Min ms | Median ms | p95 ms | Max ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| liveness | 1 | 21.519 | 21.519 | 21.519 | 21.519 |
| readiness | 1 | 10236.788 | 10236.788 | 10236.788 | 10236.788 |
| administrator login | 1 | 47316.377 | 47316.377 | 47316.377 | 47316.377 |
| administrator session | 1 | 13012.891 | 13012.891 | 13012.891 | 13012.891 |

The manager-creation sample ended with HTTP 503 at 30097.38 ms server request duration. Each row has one sample.

