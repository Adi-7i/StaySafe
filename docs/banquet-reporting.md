# StayEasy V1.1 banquet reporting

B06 reads the B03 allocation ranges, B04 booking lifecycle and B05 financial ledger. Calendar availability applies the same hall operating rules and physical-stay restrictions as booking. Reporting keeps room and banquet record ownership distinct. It uses half-open ranges and property-local day, Monday-start week and calendar month boundaries.

The approved banquet operating-hours default is a continuous local day. Each hall stores its opening minute and daily operating duration. Changes use the existing authorized hall configuration workflow. The report distinguishes planned event time, buffered holds, observed occupancy, maintenance and operating hours. Historical periods that precede known hours have an unavailable utilisation denominator.

## Reporting conventions

Daily periods start at local midnight. Weekly periods start on Monday. Monthly periods follow the local calendar month. Custom periods require explicit UTC offsets and allow up to 31 elapsed days. Adjacent ranges share an exclusive end. Reports return UTC instants and the property timezone. A daylight-saving transition can change the elapsed hours in a local day. Custom hall opening boundaries follow PostgreSQL's local timestamp transition rules. [PostgreSQL timestamp transition rules](https://www.postgresql.org/docs/current/datetime-invalid-input.html)

Calendar rows show the planned event, setup and cleanup windows, authoritative effective allocation, and actual start, end and cleanup release where present. Provisional events have no effective block. Cancelled and completed entries are available by request. An active overrun remains visible after its planned allocation ends. Standalone B03 reservation and maintenance allocations also appear. Calendar customers are optional and limited to an authorized display name and UUID. Maintenance reasons, contact data and financial records are excluded from calendar payloads.

A hall's `operating_open_minute` is a minute after local midnight. Its `operating_duration_minutes` gives its local daily span. Migration `0014_banquet_reporting` stores the approved defaults of 0 and 1440. Administrators can set the values through the hall configuration API. Existing future reservations and physical occupancy protect changes to the operating schedule. Availability and allocation writes apply the same opening rules to the entire effective interval, including buffers. Dated administrative closures can be entered as maintenance blocks. Current inactive and maintenance conditions also restrict prospective operation. Hall activation and condition audits provide recorded historical closure intervals.

Hall schedules paginate halls and cap the returned entries and interval lists per hall. Truncation flags indicate when to use the paged calendar or a shorter period. PostgreSQL clips each range and unions overlapping intervals before duration calculations. Operating hours less maintenance and administrative closures form the utilisation denominator. Percentage numerators include only eligible operating time. Scheduled event hours, effective reservation hours and observed completed event hours are also returned as separate raw totals. Zero eligible capacity or missing historical hours yields null percentages. The actual percentage is also null when an active event leaves actual occupancy incomplete. Earlier versions of an amended operating schedule remain visible in audit but are outside the report denominator until historical reconstruction is supported. [PostgreSQL range aggregation](https://www.postgresql.org/docs/current/functions-aggregate.html)

The operational overview reports today's confirmations and completions using the property date. Hall hosting, maintenance and blocking counts refer to the response generation time. Upcoming events and cancellations use the explicitly selected interval. Provisional and in-progress counts refer to current status. Starting-soon and ending-soon queues require an explicit minute horizon. The overrunning queue uses actual commencement and planned end.

Booking reports select a single timestamp axis per request. Creation, planned start, confirmation, actual start, completion and cancellation can be grouped independently by hall, event type, source or booking status. The calendar uses overlap rather than start-date membership. Customer history reuses its B04 endpoint and can include current financial summaries with financial read access. Explicit guest linking preserves domain identity. Joint room and banquet customer histories are deferred until shared identity and field permissions are approved.

## Financial reporting

B06 groups B05 ledger entries by booking and currency using exact PostgreSQL numerics and shared ledger arithmetic. Payable, outstanding and settlement stay unknown until the agreed hall total is posted. Positive outstanding and customer credits are aggregated separately. Booking summaries and receivables use current balances with historical operational date filters. A booking's current hall provides hall-wise attribution. There is no historical as-of balance claim.

Collections are assigned to each transaction's actual `occurred_at`. A later refund or reversal affects the period of the correction. A reversal's method is derived from its original receipt for reporting. Completed refunds keep their recorded refund method. Financial transaction pages, total counts and aggregate amounts share one statement snapshot. Posted charges and discounts affect the obligation, while receipts and completed offsets contribute to recorded collection activity.

The combined overview requires its own grant and evaluates room and banquet access separately. It provides each operating section for the selected business day or period and only exposes the financial sections an actor is authorized to access. Financial totals are grouped by stored currency and include both domains only when both financial grants apply. Known outstanding amounts and unknown balance counts appear separately. Room occupancy, banquet occupancy and hall utilisation retain their own denominators.

## Versioned endpoints and permissions

All paths below are relative to `/api/v1`.

| Path | Permission |
| --- | --- |
| GET `/banquet/calendar`, `/banquet/dashboard/halls`, `/banquet/dashboard/upcoming-events` | `banquet.calendar.read` and `banquet.bookings.read` |
| GET `/banquet/dashboard/overview` | `banquet.dashboard.read` |
| GET `/banquet/dashboard/financial` | `banquet.dashboard.financial.read` |
| POST `/banquet/search` | `banquet.search.read` and `banquet.bookings.read` |
| GET `/banquet/customers/{customer_id}/bookings` | `banquet.bookings.read` and `banquet.customers.read` |
| GET `/banquet/reports/bookings` | `banquet.reports.bookings.read` |
| GET `/banquet/reports/utilisation` | `banquet.reports.utilisation.read` |
| GET `/banquet/reports/collections` | `banquet.reports.collections.read` |
| GET `/banquet/reports/outstanding-balances` | `banquet.reports.outstanding.read` |
| GET `/dashboard/combined` | `dashboard.combined.read` plus the existing grant for each returned section |

The baseline receptionist role receives calendar, upcoming and search access. Management receives the additional dashboards and reports. Administrators receive the combined dashboard. Contact filtering requires `banquet.customers.contacts.read`, customer summaries require `banquet.customers.read`, and individual settlement filtering or optional history balances require `banquet.financial.read`. Protected search terms are accepted in the POST body. Application request logs record route and correlation metadata.

## B06 verification

The unchanged B05 baseline collected 235 cases and passed 234 with the separate-runtime-role test skipped. Locked sync, Ruff, Mypy and pre-commit configuration validation passed. The B06 focused run verified 12 unit and live cases, including daily, weekly and monthly overlap, setup and cleanup, administrative closure, active overruns, utilization and denominator calculations, customer history, permissions and mixed-currency reporting. The live online migration installed `0014_banquet_reporting` in disposable schemas. B07 repeats the verification against the integrated backend and records measured query behavior.
