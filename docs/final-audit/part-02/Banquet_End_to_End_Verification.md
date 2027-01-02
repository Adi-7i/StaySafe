# Banquet end-to-end verification

> **Method: source review only.** At the owner's instruction, nothing was run in this audit: no application, tests, database, linters or Postman. "Reviewed" means the code was read and no defect was left unfixed. It does not mean the operation was tested.

**Workflows executed: 0 of 10.** The table shows whether the code supports each path and which existing tests cover part of it. Those tests were not run here.

| # | Workflow | Code path reviewed | Closest existing test | Execution |
| --- | --- | --- | --- | --- |
| 01 | Standard event | Supported | `test_advance_partial_full_discount_due_date_and_history` | NOT EXECUTED |
| 02 | Cancellation | Supported. Refunds are recorded separately, never automatically. | `test_refunds_reversals_cancellation_and_credit_are_distinct` | NOT EXECUTED |
| 03 | Rescheduling | Supported. The same allocation row moves in one transaction. | `test_schedule_capacity_pricing_and_hall_changes` | NOT EXECUTED |
| 04 | Hall transfer | Supported before the event starts only | `test_schedule_capacity_pricing_and_hall_changes` | NOT EXECUTED |
| 05 | Overnight event | Supported | `test_overnight_multi_day_and_dst_fold_use_elapsed_time` (interval logic only) | NOT EXECUTED |
| 06 | Multiple payments | Supported | `test_advance_partial_full_discount_due_date_and_history` | NOT EXECUTED |
| 07 | Concurrent bookings | Supported | `test_concurrent_confirmations_and_direct_bookings` | NOT EXECUTED |
| 08 | Staff permission change | Supported. Permissions are read live. | `test_banquet_rates_event_types_and_live_rbac` | NOT EXECUTED |
| 09 | Maintenance conflict | Supported | `test_maintenance_api_retries_permissions_and_audit` | NOT EXECUTED |
| 10 | Hotel integration | Supported | `test_combined_dashboard_applies_banquet_and_room_grants_independently` | NOT EXECUTED |

## Booking states

The service checks and the database trigger agree on these transitions.

| From | Allowed next states |
| --- | --- |
| Provisional | Confirmed, cancelled |
| Confirmed | In progress, cancelled |
| In progress | Completed |
| Completed | None |
| Cancelled | None |

## Buffer example from the brief

Event A runs 10:00–14:00 with 60 minutes of setup and 30 of cleanup, so it blocks 09:00–14:30. The end is exclusive.

| Event B start | No setup | 30 minutes of setup |
| --- | --- | --- |
| 13:30 | Rejected | Rejected |
| 14:00 | Rejected | Rejected |
| 14:15 | Rejected | Rejected |
| 14:30 | Allowed | Rejected |
| 15:00 | Allowed | Allowed |

These results were worked out by hand from the interval rules in `scheduling.py` and the database constraint.
