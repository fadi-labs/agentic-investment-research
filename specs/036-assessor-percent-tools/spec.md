# Feature Specification: Assessor tools in percent

**Feature Branch**: `feat/spec-036-assessor-percent-tools`

**Created**: 2026-12-24

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 4, slice 3 in `docs/phases/phase-04-portfolio-aware-assessment.md` | **BRD**: FR-057, FR-028, NFR-011, NFR-014, NFR-015, threats T2 and T3 | **ADRs**: ADR-0005, ADR-0014

**Input**: User description: "Phase 4, slice 3 "Assessor tools in percent" from docs/phases/phase-04-portfolio-aware-assessment.md. Add the strict read-only tools check_policy, get_exposure, get_risk, simulate_purchase and simulate_sale over the policy and risk services, taking and returning only percentages of portfolio, ratios and policy results, through the existing data allowlist. Test with seeded sensitive values. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-057, FR-028, NFR-011, NFR-014, NFR-015, ADR-0005, ADR-0014."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: the allowlist fields added here and their narrowing by `privacy.share_with_models`, the conversion between percentages and currency, the seeded-sensitive-value tests and the rule that no tool writes or fetches. Store-backed tests run against a throwaway PostgreSQL container. No test calls a provider or a model.

## User Scenarios & Testing *(mandatory)*

The user is the maintainer. No new user command exists in this slice: the slice 5 assessor agent calls the tools, and the maintainer sees them through tests. Terms from specs 019, 026 and 035 keep their meaning: **holding**, **listing**, **weight**, **policy results**, **concentration**, **covered**, **weight left out**, **stale**, **unavailable**, **tool definition**, **tool result**, **tool error**, **allowlist** and **narrowing**. New here:

- An **assessor tool** is one of `check_policy`, `get_exposure`, `get_risk`, `simulate_purchase` and `simulate_sale`.
- **`weight_pct`** is the size of a trade as a percentage of the **current** portfolio value, the value of the holdings before the trade. Code turns it into the amount (purchase) or the share of the holding (sale). Buying 10% of a portfolio therefore gives a new position an after weight of 9.09%.
- A **size** is an amount or value in any currency, a quantity of shares, a price per share or a count of days held. No assessor tool takes or returns one.

The reference portfolio R is that of spec 019: 100,000 in value, where holding N is 16,000 and holding D is 10,000.

### User Story 1 - See exposure and policy results in percent (Priority: P1)

The assessor agent reads what is held, how the portfolio is spread and which policy rules hold, without learning how large the portfolio is.

**Why this priority**: It is the portfolio context every assessment needs (FR-028), and it carries the privacy rules that the other tools reuse.

**Independent Test**: Store R as synthetic data and call `get_exposure` and `check_policy`.

**Acceptance Scenarios**:

1. **Given** R, **When** `get_exposure` is called, **Then** it returns the exposure by currency, sector and region in %, and per held instrument its identity, sleeve, weight (N 16.00%, D 10.00%) and unrealised gain %, with an as-of date on each value.
2. **Given** R, **When** `check_policy` is called for N without `weight_pct`, **Then** it returns the current results that concern N and the portfolio-wide ones, each with rule, status, value %, limit %, reason and as-of date, equal to what `status` computes.
3. **Given** R and a candidate not held, **When** `check_policy` is called with `weight_pct`, **Then** it returns the results as they would be after buying that much, equal to the after results of `simulate_purchase` for the same arguments.
4. **Given** two listings of one ISIN, **When** `get_exposure` is called, **Then** they count as one holding with the combined weight.
5. **Given** a holding with no sector or no usable price, **When** `get_exposure` is called, **Then** a missing sector is shown as `unknown`, and a missing price is shown as unavailable with its reason and the result says the figures are incomplete.
6. **Given** an empty portfolio, **When** either tool is called, **Then** the result says there is nothing to measure, without an error or a division by zero.

---

### User Story 2 - Simulate a purchase or a sale in percent (Priority: P1)

The assessor asks what a trade of a given percentage would do to the policy results, the concentration and the risk.

**Why this priority**: A category depends on the after state, such as a new position above its cap (FR-057).

**Independent Test**: As User Story 1, plus stored price series.

**Acceptance Scenarios**:

1. **Given** R and a candidate not held, **When** `simulate_purchase` is called with `weight_pct` 10, **Then** code buys 10,000 in the base currency, the candidate's after weight is 9.09%, and no result field holds 10,000.
2. **Given** R, **When** `simulate_sale` of D is called with `weight_pct` 5, **Then** half of D is sold, D's after weight is 5.26%, and the result gives the part of the holding sold as 50.00% and of the portfolio as 5.00%.
3. **Given** R, **When** `simulate_sale` of N is called with `weight_pct` 16.00, its weight as shown, **Then** all of N is sold and N has no after results.
4. **Given** R, **When** `simulate_sale` of D is called with `weight_pct` above D's weight as shown, or for an instrument not held, **Then** it is a tool error that names the argument and nothing is evaluated.
5. **Given** any simulation, **Then** it returns before and after volatility, top-N weight, effective number of holdings and the instrument's correlation to the portfolio, or each one's reason.
6. **Given** a highly correlated candidate on the fixture, **When** its purchase is simulated, **Then** after volatility is higher than before.
7. **Given** that the risk figures cannot be worked out, **When** a trade is simulated, **Then** the policy results are still returned and the risk part says it failed.
8. **Given** any simulation run twice on the same stored data, **Then** the results are identical apart from the generation time, and nothing stored has changed.

---

### User Story 3 - Read risk (Priority: P2)

The assessor reads how the portfolio and one instrument have moved.

**Why this priority**: It informs portfolio fit, but the policy results of stories 1 and 2 decide what is allowed.

**Independent Test**: Store price series for R and call `get_risk`.

**Acceptance Scenarios**:

1. **Given** stored series, **When** `get_risk` is called without an instrument, **Then** it returns portfolio volatility, maximum drawdown, beta per benchmark, top-N weight and effective holdings, each holding's measures and the correlations of holdings, with the window used, its dates and the weight left out.
2. **Given** an instrument, **When** `get_risk` is called for it, **Then** it returns that instrument's volatility, drawdown, beta and correlation to the rest of the portfolio, beside the portfolio figures.
3. **Given** too little history, no benchmark or another missing input, **When** `get_risk` is called, **Then** that figure is unavailable with the reason of spec 035 and the others are returned.

---

### User Story 4 - Nothing about size or identity reaches a model (Priority: P1)

Every assessor result passes the one allowlist, and no seeded account, quantity, value, cost or cash figure appears anywhere.

**Why this priority**: It is the privacy control (NFR-011, NFR-014, NFR-015, threat T2). The tools may not be given to a model without it.

**Independent Test**: Seed a fake account number and label, quantities, market values, cost totals, realised gain, dividends, fees and a cash balance, call every tool in every form, errors included, and search each result, log and span for each value.

**Acceptance Scenarios**:

1. **Given** the seeded data, **When** every tool is called, **Then** no seeded value appears in any result, error, log or span, and no result holds a size.
2. **Given** a result with a field outside the allowlist, **When** it is returned, **Then** the whole result is refused with a tool error naming only the field's path.
3. **Given** `share_with_models.weights` is `false`, **When** every tool is called, **Then** no holding, exposure, before or after, top-N or left-out weight and no policy value that is a weight is returned; rule, status, reason and the configured limit are.
4. **Given** `share_with_models.unrealised_gain_pct` is `false`, **When** every tool is called, **Then** neither the gain % nor the review drop value is returned; the review status is.

---

### User Story 5 - Strict, read-only tools (Priority: P2)

A wrong call gets a clear tool error, and no call can write or fetch.

**Why this priority**: It keeps a model's access narrow and predictable (ADR-0014, constitution VII).

**Independent Test**: Read the five definitions, call each tool with bad arguments, and count writes and network calls.

**Acceptance Scenarios**:

1. **Given** the five definitions, **Then** each lists all its fields as required, marks optional ones nullable and allows no other fields, and none has an argument that can carry a size.
2. **Given** a missing, extra, wrongly typed or out-of-range argument, an unknown instrument or an unknown tool name, **When** a tool is called, **Then** it returns a tool error and never raises.
3. **Given** any tool call, **Then** it writes nothing, and makes no provider, model or network call.
4. **Given** the research agent, **Then** its tool list is still the six research tools.

### Edge Cases

- A `weight_pct` of 0, below 0, above 100, not a finite number or given as text is a tool error.
- A sale `weight_pct` from the listing's exact weight up to that weight rounded to two decimals sells all of it, so that a shown weight never leaves a remainder or is refused.
- A candidate the app knows but has no stored price or rate for: the policy results and risk figures that need it are unavailable with their reason; nothing is fetched.
- One ISIN with more than one listing: exposure and position caps combine them; a sale or risk call that does not say which listing is meant gets a tool error asking for the exchange.
- No portfolio value: a `weight_pct` cannot be turned into an amount, so the simulation is unavailable with `no_portfolio_value`.
- Stale prices or rates: the value is returned with its as-of date and marked stale.
- Names of instruments are text from outside and are escaped, as in spec 026.
- More holdings than a result limit: the result is cut in a stable order and says how many were left out.
- With `share_with_models.weights` off, holding rows, risk rows and correlation pairs are ordered by ISIN and exchange, so that their order does not show which is largest. Which holdings a result limit keeps does not change.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (FR-057, FR-028): System MUST offer `check_policy(instrument, weight_pct?)`, `get_exposure()`, `get_risk(instrument?)`, `simulate_purchase(instrument, weight_pct)` and `simulate_sale(instrument, weight_pct)`, as in `docs/architecture/agents.md`. They are a tool set for the assessor, apart from the research tools.
- **REQ-002** (FR-057, ADR-0005): The tools MUST get every figure from the existing policy, valuation, risk and simulation services, so that a tool result and `status` agree on the same stored data. They add no policy rule and no risk measure, and no model computes a number.
- **REQ-003** (FR-028, ADR-0005): The tools MUST read stored data only. No tool writes, fetches, takes an address, places an order or stores a result.
- **REQ-004** (NFR-015, FR-028): Code MUST convert `weight_pct` to a base-currency amount (purchase) or a share of the holding (sale), and every amount in a service result to a percentage, before a result exists. `weight_pct` MUST be above 0 and at most 100, and for a sale at most the weight of the listing sold, as shown.
- **REQ-005** (FR-028, NFR-015): No tool argument, result or error MUST hold a size. Average purchase price per share, days held, entry dates and the price levels of the review flag are left out, although brd/09 allows some of them elsewhere.
- **REQ-006** (FR-057): `get_risk` MUST return the measures of spec 035, and both simulations MUST also return before and after volatility, top-N weight, effective number of holdings and the instrument's correlation to the portfolio. Percentages, betas and correlations have two decimals.
- **REQ-007** (FR-057): Every value MUST carry an as-of date. Stale, incomplete and unavailable data MUST be marked with their reason, never estimated.
- **REQ-008** (NFR-011, NFR-014): Every result MUST pass the allowlist of `domain/allowlist.py` as its last step. A field added to it for these tools MUST fit a category of brd/09 "Allowed", or be result metadata (status, reason, date, mark or count) that brd/09 is updated to name. No category of "Never sent" becomes allowed.
- **REQ-009** (NFR-014): `privacy.share_with_models` MUST narrow these results too, including a figure that repeats a turned-off one under another name (User Story 4, scenarios 3 and 4). No value of the setting adds a field.
- **REQ-010** (FR-028, ADR-0014): Every tool definition MUST be strict: all fields required, optional ones nullable, no other fields allowed.
- **REQ-011** (supporting): A bad argument, unknown tool or instrument, failed read or refused field MUST give a tool error that repeats no value, and MUST NOT raise to the caller.
- **REQ-012** (NFR-011, supporting): Logs and spans MUST hold only tool names, outcomes, counts, reason codes and refused field paths: no instrument identifier, weight, percentage or other figure.
- **REQ-013** (NFR-014): Tests MUST seed an account number, quantities, values, cost totals and cash and assert that none appears in any tool result.

### Key Entities *(include if feature involves data)*

- **Assessor tool**: name, strict argument definition and a read-only function over the policy and risk services.
- **Tool result** and **Tool error**: as in spec 026.
- **Policy result**, **RiskMetrics**, **CorrelationMatrix**, **SaleSimulation**, **TradeEffect**: as built by specs 019 and 035; here shown as percentages and ratios only, never stored.

## Non-goals *(mandatory)*

- The assessor agent, its instructions, schema and category rules (slice 5).
- `sell-check` and `allocate`, and turning a user's amount or part to sell into `weight_pct` (slices 6 and 7).
- Any change to policy rules, risk measures or the research tools.
- Fetching or updating data (slice 4), storing results, a new command or report.
- Fees, taxes, realised results or orders.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: holdings and results stay in the database and in memory. Fixtures are synthetic. No real portfolio data is read, logged or committed.
- **Sent to models**: nothing in this slice calls a model. The results are built for one: instrument identity, sleeve, held or not, weight %, unrealised gain %, exposure %, policy limits and results in %, simulated before and after weights, volatility, drawdown, beta, correlations, top-N weight and effective holdings, and the part to sell in %, all "Allowed" in brd/09.
- **Provenance**: each value keeps its as-of date, price and rate staleness and the settings provenance of the policy results.
- **Settings**: uses `privacy.share_with_models`, `policy.*`, `analytics.*`, `portfolio.base_currency`, `markets.benchmark_per_market` and the existing result-size limits. One new setting: `research_tools.max_holdings`, the most holdings in one result (research R9).
- **Running cost**: none. The tools read the database.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001** (AC 1): The five tools exist, and in the tests cause 0 writes and 0 provider, model or network calls.
- **SC-002** (AC 2): In 100% of calls, inputs and outputs are percentages, ratios, dates, identities and statuses; 0 sizes appear. The reference cases on R match to two decimals.
- **SC-003** (AC 3): Every result passes the one allowlist, a field outside it is refused, and the setting widens it in 0 cases.
- **SC-004** (AC 4): All five definitions are strict, and every bad-argument test returns a tool error with 0 raised.
- **SC-005** (AC 5): Every value has an as-of date, and stale and missing data are marked in the tests.
- **SC-006** (AC 6): With an account number, quantities, values, cost totals and cash seeded, 0 of them appear in any result, error, log or span.

## Assumptions

- `weight_pct` is a share of the current portfolio value for both directions, matching brd/09 "Journey B" and "Journey C". It is not a target weight.
- `check_policy` with `weight_pct` means "after buying that much"; a sale is checked with `simulate_sale`.
- Price per share and days held are excluded to keep to "percentages, ratios and policy results". If slice 5 needs them, they go into the assessor's prompt fields, not into these tools.
- An instrument is named by ISIN, as in the research tools, with the exchange only where an ISIN has more than one listing.
- A candidate is a holding or a watchlist instrument with stored data, as in spec 035.
- "Region" is the valuation's geography grouping.
