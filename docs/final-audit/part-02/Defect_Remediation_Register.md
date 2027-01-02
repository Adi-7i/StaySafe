# Part 02 defect register

> **Method: source review only.** At the owner's instruction, nothing was run in this audit: no application, tests, database, linters or Postman. "Reviewed" means the code was read and no defect was left unfixed. It does not mean the operation was tested.

| Severity | Found | Corrected in code | Verified by execution |
| --- | ---: | ---: | ---: |
| CRITICAL | 0 | 0 | 0 |
| HIGH | 0 | 0 | 0 |
| MEDIUM | 2 | 2 | 0 |
| LOW | 2 | 2 | 0 |

## P02-01: Booking changes always reported settlement as unknown

- **Severity:** MEDIUM
- **Module:** `banquet/booking_router.py`, `banquet/financials.py`
- **Endpoints:** `PATCH /banquet/bookings/{booking_id}` and POST `confirm`, `reschedule`, `change-hall`, `extend`, `start`, `complete`, `cancel`
- **Reproduction:** Post a hall charge on a booking, then complete the event as a manager.
- **Expected:** `financial_settlement` matches `GET /banquet/bookings/{booking_id}`, for example `unpaid`.
- **Actual:** The response said `unknown`.
- **Root cause:** Only the GET handler read the ledger. The others returned the schema default.
- **Correction:** All eight use the same helper as the GET. It makes one ledger query, and only for callers with `banquet.financial.read`.
- **Regression test:** `test_schedule_and_explicit_financial_change_commit_or_roll_back_together` (extend, its replay, and complete)
- **Final verification:** Not executed

A replay returns the settlement recorded by the original request, in line with the approved replay policy. Booking creation still returns `unknown`, which is correct because a new booking has no ledger.

## P02-02: Dates at the edge of the calendar could return 500

- **Severity:** LOW
- **Module:** `banquet/scheduling.py`, `banquet/reporting/periods.py`
- **Endpoints:** Availability, calendar, dashboards, period reports, and schedule or maintenance writes
- **Reproduction:** Request availability from `9999-12-31T20:00:00Z` to `9999-12-31T22:00:00Z` for a hotel in `Asia/Kolkata`.
- **Expected:** A 4xx validation error.
- **Actual (from reading):** Conversion to hotel time overflows, giving 500.
- **Root cause:** Validation checked the UTC range but left no room for local-time conversion or neighbouring opening windows.
- **Correction:** Schedules within three days of the supported limits are rejected. Calendar-date periods return 400 and explicit timestamps return 422.
- **Regression test:** `tests/test_part02_remediation.py`, three tests
- **Final verification:** Not executed

## P02-03: Receipts accepted impossible transaction years

- **Severity:** LOW
- **Module:** `banquet/financial_schemas.py`
- **Endpoints:** `POST /banquet/bookings/{booking_id}/payments`, `POST /banquet/payments/{payment_id}/refund`
- **Reproduction:** Record a payment with `occurred_at` of `0001-01-01T10:00:00Z`.
- **Expected:** 422.
- **Actual:** Accepted. Ledger entries cannot be edited, and a database session west of UTC could fail to read the row back.
- **Root cause:** Only future timestamps were rejected.
- **Correction:** Years before 1900 are rejected, matching the limit already used for room dates.
- **Regression test:** `test_receipt_rejects_an_implausible_transaction_year`
- **Final verification:** Not executed

## P02-04: Replay could show settlement after access was removed

- **Severity:** MEDIUM
- **Module:** `banquet/booking_router.py`
- **Endpoints:** Same as P02-01
- **Reproduction:** Change a booking with financial access, remove that access, then retry with the same key.
- **Expected:** `unknown`.
- **Actual:** Not present in the original code. It would have been introduced by the P02-01 correction and was closed in the same change.
- **Root cause:** Stored replay responses are not filtered by current permissions.
- **Correction:** Settlement is hidden when the caller lacks `banquet.financial.read`.
- **Regression test:** `test_replayed_booking_hides_settlement_after_access_is_removed`
- **Final verification:** Not executed
