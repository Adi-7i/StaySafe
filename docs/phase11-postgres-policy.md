# Phase 11 approved financial policies

## Room transfers

The user approved option A. A checked-in room transfer preserves the booking’s agreed nightly rate and the authoritative accommodation charge. Earlier allocations retain historical snapshots. The new allocation carries the agreed booking rate. The transfer rejects a supplied `nightly_rate_override` so a caller receives an explicit response if they request repricing. Approved changes use the existing authorized discount or charge-adjustment endpoints. The payment service recalculates the balance from the resulting ledger.

The rule applies to both stay and legacy booking entry points for active stays. Pre-check-in booking changes retain their existing pricing contract.

## Checkout settlement

The user approved option C. A confirmed positive balance requires an explicit override and reason from a manager or administrator with `stays.force_check_out`. The approving caller is the staff member responsible for executing checkout. Checkout records both identities, the approved reason, amount and timestamp within the same transaction as closing the stay. The positive amount remains collectible. An unavailable balance blocks checkout because the approval cannot identify the amount. A confirmed credit remains in the ledger.

The previous global checkout setting has been removed. Use `override_balance_check: true` and `override_reason` to request an exception on either checkout entry point. Reusing an idempotency key with a different approval reason is a conflicting request.
