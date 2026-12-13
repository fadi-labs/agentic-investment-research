# Feature Specification: Valuation, exposure and concentration

**Feature Branch**: `feat/spec-016-valuation-exposure-concentration`

**Created**: 2026-12-13

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 2, slice 7 in `docs/phases/phase-02-data-foundation.md` | **BRD**: FR-020, FR-021, FR-054, NFR-030, NFR-031 | **ADRs**: ADR-0005, ADR-0013

**Input**: User description: "Phase 2, slice 7 "Valuation, exposure and concentration" from docs/phases/phase-02-data-foundation.md. Value the rebuilt positions in the base currency from stored prices and FX, compute weights, unrealised and realised return, dividends and fees, exposure by instrument, currency, sector and geography, top-N weight, effective number of holdings and the split of each holding's return into price and currency effect. Missing values are shown, never invented. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-020, FR-021, FR-054, NFR-030, NFR-031, ADR-0005."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: every money, weight and FX rule (conversion, round-trips and cross rates, market value, weights and their rounding, unrealised and realised return, dividends and fees, exposure, top-N weight, effective number of holdings, the price and currency effect), the choice of price and rate, the handling of missing and stale values, and keeping holdings, quantities and values out of logs and traces. The hand-calculated reference cases below are fixed expected values, worked out by hand and written into the tests. Property tests cover the invariants in User Story 6 (NFR-031).

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation. Terms from specs 009 to 015 keep their meaning: **account**, **instrument** and its reference fields (`sector`, `country`, `type`, `etf_kind`), **snapshot** and **current snapshot**, **price** (`PricePoint`) and its **source**, **FX rate** (`FxRate`), **freshness** (`fresh`, `stale`, `missing`, from the market or FX calendar and `policy.max_data_age_trading_days`), **rebuild**, **lot**, **position**, **cost basis** in the **trading** and **settlement** currency, **realised result**, **cash**, **not-applied row** and **reconciliation**. New here:

- The **base currency** is `portfolio.base_currency` (default DKK).
- The **valuation date** is today in `markets.timezone`. A **valuation** values every account's rebuilt positions at the end of that date.
- A **holding** is one instrument with a quantity above 0 in the rebuilt positions, summed over all accounts.
- The **price used** for a holding is the newest price available for it on or before the valuation date (REQ-002): a stored price, or the last price in the current snapshot, labelled `holdings_export`.
- The **rate used** converts one currency into the base currency: the newest stored rate on or before the date needed (REQ-004).
- **Market value** is quantity times the price used, in the trading currency, and converted into the base currency with the rate used.
- A **weight** is a holding's market value in the base currency divided by the **portfolio value** (REQ-008).
- **Unrealised return** is market value minus cost basis, in the base currency, as an amount and as a percentage of the cost basis.
- The **price effect** and the **currency effect** split a holding's unrealised return in the base currency into the part from the price move in the trading currency and the part from the currency move (REQ-015).
- **Exposure** is the sum of weights by one dimension: instrument, trading currency, sector or geography (`country`). A holding without the reference field is counted under `unknown`.
- **Top-N weight** is the sum of the N largest weights, with N from `analytics.concentration.top_n`. The **effective number of holdings** is 1 divided by the sum of the squared weights (the inverse Herfindahl index).
- A figure is **unavailable** when an input it needs is missing. It then has no number, only a reason, and is listed. A figure is **stale** when the price or rate it rests on is stale.

**Reference portfolio P** (used by the hand-calculated cases; base currency DKK, one account, everything settled in DKK, valuation date V):

| Holding | Trading currency | Quantity | Cost basis (trading) | Cost basis (DKK) | Price used | Rate used (DKK per unit) |
| --- | --- | --- | --- | --- | --- | --- |
| A, stock, sector Industrials, country DK | DKK | 15 | 1,693.50 DKK | 1,693.50 | 140 DKK | none needed |
| B, stock, sector Technology, country US | USD | 6 | 303 USD | 2,060.40 | 55 USD | 6.50 |
| E, broad ETF, no sector, country IE | EUR | 10 | 1,000 EUR | 7,450.00 | 110 EUR | 7.46 |

A and B are the positions left at the end of spec 015's reference cases R1 (after the average-cost sale) and the foreign-currency case. E was bought in one purchase of 10 at 100 EUR with no fees, at an FX rate of 7.45 on the row (amount −7,450 DKK).

### User Story 1 - Value the portfolio in the base currency (Priority: P1)

For each holding, the system finds the price and the rate to use, and gives its market value in the trading currency and in the base currency, with the source and as-of date of each input. The portfolio value is the sum. A value that cannot be worked out is shown as unavailable, never invented.

**Why this priority**: Every other figure in this slice, and the policy checks in slice 8, rest on market value (FR-020, acceptance criterion 1).

**Independent Test**: Value reference portfolio P with stored prices and rates in memory, with no database, and compare every figure with the values below.

**Acceptance Scenarios**:

1. **Given** portfolio P, **When** it is valued, **Then** the market values are A 2,100.00 DKK, B 330.00 USD and 2,145.00 DKK, E 1,100.00 EUR and 8,206.00 DKK, and the value of the holdings is 12,451.00 DKK.
2. **Given** each figure in scenario 1, **When** it is shown, **Then** it carries the price's source and as-of date, the rate's source and as-of date (none for A), and the freshness of each.
3. **Given** B has no stored price but the current snapshot has a last price of 54 USD for B, dated D, **When** valued, **Then** B's market value is 324.00 USD and 2,106.00 DKK, labelled source `holdings_export` with the snapshot's date D, and its freshness is worked out from D like any other price.
4. **Given** B has no stored price and no last price in the current snapshot, **When** valued, **Then** B's market value is unavailable with reason `price_missing`, and B is listed.
5. **Given** no USD rate is stored on or before V, **When** valued, **Then** B's value in USD is shown, its value in DKK is unavailable with reason `fx_rate_missing`, and B is listed. No rate is taken from a transaction row, inverted from another pair or carried from another currency.
6. **Given** the price used for E is older than `policy.max_data_age_trading_days` trading days on its market's calendar, **When** valued, **Then** E's value is shown and marked stale with the price's as-of date, and the portfolio value is marked stale.
7. **Given** a stored provider price for B dated V−3 and a snapshot last price for B dated V−1, **When** valued, **Then** the snapshot price is used, because it is newer, and labelled `holdings_export`. With both on the same date, the provider price is used.
8. **Given** the snapshot's last price for B is in another currency than B's trading currency, **When** valued, **Then** it is not used, and B's value is unavailable with reason `price_missing` unless a stored price exists.
9. **Given** an account with no rebuilt positions and no cash, **When** valued, **Then** the valuation is empty with value 0, not an error.

---

### User Story 2 - Weights that add up (Priority: P1)

Each holding gets a weight in the portfolio. The weights are exact, and their displayed values add up to exactly 100% under the documented rounding rule.

**Why this priority**: Weights drive the concentration figures here and the policy caps in slice 8 (FR-020, acceptance criterion 2).

**Independent Test**: The reference case below, and a property test on generated portfolios.

**Acceptance Scenarios**:

1. **Given** portfolio P and the portfolio value in REQ-008, **When** weights are computed, **Then** they are A 2,100/12,451, B 2,145/12,451 and E 8,206/12,451 exactly (to the working precision), and they sum to 1.
2. **Given** those weights shown as percentages with two decimals, **When** they are displayed, **Then** they read A 16.86%, B 17.23% and E 65.91% (summing to 100.00%), not the 16.87%, 17.23% and 65.91% that rounding each one on its own would give (summing to 100.01%).
3. **Given** a holding whose market value in the base currency is unavailable, **When** weights are computed, **Then** it has no weight, the portfolio value and the weights are worked out over the holdings that have a value, and they are marked "incomplete" with the number of holdings left out. With B unavailable in portfolio P, the portfolio value is 10,306.00 DKK (incomplete, 1 left out) and the weights are A 2,100/10,306 and E 8,206/10,306.
4. **Given** any generated portfolio, **When** weights are computed and displayed, **Then** the exact weights sum to 1 to within 10⁻³⁰, far below any displayed digit, and the displayed weights sum to exactly 100.00%.

---

### User Story 3 - Returns, dividends and fees in the base currency (Priority: P1)

For each holding and in total, the investor sees unrealised return, realised return, dividends (with the tax withheld on them) and fees, all in the base currency.

**Why this priority**: It answers "how am I doing on this holding" before any agent exists (FR-020, acceptance criterion 3).

**Independent Test**: Portfolio P with the ledgers from spec 015's reference cases, compared with the values below.

**Acceptance Scenarios**:

1. **Given** portfolio P, **When** returns are computed, **Then** the unrealised returns are A 406.50 DKK (24.00% of cost), B 84.60 DKK (4.11%), E 756.00 DKK (10.15%), and 1,247.10 DKK in total on a cost basis of 11,203.90 DKK (11.13%).
2. **Given** the ledgers behind A and B (spec 015: the sale of 5 A with realised result 56.50 DKK and the sale of 4 B with 271.40 DKK), **When** realised return is computed, **Then** it is A 56.50 DKK, B 271.40 DKK and 327.90 DKK in total, labelled "not a tax calculation".
3. **Given** those ledgers, **When** fees are computed, **Then** trading fees are A 87.00 DKK (three trades of 29), B 69.00 DKK (34 and 35) and 156.00 DKK in total, and `fee` rows not tied to a trade are shown on their own line.
4. **Given** a dividend on B of 30 USD booked as 195.00 DKK with withheld tax of −29.25 DKK on its own row, **When** dividends are computed, **Then** B shows gross dividends 195.00 DKK, tax withheld 29.25 DKK and net 165.75 DKK, and the totals include them.
5. **Given** a holding whose cost basis is unavailable (for example `cost_unknown` or `allocation_missing` in spec 015), **When** returns are computed, **Then** its market value and weight are shown, its unrealised return is unavailable with the rebuild's reason, and the total unrealised return covers only the holdings that have one and says how many it leaves out.
6. **Given** an amount (a dividend, a fee or a realised result) that is not in the base currency on its row, **When** it is converted, **Then** it uses the stored rate for its trade date (REQ-004); without one it is unavailable with reason `fx_rate_missing` and left out of the total, which says how many it leaves out.
7. **Given** a closed position (sold in full), **When** returns are computed, **Then** its realised return, dividends and fees still count in the totals, and it has no market value, weight or unrealised return.

---

### User Story 4 - Exposure and concentration (Priority: P1)

The investor sees how the portfolio is spread by instrument, trading currency, sector and geography, how much sits in the largest holdings, and how many holdings it is "really" spread over.

**Why this priority**: Concentration and currency exposure are what the policy and the later agents reason about (FR-021, FR-054, acceptance criteria 4 and 5).

**Independent Test**: Portfolio P, compared with the values below.

**Acceptance Scenarios**:

1. **Given** portfolio P, **When** exposure by trading currency is computed, **Then** it is DKK 16.86%, USD 17.23% and EUR 65.91% (exact values 2,100, 2,145 and 8,206 over 12,451).
2. **Given** portfolio P, **When** exposure by sector is computed, **Then** it is Industrials 16.86%, Technology 17.23% and `unknown` 65.91%; and by geography DK 16.86%, US 17.23%, IE 65.91%.
3. **Given** `analytics.concentration.top_n: 2`, **When** the top-N weight is computed, **Then** it is 83.13% (E and B). With the default of 5 and only 3 holdings, it is 100.00% and says it covers 3 holdings.
4. **Given** portfolio P, **When** the effective number of holdings is computed, **Then** it is 12,451² / (2,100² + 2,145² + 8,206²) = 2.03 (shown with two decimals).
5. **Given** two holdings with equal weights at the N-th place, **When** the top-N weight is computed, **Then** the result is the same whichever is picked, and the holdings listed are chosen by instrument id, so the output never depends on order.
6. **Given** one instrument held in two accounts, **When** exposure is computed, **Then** it appears once by instrument, with the summed quantity and value, and the account split is shown under it.
7. **Given** a holding with an unavailable value, **When** exposure and concentration are computed, **Then** it is handled as in User Story 2, scenario 3, and the figures say how many holdings they leave out.

---

### User Story 5 - Price effect and currency effect (Priority: P1)

Each holding's unrealised return in the base currency splits into the part that comes from the price in its trading currency and the part that comes from the exchange rate. The two add up to the return exactly.

**Why this priority**: A Danish investor in US and euro stocks needs to know whether a gain came from the stock or from the dollar (FR-054, acceptance criterion 6).

**Independent Test**: Portfolio P, compared with the values below.

**Acceptance Scenarios**:

1. **Given** B in portfolio P (cost 303 USD and 2,060.40 DKK, so a purchase rate of 6.80 DKK per USD; now 330 USD at 6.50), **When** its return is split, **Then** the price effect is (330 − 303) × 6.80 = 183.60 DKK and the currency effect is 330 × (6.50 − 6.80) = −99.00 DKK, summing to its unrealised return of 84.60 DKK.
2. **Given** E (cost 1,000 EUR and 7,450 DKK, purchase rate 7.45; now 1,100 EUR at 7.46), **When** split, **Then** the price effect is 745.00 DKK and the currency effect 11.00 DKK, summing to 756.00 DKK.
3. **Given** A, traded in the base currency, **When** split, **Then** the price effect is its whole unrealised return, 406.50 DKK, and the currency effect is 0.
4. **Given** the portfolio, **When** the effects are summed, **Then** the total price effect is 1,335.10 DKK and the total currency effect −88.00 DKK, summing to the total unrealised return of 1,247.10 DKK.
5. **Given** a holding whose cost basis in the trading currency or in the base currency is unavailable, or whose rate used is unavailable, **When** split, **Then** both effects are unavailable with the reason, and they are left out of the totals, which say how many they leave out.

---

### User Story 6 - Conversion and the invariants (Priority: P1)

Currency conversion follows one rule, and the calculations keep their invariants on any input.

**Why this priority**: Acceptance criterion 7 and NFR-031: rounding, missing prices, FX and duplicates are where the arithmetic goes wrong.

**Independent Test**: Unit tests and property tests on generated portfolios, prices and rates.

**Acceptance Scenarios**:

1. **Given** stored rates USD→DKK 6.50 and EUR→DKK 7.46, **When** 100 USD is converted into EUR, **Then** it goes through the base currency: 100 × 6.50 / 7.46, and no USD→EUR rate is fetched, stored or assumed.
2. **Given** any amount and any two configured currencies, **When** it is converted from one into the other and back with the same rates, **Then** the result equals the original to within a relative difference of 10⁻³⁰, far below any displayed digit.
3. **Given** a stored rate quoted the other way round (DKK→USD), **When** it is used to convert USD into DKK, **Then** it is inverted exactly; a conversion from the base currency into itself uses no rate.
4. **Given** two stored prices for one instrument on the same date (a correction, or two sources), **When** the price used is chosen, **Then** the choice follows REQ-002 and is the same whatever order they were stored in. The same holds for two rates on one date.
5. **Given** any generated portfolio, **When** valued, **Then** for each holding with all figures available the price effect plus the currency effect equals the unrealised return exactly, the unrealised return equals market value minus cost basis exactly, and the sum of the holdings' values equals the portfolio value of the holdings exactly.
6. **Given** any generated portfolio, **When** valued, **Then** the exposure in each dimension sums to the same total as the weights, the top-N weight is at least N divided by the number of holdings (when there are N or more) and at most 1, and the effective number of holdings is between 1 and the number of holdings.
7. **Given** the same ledger, prices, rates, settings and valuation date, **When** valued twice, or with stored prices and rates in another order, **Then** every figure, flag and list is identical.

---

### User Story 7 - The portfolio summary in `status` (Priority: P2)

`status` shows the portfolio summary: the valuation date, portfolio value, holdings with their values, weights and returns, the exposure tables, concentration, realised return, dividends and fees, each with its as-of dates, and stale or unavailable values marked.

**Why this priority**: Acceptance criterion 8. It is how the investor sees the numbers before any agent exists.

**Independent Test**: Run `status` on the synthetic demo portfolio in a throwaway database with recorded prices and rates, and read the output; run it on an empty database.

**Acceptance Scenarios**:

1. **Given** imported synthetic accounts with stored prices and rates, **When** `status` runs, **Then** it shows the valuation date and base currency; the portfolio value; the cash line; for each holding its quantity, price used with source and as-of date, rate used with its as-of date, market value in the trading and base currency, weight, unrealised return with its price and currency effect; exposure by instrument, currency, sector and geography; the top-N weight with N; the effective number of holdings; and realised return, dividends, tax withheld and fees, with "not a tax calculation" next to cost basis and realised return.
2. **Given** rebuilt cash in DKK and USD, **When** `status` runs, **Then** it is shown on its own line per account and currency, with its value in the base currency, and labelled as outside the portfolio value and the weights.
3. **Given** a holding whose value in the base currency is unavailable, **When** `status` runs, **Then** the portfolio value, weights, exposure and concentration are marked "incomplete" with the number of holdings left out, and the holding is shown as unavailable with its reason and listed under "to fix" (scenario 5).
4. **Given** a stale price or rate, **When** `status` runs, **Then** each value resting on it is marked stale with the as-of date, and the summary says how many values are stale. This includes income converted at its trade date with a stale rate (research R7): the instrument's income line is marked stale with the rate's as-of date and counts in the stale count.
5. **Given** an unavailable value, **When** `status` runs, **Then** it is shown as unavailable with its reason, never as 0 or a blank, and listed under "to fix" with what to do: for `price_missing`, the instrument's price source and that `import` fetches prices; for `fx_rate_missing`, the currency pair; for an unavailable cost basis, the rebuild's reason from spec 015.
6. **Given** the reconciliation of spec 015 flags differences for an account, **When** `status` runs, **Then** the summary says that the values rest on the rebuilt positions and how many holdings the reconciliation flagged, so a known difference is not hidden behind a total.
7. **Given** an empty database, **When** `status` runs, **Then** the section says there is nothing to value and the command succeeds. When there are no positions and no cash but there is income (every position sold), the section says there is nothing to value and still shows the income block, so realised return, dividends and fees are not hidden.
8. **Given** `status` runs, **When** its logs and traces are read, **Then** they hold counts and reasons only: no instrument identifier, quantity, price, rate, value, weight, return or account number.

### Edge Cases

- **Missing price**: no stored price and no usable snapshot price. The value is unavailable (`price_missing`), never 0 and never estimated from cost.
- **Missing rate**: no stored rate on or before the date needed. The value in the base currency is unavailable (`fx_rate_missing`). The row's own FX rate from a transaction is never used for a market value: it belongs to the trade.
- **A rate for a currency that is not in `portfolio.currencies`**: slice 4 fetches none, so a holding in that currency is unavailable with reason `currency_not_configured`, and `status` says to add the currency to the settings.
- **A price newer than the valuation date** (a frozen clock in tests, or a time zone edge): it is not used; only prices dated on or before the valuation date count. The same holds for rates.
- **Stale and fresh mixed**: each value carries its own freshness; the portfolio value is stale if any value in it is.
- **Duplicate prices and rates** on one date: chosen as in REQ-002 and REQ-004, never averaged or summed.
- **One instrument in two accounts**: quantities, values and costs are summed for the instrument; costs are only summed when they are in the same currency, else the instrument's cost is unavailable (`mixed_currency`).
- **Fractional quantities** (fund units) are valued exactly as stored.
- **Negative cash** (borrowing at the broker): shown on the cash line as it is, never set to 0. Cash is outside the portfolio value (REQ-008), so it moves no weight.
- **A holding the reconciliation flags** `held_without_history` is in the snapshot but not in the rebuilt positions, so it has no value here. It is counted in the reconciliation note (User Story 7, scenario 6), not added from the snapshot.
- **Zero or negative total**: if the portfolio value is 0 or below, no weights, exposure or concentration figures are computed; they are unavailable with reason `no_portfolio_value`.
- **A single holding**: weight 100%, top-N weight 100%, effective number of holdings 1.
- **The base currency changes in the settings**: the next valuation uses the new base currency throughout; nothing is kept from the old one. Costs settled in the old base currency become `cost_not_in_base` (REQ-012) unless the rates allow otherwise.
- **An ETF** has a geography from its own `country` field (its domicile or listing, as the user set it). The ETF's holdings are not looked through.

## Requirements *(mandatory)*

### Functional Requirements

**Valuation**

- **REQ-001** (FR-020): The system MUST value, for the valuation date, the positions of every account rebuilt by spec 015 at the end of that date, summed per instrument over the accounts, with the account split kept. It MUST NOT read holdings quantities from the snapshot.
- **REQ-002** (FR-020): The price used for an instrument MUST be the newest of: its stored prices dated on or before the valuation date, and the last price of its holding rows in the current snapshot of the account that holds it (in the instrument's trading currency only), dated by the snapshot. On the same date a stored provider price MUST beat a `holdings_export` price, and between stored prices of one date and source the latest retrieved MUST win, then the highest value, so the choice never depends on storage order. The source MUST be kept with the value, and a `holdings_export` price MUST be labelled as such.
- **REQ-003** (FR-020): Market value MUST be quantity times the price used, in the trading currency, and in the base currency that amount converted with the rate used on the valuation date or the newest one before it. Without a price it MUST be unavailable (`price_missing`); without a rate it MUST be unavailable in the base currency only (`fx_rate_missing`).
- **REQ-004** (FR-020, NFR-030): A conversion MUST use stored `FxRate`s only. From a currency X to the base currency it MUST use the stored X–base pair, inverted exactly when stored the other way round. Between two non-base currencies it MUST go through the base currency, never through a direct pair. The rate for a date MUST be the stored rate dated on that date, or the newest one before it, chosen like prices when two share a date. No other rate (a transaction row's, a constant, a carried value) is ever used.
- **REQ-005** (FR-020, ADR-0013): Every value MUST carry the source and as-of date of its price and rate and their freshness, worked out as in spec 012 (the instrument's market calendar for prices, `providers.fx_calendar` for rates, `policy.max_data_age_trading_days`). A value is stale if its price or rate is stale; an aggregate is stale if any value in it is, and says how many.
- **REQ-006** (FR-020): A value that cannot be worked out MUST be unavailable with a reason (`price_missing`, `fx_rate_missing`, `currency_not_configured`, `cost_unavailable` with the rebuild's reason, or with no rebuild reason when a cost is known to be 0 and the figures resting on it cannot be worked out, `cost_not_in_base`, `mixed_currency`, `no_portfolio_value`), never 0, never estimated. Every unavailable value MUST be listed, including a percentage that is unavailable because its cost is 0.
- **REQ-007** (FR-020): An aggregate (a total, a weight sum, an exposure, a concentration figure) MUST say how many holdings or amounts it leaves out because they are unavailable.

**Weights**

- **REQ-008** (FR-020): The portfolio value MUST be the sum of the holdings' market values in the base currency. Rebuilt cash (spec 015) MUST NOT be part of it: it MUST be shown on its own line, per account and currency in its own currency and converted into the base currency (REQ-004), with no weight and outside exposure and concentration. Each holding's weight MUST be its market value in the base currency divided by the portfolio value.
- **REQ-009** (FR-020, NFR-030): Weights MUST be exact to the working precision and used unrounded by every calculation. For display they MUST be shown in percent with two decimals, rounded by the largest-remainder method: each weight is cut to two decimals, and the hundredths still missing to reach 100.00% go one each to the weights with the largest remainders, ties broken by instrument id. Exposure tables are displayed the same way.
- **REQ-010** (FR-020): When a holding's value in the base currency is unavailable, the portfolio value, weights, exposure and concentration MUST be worked out over the holdings that have a value, MUST be marked "incomplete" with the number of holdings left out, and the left-out holdings MUST be listed with their reasons. No stand-in value (such as the cost basis) is ever used. `status` MUST show the "incomplete" mark and the count in the summary, show each left-out holding as unavailable with its reason, and list it under "to fix" (User Story 7, scenarios 3 and 5).

**Returns, dividends and fees**

- **REQ-011** (FR-020): Unrealised return MUST be computed per holding and in total as market value minus cost basis in the base currency, as an amount and as a percentage of the cost basis. The cost basis MUST be spec 015's at the end of the valuation date by `analytics.cost_basis_method`.
- **REQ-012** (FR-020, NFR-030): The cost basis in the base currency MUST be the cost basis in the settlement currency when that is the base currency. When it is not, it MUST be unavailable (`cost_not_in_base`): a cost paid over many dates is never converted at one rate. An unavailable cost basis in spec 015 MUST make the unrealised return unavailable with the rebuild's reason.
- **REQ-013** (FR-020): Realised return MUST be the sum of spec 015's realised results in the settlement currency, per holding (including closed positions) and in total, since the first transaction. Dividends (gross), tax withheld, and fees MUST be summed the same way from the ledger rows the rebuild applied to cash: trading fees (the fees on buys and sells) per instrument, and `fee` rows on their own line. An amount not in the base currency MUST be converted at the rate for its trade date (REQ-004), or be unavailable (`fx_rate_missing`).
- **REQ-014** (FR-020, FR-053): Wherever cost basis, unrealised return or realised return is shown, the label "not a tax calculation" MUST be shown with it.

**Price and currency effect**

- **REQ-015** (FR-054): For each holding with all inputs available, the purchase rate MUST be its cost basis in the base currency divided by its cost basis in the trading currency. The price effect MUST be (market value in the trading currency − cost basis in the trading currency) × purchase rate, and the currency effect MUST be the unrealised return minus the price effect, which equals market value in the trading currency × (rate used − purchase rate) to within the working precision. The two MUST sum to the unrealised return exactly. For a holding traded in the base currency the currency effect MUST be 0. If any input is unavailable, both effects MUST be unavailable with the reason.

**Exposure and concentration**

- **REQ-016** (FR-021): Exposure MUST be shown by instrument, by trading currency, by sector and by geography (the instrument's `country`), as the sum of the weights in each group. A holding without the reference field MUST be counted under `unknown`, and no reference field is ever guessed.
- **REQ-017** (FR-054): The top-N weight MUST be the sum of the N largest weights, N from `analytics.concentration.top_n`, with ties broken by instrument id. With fewer than N holdings it MUST be the sum of all and say how many it covers.
- **REQ-018** (FR-054): The effective number of holdings MUST be 1 divided by the sum of the squared weights, shown with two decimals.
- **REQ-019** (FR-054): Exposure by trading currency MUST be shown with the concentration figures.

**Status, privacy and correctness**

- **REQ-020** (FR-020, FR-021, FR-054): `status` MUST show the portfolio summary that User Story 7 lists, with as-of dates and stale and unavailable values marked, the reconciliation note, and the "to fix" entries; it MUST work on an empty database.
- **REQ-021** (NFR-030): Money, quantities, rates and weights MUST be exact decimals, with no rounding inside any calculation; rounding happens only for display, by the conventions below. Amounts in two currencies are never added without a conversion.
- **REQ-022** (NFR-031, ADR-0005): Valuation, conversion, weights, returns, effects, exposure and concentration MUST be deterministic domain code, with settings passed in as values, unit tests for each hand-calculated case and property tests for the invariants in User Story 6.
- **REQ-023** (supporting): Logs and traces of the valuation and of `status` MUST hold only counts and reasons: no instrument identifier, quantity, price, rate, value, weight, return or account number.

### Conventions (NFR-030)

- **Currency**: every amount carries its ISO 4217 currency. Amounts are added only within one currency. The base currency is `portfolio.base_currency`. Conversion uses stored rates only, by REQ-004: the pair to the base currency, inverted exactly if needed, and between two other currencies through the base currency.
- **Precision and rounding**: calculations use exact decimals at a fixed working precision of 34 significant digits, with no rounding in between: sums, differences and products are exact, and a quotient (a weight, a rate, a percentage, an inverse) is rounded once, half-even, to that precision. Invariants that pass through quotients are checked to within 10⁻³⁰ (absolute for the sum of weights, relative for a round trip). For display only: money is rounded half-even to two decimals in its currency; percentages and weights are shown with two decimals, weights and exposure by the largest-remainder rule in REQ-009, other percentages half-even; the effective number of holdings with two decimals, half-even; quantities as stored.
- **Time**: the valuation date is today in `markets.timezone`. Prices and rates are dated by their as-of date (a calendar date with no time). Stored timestamps are UTC and shown in `markets.timezone`. A price or rate dated after the valuation date is never used.

### Key Entities *(include if feature involves data)*

- **Valuation** (new): valuation date, base currency, settings hash, the holdings' values, portfolio value and whether it is stale or incomplete (with the number left out), the cash line per account and currency, and the lists of unavailable and stale values.
- **HoldingValue** (new; `Holding` in the domain model): instrument, quantity per account and in total, price used (value, currency, source, as-of date, freshness), rate used (value, as-of date, freshness, or none for the base currency), market value in the trading and base currency, weight, cost basis in the trading and base currency, unrealised return (amount and percentage), price effect, currency effect, each a number or unavailable with a reason.
- **IncomeSummary** (new): per instrument and in total, in the base currency: realised return, gross dividends, tax withheld, trading fees, and `fee` rows, each with the number of amounts left out.
- **Exposure** (new): dimension (instrument, currency, sector, geography), groups with their weights, and the number of holdings left out.
- **Concentration** (new): N, top-N weight, the holdings it covers, effective number of holdings, and the number of holdings left out.
- **DailyPosition** (domain model): `market_value_base` is filled by the valuation for the valuation date only; there is no history of values in this slice.

## Non-goals *(mandatory)*

- Time-weighted and money-weighted returns, returns over periods (`analytics.return_periods`), and risk: volatility, drawdown, beta, correlation (FR-055, FR-056, Phase 4).
- A history of portfolio values over time; the valuation is for one date.
- Agent tools and the %-only serializers (FR-027, FR-028, FR-057, Phases 3 and 4).
- Policy checks, caps and purchase simulation (slice 8).
- Reference data from a provider: `sector` and `country` come from `instrument_overrides.yaml` and the watchlist only (phase open question 2). No look-through of ETF holdings.
- Splitting realised return into price and currency effect: the split is for unrealised return only (Assumptions).
- Tax: realised and unrealised returns are "not a tax calculation".
- Fetching prices or rates: this slice reads what slices 4 and 5 stored, and never calls a provider.
- Changing stored prices, rates, transactions or snapshots.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: the valuation works on real holdings, quantities, values, weights and returns. They stay in the database and in `status` output on the terminal. Logs and traces hold counts and reasons only (REQ-023). Every fixture, reference case and generated portfolio is synthetic.
- **Sent to models**: None. No model is used in this slice.
- **Provenance**: every value names the source, as-of date and freshness of its price and rate (REQ-005); every return names the transactions behind it through spec 015's rebuild; a valuation records its date and the settings hash.
- **Settings**: uses `portfolio.base_currency`, `portfolio.currencies`, `portfolio.accounts`, `analytics.cost_basis_method`, `analytics.concentration.top_n`, `policy.max_data_age_trading_days`, `providers.fx_calendar`, `markets.exchange_calendars` and `markets.timezone`, all validated already (brd/08). Adds none.
- **Running cost**: None. No provider or model calls.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001** (AC 1): Every holding of reference portfolio P has its market value in the base currency matching the hand-calculated value to the exact decimal; a holding with no stored price is valued from the snapshot and labelled `holdings_export`; a holding with no rate is unavailable, in 100% of the test cases.
- **SC-002** (AC 2): On at least 200 generated portfolios, the exact weights sum to 1 within 10⁻³⁰ and the displayed weights sum to exactly 100.00%.
- **SC-003** (AC 3): Unrealised and realised return, dividends, tax withheld and fees for portfolio P match the hand-calculated values to the exact decimal, and 100% of places that show cost basis or returns show "not a tax calculation".
- **SC-004** (AC 4): Exposure by instrument, currency, sector and geography for portfolio P matches the hand-calculated values, with `unknown` where a reference field is missing.
- **SC-005** (AC 5): The top-N weight and the effective number of holdings for portfolio P match the hand-calculated values, with N taken from the settings with no code change.
- **SC-006** (AC 6): For every holding of portfolio P, the price and currency effects match the hand-calculated values and sum to the unrealised return exactly; the property holds on at least 200 generated portfolios.
- **SC-007** (AC 7): Unit and property tests cover display rounding, missing prices, missing rates, FX round-trips and cross rates through the base currency, and duplicate prices and rates; this spec's Conventions section documents the currency, rounding and timezone conventions.
- **SC-008** (AC 8): `status` shows the portfolio summary for the synthetic demo portfolio with every as-of date, marks each stale value, and runs on an empty database.
- **SC-009**: No log line or trace of the valuation or `status` contains a seeded instrument identifier, quantity, price, rate, value or weight.
- **SC-010**: Valuing a portfolio of 100 holdings over 3 accounts, with the rebuild of 5,000 transactions, takes under 3 seconds on the maintainer's machine.

## Assumptions

- Slices 3 to 6 (specs 010, 012, 013 and 015) are merged: instruments and their reference fields, stored prices and rates with their freshness, and the rebuild with lots, cost basis, realised results and cash are read as they are.
- **Rebuilt positions, not the snapshot**: the valuation values what the ledger rebuild holds. The snapshot gives only a fallback price. A difference between the two is the reconciliation's job (spec 015), and the summary points to it.
- **Price fallback**: slice 4 already stores a `holdings_export` price for instruments routed to it. This slice also falls back to the snapshot's last price for an instrument whose routed provider has no price, as acceptance criterion 1 asks, choosing the newer of the two.
- **Cost in the base currency**: the investor's broker settles in DKK, the default base currency, so the settlement cost of spec 015 is already in the base currency. A cost settled in another currency is unavailable (`cost_not_in_base`) rather than converted at one rate across many purchase dates; this is visible and can be revisited if a broker that settles in a foreign currency is added.
- **Price and currency effect**: the purchase rate is implied by the two costs of spec 015 (base over trading), so it includes the row's own FX rate and fees as the broker booked them, and the split adds up exactly. The split is for unrealised return; a realised result in the settlement currency already contains the currency move (spec 015).
- **Dividends and fees** are counted from the first transaction to the valuation date. Periods are Phase 4. Interest, deposits and withdrawals are not part of this slice's figures.
- **Geography** is the instrument's `country` reference field as the user set it. For an ETF this is what the user chose (domicile or market), not its holdings.
- **Cross rates** are worked out through the base currency because slice 4 stores only pairs to the base currency (domain model, `FxRate`).
- **Decided 2026-12-13, cash (Q1)**: the portfolio value is the holdings only. Rebuilt cash is not reconciled (the holdings export has none), so it is shown on its own line and moves no weight; slice 8's caps act on invested value.
- **Decided 2026-12-13, incomplete valuation (Q2)**: totals, weights, exposure and concentration are worked out over the holdings that have a value and marked "incomplete" with the count left out, and `status` reports it in the summary, on the holding and under "to fix". The weights of the other holdings come out a little high, the cautious direction for caps.
- The valuation runs on demand when `status` (or a later step) needs it. It is not a new command, and whether anything is stored is a plan decision; nothing stored is edited, only replaced.
