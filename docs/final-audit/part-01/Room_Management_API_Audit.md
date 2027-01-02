# Room management API audit

| Area | Behavior reviewed | Evidence |
| --- | --- | --- |
| Property, floors, types and rooms | Single hotel, local timezone, decimal rate, capacity, active parents and unique room number | Phase 05 local regression and the inventory defect cases |
| Guest management | Contact normalization, masked identification and dedicated history access | Phase 06 and guest HTTP guard tests |
| Availability and reservations | Half-open nights, active inventory, optional readiness filter, overlap and agreed rate snapshots | Phase 07 tests and OpenAPI checks |
| Stays, transfer and extension | Confirmed reservation and occupancy, ordered locks and retention of historical assignments | Phase 08 tests and PostgreSQL evidence where it completed |
| Checkout and finance | Settlement override, immutable ledger, refunds and reversals | Phase 09 tests and the finance report |
| Dashboards, search and reports | Date windows, paging, permission checks and disjoint status counts | Phase 10 and Phase 11 regressions |

Date availability is separate from current housekeeping. Operational condition is returned independently, and immediate check-in rechecks readiness and physical assignment. The audit corrected activation beneath an inactive floor or type. Both local regression cases and the guarded PostgreSQL integration test passed. The integration test verified that concurrent activation and parent deactivation produce one winner for each parent type.

[Endpoint matrix](API_Endpoint_Coverage_Matrix.md) · [Workflow results](End_to_End_Workflow_Verification.md) · [Defect register](Defect_Remediation_Register.md)
