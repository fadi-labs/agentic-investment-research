# Feature Specification: Risk measures and sale simulation

**Feature Branch**: `feat/spec-035-risk-sale-simulation`

**Created**: 2026-12-23

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 4, slice 2 in `docs/phases/phase-04-portfolio-aware-assessment.md` | **BRD**: FR-056, FR-023 (sales), FR-022, NFR-030, NFR-031 | **ADRs**: ADR-0005

**Input**: User description: "Phase 4, slice 2 "Risk measures and sale simulation" from docs/phases/phase-04-portfolio-aware-assessment.md. Compute volatility, maximum drawdown, beta, correlations and correlation to the rest of the portfolio from daily returns over analytics.risk_window_days, show them in status, add sale simulation beside the purchase simulation, and give risk and concentration before and after both. All deterministic code, "unavailable" below analytics.min_history_days, checked against reference values. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-056, FR-023, FR-022, NFR-030, NFR-031, ADR-0005."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: every risk measure, the date alignment, currency conversion, every sale and concentration calculation, and keeping identifiers, amounts and results out of logs and traces. The reference cases below are fixed expected values, worked out by hand and written into the tests.

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation. Terms from specs 016, 019, 020 and 034 keep their meaning: **holding**, **listing**, **base currency**, **valuation date**, **weight**, **benchmark**, **stale**, **unavailable**, **policy evaluation**, **concentration** (`top_n` weight and effective number of holdings, one per ISIN) and **purchase simulation**. New here:

- A **daily value** of a listing is its split-adjusted close in the base currency, at the rate for that date. Dividends are not added.
- A **daily return** is the change from one daily value to the next: `v / v_before − 1`.
- **Aligned dates** are the dates on which every series in one calculation has a close. A return runs from one aligned date to the next, so a day on which one exchange was closed is part of the following return.
- The **risk window** is the newest `analytics.risk_window_days` returns up to the valuation date, or all there are when fewer. Each listing's series ends at its own window, so that a gap older than it is never bridged; a calculation across exchanges with different holidays therefore has fewer aligned returns than the window, however long the stored history. Below `analytics.min_history_days` returns, a measure is unavailable.
- The **portfolio series** is the holdings held today at today's weights, applied to each aligned date: the return of a date is `Σ weight × holding return`. It says how today's mix has moved, not what the investor earned (spec 034 does that).
- A holding is **covered** when it has a usable series: at least `analytics.min_history_days` returns and no missing input. Portfolio figures use the covered holdings only, at their weights rescaled to 100%. The **weight left out** is the share of the portfolio value held in the others.
- **Volatility** is the sample standard deviation of the daily returns times √252, a fixed convention.
- **Maximum drawdown** is the largest fall from an earlier peak of the series chained from the daily returns, shown as a positive percentage.
- **Beta** is the covariance with the benchmark's daily returns divided by the benchmark's variance. **Correlation** is the Pearson correlation of two return series.

### User Story 1 - Risk of each holding and of the portfolio (Priority: P1)

The investor sees how much each holding and the whole portfolio have swung, how far they have fallen and how closely they follow the market.

**Why this priority**: These are the measures of FR-056, and the later simulations and agent tools rest on them.

**Independent Test**: Compute the reference cases in memory with `min_history_days` set to 4, and compare with the values below.

**Acceptance Scenarios** (one currency unless said):

1. **Given** daily returns +10%, −10%, +10%, −10%, **When** computed, **Then** volatility is 183.30% and maximum drawdown is 10.90%.
2. **Given** a holding whose daily returns are exactly twice the benchmark's, **When** computed, **Then** beta is 2.00 and the correlation with the benchmark series is 1.00.
3. **Given** a holding with a constant price in USD and a changing USD rate, **When** computed in DKK, **Then** its volatility is that of the rate and is above zero.
4. **Given** 3 returns and `min_history_days` 4, **When** computed, **Then** every measure of that holding is unavailable with reason `insufficient_history`; with 4 returns they are shown.
5. **Given** 100 returns, `min_history_days` 60 and `risk_window_days` 252, **When** computed, **Then** the measures use the 100 returns and the output says 100 of 252, with the first and last date.
6. **Given** 300 returns, **When** computed, **Then** only the newest 252 count.
7. **Given** no benchmark set for the holding's exchange, **When** computed, **Then** beta is unavailable with reason `no_benchmark` and the other measures are shown.
8. **Given** a 2-for-1 split inside the window with no change in value, **When** computed, **Then** that date's return is 0%. **Given** no stored split list, **Then** the holding's measures are unavailable with reason `splits_pending`.

---

### User Story 2 - Correlations (Priority: P1)

The investor sees which holdings move together, and how much each one moves with the rest.

**Why this priority**: It is what shows that two names are one bet (FR-056).

**Independent Test**: As User Story 1.

**Acceptance Scenarios**:

1. **Given** holdings A and B where B's daily returns are the negative of A's, **When** computed, **Then** their correlation is −1.00 and the matrix is symmetric with 1.00 on the diagonal.
2. **Given** those two at equal weight and nothing else, **When** computed, **Then** portfolio volatility is 0.00%.
3. **Given** three holdings, **When** the correlation of A to the rest is computed, **Then** "the rest" is the other two at their weights rescaled to 100%.
4. **Given** A on an exchange that is open on dates 1 to 4 and B on one that is closed on date 3, **When** their correlation is computed, **Then** it uses the returns 1→2 and 2→4 for both.
5. **Given** only one holding, **When** computed, **Then** its correlation to the rest is unavailable with reason `no_other_holdings`.
6. **Given** a series that never changes, **When** correlated, **Then** the result is unavailable with reason `no_variation`.
7. **Given** two listings of one ISIN, **When** the correlation of one to the rest is computed, **Then** the other listing is not part of the rest.
8. **Given** holdings A (30%), B (30%) and X (40%), where X has no usable series, **When** computed, **Then** the portfolio figures are those of A and B at 50% each, marked with 40.00% left out and naming X and its reason; X's own measures and correlations are unavailable with that reason.
9. **Given** no holding is covered, **When** computed, **Then** the portfolio figures are unavailable with reason `no_covered_holdings`.

---

### User Story 3 - Simulate a sale (Priority: P1)

The investor, or later an agent tool, gives a holding and the share of it to sell, and gets the policy results before and after.

**Why this priority**: It is the sales part of FR-023 and what `sell-check` (slice 6) needs.

**Independent Test**: Run sales on the reference portfolio R of spec 019 in memory and compare.

**Acceptance Scenarios**:

1. **Given** R and a sale of all of holding N (16,000 of 100,000), **When** simulated, **Then** the after value is 84,000, N has no results, and every other weight is its value over 84,000.
2. **Given** R and a sale of half of holding D, **When** simulated, **Then** D's after value is 5,000 of 95,000, its cap result follows the new weight, and under the average cost method its review drop is unchanged at 20%.
3. **Given** a holding still above its cap after a partial sale, **When** simulated, **Then** it is `over_limit_existing` under `new_positions` and `breach` under `all_positions`, never `warn` because of the sale.
4. **Given** a holding with an older and a newer lot and a `recent_high` review basis, **When** a share that uses up the older lot is sold, **Then** the after review looks for the high only from the newer lot's date. Under either cost method the average purchase price per share does not change.
5. **Given** a share of 0, below 0 or above 1, or an instrument not held, **When** simulated, **Then** it is refused before anything is evaluated.
6. **Given** the only holding sold in full, **When** simulated, **Then** the after set says there is nothing to check, without a division by zero.
7. **Given** any sale, **When** it is run twice, **Then** the results are identical and nothing stored has changed.

---

### User Story 4 - Risk and concentration before and after a purchase or a sale (Priority: P1)

Every simulation also says what the trade does to portfolio volatility, top-N weight, effective number of holdings and the instrument's correlation to the portfolio.

**Why this priority**: A purchase within every cap can still add more of the same risk (FR-057 builds on this in slice 3).

**Independent Test**: As User Story 3.

**Acceptance Scenarios**:

1. **Given** a portfolio of one holding B with returns +1%, −1%, +1%, −1%, and a candidate C whose returns are twice B's, **When** a purchase of C equal to the portfolio value is simulated, **Then** volatility goes from 18.33% to 27.50%.
2. **Given** four holdings of 25% each and `top_n` 5, **When** all of one is sold, **Then** top-5 weight stays 100.00% and effective holdings go from 4.00 to 3.00.
3. **Given** the same and half of one sold, **Then** effective holdings are 3.77.
4. **Given** a simulation, **When** the instrument's correlation to the portfolio is given, **Then** "before" is against the whole portfolio as held and "after" against the whole portfolio after the trade; after a full sale it is against what remains.
5. **Given** a candidate with fewer than `min_history_days` returns, **When** its purchase is simulated, **Then** the policy results and concentration are given, and after volatility and both correlations are unavailable with reason `insufficient_history`, while before volatility is shown.
6. **Given** a purchase of a second listing of a held ISIN, **When** simulated, **Then** concentration counts the two as one holding.
7. **Given** a held instrument other than the traded one has no usable series, **When** a trade is simulated, **Then** before and after volatility and correlation are computed without it, each with its own weight left out.

---

### User Story 5 - Risk in `status` (Priority: P2)

`status` shows the risk of the portfolio and of each holding, and the correlations.

**Why this priority**: It is what the investor reads today; simulations have no command yet.

**Independent Test**: Run `status` on the synthetic demo portfolio in a throwaway database with recorded data, and on an empty database.

**Acceptance Scenarios**:

1. **Given** stored data, **When** `status` runs, **Then** it shows for the portfolio and each holding volatility and maximum drawdown, beta per benchmark, for each holding its correlation to the rest, the correlation matrix, the window used with its dates, and the basis (REQ-014). `status --report` includes the same section.
2. **Given** an empty database, **When** `status` runs, **Then** the section says there is nothing to measure and the command succeeds.
3. **Given** the risk section fails, **When** `status` runs, **Then** it says so and every other section is still shown.
4. **Given** `status` and simulations run, **When** logs and traces are read, **Then** they hold counts and reason codes only.

### Edge Cases

- Histories of very different length: the portfolio and each pair use their aligned dates, so the shortest decides, and the output names the holding that limits the window.
- A missing close on a day the listing's own exchange was open: unavailable with `history_incomplete`; the gap is never bridged. A day the exchange was closed is not a gap.
- The newest close is older than `policy.max_data_age_trading_days`: the figure is shown and marked stale.
- A missing exchange rate within the freshness limit: unavailable with `fx_rate_missing`; a later rate is never used for an earlier date.
- A market without fetched prices (such as Xetra, priced from the export): the holding is unavailable with `insufficient_history` and is left out of the portfolio figures.
- A holding with no value at all (left out of the valuation): its weight is unknown, so the portfolio figures also carry the valuation's incomplete mark and omitted count.
- Markets that close at different times of the same day make their correlation look lower than it is; the basis says so.
- A purchase of an instrument already held: the same series at a larger weight.
- A sale that leaves one holding: its correlation to the rest is `no_other_holdings`.

## Requirements *(mandatory)*

### Functional Requirements

**Series**

- **REQ-001** (FR-056, ADR-0005, NFR-030): Risk MUST be computed in deterministic domain code with exact decimals from stored closes, stored rates and stored split lists, in the base currency, as price returns on split-adjusted closes. The split-list rules of spec 034 (REQ-014) apply. No calculation sends a request or stores a result.
- **REQ-002** (FR-056, NFR-030): The series of two or more listings MUST be compared on aligned dates only. A single holding's volatility and drawdown use its own sessions; beta uses the dates aligned with its benchmark.
- **REQ-003** (FR-056): A measure MUST use the newest `analytics.risk_window_days` returns, or all there are, and MUST be unavailable below `analytics.min_history_days` returns. The number used and the first and last date MUST be given with it.
- **REQ-004** (FR-056): The exchange-rate history fetched (spec 034, REQ-002) MUST also reach back far enough for the risk window, also before the first transaction.

**Measures**

- **REQ-005** (FR-056): Volatility and maximum drawdown MUST be given for each holding and for the portfolio series, as defined above.
- **REQ-006** (FR-056): Beta MUST be given for each holding against the benchmark of its exchange, and for the portfolio beside each set benchmark of an exchange it holds, with no blend. Without one the reason is `no_benchmark`; with too few aligned returns, `benchmark_history`.
- **REQ-007** (FR-056): The system MUST give the correlation matrix of holdings, one row per listing, and each holding's correlation to the rest of the portfolio, excluding every listing of its ISIN.
- **REQ-008** (FR-056, NFR-030): A figure whose input is missing MUST be unavailable with one reason (`insufficient_history`, `history_incomplete`, `price_missing`, `fx_rate_missing`, `splits_pending`, `no_benchmark`, `benchmark_history`, `no_other_holdings`, `no_variation`, `no_portfolio_value`, `no_covered_holdings`), never estimated.
- **REQ-009** (FR-056): Portfolio-level figures, and each holding's correlation to the rest, MUST be computed over the covered holdings at rescaled weights. Each MUST carry the weight left out, the names and reasons of the holdings left out (terminal and report only) and the valuation's incomplete mark. With no covered holding the reason is `no_covered_holdings`. A holding is never given a stand-in series. This differs from returns (spec 034), which are never computed over part of the portfolio.

**Simulation**

- **REQ-010** (FR-023, FR-022): A sale simulation MUST take one held listing and a share above 0 and at most 1, and give the complete policy evaluation before and after. The sold value leaves the invested portfolio; other values are unchanged. Shares leave the oldest lots first, as the rebuild takes them under either cost method, and the average purchase price per share is unchanged (spec 019, REQ-008).
- **REQ-011** (FR-022): After-sale results MUST follow the rules for existing holdings in spec 019 under `policy.limit_scope`, with combined ISIN caps as in spec 020. Stale and unavailable inputs are marked as for purchases.
- **REQ-012** (FR-023, FR-056): Purchase and sale simulations MUST give, before and after: portfolio volatility, top-`analytics.concentration.top_n` weight, effective number of holdings, and the instrument's correlation to the whole portfolio. Before and after volatility MUST use the same aligned dates, so that the difference comes from the trade alone. When the traded instrument is not covered, after volatility and both correlations MUST be unavailable with its reason, so that a trade never looks as if it changed nothing.
- **REQ-013** (FR-023): A simulation MUST be read-only: no stored change, no request, no order, no cash, fee or tax. The same inputs give the same results.

**Output and correctness**

- **REQ-014** (FR-056, NFR-030): `status` and its report MUST show what User Story 5 lists, with its own failure boundary, and state the basis: today's holdings at today's weights, securities only, base currency so currency moves count, price returns without dividends, and markets closing at different times. Percentages, betas and correlations have two decimals.
- **REQ-015** (NFR-031): Unit tests MUST cover each reference case, and property tests at least: correlation is symmetric and within −1 and 1; volatility and drawdown are not negative; scaling a price series changes no measure; input order changes nothing; a missing close or rate never produces a number; selling all of a holding equals a portfolio that never had it.
- **REQ-016** (supporting): Logs and traces MUST hold only counts, reason codes and currency codes: no instrument identifier, quantity, price, amount, weight or risk figure.

### Key Entities *(include if feature involves data)*

- **RiskMetrics** (domain model, built here, not stored): scope (portfolio or holding), valuation date, returns used with first and last date, volatility, maximum drawdown, beta per benchmark, correlation to the rest, weight left out, stale mark, reason when unavailable.
- **CorrelationMatrix** (new, not stored): the listings and their pairwise correlations, each with the number of returns behind it.
- **SaleSimulation** (new, not stored): listing, share sold, valuation date, before and after policy evaluations.
- **TradeEffect** (new, not stored): before and after volatility, top-N weight, effective holdings and the instrument's correlation to the portfolio, part of purchase and sale simulations.

## Non-goals *(mandatory)*

- Agent tools (`get_risk`, `simulate_purchase`, `simulate_sale`) and percent-only inputs and outputs (slice 3).
- A command for simulations; `sell-check` and `allocate` come in slices 6 and 7.
- Fees, taxes, realised result or orders for a sale.
- Recommendation categories or any limit on a risk figure; the policy gains no rule.
- Storing results, fetching more price history than today's rules do, dividend-adjusted series, a blended benchmark, value at risk or forecasts.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: holdings, weights, values and results stay in the database and on the user's screen and report. Fixtures are synthetic.
- **Sent to models**: None.
- **Provenance**: each figure carries its first and last date, the number of returns and a stale mark; simulations keep the provenance of spec 019.
- **Settings**: `analytics.risk_window_days`, `analytics.min_history_days`, `analytics.concentration.top_n`, `policy.max_data_age_trading_days`, `policy.limit_scope`, `portfolio.base_currency`, `markets.benchmark_per_market`, `technicals.history_days` (how much history is fetched). No new setting.
- **Running cost**: no money. Possibly one longer FX history request per currency.

## Success Criteria *(mandatory)*

- **SC-001** (AC 1, AC 3): All reference cases match to two decimals, and every holding and the portfolio show each measure or a reason.
- **SC-002** (AC 2): No measure is shown from fewer than `min_history_days` returns, and no beta without a benchmark.
- **SC-003** (AC 4): Sales of part and all of a holding give before and after policy results matching the hand-worked values.
- **SC-004** (AC 5, AC 6): Every simulation gives the four before and after figures or their reasons, and the correlated candidate raises volatility.
- **SC-005** (AC 7): Two runs on the same stored data give identical output, and a simulation leaves the stored data unchanged.

## Assumptions

- **A short history is used, not refused**: between `min_history_days` and `risk_window_days` the measure is computed and labelled with its count. The free plan for Copenhagen gives about 249 sessions, below the default window of 252, so requiring a full window would hide every figure there.
- `risk_window_days` and `min_history_days` count daily returns.
- Portfolio risk uses today's weights, not the historical ledger, so that a simulated trade changes it.
- Price returns, matching spec 034's benchmarks.
- A sale is at the valuation's price and rate, with no fee; fractional shares are allowed.
- Simulations are an application capability without a command, as in spec 019.
- Instruments can be simulated only from stored data: a candidate is a holding or a watchlist instrument whose history `import` has fetched.
