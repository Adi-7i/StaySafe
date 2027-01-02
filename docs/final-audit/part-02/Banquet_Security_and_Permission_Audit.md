# Banquet security and permission audit

> **Method: source review only.** At the owner's instruction, nothing was run in this audit: no application, tests, database, linters or Postman. "Reviewed" means the code was read and no defect was left unfixed. It does not mean the operation was tested.

## Permissions

- All 69 banquet operations require a bearer session and at least one banquet permission.
- The 50 `banquet.*` permissions in the code were compared with the grants seeded by migrations 0010–0014, and no mismatch was found.

| Area | Receptionist | Manager | Administrator |
| --- | --- | --- | --- |
| View halls, rates, event types, availability | Yes | Yes | Yes |
| Change halls, rates, event types, hall condition | No | No | Yes |
| Read dated maintenance | No | Yes | Yes |
| Create or change dated maintenance | No | No | Yes |
| Create and edit customers | Yes | Yes | Yes |
| Read customer contact details | No | Yes | Yes |
| Create provisional bookings | Yes | Yes | Yes |
| Confirm, amend, reschedule, move, extend, cancel | No | Yes | Yes |
| Start and complete events | Yes | Yes | Yes |
| Record payments, read balance and payment history | Yes | Yes | Yes |
| Charges, discounts, adjustments, refunds, reversals | No | Yes | Yes |
| Dashboards and reports | No | Yes | Yes |
| Booking and configuration history | No | Yes | Yes |
| Combined hotel dashboard | No | No | Yes |

Individual staff grants and denials can change these defaults.

## Findings by reading

| Check | Result |
| --- | --- |
| Conditional permissions (direct confirmation, contact filters, settlement filter, customer expansion) | Enforced in the handlers |
| Financial change attached to a schedule change | Checked separately before the change starts |
| Object scope | Customers, bookings, halls and receipts are limited to the hotel. Layouts, rates and receipts are checked against their parent. |
| Mass assignment | Unknown request fields are rejected |
| SQL construction | Queries use bound parameters, and search wildcards are escaped |
| Payment credentials | Card-like numbers and credential words are rejected in references |
| Audit log | Hides banquet entries the caller cannot read |
| Replayed responses | P02-04 closed a settlement exposure before release |

## Not executed

Requests with no session, or an invalid, expired, revoked or deactivated one, were not sent. Neither were role-by-role HTTP calls or hostile inputs.
