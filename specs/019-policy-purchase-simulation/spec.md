# Feature Specification: Policy checks and purchase simulation

**Feature Branch**: `feat/spec-019-policy-purchase-simulation`

**Created**: 2026-12-16

**Status**: Draft <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 2, slice 9 in `docs/phases/phase-02-data-foundation.md` | **BRD**: FR-022, FR-023 (purchases) | **ADRs**: ADR-0005

**Scope amendment**: Add current-policy results to the local `status --report` Markdown output and update shipped market defaults to research XCSE/XNAS, track XETR only, and ship null benchmarks for XCSE/XNAS. These additions require maintainer approval before implementation/ship continues.

**Input**: User description: "Phase 2, slice 9 "Policy checks and purchase simulation" from docs/phases/phase-02-data-foundation.md. Evaluate the investment policy from policy.yaml (single-stock, ETF and opportunity-sleeve caps, review drop by sleeve basis) with limit_scope as in docs/brd/02-investment-policy.md, simulate a candidate purchase as a new position or a top-up with before and after results, mark results that rest on stale data, and show policy results in status. Complete the synthetic demo portfolio so every case is covered. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-022, FR-023, ADR-0005."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: every weight, cap, FX conversion, average-price and review-drop calculation; every `limit_scope` case; stale-input propagation; incomplete and unavailable data; simulation without writes; and keeping identifiers, quantities and amounts out of logs and traces. The hand-calculated reference cases below are fixed expected values, worked out independently of the code under test. Property tests cover the invariants in User Story 3. The completed demo is imported into a throwaway database for the integration scenarios.

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation. Terms from specs 010 to 016 keep their meaning: **instrument**, **type**, **`etf_kind`**, **sleeve**, **lot**, **position**, **average cost in the trading currency**, **price used**, **rate used**, **freshness**, **holding value**, **weight**, **valuation**, **portfolio value**, **coverage** and **incomplete**. Cash remains outside portfolio value and weights (spec 016). New here:

- An **`InvestmentPolicy`** is the immutable, versioned value passed to the domain with the effective policy settings. The domain never reads a settings file.
- A **policy evaluation** is the set of `PolicyResult`s for the valued holdings on the valuation date. It has one applicable position-cap result and one review-drop result per holding, plus one opportunity-sleeve-cap result for the whole portfolio.
- The position-cap rule is `single_stock_cap` for a stock, `broad_etf_cap` for a broad ETF and `narrow_etf_cap` for a narrow ETF. An ETF without `etf_kind` uses the narrow cap, as instrument resolution already specifies. The aggregate rule is `opportunity_sleeve_cap`; the other rule is `review_drop`.
- A **new position** is a candidate whose exact instrument identity (ISIN + exchange + currency) has no rebuilt quantity above 0. A **top-up** already has such a position, even if it is also on the watchlist or its current value is unavailable. Different listings remain different instruments until slice 10.
- A cap fires only when the exact, unrounded weight is **strictly above** its limit. A review drop fires when it is **at or above** `review_drop_threshold`. No rounded display value decides either outcome.
- `warn` means “flagged”; it does not assign a recommendation category. `over_limit_existing` is information only, displayed as “above cap”. `unavailable` has a reason and no numeric value.

| Cap situation | `limit_scope: new_positions` | `limit_scope: all_positions` |
| --- | --- | --- |
| Existing holding above a cap | `over_limit_existing`, info | `breach` |
| Simulated new position above its cap | `warn` | `breach` |
| Simulated top-up that is or ends above its cap | `over_limit_existing`, allowed with info | `breach` |
| Existing or simulated review drop at/above threshold | `warn` | `warn` |

**Reference portfolio R** (base and trading currency DKK, complete valuation of 100,000 DKK, default policy, no fees in these reference lots):

| Holding | Sleeve and type | Quantity | Average purchase price | Current price | Highest close since entry | Value | Exact weight |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| S, clean stock | core_stock, stock | 100 | 80 | 80 | 80 | 8,000 | 8% |
| D, falling stock | core_stock, stock | 125 | 100 | 80 | 100 | 10,000 | 10% |
| B, broad ETF | core, broad ETF | 480 | 100 | 100 | 100 | 48,000 | 48% |
| N, narrow ETF | core, narrow ETF | 160 | 100 | 100 | 100 | 16,000 | 16% |
| O1, opportunity one | opportunity, stock | 125 | 100 | 80 | 100 | 10,000 | 10% |
| O2, opportunity two | opportunity, stock | 80 | 100 | 100 | 100 | 8,000 | 8% |

C is an unheld core-stock candidate at 50 DKK. P is an unheld opportunity-stock candidate at 50 DKK. All histories needed by R cover every session from entry through the current price's as-of date.

### User Story 1 - Check every policy cap with the configured scope (Priority: P1)

The investor sees which holdings are within their caps, which existing holdings are merely above a cap under the default scope, and which would be breaches when every position is subject to the caps.

**Why this priority**: This is FR-022 and the basis for safe purchase simulation. The default must not turn an existing holding that grew above a cap into a reduction alert, while `all_positions` must do so.

**Independent Test**: Build `InvestmentPolicy` from effective settings, evaluate reference portfolio R in memory under each scope, and compare rule, value, limit, status and severity with the hand-worked outcomes.

**Acceptance Scenarios**:

1. **Given** R and default settings, **When** evaluated, **Then** S, D, O1 and O2 each have `single_stock_cap = over_limit_existing`; N has `narrow_etf_cap = over_limit_existing`; B has `broad_etf_cap = ok` with value 48% and no limit because the default is null; and `opportunity_sleeve_cap = over_limit_existing` with value 18% and limit 15%. Every cap above its limit is info (“above cap”), not a breach.
2. **Given** R with `limit_scope: all_positions`, **When** evaluated, **Then** S, D, O1 and O2 are `breach` at their respective 8%, 10%, 10% and 8% weights, N is `breach` at 16%, the opportunity sleeve is `breach` at 18%, and B remains `ok` with no cap.
3. **Given** a stock at exactly 7%, a narrow ETF at exactly 15%, and an opportunity sleeve at exactly 15%, **When** evaluated under either scope, **Then** each is `ok`; only a value strictly above the limit changes that result.
4. **Given** R with `max_broad_etf_weight: 0.40`, **When** evaluated with the default scope, **Then** B is `over_limit_existing` at 48% against 40%; under `all_positions` it is `breach`. Setting the limit back to null restores `ok` without a code change.
5. **Given** an ETF with no `etf_kind`, **When** evaluated, **Then** the narrow cap applies and the existing instrument-resolution warning remains visible; its kind is never guessed to be broad.
6. **Given** R under either scope, **When** the review results are compared, **Then** they are identical: `limit_scope` changes only caps.

---

### User Story 2 - Flag review drops from the basis configured for each sleeve (Priority: P1)

The investor sees a review flag when a holding has fallen by the configured threshold from its sleeve's basis: average purchase price for core and core stocks by default, or highest close since entry for opportunity positions.

**Why this priority**: A single formula for every sleeve would contradict the investment policy. The highest-close rule also needs point-in-time history and a well-defined entry, not a model's judgement.

**Independent Test**: Evaluate R with both review bases, exact threshold cases, split and reopened-position histories, and insufficient history; compare all values and statuses with independent calculations.

**Acceptance Scenarios**:

1. **Given** R and default settings, **When** review drops are evaluated, **Then** D is `review_drop = warn` at 20% from `purchase_price` (100 to 80), O1 is `warn` at 20% from `recent_high` (100 to 80), and S, B, N and O2 are `ok` at 0%. Each result names its sleeve, basis, basis price, current price and relevant entry or high date.
2. **Given** average purchase price 100 and current prices 90 and 90.01, **When** the threshold is 10%, **Then** the first result is `warn` at exactly 10% and the second is `ok` at 9.99%. A current price above the basis gives a drop of 0%, never a negative “drop”.
3. **Given** `review_drop_basis.core_stock: recent_high`, **When** D has average purchase price 80 but a highest close since entry of 100 and current price 89, **When** evaluated, **Then** D is `warn` at 11% from the high; changing only the setting selects the new basis.
4. **Given** an opportunity position with several open lots, **When** its highest close is selected, **Then** entry is the earliest original trade date of those open lots, the window includes both entry and the current price's as-of date, and the current price itself is included in the maximum. A top-up does not move that entry date.
5. **Given** a position that was sold to 0 and later reopened, **When** reviewed, **Then** entry comes only from the new open lots; closes from the earlier holding period do not set its high.
6. **Given** a split inside the entry-to-current window, **When** the high is calculated, **Then** earlier closes and the current share basis are split-adjusted consistently, so the split alone neither creates nor hides a drop.
7. **Given** no usable current price, no history from the required source, a history that starts after entry, a missing session inside the window, or a required split list that is unavailable, **When** a recent-high result is evaluated, **Then** it is `unavailable` with the corresponding reason (`price_missing`, `insufficient_history`, `history_incomplete` or `splits_pending`), never a high calculated from a partial window or by mixing providers.

---

### User Story 3 - Simulate a new position or top-up, before and after (Priority: P1)

The investor enters a candidate instrument and an amount in the base currency. The result identifies a new position or top-up and gives the complete policy evaluation before and after, including changes to other holdings' weights and to the candidate's review basis.

**Why this priority**: FR-023 requires the effect on all policy checks, not only the candidate's own weight. Since cash is outside invested portfolio value, the purchase adds to that value and dilutes every other weight.

**Independent Test**: Run the R, candidate and foreign-currency cases below without a database; assert the exact before/after values and statuses, then repeat with inputs in another order and confirm that no ledger, snapshot, price, rate or settings data changes.

**Acceptance Scenarios**:

1. **Given** R and a purchase of C for 8,000 DKK, **When** simulated, **Then** the kind is `new_position`, the before set equals R's current evaluation, the after portfolio value is 108,000 DKK, C's value is 8,000 DKK and its single-stock weight is 8,000/108,000 = 7.407407…%, so its cap is `warn`; C's review drop is 0%; and N changes from `over_limit_existing` at 16% to `ok` at 16,000/108,000 = 14.814814…%. The after set still contains every other holding and the opportunity-sleeve result.
2. **Given** R and a purchase of S for 800 DKK with the default scope, **When** simulated, **Then** the kind is `top_up`, S's after value is 8,800 DKK and its weight is 8,800/100,800 = 8.730158…%, its cap remains `over_limit_existing` with an info note that the top-up is allowed above the cap, and its review drop remains 0%. There is no `warn` or `breach` on S's cap.
3. **Given** the same top-up with `limit_scope: all_positions`, **When** simulated, **Then** S's before and after cap results are both `breach`; the after review result is unchanged.
4. **Given** R and a purchase of P for 1,000 DKK with the default scope, **When** simulated, **Then** P is a new position whose own stock weight is 1,000/101,000 = 0.990099…% and `ok`, while the opportunity sleeve becomes 19,000/101,000 = 18.811881…% and is `warn`: the aggregate cap blocks the new position even though P itself is below 7%.
5. **Given** a 1,000 DKK top-up of O1 instead, **When** simulated with the default scope, **Then** the opportunity sleeve has the same after value of 19,000/101,000 but is `over_limit_existing`, allowed with info; under `all_positions` it is `breach`. O1's recent-high review remains `warn` at 20% in either scope.
6. **Given** foreign holding F with 10 shares at average cost 50 USD, current price 45 USD, a rate of 7 DKK per USD, and other holdings worth 6,850 DKK, **When** a 700 DKK top-up is simulated, **Then** the before portfolio value is 10,000 DKK and F is 3,150 DKK (31.5%) with a 10% purchase-price drop; the amount becomes 100 USD and buys 100/45 = 20/9 shares; the after average is (500 + 100)/(10 + 20/9) = 540/11 USD, the after drop is 10 × (50 − 45)/(500 + 100) = 1/12 = 8.333333…% and `ok`, and F's after value and weight are 3,850 DKK and 3,850/10,700 = 35.981308…%. The default-scope cap remains info; no fee or quantity rounding is invented.
7. **Given** an empty portfolio and a positive purchase of a stock, **When** simulated, **Then** the before set says there is nothing to check, the candidate is new with after weight 100%, its applicable cap follows the scope table, and its review drop is 0%; no division by zero occurs.
8. **Given** any complete generated portfolio with positive invested value and a positive amount A, **When** simulated, **Then** the after portfolio value is P + A, the candidate's after value is its before value (0 for a new position) + A, every other value is unchanged, the exact after weights sum to 1 within 10⁻³⁰ at working precision, and repeating or reordering inputs gives identical ordered results. These invariants pass on at least 200 generated portfolios.

---

### User Story 4 - See stale, incomplete and unavailable inputs without losing the arithmetic (Priority: P1)

Every policy result that can be calculated is shown, but it carries stale provenance when an input is too old. Missing inputs produce explicit unavailable or incomplete results, never a stand-in number.

**Why this priority**: A correct calculation based on old or partial data can still mislead. FR-022, FR-023 and slice acceptance criterion 6 require that dependency to remain visible.

**Independent Test**: Evaluate R and F with frozen clocks, stale prices and rates, missing candidate data and incomplete valuations; inspect each result's status, stale mark, source dates, coverage and reason.

**Acceptance Scenarios**:

1. **Given** one holding's price used is older than `policy.max_data_age_trading_days`, **When** policy is evaluated, **Then** every cap result is marked stale because every weight uses the stale portfolio denominator, and that holding's review result is stale; a purchase-price review of another holding with fresh own-price data is not marked stale merely because the first holding is stale.
2. **Given** F's current price is fresh but its USD/DKK rate is stale, **When** F is evaluated before the User Story 3 top-up, **Then** its cap is stale while its purchase-price review is not stale, because that review compares two USD figures. **When** the top-up is simulated, **Then** the after purchase-price review is also stale because converting the base-currency amount uses that rate.
3. **Given** a recent-high result whose highest close is months old but whose current price is fresh and whose history is complete, **When** evaluated, **Then** it is not stale just because the high is old; the high's date remains shown. If the current price is stale, the result is stale.
4. **Given** a new candidate with no usable price but a known base-currency purchase amount, **When** simulated, **Then** its after weight and applicable cap can still be calculated from the amount, while its review result is `unavailable (price_missing)`. A stale candidate price leaves the amount-based cap fresh when all other inputs are fresh, but marks the review stale.
5. **Given** holdings left out of valuation for missing price or FX, **When** policy is evaluated, **Then** the existing incomplete-valuation convention and omitted count are carried into the policy evaluation, each left-out holding's own cap is `unavailable` with the underlying reason, and no total is presented as complete. A valued holding with no sleeve also makes the opportunity-sleeve result `unavailable (no_sleeve)` rather than silently excluding a possible opportunity position.
6. **Given** a missing type, missing review basis input, or non-positive purchase-price basis, **When** the affected rule is evaluated, **Then** only that result is `unavailable` with `missing_type`, `no_sleeve`, `cost_unavailable` or `invalid_basis` as applicable; unrelated calculable rules remain present.

---

### User Story 5 - Show policy results in `status` (Priority: P2)

The investor sees the current policy evaluation beside the existing portfolio summary in terminal `status` and the local Markdown `status --report`, with caps and review drops in percent, their limits and bases, info versus flag or breach, stale and incomplete marks, and what needs fixing.

**Why this priority**: This is the local, pre-agent interface required by acceptance criterion 7. It makes the default “above cap” behaviour visible without turning it into a recommendation.

**Independent Test**: Run `status` on the completed demo in a throwaway database at fresh and later stale times, on an empty database, and with planted missing data; read the policy section and inspect logs and traces.

**Acceptance Scenarios**:

1. **Given** the completed demo with fresh recorded data, **When** `status` runs, **Then** its policy section shows each holding's applicable cap and review result, the portfolio-level opportunity-sleeve result, values and limits in percent, the review basis (with the date of a highest close), and the settings version/hash, in one table for the caps and one for the review drops, each with one row per holding; S-like existing holdings above a cap say `above limit (info)`, not “Review” or “Consider reducing”.
2. **Given** stale or unavailable inputs, **When** `status` runs, **Then** each line whose own input is old or missing says so with the as-of date or reason, one line below the caps names every holding whose old price or rate is in the shared portfolio total, and the section carries the incomplete count and a “to fix” entry for each missing input. A stale result keeps its calculated value and status.
3. **Given** an empty database, **When** `status` runs, **Then** the policy section says there is nothing to check and the command succeeds.
4. **Given** repeated runs with unchanged inputs, **When** output is compared, **Then** rule and holding order and all displayed figures are identical. Logs and traces contain counts and reason codes only: no instrument identifier, quantity, price, rate, amount, value, weight, purchase basis or account identifier.
5. **Given** `status --report` runs with a populated, stale, unavailable, incomplete, or empty synthetic portfolio, **When** it writes its Markdown file, **Then** the file includes the same current-policy results and settings version/hash as terminal `status`, including stale provenance, unavailable reasons, incomplete coverage and “to fix”; an empty portfolio says “nothing to check”. The Markdown remains local and is not sent to a model.

---

### User Story 6 - Complete one synthetic demo for every slice case (Priority: P2)

The maintainer has one documented Nordnet demo that later Phase 3 and 5 end-to-end tests can reuse for all cap types, both scopes, both review bases, new positions, top-ups, stale data and empty data.

**Why this priority**: Acceptance criteria 4 and 8 require the same shared fixture to prove the rules end to end, rather than isolated examples whose integration behaviour is unknown.

**Independent Test**: Import the extended demo with recorded provider answers, run current policy and the named simulations under default and overridden settings, and compare the documented outcomes. Verify the exact shipped market defaults and local overrides. The separate examplebroker fixture and its planted reconciliation difference remain unchanged.

**Acceptance Scenarios**:

1. **Given** the existing four Nordnet holdings, **When** the demo is extended, **Then** the following DKK, XCSE instruments are bought on 2026-09-28 with no fees and appear in both the ledger and the 2026-09-30 holdings snapshot; their recorded current closes are dated 2026-10-01:

   | Instrument | ISIN | Type and sleeve | Quantity | Purchase price | Current close | Highest close since entry |
   | --- | --- | --- | ---: | ---: | ---: | ---: |
   | Synthetic Sector ETF | DK0000000134 | narrow ETF, core | 100 | 200 | 200 | 200 |
   | Synthetic Falling Stock | DK0000000142 | stock, core_stock | 100 | 100 | 80 | 100 |
   | Synthetic Opportunity One | DK0000000159 | stock, opportunity | 100 | 100 | 80 | 100 |
   | Synthetic Opportunity Two | DK0000000167 | stock, opportunity | 80 | 100 | 100 | 100 |

   Opportunity One and Two have complete split-adjusted histories for every XCSE session from 2026-09-28 through 2026-10-01; One's high is 100 and its latest close is 80. The demo profile assigns the two opportunity sleeves by ISIN and assigns narrow ETFs to core without removing the existing default rules.
2. **Given** the existing recorded prices and FX (Software 145 USD at 6.8123 DKK/USD and Europe ETF 52.40 EUR at 7.4693 DKK/EUR), **When** the eight holdings are valued on 2026-10-02, **Then** the base values are Shipping 22,400; Danish Index ETF 10,130; Software 14,816.7525; Europe ETF 11,741.7396; Sector ETF 20,000; Falling Stock 8,000; Opportunity One 8,000; and Opportunity Two 8,000 DKK, totalling 103,088.4921 DKK. With default settings, Shipping (21.728904…%), Software (14.372848…%), Falling (7.760323…%) and each opportunity stock (7.760323…%) are `over_limit_existing`; the narrow ETF is `over_limit_existing` at 19.400807…%; the opportunity sleeve is `over_limit_existing` at 15.520646…%; Falling's purchase-price review is `warn` at 20%; Opportunity One's recent-high review is `warn` at 20%; and Opportunity Two's review is `ok`.
3. **Given** two unheld demo watchlist candidates, Synthetic Candidate Stock (DK0000000175, core_stock) and Synthetic Candidate Opportunity (DK0000000183, opportunity), each with a recorded close of 50 DKK, **When** purchases of 8,000 and 1,000 DKK respectively are simulated, **Then** the first is new and flagged at 7.201466…% against the 7% stock cap; the second is new with its own stock cap `ok` at 0.960720…%, but its opportunity-sleeve cap is flagged at 16.332256…%. Both have recorded prices and empty split lists.
4. **Given** a 1,000 DKK top-up of Shipping, **When** simulated with default settings, **Then** it is allowed with `over_limit_existing` info at 22.480871…%; with `all_positions` the same after result is `breach`. With `max_broad_etf_weight: 0.10`, Europe ETF at 11.389961…% demonstrates the broad cap as `over_limit_existing` by default and `breach` under `all_positions`.
5. **Given** the same imported demo at a later frozen time when its prices and rates exceed the freshness limit, **When** `status` and simulations run, **Then** the dependent policy results are marked stale as in User Story 4, while their calculated values and statuses remain visible.
6. **Given** the demo fixtures and profile, **When** their README and settings comments are read, **Then** they document every instrument, transaction period, price/history recording, candidate amount, default and overridden expected result, stale case, and how Phase 3 and 5 tests select each case. Existing import expectations are updated from 14 to 18 stored Nordnet transactions and from 4 to 8 holdings; the cancelled-purchase pair and the original overlap remain intact.
7. **Given** the examplebroker demo, **When** all slice tests run, **Then** its two holdings, 14 transactions and planted Motors reconciliation difference are unchanged, and it is still imported only into its own separate installation.
8. **Given** the domain-model and user-guide documentation, **When** compared with this behaviour, **Then** the policy value, evaluation, result and simulation entities include their status, unavailable and provenance fields, and the guides describe slice 9 as active without changing any documented policy default or calling the feature planned. Market defaults are documented under User Story 7.

---

### User Story 7 - Align shipped market defaults with supported research markets (Priority: P2)

The maintainer ships defaults that research only Copenhagen and Nasdaq US, tracks Xetra-only instruments, and defines null benchmarks only for the researched markets. A user can still override these values locally.

**Why this priority**: Defaults must match the supported out-of-box provider/calendar configuration and must not advertise unconfigured research markets.

**Independent Test**: Load shipped settings and verify the exact market lists and benchmark map; verify local settings can still add a market without changing the shipped defaults.

**Acceptance Scenarios**:

1. **Given** shipped settings with no local market override, **When** they load, **Then** `research_markets` is exactly `[XCSE, XNAS]`, `tracked_only_markets` is exactly `[XETR]`, and `benchmark_per_market` contains exactly `XCSE: null` and `XNAS: null`.
2. **Given** a local market override, **When** settings load, **Then** the local override still replaces or extends the shipped values according to the existing settings contract, while the shipped defaults and their documentation remain unchanged.

### Edge Cases

- **Cap and drop boundaries**: exactly at a cap is `ok`; exactly at the review threshold is `warn`. Comparisons use unrounded values.
- **No broad cap**: null means `ok` with `limit: null`, never an implicit 100% or narrow-ETF limit.
- **Unknown reference fields**: unknown type gives no guessed cap; an ETF missing its kind is narrow; a missing or conflicting sleeve makes only the dependent review and opportunity results unavailable.
- **Incomplete valuation**: available weights follow spec 016 over the valued subset and retain the omitted count; unavailable holdings are never valued from cost or cash.
- **Empty portfolio**: current policy says there is nothing to check; a new purchase can still be simulated and has 100% after weight.
- **Non-positive amount**: zero, negative, malformed or wrong-currency purchase amounts are refused before evaluation; positive fractional base-currency amounts and fractional simulated shares are allowed exactly.
- **Candidate already held**: a watchlist instrument with rebuilt quantity above 0 is a top-up, including when its value is unavailable. A fully closed former holding is a new position.
- **Candidate price or FX missing**: no quantity, average price or high is invented; only results that mathematically depend on the missing input become unavailable.
- **Stale price versus stale FX**: freshness follows actual dependencies. A base-currency amount does not create an artificial FX dependency for an after weight; a base-to-trading conversion for a top-up's new average does create one.
- **Recent-high history**: entry predating stored history, an internal missing session, an unavailable required split list or a non-positive basis gives unavailable, never a partial or estimated result. Historical age alone is not staleness.
- **Reopened position and splits**: closed lots do not set entry; open carried lots keep their original trade dates; prices are compared on one split-adjusted share basis.
- **Cash and affordability**: the simulation does not check cash, borrowing, fees, taxes, lot size or execution. Its amount is additional invested value for policy arithmetic, not an order or forecast.
- **Opportunity mode**: `paper` versus `live` does not suppress or change these deterministic checks; it controls later allocation behaviour only.
- **Several listings**: this slice evaluates each ISIN + exchange + currency identity separately. Combining listings of one ISIN is slice 10.
- **Repeated runs**: no evaluation or simulation writes domain data or fetches a provider value, and input storage order cannot change output order or values.

## Requirements *(mandatory)*

### Functional Requirements

**Policy value and cap evaluation**

- **REQ-001** (FR-022, ADR-0005): The application MUST build an immutable `InvestmentPolicy` from the effective `policy.yaml` settings and pass it into the domain as a value. It MUST contain `max_single_stock_weight`, `max_broad_etf_weight`, `max_narrow_etf_weight`, `opportunity_sleeve_cap`, `opportunity_sleeve_mode`, `review_drop_threshold`, all three `review_drop_basis` values, `max_data_age_trading_days`, `limit_scope` and the effective settings hash/version. The domain MUST NOT read settings files or environment variables, and research-only source/critic settings MUST NOT affect these results.
- **REQ-002** (FR-022): Policy evaluation MUST use spec 016's valuation on one valuation date, the rebuilt positions and open lots, instrument reference fields and sleeves, stored price history and split data, and the passed policy. Cash MUST stay outside portfolio value and weights. Existing incomplete-valuation coverage MUST be retained.
- **REQ-003** (FR-022): For each held instrument with quantity above 0, the evaluation MUST emit exactly one applicable position-cap result (`single_stock_cap`, `broad_etf_cap` or `narrow_etf_cap`) and one `review_drop` result, plus one portfolio-level `opportunity_sleeve_cap` result whenever the evaluation is non-empty. An ETF without `etf_kind` MUST use the narrow cap. A null broad-ETF limit MUST produce `ok` with a null limit and no breach or warning.
- **REQ-004** (FR-022): A position-cap value MUST be the holding's exact weight; the opportunity-cap value MUST be the sum of exact weights of opportunity holdings. A cap MUST fire only when its value is strictly above the configured limit. The opportunity value MUST include every valued opportunity holding and MUST NOT apply per non-opportunity holding.
- **REQ-005** (FR-022): Current results MUST follow this status rule: at or below the cap is `ok`; above it under `all_positions` is `breach`; above it under `new_positions` is `over_limit_existing` and informational. No current existing cap result under `new_positions` may become `warn` or `breach`, and no recommendation category may be attached.
- **REQ-006** (FR-022): A holding with unknown type MUST have an `unavailable` position-cap result with reason `missing_type`. A missing or conflicting sleeve MUST make that holding's review result unavailable with `no_sleeve` and MUST make the opportunity-sleeve result unavailable with the count of affected valued holdings, rather than silently treating those holdings as non-opportunity. Other independent rules MUST still be returned.

**Review drop**

- **REQ-007** (FR-022, ADR-0005): The review basis MUST come from `review_drop_basis` for the holding's sleeve. With basis price B and current price C, the drop MUST be `max(0, (B − C) / B)` using exact decimals. A value at or above `review_drop_threshold` MUST be `warn`; below it MUST be `ok`, independently of `limit_scope`. B at or below 0 MUST give `unavailable (invalid_basis)`. The result MUST retain basis, B, C, threshold and relevant dates.
- **REQ-008** (FR-022): For `purchase_price`, B MUST be the rebuilt position's average cost per current share in the trading currency, including purchase fees as spec 015 defines it, regardless of whether the configured sale cost method is average or FIFO. C MUST be the valuation's price used in the same trading currency and current share basis. An unavailable average cost MUST give `unavailable (cost_unavailable)` with the rebuild reason retained.
- **REQ-009** (FR-022): For `recent_high`, entry MUST be the earliest original trade date of the current open lots, ignoring all closed periods. B MUST be the maximum of C and every split-adjusted close from entry through C's as-of date, inclusive. The history MUST come from C's provider when C is provider-sourced, and otherwise from the instrument's routed provider; histories from different providers MUST NOT be mixed. The series MUST use the newest split data and cover every market session in that window; no matching series or one starting after entry is `insufficient_history`, and an internal missing session is `history_incomplete`. If the required split list is unavailable, the reason MUST be `splits_pending`. The source series, high date and entry date MUST be retained. Historical age alone MUST NOT make the result stale.
- **REQ-010** (FR-022): The review calculation MUST always compare split-consistent prices, independently of the indicator-only `technicals.use_adjusted_prices` display setting. No dividend adjustment, future close, intraday value or estimate may enter the calculation.

**Purchase simulation**

- **REQ-011** (FR-023): A simulation MUST accept one resolved candidate instrument and one exact positive amount denominated in `portfolio.base_currency`. It MUST reject zero, negative, malformed or differently denominated input. It MUST classify the candidate as `top_up` when the rebuilt quantity of that exact instrument identity is above 0, and `new_position` otherwise, without grouping different listings.
- **REQ-012** (FR-023, ADR-0005): For before invested value P of the valued subset and amount A, the after invested value MUST be P + A. For every available candidate before value V (0 for a new position), its after value MUST be V + A; every other holding's available value MUST be unchanged. An unavailable top-up value MUST remain unavailable rather than become 0, as REQ-018 specifies. After weights and the opportunity-sleeve weight MUST be recomputed from the available values over P + A, with existing incomplete coverage retained. The result MUST contain the complete before and after policy evaluations, including unaffected results and changes to non-candidate weights.
- **REQ-013** (FR-022, FR-023): After-cap statuses MUST apply `limit_scope` by position kind: a new candidate above its own cap is `warn` under `new_positions`; a top-up above its cap is `over_limit_existing` with an allowed-with-info note; under `all_positions`, either is `breach`. Other existing holdings retain the current-existing rule. For a new opportunity candidate, an above-cap aggregate sleeve result is `warn`; for a top-up it is `over_limit_existing`; under `all_positions` it is `breach`. At or below a cap is always `ok`.
- **REQ-014** (FR-023, ADR-0005): For a top-up using `purchase_price`, the simulated execution price MUST be the valuation's price used and the base amount MUST be converted to the trading currency with the valuation's rate used, exactly as spec 016 converts currency. With existing quantity q, average cost b, amount in trading currency a and execution price c, the after average MUST be `(q × b + a) / (q + a / c)`, calculated by the algebraically equivalent single-quotient form `(q × b + a) × c / (q × c + a)` with no fees and no quantity rounding. Its after drop MUST be `max(0, q × (b − c) / (q × b + a))`, which is algebraically identical to comparing that after average with c and avoids a nested quotient changing the result. A missing input MUST leave the review unavailable rather than reset or estimate the basis.
- **REQ-015** (FR-023): For a top-up using `recent_high`, entry and high MUST NOT move merely because of the simulated purchase; after review uses the same C and entry-to-C history as before. For a new position, either basis MUST give a 0% after drop from the execution price, with entry on the valuation date, when that price is available. All other holdings' review calculations MUST remain unchanged.
- **REQ-016** (FR-023): Simulation MUST be read-only and MUST NOT create a transaction, lot, position, cash movement, paper trade, order, recommendation or stored policy history; MUST NOT check affordability, fees, taxes or lot size; and MUST NOT fetch a price, rate or split list. It is a policy calculation, not trade execution or a price forecast.

**Freshness, missing data and status**

- **REQ-017** (FR-022, FR-023): Every result MUST carry its calculated status independently of staleness, plus the source/as-of freshness of the inputs on which it depends. A cap result MUST be stale when any price or rate contributing to its numerator or the shared portfolio denominator is stale. A review result MUST be stale when its current price is stale; an after purchase-price top-up review MUST also be stale when the amount-conversion rate is stale. A new candidate's amount-based after cap MUST NOT inherit staleness solely from the candidate price, although its review must. Results MUST remain visible when stale.
- **REQ-018** (FR-022, FR-023): A result whose required value cannot be calculated MUST be `unavailable` with no number and a stable reason, retaining the underlying valuation, rebuild or history reason where one exists. A partial portfolio evaluation MUST show spec 016's incomplete mark and omitted count. Missing values MUST NOT become 0, cost-based substitutes, carried-forward values or silently omitted positions.
- **REQ-019** (supporting): `status` MUST add a current-policy section with every current result, the caps and the review drops in separate tables with one row per holding: what the rule applies to, value and limit in percent, status with its severity (info, flag or breach), review basis and dates, stale provenance (that of the portfolio total once, below the caps), unavailable reasons, incomplete coverage and settings hash/version. Existing holdings above a cap under the default scope MUST read as info (“above limit (info)”), with no recommendation wording. The section MUST list missing inputs under “to fix” and MUST succeed with “nothing to check” on an empty database.
- **REQ-020** (FR-022, FR-023, ADR-0005): All policy and simulation arithmetic MUST be deterministic domain code using exact decimals at spec 016's 34-significant-digit working precision, with no intermediate display rounding. Percentages are display-only, half-even to two decimals. Identical inputs MUST give identical values, statuses and stable output order regardless of storage order. At least 200 generated portfolios MUST verify the simulation invariants in User Story 3 and that `limit_scope` never changes a review result.
- **REQ-021** (supporting): Logs and traces of evaluation, simulation and `status` MUST contain counts and reason codes only: no instrument identifier, quantity, price, rate, amount, value, weight, average purchase basis or account identifier.

**Reference fixtures, demo and documentation**

- **REQ-022** (FR-022, FR-023): Synthetic policy reference fixtures MUST contain R, C, P, foreign holding F and the boundary/history cases in this spec, with independently hand-calculated expected values for every acceptance scenario. Expected values MUST NOT be generated from the code under test.
- **REQ-023** (supporting): The Nordnet synthetic demo and demo profile MUST be extended exactly as User Story 6 specifies: four new held instruments, their transactions and holdings rows, current and historical recorded prices and split lists, two unheld watchlist candidates, reference-field and sleeve assignments, and documented simulations. Its README MUST map every slice acceptance case to fixture inputs and expected outcomes for reuse in Phase 3 and 5. Existing import expectations MUST be updated to 18 Nordnet transactions and 8 holdings without changing the original overlap, cancellation pair or separate examplebroker fixture.
- **REQ-024** (supporting): `docs/architecture/domain-model.md` MUST describe the completed `InvestmentPolicy`, `PolicyResult`, `PolicyEvaluation` and `PurchaseSimulation` values, including unavailable and provenance fields. `docs/guide/investment-settings.md` and `docs/guide/reference.md` MUST describe the active slice 9 behaviour rather than saying policy checks are planned. No BRD policy default or setting key changes are needed.
- **REQ-025** (supporting): When `status --report` writes its local Markdown file and a valuation is available, it MUST include a current-policy section with every field required by REQ-019, including settings version/hash, status severity, stale provenance, unavailable reasons, incomplete coverage and “to fix”. It MUST say “nothing to check” for an empty portfolio. The renderer MUST remain deterministic, use display-only two-decimal percentages, and MUST NOT call a model or change generated research reports.
- **REQ-026** (supporting): Shipped `markets` defaults MUST be `research_markets: [XCSE, XNAS]`, `tracked_only_markets: [XETR]`, and `benchmark_per_market: {XCSE: null, XNAS: null}`. Local overrides MUST continue to work under the existing settings contract. The settings schema/version and policy defaults MUST NOT change, and the settings guide and shipped-default tests MUST match these values.

### Key Entities *(include if feature involves data)*

- **InvestmentPolicy** (domain model, completed): immutable position and sleeve limits, opportunity mode, review threshold and per-sleeve bases, freshness limit, `limit_scope`, and effective settings hash/version. Built from settings and passed into the domain; never read from a file there.
- **PolicyEvaluation** (new): valuation date, settings hash/version, ordered `PolicyResult`s, incomplete coverage and omitted count. Never stored by this slice.
- **PolicyResult** (domain model, extended): rule (`single_stock_cap`, `broad_etf_cap`, `narrow_etf_cap`, `opportunity_sleeve_cap` or `review_drop`), optional instrument, exact value or unavailable reason, limit or review threshold, status (`ok`, `warn`, `breach`, `over_limit_existing` or `unavailable`), severity, stale input provenance, and review basis/prices/dates where applicable.
- **PurchaseSimulation** (new): candidate, positive base-currency amount, valuation date, kind (`new_position` or `top_up`), and complete before and after `PolicyEvaluation`s. It records no order and changes no stored portfolio data.
- **ReviewBasis** (new value inside a result): sleeve, `purchase_price` or `recent_high`, basis price, current price, threshold, and average-cost date range or source series and entry/high dates as applicable. Its inputs remain traceable to the rebuild and the selected provider's stored price series.

## Non-goals *(mandatory)*

- Simulating a sale, including before/after weights or review effects (FR-023 sales part, Phase 4).
- Recommendation categories, including downgrading a candidate to “Watch”, “Review” or “Consider reducing”; `warn` and `breach` here are policy results only (Phase 4).
- The `allocate` command, candidate ranking, diversification-gap scoring and choosing an amount for the investor (Phase 4).
- Agent tools and serializers, including `check_policy` and `simulate_purchase` percentage-only output (Phases 3 and 4). No new user-facing allocation or order command is required by this slice.
- Before/after volatility, correlation, top-N concentration, effective holdings or other risk analytics (Phase 4).
- Combining multiple listings of one ISIN for caps, exposure or top-up classification (slice 10).
- Trade execution, order sizing constraints, affordability, cash movements, fees, taxes, paper trades or live-versus-paper allocation decisions. `opportunity_sleeve_mode` is carried but does not alter the checks here.
- Fetching or backfilling market data, storing a policy-run history, changing transactions, snapshots, prices, rates or settings, and any model call.
- Grouping different ISINs of one company, depositary receipts or share classes.
- Generated research-report rendering and stale-portfolio warnings beyond policy results (Phases 4 and 5); this slice adds policy results to terminal `status` and its separate local `status --report` Markdown output only.
- Demo mode or a guided demo command (FR-082, Phase 5); this slice extends only the synthetic fixtures and demo profile used by tests.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: evaluation touches real holdings, quantities, cost bases, prices, FX rates, weights and candidate amounts. They remain in the local database, local terminal output, and local `status --report` file. Logs and traces contain counts and reason codes only (REQ-021). Every reference fixture, demo identifier, account number, ISIN, price and amount is synthetic; no real portfolio data is committed.
- **Sent to models**: None. This slice has no model call and no agent serializer. Later tools must separately enforce `docs/brd/09-data-sent-to-models.md`, including percentages only and no currency amounts or quantities.
- **Provenance**: every result carries valuation date and settings hash/version; caps trace to the valuation's price/rate sources, as-of dates, freshness and coverage; purchase-price reviews trace to the rebuilt average cost and current price; recent-high reviews trace to entry, source price series, split data and high/current dates. Simulation before results are exactly the current evaluation. Both status renderers preserve this provenance.
- **Settings**: uses existing `policy.yaml` keys listed in REQ-001, `portfolio.base_currency`, `portfolio.sleeve_rules`, instrument override/watchlist reference fields, market and FX calendars through existing freshness, and stored history/split data from spec 013. Adds no setting and raises no settings version. Demo-only reference fields, candidates and sleeve rules remain synthetic profile data.
- **Running cost**: None. No provider or model calls; evaluation and simulation reuse already stored data and add no persistent run records.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001** (AC 1): In 100% of reference cases, `InvestmentPolicy` contains every effective policy value and the domain receives it without file access; all five rule types match the hand-worked value, limit, status, basis and provenance exactly.
- **SC-002** (AC 2): For R, every existing above-cap result is `over_limit_existing` and informational under `new_positions`, and the same complete set is `breach` under `all_positions`; exact-boundary and null-cap cases remain `ok`.
- **SC-003** (AC 3): Every new-position and top-up simulation returns its correct kind and complete before/after sets; R, C, P, S, O1 and F match every written value and status to the 34-digit working precision, and at least 200 generated portfolios satisfy the simulation invariants.
- **SC-004** (AC 4): With the extended demo and default settings, 100% of the documented 7% stock, 15% narrow-ETF, 15% opportunity-sleeve and 10% review cases have the documented outcomes; a new 8,000 DKK stock is flagged, and a 1,000 DKK Shipping top-up is allowed with info.
- **SC-005** (AC 5): With `all_positions`, 100% of simulated top-ups ending above a cap in R and the demo are `breach`, while their review results are unchanged from `new_positions`.
- **SC-006** (AC 6): Every stale price/FX dependency in User Story 4 marks exactly the dependent results stale, including the FX-only after-review case, and 0 old historical highs are marked stale solely because of age.
- **SC-007** (AC 7): Repeating evaluation or simulation at least twice with unchanged or reordered inputs yields byte-identical ordered results; terminal `status` and `status --report` show all current results with info (“above limit (info)”), stale/incomplete/unavailable details, and succeed on an empty database.
- **SC-008** (AC 8): The extended Nordnet demo imports 18 transactions and 8 holdings and covers every scenario in User Story 6; its README maps all cases for Phase 3 and 5, while the separate examplebroker demo retains 14 transactions, 2 holdings and exactly its original planted reconciliation difference.
- **SC-009**: No log line or trace from evaluation, simulation, terminal `status`, or `status --report` contains a seeded instrument identifier, quantity, price, rate, amount, value, weight, average basis or account identifier; no simulation writes portfolio data or makes a provider/model call.
- **SC-010**: Missing type, sleeve, price, FX, cost and history fixtures return the specified unavailable or incomplete reason in 100% of cases, with 0 substituted or estimated numbers and all independent results still present.
- **SC-011** (US5-AS5): `status --report` renders the complete policy projection with settings provenance and all stale/unavailable/incomplete details; its output is deterministic and does not change generated research reports.
- **SC-012** (US7-AS1–US7-AS2): Shipped market defaults and their documentation/tests agree exactly, and existing local override behavior remains available.

## Assumptions

- Specs 010, 012, 013, 015 and 016 are merged: resolved instruments and sleeves, point-in-time prices/rates and freshness, price histories and splits, rebuilt lots/average costs, and valuation/coverage are used unchanged.
- **Invested value**: spec 016 excludes cash, so a simulated amount A increases invested portfolio value from P to P + A and dilutes other weights. Whether the money would come from cash or outside the account does not change this policy arithmetic; affordability is intentionally not checked.
- **Execution convention**: a simulation uses the valuation's current price and rate as its execution convention, charges no fees and allows exact fractional quantities. This is a deterministic what-if, not a forecast or order.
- **Average purchase price**: GAK means spec 015's average book cost per current share, including purchase fees, even when realised sales use FIFO. The simulated top-up itself has no fee, so its added trading-currency cost equals the converted amount.
- **Recent-high adjustment**: split adjustment is always required for a financially comparable high, independently of the indicator display setting. Dividend adjustment is not applied. An incomplete window is unavailable rather than optimistic partial evidence.
- **No new command**: this slice supplies the application capability that later agent tools reuse and adds current results to terminal `status` and `status --report`. It does not introduce `allocate` or a separate order command.
- **No policy persistence**: evaluations and simulations are reproducible on demand from existing stored data and are not a new historical research run. The effective settings hash/version supplies policy provenance.
- **Opportunity paper mode**: the cap and review rules still apply to held and simulated opportunity positions in either mode. Paper/live controls later recommendations and allocation, not arithmetic.
- **Instrument boundary**: exact identity remains ISIN + exchange + currency in this slice. Cross-listing aggregation and second-listing top-ups belong to slice 10.
