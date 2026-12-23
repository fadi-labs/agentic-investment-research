# Feature Specification: Exchange-rate history and returns

**Feature Branch**: `feat/spec-034-fx-history-returns`

**Created**: 2026-12-23

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 4, slice 1 in `docs/phases/phase-04-portfolio-aware-assessment.md` | **BRD**: FR-055, FR-011, FR-012, FR-014, NFR-030, NFR-031 | **ADRs**: ADR-0005, ADR-0006, ADR-0013

**Input**: User description: "Phase 4, slice 1 "Exchange-rate history and returns" from docs/phases/phase-04-portfolio-aware-assessment.md. Backfill daily exchange rates from the existing FX provider, and compute time-weighted return for the portfolio and each holding and money-weighted return (XIRR) for the portfolio over analytics.return_periods, against the market benchmark, in deterministic code over the ledger and stored prices. Show them in status, with "unavailable" and a reason where history is too short. Check against reference values on fixtures. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-055, FR-011, FR-012, FR-014, NFR-030, NFR-031, ADR-0005, ADR-0013."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: every return calculation, the treatment of each transaction type, currency conversion, and keeping amounts and returns out of logs and traces. The reference cases below are fixed expected values, worked out by hand and written into the tests.

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation. Terms from specs 009 to 016 keep their meaning: **ledger**, **rebuild**, **not-applied row**, **holding**, **base currency**, **valuation date**, **price used**, **rate used**, **benchmark**, **stale**, **unavailable**. New here:

- A **period** is one entry of `analytics.return_periods`. It ends on the valuation date E and starts at the end of date S: `1m`, `3m` and `1y` start on the same day of the month 1, 3 and 12 months before E (the month's last day when that day does not exist); `ytd` starts on 31 December of the year before E; `since_start` starts just before the first share movement (of the portfolio, or of the holding).
- A **flow** is value moved into or out of what is being measured on one date, in the base currency: **in** (a purchase, shares received from outside) or **out** (sale proceeds, a dividend, shares moved out).
- **Time-weighted return (TWR)** is the chained daily return, where the return of day d is `(V_d + out_d) / (V_d−1 + in_d) − 1` and V is the market value at the end of a date. It does not depend on how much was invested when.
- **Money-weighted return (XIRR)** is the yearly rate at which the value at S, the flows and the value at E balance, counting days as actual days over 365. It does depend on the timing and size of the flows.

### User Story 1 - Exchange-rate history (Priority: P1)

The market data update fetches the daily exchange rates the return periods need, once, and keeps them.

**Why this priority**: Without rates for past dates, no return in the base currency can be worked out for a foreign holding.

**Independent Test**: Run the update on a synthetic ledger with recorded provider answers, twice, against a throwaway database, and compare the stored rates and the requests sent.

**Acceptance Scenarios**:

1. **Given** base currency DKK, configured currencies DKK, USD and EUR, a first transaction on 2025-03-14 and only today's rates stored, **When** the update runs, **Then** the daily USD and EUR rates from the start of the history needed (REQ-002) to today are stored, each with source, retrieval time, as-of date and publication time.
2. **Given** that history is stored, **When** the update runs again on the same day, **Then** no rate is stored twice and no history request is sent.
3. **Given** the history was last fetched five business days ago, **When** the update runs, **Then** only the days from then on are fetched, also when single daily rates are stored in between.
4. **Given** the history request for USD fails, **When** the update runs, **Then** EUR is still stored, the failure and its reason are shown, the exit code of `import` does not change, and the next run asks for USD again.
5. **Given** a provider answer with another base currency, a rate of 0 or below, a date after today or after the range asked for, or a date more than 14 days before it (an earlier date within that is the previous publication day and is kept), **When** it is read, **Then** nothing from that answer is stored and the pair is reported as `invalid_response`.

---

### User Story 2 - Time-weighted return (Priority: P1)

For each configured period, the portfolio and each holding get a time-weighted return.

**Why this priority**: It answers "how have my investments done", which is the slice's main value (FR-055).

**Independent Test**: Compute the reference cases in memory, with no database, and compare with the values below.

**Acceptance Scenarios** (all in DKK unless said):

1. **Given** 10 A held at S with price 100, a price of 110 on the day before a purchase of 10 more at 110 (no fee, closing price 110), and a price of 121 at E, **When** computed, **Then** TWR is 21.00%, the same as A's price move, although money was added.
2. **Given** a holding worth 1,000 with an unchanged price and a net dividend of 50 in the period, **When** computed, **Then** TWR is 5.00%.
3. **Given** a purchase on the first day for 1,029 including a fee of 29, closing at a value of 1,000, **When** `since_start` is computed, **Then** TWR is −2.82%.
4. **Given** a position worth 1,000 the day before, sold in full for 1,100 net, **When** computed, **Then** the day's return is 10.00%.
5. **Given** 10 C bought at 50 USD and worth that at S with 7.00 DKK per USD, and at E a price of 55 USD and a rate of 6.30, **When** computed, **Then** TWR in DKK is −1.00%.
6. **Given** a 2-for-1 split, or a share exchange booked as a corporate event, with no change in value, **When** computed, **Then** it is no flow and the return is 0.00%.
7. **Given** shares moved in from another broker (cost unknown), **When** computed, **Then** they are a flow in at their market value on that date, and the missing cost does not make the return unavailable.
8. **Given** a holding bought for 1,000, sold in full for 1,000 and then paying a net dividend of 100 while nothing is held, **When** `since_start` is computed, **Then** TWR is 10.00%.

---

### User Story 3 - Money-weighted return of the portfolio (Priority: P1)

For each configured period, the portfolio gets an XIRR beside its TWR.

**Why this priority**: It answers "what did I earn on my money, given when I added it" (FR-055).

**Independent Test**: As User Story 2.

**Acceptance Scenarios**:

1. **Given** 10 B bought at 100 on 2021-01-01, 10 more at 100 on 2022-01-01 and a value of 2,310 on 2023-01-01 (price 115.50), **When** `since_start` is computed, **Then** XIRR is 10.00% per year and TWR is 15.50%.
2. **Given** a period shorter than 365 days, **When** XIRR is shown, **Then** it is shown as the return for the period, not scaled up to a year, and labelled so.
3. **Given** flows for which no single rate balances them, **When** computed, **Then** XIRR is unavailable with reason `no_solution`; TWR is still shown.

---

### User Story 4 - Never estimated, never shortened (Priority: P1)

A return that cannot be worked out from stored data is shown as unavailable with its reason.

**Why this priority**: A wrong return is worse than none, and free price history is short (acceptance criterion 5).

**Independent Test**: Cases with one input removed at a time, and property tests with generated gaps.

**Acceptance Scenarios**:

1. **Given** a first share movement six months before E, **When** `1y` is computed, **Then** it is unavailable with reason `period_before_start`; `since_start` covers the six months and shows its start date.
2. **Given** no price for a holding on a date the calculation needs, within `policy.max_data_age_trading_days` before it, **When** computed, **Then** that holding's return is unavailable with reason `price_missing`, naming the date.
3. **Given** the same for a rate, **Then** the reason is `fx_rate_missing`, naming the currency pair and date. A later rate is never used for an earlier date.
4. **Given** a not-applied row, dated in the period or before it, that may have changed the shares held (REQ-010), **When** computed, **Then** the returns of the affected holding and of the portfolio are unavailable with reason `ledger_incomplete`.
5. **Given** a not-applied row that affects cost only (for example `allocation_missing` or `cost_unknown`), **When** computed, **Then** returns are not affected.
6. **Given** one holding has no price for a period, **When** the portfolio return is computed, **Then** the portfolio's TWR and XIRR for that period are unavailable with the same reason, naming the holding, and the other holdings' returns are still shown.
7. **Given** the sale of US2-AS8 on or before S and the dividend after S, **When** that period is computed, **Then** the affected return is unavailable with reason `income_not_held`; the money is never left out.
8. **Given** a holding or a benchmark with prices but no stored split list, **When** computed, **Then** its figure is unavailable with reason `splits_pending`, and for a holding the portfolio's too. A stored list with no splits in it gives a figure.
9. **Given** `providers.prices.split_list_max_age_days` is 1 and a stored list from a source that cannot signal a split, retrieved before the date of the newest price used for the instrument, **When** computed, **Then** the figure is `splits_pending`; after an update fetches the list again, it is shown. A list retrieved on or after that date is still usable on later days with no update.
10. **Given** a holding sold inside a period with no usable split list, **When** the update runs, **Then** its list is fetched, and the next computation shows the figures that needed it.

---

### User Story 5 - Against the benchmark, in `status` (Priority: P2)

`status` shows the returns per period, beside the benchmark over the same dates, with the basis stated.

**Why this priority**: It is what the investor reads; the figures are only useful with their comparison and basis (acceptance criterion 3).

**Independent Test**: Run `status` on the synthetic demo portfolio in a throwaway database with recorded prices and rates, and on an empty database.

**Acceptance Scenarios**:

1. **Given** stored data, **When** `status` runs, **Then** it shows for each period the start and end date, the portfolio's TWR and XIRR, each holding's TWR, the benchmark return and the difference in percentage points, and the basis (REQ-016). `status --report` includes the same section. A line whose return is unavailable shows its reason only, without benchmark figures.
2. **Given** a benchmark of 200 USD at S (7.00 DKK) and 210 USD at E (6.30), **When** compared, **Then** its return in DKK is −5.50%.
3. **Given** the benchmark for an exchange is `null`, **When** `status` runs, **Then** the benchmark column is unavailable with reason `no_benchmark` and the holding's own return is still shown. With too little benchmark history the reason is `benchmark_history`.
4. **Given** holdings on two exchanges with different benchmarks, **When** `status` runs, **Then** the portfolio is listed beside both, each with its own return and difference, and no blended figure.
5. **Given** an empty database, **When** `status` runs, **Then** the section says there is nothing to measure and the command succeeds.
6. **Given** the returns section fails, **When** `status` runs, **Then** it says so and every other section is still shown.
7. **Given** `status` runs, **When** its logs and traces are read, **Then** they hold counts and reasons only.
8. **Given** the same stored data, settings and valuation date, **When** run twice, **Then** every figure and reason is identical.

### Edge Cases

- A holding sold and bought again inside a period: days with nothing held are left out of its chain, and the output says it was not held all period.
- A holding first bought after S: unavailable with `period_before_start`; `since_start` covers it.
- A position closed before E: it has no holding line, and it still counts in the portfolio.
- A cancelled trade and its reversal: no flow and no return effect.
- A split the price provider has signalled but not yet listed, or no stored split list at all (not fetched yet, a provider with none, or prices only from the holdings export): unavailable with reason `splits_pending`, never a price on another share basis than the quantity.
- A trade booked on a day with no closing price (weekend, holiday): the newest price on or before it is used.
- A dividend booked after the position was sold: it counts in the portfolio and in that instrument's history, as REQ-008 says for money paid while nothing is held.
- Portfolio value 0 on every day of a period: unavailable with reason `no_portfolio_value`.
- The reconciliation flags differences: the section says how many holdings are flagged, as the valuation does.
- Two listings of one ISIN: each listing has its own return.
- The base currency changes: rates for the new pairs are backfilled on the next update; until then, `fx_rate_missing`.

## Requirements *(mandatory)*

### Functional Requirements

**Exchange-rate history**

- **REQ-001** (FR-011, ADR-0006): The market data update MUST fetch daily rates for every configured currency against the base currency from the existing FX provider, behind the same provider interface, with its timeouts, retries and rate limit.
- **REQ-002** (FR-011, FR-014): The history needed starts `policy.max_data_age_trading_days` before the earliest start date of any configured period, and never before that margin ahead of the first transaction. Rates already stored MUST NOT be requested again, apart from what a whole-range request unavoidably returns, and MUST NOT be stored twice. A request MUST carry only currency codes and a date range that starts on 1 January or continues from the last date the history was fetched to, so that it does not reveal a transaction date.
- **REQ-003** (FR-012, ADR-0013): Each rate MUST keep source, retrieval time, as-of date and publication time. Stored rates are never changed.
- **REQ-004** (FR-014): A failed or invalid answer stores nothing from it, is reported with its reason, has its own failure boundary per currency, and does not change `import`'s exit code. `status` sends no request.

**Returns**

- **REQ-005** (FR-055, ADR-0005, NFR-030): TWR and XIRR MUST be computed in deterministic domain code with exact decimals, from the rebuild, stored prices and stored rates, for each period in `analytics.return_periods`: TWR for the portfolio and for each current holding, XIRR for the portfolio. Results are not stored.
- **REQ-006** (FR-055): Values MUST use the price and rate rules of spec 016 as of the date valued, on the same share basis as the quantity held that day.
- **REQ-007** (FR-055): "The portfolio" MUST be the securities held, as for valuation and weights (spec 016, REQ-008). Cash is outside it.
- **REQ-008** (FR-055): Flows MUST be: `buy` in, the amount paid including fees; `sell` out, the net proceeds; `dividend` out, with its `tax_withheld` subtracted, on the booking date; a redemption cash payment out; `transfer_in` and `transfer_out` without a matching event, in or out at market value that day. A `fee` row not tied to a trade reduces the return (a negative flow out), at portfolio level, and at holding level only when the row names the instrument. `deposit`, `withdrawal` and `interest` are not flows and not return. A dividend or fee on a day with nothing to earn it on (nothing held at the end of the day before and nothing bought that day) counts on the last day before it that had, separately for the holding and for the portfolio. A period that starts on or after that day and contains the payment is unavailable with reason `income_not_held`.
- **REQ-009** (FR-055): Corporate events, `split` rows, spin-off share arrivals and cancelled pairs MUST be no flow; their effect on value is return.
- **REQ-010** (FR-055): A not-applied row that may have changed shares (`corporate_action`, `unclassified` with a quantity, `instrument_unresolved`, `unpaired_reversal`, `unpaired_cancellation`, `history_incomplete`, `quantity_missing`) MUST make every period that contains it or starts after it unavailable for the affected instrument and for the portfolio, because the quantity may stay wrong. A row with no resolved instrument affects the portfolio only. Cost-only reasons affect nothing.
- **REQ-011** (NFR-030): A flow in another currency than the base currency MUST be converted with the stored rate for its date. A row's own booked amount in the base currency is used as it is.
- **REQ-012** (FR-014): A figure whose input is missing MUST be unavailable with one reason (`period_before_start`, `price_missing`, `fx_rate_missing`, `splits_pending`, `ledger_incomplete`, `income_not_held`, `no_solution`, `no_portfolio_value`), never estimated, never a shorter period. A price or rate older than `policy.max_data_age_trading_days` before the date needed counts as missing. When any instrument held during a period, including one sold in it, lacks an input the portfolio figure needs, the portfolio figure MUST be unavailable; it is never computed over part of the portfolio.
- **REQ-013** (FR-055): XIRR over a period of 365 days or more MUST be shown per year; under 365 days it MUST be shown as the return for the period. The label says which.

**Benchmark and output**

- **REQ-014** (FR-055, FR-012): A benchmark's return MUST be worked out over the same start and end dates, in the base currency, from stored prices and rates, as a price return. Each holding is compared with the benchmark of its exchange (`markets.benchmark_per_market`). The portfolio is listed beside each set benchmark of an exchange held during the period, each with its own difference, with no blend; with none set, the reason is `no_benchmark`. The split lists of holdings and benchmarks MUST be fetched also when `technicals.use_adjusted_prices` is off. Without a stored list the figure is `splits_pending`, so that a split is never read as a price move. Lists are fetched for every instrument held during a configured period, including one sold since. A source whose price answers cannot signal a split has its list fetched again when the stored one is too old: it is usable only when retrieved less than `providers.prices.split_list_max_age_days` days before the date of the newest price used for the instrument, and otherwise the figure is `splits_pending`. The age is counted from that price, not from today, so a day without an update hides no figure.
- **REQ-015** (FR-055): `status` and its report MUST show what User Story 5 lists, with its own failure boundary. Percentages have two decimals.
- **REQ-016** (FR-055): The output MUST state the basis: securities only, cash excluded; dividends net of withheld tax and trade fees included; in the base currency, so currency moves count; benchmarks are price returns, so a distributing index ETF's dividends are not counted.

**Correctness and privacy**

- **REQ-017** (NFR-031): The calculations MUST have unit tests for each reference case and property tests for at least: with no flows, TWR equals the change in value; splitting a period at any date and chaining gives the same TWR; scaling every amount by one factor changes no return; row and price storage order change nothing; a missing price or rate never produces a number.
- **REQ-018** (supporting): Logs and traces MUST hold only counts, reasons, periods and currency codes: no instrument identifier, quantity, price, amount, value, return or date of a transaction.

### Key Entities *(include if feature involves data)*

- **FxRate** (existing): now with history, one rate per pair, date and source.
- **Flow** (new, not stored): date, direction, amount in the base currency, the transaction it came from.
- **PeriodReturn** (new, not stored): scope (portfolio or holding), period, start and end date, TWR, XIRR (portfolio), benchmark return, status and reason.

## Non-goals *(mandatory)*

- Volatility, drawdown, beta, correlations and sale simulation (slice 2).
- Agent tools for returns (slice 3). Nothing is sent to a model in this slice.
- Storing computed results or anything for the track record (Phase 5).
- Fetching more price history than today's rules do, including for instruments no longer held. Split lists are not price history (REQ-014).
- XIRR for a single holding, a blended benchmark, dividend-adjusted benchmarks, tax.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: holdings, amounts, values and returns stay in the database and on the user's screen and report. Fixtures are synthetic.
- **Sent to models**: None.
- **Provenance**: rates keep source and timestamps; each figure names its start and end date; a stale input counts as missing (REQ-012).
- **Settings**: `analytics.return_periods`, `policy.max_data_age_trading_days`, `portfolio.base_currency`, `portfolio.currencies`, `markets.benchmark_per_market`, `providers.fx_calendar`, the FX provider's limits. One new setting: `providers.prices.split_list_max_age_days`, default 1.
- **Running cost**: no money. The FX provider is free, needs no key and publishes no quota; the first backfill is one request per currency, or a few. Split lists use the price providers' free allowance: at the default, one more request a day for each instrument of a source that cannot signal a split (REQ-014).

## Success Criteria *(mandatory)*

- **SC-001** (AC 1): After one update on the fixtures, every date a period needs has a rate on or shortly before it, and a second update stores nothing.
- **SC-002** (AC 2, AC 4): Every configured period shows either a figure or a reason for the portfolio and for every holding, and all reference cases match to two decimals.
- **SC-003** (AC 3): The treatment of every canonical transaction type is covered by a test, and the output states the basis.
- **SC-004** (AC 5): In tests with any one input removed, no figure that needed it is shown.
- **SC-005** (AC 6): Two runs on the same stored data give identical output.

## Assumptions

- A purchase counts at the start of its day and money paid out at the end, which keeps the first and last day of a position defined.
- Periods are calendar periods ending on the valuation date; `ytd` starts at the previous year's last day.
- The benchmark is compared with TWR. XIRR has no benchmark equivalent in this slice.
- Price returns for benchmarks are accepted because no free source in use gives dividend-adjusted series; an accumulating ETF as benchmark includes dividends by itself.
- Free price history is about 1 to 2 years, and instruments sold before the app first fetched them have none. Longer periods, `since_start` above all, will often be unavailable, especially for the portfolio.
- The FX provider serves a date range of past rates on the same terms as its latest rate (terms read 2026-12-11); to be confirmed in the plan.
