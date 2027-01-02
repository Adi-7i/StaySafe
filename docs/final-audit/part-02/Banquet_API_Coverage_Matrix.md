# Banquet API coverage matrix

> **Method: source review only.** At the owner's instruction, nothing was run in this audit: no application, tests, database, linters or Postman. "Reviewed" means the code was read and no defect was left unfixed. It does not mean the operation was tested.

## Totals

| Measure | Result |
| --- | ---: |
| Registered banquet operations | 69 |
| Represented in `docs/openapi.json` | 69 |
| Represented in the Postman collection | 69 |
| Source reviewed in this audit | 69 |
| Executed in this audit | 0 |
| Passed by execution | 0 |
| Failed by execution | 0 |
| Blocked (awaiting execution) | 69 |
| Endpoint execution coverage | 0% |

The repository's earlier [Postman matrix](../../../postman/API_Coverage_Matrix.md) records HTTP evidence for 30 of these 69 operations. That evidence predates the changes on this branch and was not reproduced here. It is shown in brackets in the Postman column.

Two shared operations also return banquet data and were reviewed: `GET /dashboard/combined` and `GET /audit-logs`. They are not counted above.

## Operations

Paths are relative to `/api/v1`. All operations need a bearer session. "Default roles" are the seeded grants. Race numbers refer to the [concurrency report](Banquet_Concurrency_and_Integrity_Report.md). Defect IDs refer to the [register](Defect_Remediation_Register.md).

| Method | Endpoint | Permission | Default roles | Positive test | Negative test | Authorization | Database state | Concurrency | HTTP execution | Postman (earlier evidence) | Defects | Result |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| GET | `/banquet/allocations/{allocation_id}/history` | `banquet.allocations.read`, `banquet.allocation_history.read` | manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| GET | `/banquet/availability` | `banquet.availability.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Isolated HTTP success) | P02-02 fixed | Reviewed, unverified |
| GET | `/banquet/bookings` | `banquet.bookings.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | P02-02 fixed | Reviewed, unverified |
| POST | `/banquet/bookings` | `banquet.bookings.create` | receptionist, manager, admin | Not executed | Not executed | Reviewed | Not executed | Race 1–3 | NOT EXECUTED | Yes (Isolated HTTP error/success) | P02-02 fixed | Reviewed, unverified |
| GET | `/banquet/bookings/{booking_id}` | `banquet.bookings.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Isolated HTTP success) | None found | Reviewed, unverified |
| PATCH | `/banquet/bookings/{booking_id}` | `banquet.bookings.update` | manager, admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Static only) | P02-01 fixed | Reviewed, unverified |
| POST | `/banquet/bookings/{booking_id}/adjustments` | `banquet.financial.read`, `banquet.financial.adjust` | manager, admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| GET | `/banquet/bookings/{booking_id}/balance` | `banquet.financial.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Isolated HTTP success) | None found | Reviewed, unverified |
| POST | `/banquet/bookings/{booking_id}/cancel` | `banquet.bookings.cancel` | manager, admin | Not executed | Not executed | Reviewed | Not executed | Race 6 | NOT EXECUTED | Yes (Isolated HTTP success) | P02-01 fixed | Reviewed, unverified |
| POST | `/banquet/bookings/{booking_id}/change-hall` | `banquet.bookings.change_hall` | manager, admin | Not executed | Not executed | Reviewed | Not executed | Race 8 | NOT EXECUTED | Yes (Static only) | P02-01 fixed | Reviewed, unverified |
| GET | `/banquet/bookings/{booking_id}/charges` | `banquet.financial.history.read` | manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| POST | `/banquet/bookings/{booking_id}/charges` | `banquet.financial.read`, `banquet.charges.manage` | manager, admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Isolated HTTP success) | None found | Reviewed, unverified |
| POST | `/banquet/bookings/{booking_id}/complete` | `banquet.events.complete` | receptionist, manager, admin | Not executed | Not executed | Reviewed | Not executed | Race 11, 15 | NOT EXECUTED | Yes (Isolated HTTP error/success) | P02-01 fixed | Reviewed, unverified |
| POST | `/banquet/bookings/{booking_id}/confirm` | `banquet.bookings.confirm` | manager, admin | Not executed | Not executed | Reviewed | Not executed | Race 4 | NOT EXECUTED | Yes (Isolated HTTP success) | P02-01 fixed | Reviewed, unverified |
| GET | `/banquet/bookings/{booking_id}/contact` | `banquet.bookings.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| POST | `/banquet/bookings/{booking_id}/discounts` | `banquet.financial.read`, `banquet.discounts.apply` | manager, admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Isolated HTTP success) | None found | Reviewed, unverified |
| POST | `/banquet/bookings/{booking_id}/due-date` | `banquet.financial.read`, `banquet.financial.due_date` | manager, admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Isolated HTTP success) | None found | Reviewed, unverified |
| POST | `/banquet/bookings/{booking_id}/extend` | `banquet.bookings.extend` | manager, admin | Not executed | Not executed | Reviewed | Not executed | Race 9 | NOT EXECUTED | Yes (Static only) | P02-01, P02-02 fixed | Reviewed, unverified |
| GET | `/banquet/bookings/{booking_id}/financial-history` | `banquet.financial.read`, `banquet.financial.history.read`, `banquet.payments.history.read` | manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Isolated HTTP success) | None found | Reviewed, unverified |
| POST | `/banquet/bookings/{booking_id}/hall-charge` | `banquet.financial.read`, `banquet.charges.manage` | manager, admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Isolated HTTP success) | None found | Reviewed, unverified |
| GET | `/banquet/bookings/{booking_id}/history` | `banquet.bookings.read`, `banquet.bookings.history.read` | manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Isolated HTTP success) | None found | Reviewed, unverified |
| GET | `/banquet/bookings/{booking_id}/payments` | `banquet.payments.history.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| POST | `/banquet/bookings/{booking_id}/payments` | `banquet.financial.read`, `banquet.payments.record` | receptionist, manager, admin | Not executed | Not executed | Reviewed | Not executed | Race 12, 13, 15 | NOT EXECUTED | Yes (Isolated HTTP error/success) | P02-03 fixed | Reviewed, unverified |
| GET | `/banquet/bookings/{booking_id}/reconciliation` | `banquet.financial.read`, `banquet.financial.reconcile` | manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Isolated HTTP success) | None found | Reviewed, unverified |
| POST | `/banquet/bookings/{booking_id}/reschedule` | `banquet.bookings.reschedule` | manager, admin | Not executed | Not executed | Reviewed | Not executed | Race 7 | NOT EXECUTED | Yes (Isolated HTTP success) | P02-01, P02-02 fixed | Reviewed, unverified |
| POST | `/banquet/bookings/{booking_id}/start` | `banquet.events.start` | receptionist, manager, admin | Not executed | Not executed | Reviewed | Not executed | Race 10 | NOT EXECUTED | Yes (Isolated HTTP success) | P02-01 fixed | Reviewed, unverified |
| GET | `/banquet/calendar` | `banquet.calendar.read`, `banquet.bookings.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Isolated HTTP success) | P02-02 fixed | Reviewed, unverified |
| GET | `/banquet/customers` | `banquet.customers.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| POST | `/banquet/customers` | `banquet.customers.create` | receptionist, manager, admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Isolated HTTP success) | None found | Reviewed, unverified |
| GET | `/banquet/customers/{customer_id}` | `banquet.customers.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| PATCH | `/banquet/customers/{customer_id}` | `banquet.customers.update` | receptionist, manager, admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| GET | `/banquet/customers/{customer_id}/bookings` | `banquet.bookings.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | P02-02 fixed | Reviewed, unverified |
| GET | `/banquet/dashboard/financial` | `banquet.dashboard.financial.read` | manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | P02-02 fixed | Reviewed, unverified |
| GET | `/banquet/dashboard/halls` | `banquet.calendar.read`, `banquet.bookings.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | P02-02 fixed | Reviewed, unverified |
| GET | `/banquet/dashboard/overview` | `banquet.dashboard.read` | manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | P02-02 fixed | Reviewed, unverified |
| GET | `/banquet/dashboard/upcoming-events` | `banquet.calendar.read`, `banquet.bookings.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | P02-02 fixed | Reviewed, unverified |
| GET | `/banquet/event-types` | `banquet.event_types.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| POST | `/banquet/event-types` | `banquet.event_types.manage` | admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Isolated HTTP success) | None found | Reviewed, unverified |
| GET | `/banquet/event-types/{event_type_id}` | `banquet.event_types.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| PATCH | `/banquet/event-types/{event_type_id}` | `banquet.event_types.manage` | admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| GET | `/banquet/event-types/{event_type_id}/history` | `banquet.event_types.read`, `banquet.history.read` | manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| GET | `/banquet/halls` | `banquet.halls.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| POST | `/banquet/halls` | `banquet.halls.create` | admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Isolated HTTP error/success) | None found | Reviewed, unverified |
| GET | `/banquet/halls/{hall_id}` | `banquet.halls.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Isolated HTTP success) | None found | Reviewed, unverified |
| PATCH | `/banquet/halls/{hall_id}` | `banquet.halls.update` | admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| POST | `/banquet/halls/{hall_id}/activate` | `banquet.halls.activate` | admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Isolated HTTP success) | None found | Reviewed, unverified |
| GET | `/banquet/halls/{hall_id}/allocations` | `banquet.allocations.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Isolated HTTP success) | P02-02 fixed | Reviewed, unverified |
| POST | `/banquet/halls/{hall_id}/deactivate` | `banquet.halls.deactivate` | admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| GET | `/banquet/halls/{hall_id}/history` | `banquet.halls.read`, `banquet.history.read` | manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| GET | `/banquet/halls/{hall_id}/layouts` | `banquet.halls.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| POST | `/banquet/halls/{hall_id}/layouts` | `banquet.halls.update` | admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Isolated HTTP success) | None found | Reviewed, unverified |
| PATCH | `/banquet/halls/{hall_id}/layouts/{layout_id}` | `banquet.halls.update` | admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| GET | `/banquet/halls/{hall_id}/maintenance` | `banquet.maintenance.read` | manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | P02-02 fixed | Reviewed, unverified |
| POST | `/banquet/halls/{hall_id}/maintenance` | `banquet.maintenance.manage` | admin | Not executed | Not executed | Reviewed | Not executed | Race 5 | NOT EXECUTED | Yes (Static only) | P02-02 fixed | Reviewed, unverified |
| PATCH | `/banquet/halls/{hall_id}/operational-condition` | `banquet.halls.maintenance.manage` | admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| GET | `/banquet/halls/{hall_id}/rates` | `banquet.rates.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| POST | `/banquet/halls/{hall_id}/rates` | `banquet.rates.manage` | admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Isolated HTTP success) | None found | Reviewed, unverified |
| PATCH | `/banquet/halls/{hall_id}/rates/{rate_id}` | `banquet.rates.manage` | admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| GET | `/banquet/maintenance/{allocation_id}` | `banquet.maintenance.read` | manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| PATCH | `/banquet/maintenance/{allocation_id}` | `banquet.maintenance.manage` | admin | Not executed | Not executed | Reviewed | Not executed | Row lock | NOT EXECUTED | Yes (Static only) | P02-02 fixed | Reviewed, unverified |
| POST | `/banquet/maintenance/{allocation_id}/cancel` | `banquet.maintenance.manage` | admin | Not executed | Not executed | Reviewed | Not executed | Race 6 | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| GET | `/banquet/payments/{payment_id}` | `banquet.payments.history.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| POST | `/banquet/payments/{payment_id}/refund` | `banquet.financial.read`, `banquet.refunds.record` | manager, admin | Not executed | Not executed | Reviewed | Not executed | Race 14 | NOT EXECUTED | Yes (Isolated HTTP success) | P02-03 fixed | Reviewed, unverified |
| POST | `/banquet/payments/{payment_id}/reverse` | `banquet.financial.read`, `banquet.payments.reverse` | manager, admin | Not executed | Not executed | Reviewed | Not executed | Race 14 | NOT EXECUTED | Yes (Isolated HTTP error/success) | None found | Reviewed, unverified |
| GET | `/banquet/reports/bookings` | `banquet.reports.bookings.read` | manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | P02-02 fixed | Reviewed, unverified |
| GET | `/banquet/reports/collections` | `banquet.reports.collections.read` | manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Isolated HTTP error/success) | P02-02 fixed | Reviewed, unverified |
| GET | `/banquet/reports/outstanding-balances` | `banquet.reports.outstanding.read` | manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | None found | Reviewed, unverified |
| GET | `/banquet/reports/utilisation` | `banquet.reports.utilisation.read` | manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Isolated HTTP success) | P02-02 fixed | Reviewed, unverified |
| POST | `/banquet/search` | `banquet.search.read`, `banquet.bookings.read` | receptionist, manager, admin | Not executed | Not executed | Reviewed | N/A (read) | N/A | NOT EXECUTED | Yes (Static only) | P02-02 fixed | Reviewed, unverified |
