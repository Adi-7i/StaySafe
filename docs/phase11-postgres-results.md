# Phase 11 PostgreSQL case results

The final regression suite collected 27 PostgreSQL cases. Twenty-six passed on the configured remote database. The account used by this suite owns the fixture schemas and the ordinary financial tables. The separate restricted-runtime role case is the sole skip. Elapsed case time includes schema creation, test execution and cleanup under the three-worker schedule. It is distinct from the [request-level benchmark](phase11-performance.md).

| Case | Result | Elapsed |
|---|---|---:|
| `test_advance_booking_settlement_checkout_and_reports[api-inventory]` | Passed | 188.1 s |
| `test_bounded_operational_performance` | Passed | 171.7 s |
| `test_cancel_competing_with_amendment_releases_allocation` | Passed | 65.8 s |
| `test_cancellation_release_refund_and_reversal_history` | Passed | 114.3 s |
| `test_checkout_competes_with_transfer` | Passed | 88.4 s |
| `test_concurrent_amendments_leave_only_one_active_allocation` | Passed | 71.4 s |
| `test_concurrent_checkins_leave_one_physical_assignment[same-booking]` | Passed | 64.5 s |
| `test_concurrent_checkins_leave_one_physical_assignment[same-room]` | Passed | 81.1 s |
| `test_concurrent_demote_and_deactivate_preserve_last_admin` | Passed | 69.0 s |
| `test_concurrent_discounts_and_payment_competing_with_checkout` | Passed | 91.6 s |
| `test_concurrent_first_login_failures_count_both_attempts` | Passed | 51.2 s |
| `test_concurrent_reservation_windows[adjacent]` | Passed | 55.2 s |
| `test_concurrent_reservation_windows[different-rooms]` | Passed | 53.5 s |
| `test_concurrent_reservation_windows[overlap]` | Passed | 54.0 s |
| `test_configured_role_privileges_and_schema_readiness` | Passed | 21.5 s |
| `test_constraints_transactions_timestamps_and_decimal_precision` | Passed | 42.6 s |
| `test_database_refuses_changes_to_append_only_history[DELETE FROM financial_adjustments]` | Passed | 20.1 s |
| `test_database_refuses_changes_to_append_only_history[UPDATE audit_logs SET action = action]` | Passed | 18.5 s |
| `test_database_refuses_changes_to_append_only_history[UPDATE payments SET amount = amount]` | Passed | 19.0 s |
| `test_extension_competes_with_future_reservation` | Passed | 78.8 s |
| `test_pool_exhaustion_is_bounded` | Passed | 26.8 s |
| `test_postgres_connectivity_version_and_schema` | Passed | 37.3 s |
| `test_reserved_room_cannot_be_deactivated_during_checkin` | Passed | 68.3 s |
| `test_runtime_cannot_modify_shared_schema_when_separate_role_is_available` | Blocked by role separation | 18.4 s |
| `test_staff_granular_permissions_and_session_revocation` | Passed | 101.0 s |
| `test_two_transfers_competing_for_same_destination` | Passed | 108.7 s |
| `test_walk_in_extension_transfer_and_conflict_rollback` | Passed | 127.4 s |
