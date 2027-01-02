# Banquet financial reconciliation report

> **Method: source review only.** At the owner's instruction, nothing was run in this audit: no application, tests, database, linters or Postman. "Reviewed" means the code was read and no defect was left unfixed. It does not mean the operation was tested.

**No live reconciliation was run.** No ledger data was read or changed.

## Calculation review

```text
net payable  = hall charge + additional charges - discounts + signed adjustments
net received = receipts - refunds - reversals
outstanding  = net payable - net received
```

The balance endpoint, the SQL reports and the reconciliation check use this same formula. Amounts are exact decimals with two places. Floats, extra decimals and non-finite values are rejected.

| Example from the brief | Worked by hand |
| --- | ---: |
| Agreed amount | 50,000 |
| Additional charges | 5,000 |
| Discount | 2,000 |
| Net payable | 53,000 |
| Payments (20,000 + 15,000) | 35,000 |
| Outstanding | 18,000 |

Applying the formula in the code to these inputs gives 18,000, as expected.

## Rules confirmed by reading

| Rule | Enforced by |
| --- | --- |
| Hall charge posted once, using the agreed rate snapshot | Service and database |
| A payment cannot exceed a known outstanding balance | Service, under the booking lock |
| Refunds and reversals cannot exceed the receipt | Service and database trigger |
| A reversal covers a whole receipt with no earlier refund | Service and database trigger |
| Discounts and adjustments cannot make the payable negative | Service |
| Entries cannot be edited or deleted | Database trigger |
| Changing a hall rate does not change existing bookings | Rate snapshot on the booking |
| Cancellation blocks new payments and charges but keeps history | Service |
| Room and banquet money stay separate | Separate tables, with totals grouped by currency |

Before a hall charge is posted, the balance and settlement are `unknown`. This is approved policy.

## Corrections

P02-01 (settlement status on booking changes) and P02-03 (impossible transaction years). See the [register](Defect_Remediation_Register.md).

## Not executed

Posting, refund, reversal and retry flows, and comparing report totals with the database.
