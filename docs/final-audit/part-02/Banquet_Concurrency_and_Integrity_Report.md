# Banquet concurrency and integrity report

> **Method: source review only.** At the owner's instruction, nothing was run in this audit: no application, tests, database, linters or Postman. "Reviewed" means the code was read and no defect was left unfixed. It does not mean the operation was tested.

**Races executed: 0 of 15.** Concurrency guarantees can only be proven on a live PostgreSQL database. This report records the protection found in the code and the existing test for each race.

| # | Race | Protection in code | Existing test (not run here) |
| --- | --- | --- | --- |
| 1 | Overlapping bookings, same hall | Exclusion constraint | `test_concurrent_confirmations_and_direct_bookings` |
| 2 | Different halls, same time | Constraint is per hall | Same test, `independent` case |
| 3 | Adjacent bookings | Exclusive interval end | `test_concurrent_creation`, `adjacent` case |
| 4 | Competing confirmations | Exclusion constraint | `test_concurrent_confirmations_and_direct_bookings`, `confirm` case |
| 5 | Booking against maintenance | Shared constraint | `test_concurrent_creation`, `maintenance` case |
| 6 | Cancellation against new allocation | Allocation and hall locks | `test_concurrent_release_and_reallocation` (allocation level) |
| 7 | Reschedule against new booking | Exclusion constraint | Gap: only competing reschedules are tested |
| 8 | Hall transfer against allocation | Ordered hall locks, constraint | Gap: only competing transfers are tested |
| 9 | Extension against next booking | Exclusion constraint | `test_concurrent_booking_amendments_keep_the_losing_agreement`, `extend` case |
| 10 | Concurrent starts | Booking lock, one active event per hall | `test_concurrent_retries_create_one_booking_and_one_execution` (same key only) |
| 11 | Concurrent completions | Booking lock | Same test (same key only) |
| 12 | Concurrent payments | Booking lock | `test_concurrent_financial_consumption_and_valid_receipts` |
| 13 | Identical payment retries | Unique idempotency key | `test_concurrent_identical_receipts_create_one_account_receipt_and_audit` |
| 14 | Concurrent refunds | Booking lock, database trigger | `test_concurrent_receipt_offsets_are_bound_to_available_funds` |
| 15 | Payment against completion | Booking lock | `test_receipt_races_with_booking_lifecycle` |

The gaps in races 7, 8, 10 and 11 are missing tests, not known defects.

## Transactions

- A booking change, its allocation, ledger entry, audit record and idempotency record commit together or not at all.
- A failed reschedule or move keeps the original allocation.
- Locks are taken in a fixed order: booking, allocation, then halls by ID.
- Hall, layout, rate and event-type changes do not use idempotency keys. Unique constraints stop duplicate codes, names and rates.

## Schema

The reviewed migrations contain the exclusion constraint, the single-active-event index, the booking and allocation agreement check, the state-transition trigger and the append-only protection. No migration was added or applied in Part 02.
