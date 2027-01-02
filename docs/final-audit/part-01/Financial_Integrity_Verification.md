# Financial integrity verification

The local finance and shared tests verified exact decimal inputs and database precision boundaries, currency and balance response contracts, idempotent response handling, discount and adjustment effects, guarded settlement and separate finance permissions. The core calculates charges from agreed room rates and posted adjustments. Refund and reversal records offset original receipts and remain part of history.

The independent live HTTP plan used a two-night INR 200.50 charge, one recorded payment, a same-key replay and a reconciled zero balance. The first run stopped at profile retrieval and the retry stopped at staff creation. Both stopped before financial processing. Existing PostgreSQL tests cover concurrent payment retry, refund limits, checkout races and append-only guards. The broader PostgreSQL run ended before executing them. [PostgreSQL concurrency report](PostgreSQL_Concurrency_Report.md) · [Earlier regression report](../../V1.1.1_Final_Regression_Report.md)

## Dedicated booking-to-settlement integration test

The dedicated booking-to-settlement integration test did not complete. The final test table records its result. The fixture returned HTTP 503 during property configuration, before reservation and payment requests.
