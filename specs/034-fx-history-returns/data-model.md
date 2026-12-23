# Data model: Exchange-rate history and returns

## Stored

**`fx_rates`** (existing, unchanged): one row per pair, date, source and value, so fetching again adds nothing.

**`fx_history_fetches`** (new, migration 0011, append-only like `fx_rates`):

| Field | Rule |
| --- | --- |
| `base`, `quote` | currency codes, different |
| `source` | provider name |
| `year` | the calendar year asked for |
| `last_as_of` | newest publication date in the answer |
| `complete` | true when the year had ended at the time of the answer |
| `fetched_at` | time of the answer |

A year is due when it has no complete row and either no row or a `last_as_of` older than the newest stored rate of the pair.

## In memory (domain, never stored)

- **Move** (added to `Rebuild`): source row, instrument, date, quantity applied, incoming or outgoing.
- **Flow**: date, `in` or `out`, amount in the base currency, instrument (None for a fee without one), source row. A fee is a negative `out`.
- **DayValue**: a value in the base currency, or a reason.
- **PeriodReturn**: scope (portfolio or listing), period, S, E, TWR, XIRR with whether it is per year, each a figure or a reason.
- **BenchmarkReturn**: exchange, period, figure or reason, and the difference in percentage points when both exist.

## Reasons

`period_before_start`, `price_missing`, `fx_rate_missing`, `splits_pending`, `ledger_incomplete`, `income_not_held`, `no_solution`, `no_portfolio_value`, `no_benchmark`, `benchmark_history`. One per figure, with the date, currency pair or holding it concerns. When several apply, the first in this order: `period_before_start`, `ledger_incomplete`, `income_not_held`, `splits_pending`, `price_missing`, `fx_rate_missing`; then the earliest date.

## Which instruments and dates

- A holding line: each listing held at E.
- The portfolio: every listing held on any date of the period.
- Dates valued: S, E, each flow date and the day before it.
