# Research: Valuation, exposure and concentration

Decisions behind [plan.md](plan.md). Each entry gives the decision, why, and what else was weighed. The spec left no `NEEDS CLARIFICATION`. These entries settle what it left to the plan: storage, precision, the tie-break rules, and how the code is split.

## R1. Nothing is stored

**Decision**: the valuation is computed on demand, like the spec 015 rebuild. `status` reads the ledger, the stored prices and rates and the current snapshots, values the portfolio in memory and prints it. There is no migration and no table. `DailyPosition.market_value_base` exists only in the in-memory result for the valuation date.

**Why**: the valuation is a pure function of stored rows, settings and the date, so it can always be repeated (spec Assumptions: "nothing stored is edited, only replaced"). A stored valuation would go stale the moment a price, rate or setting changes, and slice 8 can call the same function. Spec 015 R1 made the same choice for the rebuild.

**Alternatives**: a `valuations` table keyed by date and settings hash. Rejected for now. Nothing reads it yet, and it would add a migration and an invalidation rule. It is cheap to add later without changing the domain.

## R2. Precision: exact sums and products, one rounding per quotient

**Decision**: reuse the spec 015 contexts from `domain/ledger.py`:

- `_EXACT` (1,000 digits, so nothing rounds) for sums, differences and products;
- `CONTEXT` (34 significant digits, half-even, with traps) for every quotient.

So market values, costs, unrealised returns and totals are exact. Only these round, each once:

- weights;
- percentages;
- the purchase rate;
- a conversion through an inverted pair or through the base currency;
- the top-N weight;
- the effective number of holdings.

The working precision of the spec's Conventions is **34 significant digits**.

**Why**: products of decimals are exact when the precision is wide enough, so quantity × price × rate never rounds. This gives REQ-021 and the exact equalities of US6.5 (sum of values = portfolio value, unrealised = value − cost) by construction.

**Alternatives**: one 34-digit context for everything. Rejected: a long sum or a product of three factors could round, and an exact invariant would then fail on rare inputs.

## R3. Tolerances for the invariants that pass through a quotient

A quotient at 34 digits is off by at most half a unit in its 34th digit, so its relative error is at most 5 × 10⁻³⁴. Two invariants of the spec pass through several quotients:

- **Weights sum to 1 (US2.4, SC-002)**: n weights, each rounded once. The error of the sum is at most n × 5 × 10⁻³⁴. For 10 holdings or more, that can exceed "one unit in the last digit".
- **Round trip X → Y → X (US6.2)**: up to four roundings, and the position of the last digit moves with the magnitude. The relative error can reach a few units in the 34th digit.

**Decision**: test both against a fixed tolerance:

- the weights: `|Σ weights − 1| ≤ 10⁻³⁰`;
- the round trip: `|back − amount| ≤ |amount| × 10⁻³⁰`.

The tolerance is written in the tests as `TOLERANCE`, with this reasoning. It holds for up to 1,000 holdings, and it is 28 orders of magnitude below a displayed hundredth. **This needs a wording change in the spec** (Spec changes, item 1): the spec says "one unit in the last digit".

**Alternatives**:

- compute weights at a higher precision and round their sum. Rejected: it hides the error rather than bounding it;
- force the last weight to be 1 minus the others. Rejected: that weight would then depend on the order of the holdings.

## R4. Price and currency effect add up exactly by construction

REQ-015 defines both effects with the purchase rate `pr = cost_base ÷ cost_trading`. `pr` is a quotient, so `cost_trading × pr` can differ from `cost_base` in the 34th digit. Then the two formulas, computed separately, could miss the unrealised return by that much.

**Decision**:

- price effect = `(mv_trading − cost_trading) × pr`, an exact product;
- currency effect = unrealised return − price effect, an exact difference.

The sum is then exact (US5, US6.5). The currency effect equals `mv_trading × (rate − pr)` to within `|cost_trading| × 5 × 10⁻³⁴`, which a property test checks against `TOLERANCE`. When `pr` divides evenly, both formulas agree to the digit, as in every reference case (6.80 and 7.45). A holding in the base currency gets price effect = unrealised return and currency effect = 0, with no division. **This needs a wording change in REQ-015** (Spec changes, item 2).

**Alternatives**: compute the currency effect by its formula and the price effect as the rest. Rejected: equivalent, but the price effect is the one investors read first, so it should be the one with the plain formula.

## R5. Price choice (REQ-002)

**Decision**: a pure `choose_price(candidates, valuation_date, routed_source)`. Its candidates are:

- the stored `price_points` of the instrument with `adjusted = false`, dated on or before the valuation date, in its trading currency;
- one `holdings_export` candidate per account that holds the instrument: the last price of its holding rows in that account's current snapshot. Taken only when the snapshot is dated on or before the valuation date and its currency is the instrument's trading currency (US1.8).

The candidates are ordered by this key, and the largest wins:

1. `as_of` (newest);
2. not `holdings_export` (a provider price beats the export on the same date);
3. the routed source;
4. `retrieved_at` (latest; for a snapshot price, the snapshot's `imported_at`);
5. `close` (highest);
6. `source` name.

The key is a total order, so the result never depends on the order the rows were stored or read in (US6.4, US6.7).

**Why**:

- Items 1, 2, 4 and 5 are REQ-002 as written.
- Item 3 follows spec 012's `current_value`, so `status`'s prices section and the valuation pick the same price whenever both look at the same rows.
- Item 6 only separates two providers whose values are equal in every other way.
- Adjusted bars (spec 013) are left out: the rebuilt quantity is in today's shares, and the latest unadjusted close is too.
- A stored `holdings_export` price, which slice 4 writes for instruments routed to it, counts as `holdings_export` too.

**Alternatives**: use only `current_prices` from spec 012. Rejected: it has no date bound, so a price after the valuation date could win. It also ignores the snapshot fallback for instruments routed to a provider.

## R6. Rate choice and conversion (REQ-004)

**Decision**: a `RateBook` value per valuation. It is built from every stored `fx_rates` row whose pair has the base currency on one side, dated on or before the valuation date. It is indexed per foreign currency and sorted by date.

- **The rate for (X, day)**: candidates on the newest date on or before `day`, in both directions. The key, largest wins:
  1. `as_of`;
  2. the configured `providers.fx` source;
  3. `retrieved_at`;
  4. the direct pair (X→base) before the inverted one;
  5. the value in DKK per X;
  6. `source` name.
- **X → base**: `amount × rate`, exact, with the direct pair. With the inverted pair it is `amount ÷ rate`, one quotient. "Inverted exactly" (US6.3) means dividing by the stored rate, never multiplying by a rounded reciprocal.
- **X → Y, neither the base**: `amount × r_X ÷ r_Y`, an exact product and one quotient (US6.1). No direct X–Y pair is ever looked up, even if one is stored.
- **base → base**: no rate (US6.3). A currency not in `portfolio.currencies` gives `currency_not_configured` before any lookup.

**Why**: slice 4 stores only X→base pairs (domain model, `FxRate`). Loading all the stored base pairs is small: a few thousand rows a currency over ten years. It serves the valuation date and every trade date of dividends, fees and realised results in one read.

**Alternatives**: one query per date. Rejected: one round trip per dividend.

## R7. Freshness is worked out in the application layer and passed in as values

**Decision**: the domain chooses the price and the rate. The application then works out the freshness of each chosen value with the spec 012 rule:

- for prices, the instrument's market calendar from `markets.exchange_calendars[mic]`;
- for rates, `providers.fx_calendar`;
- `policy.max_data_age_trading_days`;
- now from the clock.

The application then passes `PriceUsed` and `RateUsed`, with their freshness, into the valuation. A value without a calendar is `stale`, as in spec 012: a past instrument, or an unknown market.

`market_data._freshness_of` becomes public as `value_freshness`, so both sections share one rule.

A conversion at a trade date (a dividend, a fee or a realised result in a foreign currency) is judged against the end of that trade date, not now. A rate from two months before a dividend is then marked stale, and a rate from the dividend's own date stays fresh for good.

**Why**: the domain must not read calendars or the clock (constitution IV and V; `domain/market_data.py` already works this way).

## R8. Rebuild once, share it with the reconciliation

**Decision**: split spec 015's `reconciliation_status` in two:

- a new `rebuild_accounts(reader, accounts, mappings, config, today) -> tuple[AccountRebuild, ...]`, which gives each account's entries and rebuild;
- `reconciliation_status`, which now takes those rebuilds.

`read_status` rebuilds once, then passes the result to both the reconciliation and the valuation. The valuation also reads the reconciliation's flagged count for its note (US7.6).

**Why**: the rebuild is the expensive part (SC-010, SC-011). Running it twice per `status` would double it for nothing.

## R9. Which rows count for dividends, tax and fees

**Decision**: count rows dated on or before the valuation date:

- **dividends (gross)**: the signed sum of `dividend` row amounts;
- **tax withheld**: the negated signed sum of `tax_withheld` amounts;
- **`fee` rows**: the negated signed sum of `fee` amounts;
- **trading fees**: `row.fees or row.brokerage` of `buy` and `sell` rows the rebuild applied as trades, by instrument.

A reversed dividend and its reversal therefore net to 0. A `buy` or `sell` row that the rebuild treated as cash only (a paired or unpaired cancellation, spec 015 R6) adds no trading fee. Otherwise a cancelled purchase would count its fee twice.

To know which rows those are, `Rebuild` gets one new field: `cash_only: frozenset[str]`, the `dedup_key`s of the rows the pairing pre-pass applied to cash only. It is a small, additive change to spec 015's result. The rebuild already computes this set (`_pair_cancellations`).

**Signs**: costs are shown as positive amounts (spec US3.3 and US3.4: fees 87.00 DKK, tax withheld 29.25 DKK). A dividend or tax row without an instrument link counts in the totals only, on a line `not linked to an instrument`. Interest, deposits and withdrawals are left out (spec Assumptions).

**Alternatives**: copy the pairing into the valuation. Rejected: two copies of one rule drift apart.

## R10. Realised return per instrument

**Decision**: the realised return per instrument is the sum of `result_settlement` over the rebuild's `RealisedResult`s of that instrument with `trade_date` ≤ the valuation date, over all accounts. A result in a currency other than the base is converted at its trade date's rate (R6). A result that is `Unavailable`, or that has no rate, is left out of the total and counted (US3.6). Closed positions keep their line (US3.7).

## R11. Several accounts, one instrument

**Decision**: a holding is keyed by `Identity`. Its parts:

- **quantity**: the exact sum of the accounts' `PositionState.quantity`;
- **cost in the trading currency and in the settlement currency**: each summed when every account has it, in one currency. Otherwise the cost is `Missing(mixed_currency)`, or the first unavailable reason in account order;
- **market value**: worked out once, from the summed quantity (US4.6);
- **account split**: each account's quantity and its own value, for display. An account's value is exact whenever the rate is direct, which is the slice 4 case. Then the split sums to the total.

## R12. Weights, exposure and concentration from the same exact values

**Decision**:

- **weight**: `value_base ÷ portfolio_value`, one quotient (REQ-008). Display uses the largest-remainder rule of REQ-009, with ties broken by `identity_key`.
- **exposure**: the exact sum of the group's weights (the spec's definition). The groups of any dimension then sum to exactly the sum of the weights (US6.6). Groups are shown in descending exposure, then by name, with `unknown` last.
- **top-N weight**: `(sum of the N largest values) ÷ portfolio_value`, one quotient. With exact values this is the sum of the N largest weights, and it can never fall below `N ÷ n` through rounding: the exact ratio is at least N/n, and rounding is monotonic (US6.6). Ties at the N-th place go by `identity_key` (US4.5).
- **effective number of holdings**: `portfolio_value² ÷ Σ value²`, one quotient. It equals `1 ÷ Σ w²` and stays between 1 and n after rounding (Cauchy–Schwarz). Computed from rounded weights it could not: three equal weights give 3.000…01.
- **no portfolio value**: when the portfolio value is 0 or less, weights, exposure and concentration are `Missing(no_portfolio_value)`.

## R13. Display rounding

**Decision**: one domain function per rule (Conventions):

- **money**: half-even to 2 decimals;
- **other percentages**: half-even to 2 decimals;
- **the effective number of holdings**: half-even to 2 decimals;
- **`display_weights(weights, keys)`**: the largest-remainder rule, giving hundredths of a percent that sum to exactly 10,000 when the weights sum to 1;
- **quantities**: as stored.

The target is the exact sum of the weights, rounded half-even to hundredths of a percent. Weights are rounded at 34 digits, so their sum is 1 only to within `TOLERANCE` (R3), and the target is then exactly 10,000 hundredths: 100.00%. An incomplete valuation is worked out over the valued holdings, so its weights also sum to 1. The function never makes up a hundredth that the weights do not hold. Exposure tables use the same function on the group exposures.

The CLI only formats what these give.

## R14. Reasons and the to-fix list

**Decision**: a new `ValuationReason` enum: `price_missing`, `fx_rate_missing`, `currency_not_configured`, `cost_unavailable`, `cost_not_in_base`, `mixed_currency`, `no_portfolio_value`. A `Missing` value holds the reason and, for `cost_unavailable`, spec 015's `NotAppliedReason` as its detail. The ledger's `Unavailable` is not reused: its reasons are a different set.

The to-fix items, one per holding and reason, in that enum order, say what to do:

- **`price_missing`**: the routed price source for the instrument's market (`providers.prices.routing`), and that `import` fetches prices;
- **`fx_rate_missing`**: the pair, for example `USD/DKK`, and that `import` fetches rates. For income converted at a trade date the item is separate from any holding item and names the oldest trade date without a rate; because `import` fetches only the latest rate, it says the amounts stay left out instead of pointing at `import`. The only other reason for income, `currency_not_configured`, merges with the holding item for the same instrument and reason, because the fix is the same; an instrument with income but no holding gets its own item;
- **`currency_not_configured`**: add the currency to `portfolio.currencies`;
- **`cost_unavailable`**: the rebuild's reason, and a pointer to `Positions and reconciliation`. A known cost of 0 has no rebuild reason; its item says which cost is 0 and names only the figures it makes unavailable (contracts/cli.md);
- **`cost_not_in_base`**: that the cost was settled in another currency;
- **`mixed_currency`**: that the accounts hold the instrument at costs in different currencies.

## R15. Logs and spans

**Decision**: one event, `portfolio_valued`, per `status` run that has an account, with these counts:

- `accounts`;
- `holdings`;
- `unavailable`: the number of unavailable values;
- `stale`: the number of stale values.

The span of the command gets the same counts. `holdings` and `stale` are new log fields, so `SETTINGS_VERSION` becomes 11, as with every earlier field addition (spec 011, spec 015). No reason, instrument, quantity, price, rate, value, weight or return is logged (REQ-023). A failure of the section is logged as `unexpected_error` with the error type only, and the section prints `Valuation could not be computed.`, as in spec 015 R14.

## R16. Test data

**Decision**:

- **New `tests/fixtures/synthetic/valuation/portfolio-p.json`**. It holds:
  - the ledger of portfolio P: rows `b1`, `b2` and `s1` of spec 015's `r1_sale`, `f1` and `f2` of `us3_fx_buy_sell`, a purchase `e1` of 10 E at 100 EUR at a rate of 7.45 for −7,450 DKK, and the dividend and tax rows of US3.4;
  - the reference fields;
  - the stored prices and rates;
  - the valuation date;
  - every expected value of the spec, as strings.

  The unit tests read it the way `test_ledger_reference.py` reads its cases.
- **Variants** (no rate, no price, a snapshot price, stale, B unavailable) are built in the tests from this base.
- **The property tests** use Hypothesis, with at least 200 examples each:
  - 1 to 30 holdings, 1 to 3 accounts and 1 to 4 currencies;
  - quantities with up to 6 decimals, and prices and rates with up to 6 decimals.
- **The demo**: the integration test imports the synthetic demo portfolio and fetches its prices and rates through the recorded responses already under `tests/fixtures/synthetic/recordings/providers/demo/`, with `FrozenClock`. No new recording is needed.

Every expected value is from the spec and was checked by hand in research:

- the weights: 2,100, 2,145 and 8,206 over 12,451;
- the display weights: 16.86, 17.23 and 65.91, after the remainders 0.0061, 0.0075 and 0.0064;
- the top-2 weight: 83.13%;
- the effective number of holdings: 2.0305 → 2.03;
- the unrealised returns: 24.0035%, 4.1060%, 10.1477% and 11.1309% in total;
- the effects: 183.60 and −99.00 for B, 745.00 and 11.00 for E, totals 1,335.10 and −88.00.

## R17. Performance (SC-010)

**Decision**: there is one query per account for the ledger, as in spec 015. The other reads are one query each:

- the newest stored prices on or before the date, for all held instruments;
- the current snapshot prices of every account;
- all base-currency rates;
- the instruments.

The domain is a single pass over the holdings and a sort. A `slow`-marked unit test values 100 holdings over 3 accounts from 5,000 synthetic rows, with in-memory readers, in under 3 seconds.
