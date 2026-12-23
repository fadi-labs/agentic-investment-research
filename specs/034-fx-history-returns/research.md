# Research: Exchange-rate history and returns

## R1. Range requests to the FX provider

- **Decision**: `GET /v1/{first}..{last}?base=<currency>&symbols=<base currency>`, one request per currency and calendar year.
- **Checked 2026-12-23** on frankfurter.dev and two live calls with USD/DKK: a one-year range returns every publication day (about 256). A range that starts on a holiday returns the previous publication day first (`2025-01-01..` starts at 2024-12-31). No quotas; storing is allowed without limit. The data is the ECB's, so the terms in brd/05 still apply.
- **Why per year**: longer ranges were not tested and the provider may thin them out; a year is known to be daily, and a 1 January start reveals no transaction date.
- **Note**: v1 is called deprecated but "remains available indefinitely". Moving to v2 is not part of this slice.
- **Alternatives**: one request for the whole span (unverified sampling); one per day (hundreds of requests).

## R2. Knowing which history is stored

- **Decision**: a new append-only table records each answered range request (pair, source, year, last publication date, whether the year is complete).
- **Why**: stored rates alone cannot tell. The daily `latest` request leaves single rates with gaps between runs. `fetch_attempts` only allows `fx:<base>/<quote>` subjects.
- A past year answered after it ended is complete and never asked for again. The current year is asked from the last publication date received, and only when the latest stored rate is newer than it.

## R3. Accepting an answer

- **Decision**: the whole answer is rejected on another base or currency, a rate of 0 or below, a date after today or after the range, or a date more than 14 days before the range. An earlier date within 14 days is the previous publication day and is stored (spec US1.5).

## R4. Which price and rate value a date

- **Decision**: for date d, `choose_price` over stored raw prices and the current snapshot prices dated up to d, and `RateBook.rate(currency, d)`. A value whose `value_freshness` at the end of d is stale counts as missing. A market with no calendar needs a price dated d itself.
- **Why**: the same rule as the valuation, so the end value of a return equals the value shown, except that a stale value is refused here.

## R5. Share basis and splits

- **Decision**: stored bars are as traded (spec 013, R2), so they match the ledger's quantity on their date. A listed split is matched to the instrument's share change (`split` row or corporate event) booked within 7 days of its ex-date. Dates between the two are `splits_pending`; with no match, every date from the ex-date while held. A price dated before an ex-date never values a date on or after it. A share change with no listed split within 7 days of it may be a split that the list lacks: from its booked date, while the newest stored price of the instrument is dated before it, the figure is `splits_pending`, for an instrument held before that date (REQ-006). It clears once a price dated on or after the booked date is stored, also for dates that have no close of their own, and needs no request. Shares that first arrive in a share exchange or merger had no earlier position, so they are not held back. Known limits: a split booked before its ex-date that no list contains is not covered; an unlisted split booked on a day with no close can value that day at the old price once newer prices are stored; a change followed by a full sale before a newer price is stored stays `splits_pending`.
- **Why**: a broker may book a split a few days after the ex-date, when quantity and price are on different bases.
- **Benchmarks** have no ledger, so their closes are split-adjusted with `split_adjust`; a list still awaited gives `splits_pending`. The lists of holdings and benchmarks are fetched whatever `technicals.use_adjusted_prices` says, and with no stored list the figure is `splits_pending` (REQ-014). A successful answer with no splits is a stored list. A source that cannot signal a split (Massive, whose volume is unadjusted) has its list refreshed by age (`providers.prices.split_list_max_age_days`; returns count the age from the newest price used, not from today; an import can change the ledger without a newer price, which the rule for unlisted share changes above covers), which costs one more request per such instrument and day at the default. Instruments sold within a configured period get lists too.

## R6. Flows come from the rebuild

- **Decision**: `Rebuild` gains `moves`, the shares it applied as arriving from or leaving to outside. Other flows come from rows it did not list as not applied and did not pair as cancelled. A `corporate_action` row with cash that is not listed is a redemption payment.
- **Why**: event, redemption and move are decided once, in the rebuild.

## R7. TWR

- **Decision**: chain `(V_d + out_d) / (V_d-1 + in_d) - 1`. Days without flows telescope, so values are needed only at S, E, each flow date and the day before it. A day with a zero denominator is left out; a dividend or fee on such a day is first moved to the last day with a denominator (REQ-008).
- **Consequence**: shares that arrive by a corporate event or spin-off start their own holding return at that day's close; the portfolio is unaffected.

## R8. XIRR

- **Decision**: solve for the growth factor g over the whole span, with exponents `days / span days`, where the span runs from the first cash flow (or S when something is held then) to E. Look for sign changes on a fixed logarithmic grid from 1e-6 to 1e6; exactly one is bisected, none or several give `no_solution`. Period return is `g - 1`; with a span of 365 days or more it is shown as `g^(365/span) - 1`.
- **Why**: exponents stay between 0 and 1, so short periods cannot overflow. `Decimal` powers need no float.
- **Alternatives**: Newton's method (may diverge); a library (none uses `Decimal`).

## R9. Privacy and logs

One log event, `returns_computed`, with counts of figures, unavailable figures by reason and periods.
