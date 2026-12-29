# StayEasy V1.1 banquet financial architecture

B05 uses the dedicated ledger selected in [B01](banquet-v1.1.md). The existing room payment and financial adjustment tables retain their room reservation and stay ownership. A banquet financial account belongs to one banquet booking. A composite foreign key binds the account to that booking's property and customer, and a second foreign key binds its currency to the property. Financial entries reference the account and its currency. Credits against receipts reference a receipt in the same account through a composite foreign key.

Each entry has an explicit financial kind with database constraints for its permitted fields and sign. The ledger preserves the original hall agreement, additional agreed charges, commercial corrections, discounts, staff-recorded receipts, completed refunds and bookkeeping reversals. The accounts and entries are append-only. Financial summaries and settlement are derived from authoritative entries using the existing Decimal balance calculator. In the absence of a posted hall total, a summary can still report receipts and known additional amounts. Payable, outstanding, credit and settlement remain unknown until a final hall total exists.

Each financial write acquires the booking row lock that B04 uses for scheduling, commencement, completion and cancellation. Persisted entries, financial audit events and idempotency records share one transaction. The booking lock also coordinates receipt eligibility, payable checks and lifecycle gates. Read-only summaries use a consistent account and entry snapshot. The booking rate snapshot is the source for a posted hall agreement. Automatic duration and price rules remain pending.

This design follows the room system's exact monetary input conventions and shares its balance arithmetic, manual evidence provenance, actor-scoped idempotency and audit infrastructure. Dedicated banquet permissions bound these capabilities independently from room financial permissions. B05 is additive to Alembic and testable on the existing database in disposable schemas.

## Posting charges and receipts

Managers and administrators can post the confirmed customer's explicitly agreed total for hourly, session or full-day bookings. The entry captures the B04 rate ID, unit amount, basis, currency and agreement time, even after a retained-rate hall move. The agreed final amount can be zero for a documented waiver. It is entered once, then corrected by linked entries. Staff enter the final commercial amount. The rate catalog and planned duration provide context for that agreement, and the scheduling records use setup and cleanup buffers for occupancy.

An additional charge records its description, agreed unit price, positive integer quantity, exact product and supporting reason. Reschedule, change-hall and extension operations accept an optional `financial_change` object containing an additional charge or a signed correction to an existing entry. The booking and financial authorization checks apply to the same request. The amendment, allocation, ledger entry, audit and replay commit together. When there is no financial change, the operation updates scheduling only.

Staff can record actual cash, UPI, card and bank-transfer receipts against provisional, confirmed, in-progress or completed bookings. A receipt captures the transaction timestamp and staff attribution, a generated unique receipt reference and an optional external transaction reference. Where an external reference is supplied, the same reference, method and transaction kind can appear only once per account. Receipts with no external reference rely on the idempotency key for retry deduplication. Record only transaction references or commercial evidence. The API prohibits structured payment credentials, rejects credential-like values in reference fields and provides no free-form payment notes. Receipts carry `manual_record` provenance and the audit notes whether money was received before the event began.

Existing B04 bookings acquire their account on the first successful financial mutation. The balance API can return `unknown` and the property currency before an account exists. An account freezes the booking's financial customer and currency attribution. Contact corrections for the same customer remain available. The booking's financial history persists through rescheduling, rate renegotiation, completion and cancellation.

## Balance and settlement

Individual monetary inputs use exact Decimal values and PostgreSQL `NUMERIC(12, 2)`. Send money as JSON decimal strings or whole-number integers. Floating-point JSON values, excess scale, non-finite values and values beyond the supported precision are rejected. Amounts and totals serialize as decimal strings. Multiplying an exact unit amount by an integer quantity preserves cents. Currency values stay exact through calculation and serialization. Discount snapshots use `NUMERIC(18, 2)` to retain aggregate payable amounts.

```text
gross charges = posted hall total + additional agreed charges
net payable = gross charges - fixed discounts + signed charge adjustments
net received = receipts - completed refunds - payment reversals
signed outstanding = net payable - net received
customer credit = positive magnitude of a negative signed outstanding
```

Without a posted hall total, the summary shows exact receipt and charge components but returns null for gross charges, net payable, outstanding and credit. A posted zero is authoritative. Settlement uses the shared statuses `unpaid`, `partially_paid`, `paid` and `overpaid`, plus `unknown` before the hall total. A receipt may be recorded before the payable amount is known. Once known, a new receipt cannot exceed the outstanding amount. An earlier advance or later approved commercial reduction can produce a credit. The ledger preserves signed credit and attributes it to the booking.

An authorized manager or administrator approves and applies a fixed discount in one transaction. The original payable, discount amount, resulting payable, reason, actor and approval are recorded. The total discounts and adjustments cannot make the known payable negative. A signed charge adjustment targets an original hall charge, additional charge or discount and leaves the original amount intact. A charge cannot be reduced below zero, and discount corrections stay within the original reduction. Adjustments affect the amount owed.

An authorized manager or administrator can record a completed refund after money has been returned. A receipt's eligible refund amount equals its original amount less prior refunds and reversals. The refund records the payment method, reason, actual timestamp and approval. The approved direct-recording workflow counts a refund only after staff record the completed return. A reversal corrects a whole unrefunded receipt, with approval and a reason. It has no refund method or claim of external funds movement. Its balance effect is counted once. The original receipt is available in either case.

## Booking lifecycle and due dates

Completion is operationally independent from settlement. Completion with a known outstanding amount retains that amount and snapshots the ledger balance in the financial audit within the completion transaction. Staff can complete events whose payable is still unknown. Receipts remain recordable after completion.

Cancellation retains financial ownership, the original agreement and all recorded amounts. It stops new receipts, charges, discounts and positive charge corrections. An authorized linked reduction of an existing charge, an approved completed refund or an eligible bookkeeping reversal can be recorded separately. The cancellation audit snapshots the current financial state. Commercial consequences require an explicit authorized financial action.

Authorized management can record or clear an optional agreed due date using an append-only entry. When a date and payable are known, a positive balance becomes overdue after that date in the property's local timezone. Before a date or balance is available, `overdue` is null.

## Transactions, audit and reconciliation

The existing actor-scoped idempotency store separates banquet operations from room operations and hashes the request, including the booking or immutable original receipt ID. Successful retries return the original entry and historical resulting balance. Reusing the key with changed inputs or a different target is a conflict. Read the balance endpoint for a fresh balance. Authentication and authorization also apply on replay.

All financial writes lock the booking before validation of mutable eligibility. If the operation touches a receipt, a property-scoped read identifies its immutable account before the booking lock. Recalculation reads committed ledger rows under that lock. PostgreSQL serializes competing operations on the same booking. Receipt relationships, account and currency ownership, hall-rate agreement and receipt offsets have database safeguards. The existing Phase 11 append-only trigger blocks ordinary `UPDATE`, `DELETE` and `TRUNCATE` on accounts and entries. When provisioning a separate runtime identity, grant `SELECT` and `INSERT` only on these tables. An owner or superuser retains administrative control over trigger and table definitions. [PostgreSQL row-level lock behavior](https://www.postgresql.org/docs/current/explicit-locking.html#LOCKING-ROWS)

The financial audit is keyed by booking ID and includes entry and account UUIDs, recognized transaction references, attribution, reasons, and before/after balances. The existing audit service supplies the request correlation ID. Financial lifecycle events use the same financial target and permissions. B04 operational history includes the original and amended agreements. Financial history pages return financial entries newest first by ledger sequence.

Reconciliation locks the booking while it reads the ledger and required audit evidence. It checks chronological discounts and offsets, receipt and adjustment relationships, ledger totals, settlement, and matching audit evidence for each entry. Reconciliation is a read-only report of discrepancies in the internal ledger and audit.

## API and access

All paths use `/api/v1/banquet`. The booking operations below are relative to `/bookings/{booking_id}`, and the receipt operations use `/payments/{payment_id}`. Every POST requires `Idempotency-Key`. Financial POST responses include the persisted entry and its resulting balance. List endpoints use `limit` and `offset`.

| Method and path | Operation-specific permission under `banquet.` | Seeded role |
| --- | --- | --- |
| GET `/balance` | `financial.read` | Receptionist, manager, administrator |
| GET `/financial-history` | `financial.read`, `financial.history.read`, `payments.history.read` | Manager, administrator |
| GET `/charges` | `financial.history.read` | Manager, administrator |
| POST `/hall-charge`, `/charges` | `charges.manage` | Manager, administrator |
| GET `/payments` and GET receipt | `payments.history.read` | Receptionist, manager, administrator |
| POST `/payments` | `payments.record` | Receptionist, manager, administrator |
| POST `/discounts` | `discounts.apply` | Manager, administrator |
| POST `/adjustments` | `financial.adjust` | Manager, administrator |
| POST `/due-date` | `financial.due_date` | Manager, administrator |
| POST receipt `/refund` | `refunds.record` | Manager, administrator |
| POST receipt `/reverse` | `payments.reverse` | Manager, administrator |
| GET `/reconciliation` | `financial.read`, `financial.reconcile` | Manager, administrator |

All standalone financial writes also require `banquet.financial.read` because their responses contain the resulting balance. Global financial audit reads require `audit.read`, `banquet.financial.read`, `banquet.financial.history.read` and `banquet.payments.history.read`.

## Policy register and B06 integration

The approved B05 policies cover manually agreed hall totals, provisional and confirmed advances, manager-approved fixed discounts, receipt-linked actual refunds, whole unrefunded reversals, optional due dates, overpayment rejection when payable is known, and completion with an outstanding or unknown balance. Pending decisions include hourly minimums and rounding, session and full-day boundaries, billing for setup and cleanup, automatic extension or hall-change fees, percentage discount limits and multi-stage approvals, advance requirements, cancellation fees or automatic refund entitlements, partial reversals and broader customer credit workflows.

B06 should join financial accounts by booking ID and keep operational event state distinct from financial settlement. Aggregate ledger categories by currency and preserve unknown payable and outstanding values. Show receipts, refunds, reversals, discounts and charge adjustments separately. Use the transaction timestamp and property-local dates for collection activity, the agreed due date for aging, and the audit timestamp and correlation ID for investigations. Retain the financial RBAC boundary in search, dashboards and reports. Report zero and unavailable values distinctly. Existing room dashboards and financial reporting continue using the room ledger.

## Migration and evidence

Revision `0013_banquet_financials` adds the two tables, entry relationships, database protection and dedicated RBAC seeds. The supporting booking key references existing booking ownership. An empty downgrade returns to B04. A populated downgrade refuses to discard financial history.

The B04 baseline collected 197 cases on the configured StaySafe PostgreSQL server. It passed 196 and skipped the separate-runtime-role check. The B05 online migration check verified the head revision and installed triggers. A separate guarded probe downgraded an empty financial installation to B04 and upgraded it again with a pre-existing booking intact. After recording a synthetic advance, the same probe verified that the populated downgrade refused and retained both the ledger entry and current revision.

The focused B05 flow passed from a provisional advance through confirmation, reschedule and hall move to fully paid operational completion. The database evidence test rejected updates, deletes, a truncate and an excessive receipt offset. Reconciliation reported a synthetic out-of-band refund that lacked the required audit evidence.

All 19 B05 PostgreSQL cases and all 19 B05 unit and API cases passed. The live concurrency cases synchronized two independent PostgreSQL sessions at the booking lock. They checked identical receipt retries, competing refunds, competing reversals, a refund racing a reversal, concurrent discounts, adjustments and receipts, and receipt recording during cancellation and completion. The tests inspected persisted balances and audit-backed reconciliation after each race. Separate cases exercised payment, refund and reversal rollback when financial audit writing fails.

The first implementation run exposed finance idempotency scopes that exceeded the shared 64-character column limit. The tested implementation uses shorter operation scopes within that existing limit. The regression suite also verifies FK-aware `TRUNCATE` rejection and the total number of installed append-only guards after B05.

The final `uv run pytest -ra` run collected 235 cases and passed **234**, with **zero failures** and **one skip**. The skip was the restricted-runtime-role check because the configured runtime and migration URLs use the same identity. Existing room collections, discounts, refunds, reversals, checkout, reports and the bounded performance test passed alongside B02–B05. Locked dependency sync, Ruff lint and format, Mypy, and pre-commit configuration validation passed.

The final read-only catalog check on StaySafe PostgreSQL 19.0 found **zero temporary test schemas**. The ordinary schema reports revision `0008_phase10_reporting` and has no banquet booking or financial tables. The configured identity owns the ordinary audit table. The isolated tests verified append-only trigger behavior, and the separate restricted-runtime privilege check remains pending a dedicated runtime identity.
