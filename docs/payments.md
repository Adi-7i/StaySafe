# StayEasy — Phase 09: Payment Management

This document describes StayEasy's immutable, transaction-safe payment ledger, discounts/adjustments, refunds, reversals, authoritative balance model, reconciliation, and checkout integration.

## 1. Financial Separation & Immutability

Financial concepts are stored separately rather than inside one mutable record:

- **Accommodation charges (`bookings.expected_amount`)** — Derived from the agreed nightly rate snapshot at booking time (never recalculated from current room rates).
- **Financial adjustments (`financial_adjustments`)** — Immutable `discount` and `charge_adjustment` entries with `original_net_payable`, `resulting_net_payable`, `adjustment_reference`, reason, actor, and approver. Discounts are never treated as payments.
- **Payment receipts, refunds & reversals (`payments`)** — Immutable append-only ledger rows (`payment`, `refund`, `reversal`) with `receipt_reference` (`PAY-`/`REF-`/`REV-YYYYMMDD-XXXXXXXX`), `currency_code`, `stay_id` (when linked to a stay), `entry_source = "manual_record"` (explicitly distinguishing staff-recorded entries from future gateway-verified ones), and `related_payment_id` for offsets.
- **No delete/edit APIs exist** for `payments` or `financial_adjustments`. Production deployments using separate `stayeasy_runtime` / `stayeasy_migrator` roles should additionally enforce:
  ```sql
  REVOKE UPDATE, DELETE ON payments, financial_adjustments FROM stayeasy_runtime;
  ```

No full card numbers, CVV/CVC values, UPI PINs, bank credentials, or external payment gateways exist in Phase 09.

## 2. Monetary Precision & Rounding

- All financial calculations use Python `Decimal` and PostgreSQL `NUMERIC(12, 2)`.
- `MoneyDecimal` preserves the project's existing `ROUND_HALF_UP` quantization convention.
- `ExactMoneyDecimal` (used on all Phase 09 payment, refund, reversal, discount, and adjustment request schemas) rejects `float`, `bool`, `NaN`/`Infinity`, **and** inputs with more than 2 decimal places (`"100.123"` → `422`).
- Currency defaults to and snapshots from `Booking.currency_code` (originating from `Hotel.currency_code`).

## 3. Authoritative Balance & Derived Payment Status

Implemented centrally in `src/stayeasy/modules/payments/balance.py`:

```text
net_payable         = gross_amount - total_discounts + total_charge_adjustments
net_received        = total_receipts - total_reversals - total_refunds
outstanding_balance = net_payable - net_received
```

- `total_refunds` and `total_reversals` are reported separately (and `total_refunded = total_refunds + total_reversals` is retained for backward compatibility without double-subtracting).
- `outstanding_balance` is **never clamped to zero** — negative values represent overpayment/guest credit (`DerivedPaymentStatus.OVERPAID`).
- Derived statuses: `unpaid`, `partially_paid`, `paid`, `overpaid`.

## 4. Database Constraints & Lock Hierarchy

Added in migration `0007_phase09_payments`:

- `payments`: `uq_payments_receipt_reference`, `ck_payments_payment_amount_positive`, `ck_payments_payment_currency_iso3`, `ck_payments_offset_requires_original` (`payment_type = 'payment' OR related_payment_id IS NOT NULL`), `fk_payments_stay_id_stays` (`ON DELETE RESTRICT`).
- `financial_adjustments`: `uq_financial_adjustments_adjustment_reference`, `ck_financial_adjustments_adjustment_amount_positive`, `ck_financial_adjustments_adjustment_currency_iso3`, `ck_financial_adjustments_adjustment_resulting_non_negative`.
- **Consistent lock hierarchy across financial & checkout flows:**
  1. Lock `bookings` row (`SELECT ... FOR UPDATE`).
  2. Lock target `payments` row (`SELECT ... FOR UPDATE`) for refund/reversal.
  - Because `execute_check_out_in_session()` also locks `bookings` first, checkout cannot race with concurrent payments, discounts, refunds, or reversals.

## 5. Idempotency & Reconciliation

- All five mutations reuse `idempotency_records` with canonical SHA-256 request hashing, permission checks executed before lookup, and rollback-and-replay recovery on concurrent `23505` / conflict races:
  - `payment:record` (`POST /payments`, `POST /reservations/{id}/payments`)
  - `payment:refund` (`POST /payments/{id}/refund`)
  - `payment:reversal` (`POST /payments/{id}/reverse`)
  - `payment:discount` (`POST /reservations/{id}/discounts`)
  - `payment:adjustment` (`POST /reservations/{id}/adjustments`)
- `GET /api/v1/reservations/{booking_id}/reconcile` runs read-only internal consistency verification (currency match, `stay_id` match, per-original offset bounds `<= original.amount`, valid `related_payment_id` linkage, and exact balance recalculation) without altering or deleting any record.

## 6. Checkout Integration

`SqlAlchemyPaymentBalanceProvider` in `src/stayeasy/modules/stays/payment_port.py` queries both `payments` and `financial_adjustments`, distinguishing `"unavailable"` (never fabricating `0.00`) from `"confirmed"` zero/positive/negative balances.

## 7. Permissions & API Endpoints

| Permission | Baseline Roles | Scope |
|---|---|---|
| `payments.read` | Admin, Manager, Receptionist | View payments and balances |
| `payments.record` | Admin, Manager, Receptionist | Record advance/partial CASH/UPI/CARD receipts |
| `payments.history.read` | Admin, Manager, Receptionist | Chronological combined financial history |
| `payments.refund` | Admin, Manager | Record authorized refunds |
| `payments.reverse` | Admin, Manager | Record full linked reversals |
| `payments.discount.apply` | Admin, Manager | Apply authorized discounts |
| `payments.adjust` | Admin, Manager | Apply authorized charge adjustments |
| `payments.reconcile` | Admin, Manager | Run internal reconciliation checks |

Routes under `/api/v1/`:

- `POST /reservations/{booking_id}/payments`, `GET /reservations/{booking_id}/payments`
- `POST /payments` (legacy alias), `GET /payments/{payment_id}`
- `GET /reservations/{booking_id}/balance`, `GET /bookings/{booking_id}/balance` (alias), `GET /stays/{stay_id}/balance`
- `POST /payments/{payment_id}/refund`, `POST /payments/{payment_id}/reverse`
- `POST /reservations/{booking_id}/discounts`, `POST /reservations/{booking_id}/adjustments`
- `GET /reservations/{booking_id}/financial-history`, `GET /reservations/{booking_id}/reconcile`

## 8. Pending Business Decisions

Before production rollout, confirm hotel policies for:

- Overpayment and guest-credit settlement/refund handling.
- Discount percentage caps, dual-approval thresholds, and separate request vs approve workflows.
- Refund request → approval → payout staging vs direct authorized recording.
- Whether partial payment reversals should be permitted (currently full remaining amount only).
- Cancellation-related refund policies and post-checkout payments.
- Final checkout outstanding-balance policy (`allow_checkout_with_balance`).
- Extension and room-transfer pricing rules.
