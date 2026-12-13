# Data model: Valuation, exposure and concentration

Plain frozen dataclasses on `Decimal`, in `domain/`. Nothing is stored (research R1): no table, no migration. Terms from specs 012 and 015 (`PricePoint`, `FxRate`, `Freshness`, `Identity`, `ReferenceFields`, `PositionState`, `CashBalance`, `RealisedResult`, `Rebuild`) keep their meaning.

## Shared

| Name | Fields | Rules |
| --- | --- | --- |
| `ValuationReason` (StrEnum) | `price_missing`, `fx_rate_missing`, `currency_not_configured`, `cost_unavailable`, `cost_not_in_base`, `mixed_currency`, `no_portfolio_value` | Declared in the order `status` lists them (R14) |
| `Missing` | `reason: ValuationReason`, `detail: NotAppliedReason \| None` | `detail` is set only with `cost_unavailable` (the rebuild's reason). Never carries a number |
| `Num` | `Decimal \| Missing` | A figure with no currency: a quantity, a weight, a percentage |
| `Money` | `Amount \| Missing` | A figure in one currency |

## `domain/conversion.py` (new)

| Name | Fields | Rules |
| --- | --- | --- |
| `PriceCandidate` | `as_of`, `close`, `currency`, `source`, `retrieved_at` | From a stored unadjusted `PricePoint` or from a snapshot holding row (`source = holdings_export`) |
| `RateQuote` | `currency` (the foreign one), `as_of`, `per_unit` (base per 1 foreign, as stored or as stored inverted), `direct: bool`, `source`, `retrieved_at`, `stored: Decimal` | One stored `FxRate` with the base currency on one side. `per_unit` is kept only for ordering; a conversion uses `stored` and `direct` (R6) |
| `RateBook` | `base`, `configured: frozenset[str]`, `fx_source`, quotes per currency sorted by date | Built once per valuation from every stored base pair on or before the valuation date |
| `choose_price(candidates, on, currency, routed) -> PriceCandidate \| None` | | Leaves out candidates after `on` or in another currency, then the key of R5. Total order: the same result in any order |
| `RateBook.rate(currency, on) -> RateQuote \| Missing` | | `currency_not_configured` when the currency is neither the base nor in `configured`. `fx_rate_missing` when nothing is stored on or before `on`. Otherwise the key of R6 |
| `RateBook.to_base(amount, on) -> tuple[Amount, RateQuote \| None] \| Missing` | | The base currency needs no rate (returns `None`). Direct: `amount × stored`, exact. Inverted: `amount ÷ stored`, one quotient |
| `RateBook.convert(amount, to, on) -> Amount \| Missing` | | Through the base currency: `amount × r_X ÷ r_Y`, one quotient. Never a direct X–Y pair (US6.1) |

## `domain/valuation.py` (new)

### Inputs (built by the application)

| Name | Fields | Rules |
| --- | --- | --- |
| `PriceUsed` | `close`, `currency`, `as_of`, `source`, `freshness` | The chosen `PriceCandidate`, with freshness from the application (R7) |
| `RateUsed` | `currency`, `as_of`, `source`, `direct`, `stored`, `freshness` | The chosen `RateQuote` with freshness. None for the base currency |
| `AccountPosition` | `account_id`, `state: PositionState` | One account's rebuilt position at the end of the valuation date |
| `HoldingInput` | `instrument: Identity`, `reference: ReferenceFields`, `positions: tuple[AccountPosition, ...]`, `price: PriceUsed \| Missing`, `rate: RateUsed \| Missing \| None` | One instrument with quantity > 0 over all accounts (REQ-001). `price` is `Missing(price_missing)` without a usable candidate. `rate` is None in the base currency, else `Missing(fx_rate_missing \| currency_not_configured)` without one |
| `ValuationInput` | `on: date`, `base: str`, `top_n: int`, `settings_hash: str`, `holdings: tuple[HoldingInput, ...]`, `cash: tuple[CashInput, ...]`, `income: IncomeInput` | Everything the domain needs, as values (constitution IV) |
| `CashInput` | `account_id`, `balance: CashBalance`, `base_value: Money`, `rate: RateUsed \| None` | The rebuilt cash at the end of the date, converted by the application with the `RateBook` |

### Results

| Name | Fields | Rules |
| --- | --- | --- |
| `AccountShare` | `account_id`, `quantity`, `value_base: Money` | The account split of a holding (US4.6) |
| `HoldingValue` | `instrument`, `reference`, `quantity`, `accounts: tuple[AccountShare, ...]`, `price: PriceUsed \| Missing`, `rate: RateUsed \| Missing \| None`, `value_trading: Money`, `value_base: Money`, `weight: Num`, `cost_trading: Money`, `cost_base: Money`, `unrealised: Money`, `unrealised_pct: Num`, `price_effect: Money`, `currency_effect: Money`, `stale: bool` | The spec's `HoldingValue` (`Holding` in the domain model). `value_trading = quantity × close`, exact. `value_base` is converted (R6). Costs are summed as in R11, and `cost_base` is `cost_settlement` only when it is in the base currency, else `Missing(cost_not_in_base)` (REQ-012). `unrealised = value_base − cost_base`, exact. The effects follow R4. Every figure is a number or `Missing`, never both. `stale` is set when the price or the rate is stale |
| `Coverage` | `left_out: int`, `stale: int` | Attached to each aggregate: how many holdings or amounts it leaves out, and how many of its values are stale (REQ-005, REQ-007) |
| `PortfolioValue` | `value: Money`, `coverage: Coverage` | The sum of the available `value_base`, exact (REQ-008). `incomplete` ⇔ `left_out > 0` |
| `CashLine` | `account_id`, `balance: Amount`, `value_base: Money`, `rate: RateUsed \| None` | Outside the portfolio value, the weights, the exposure and the concentration. A negative balance is shown as it is |
| `ExposureGroup` | `key: str` (`unknown` when the field is unset), `weight: Decimal`, `holdings: int` | The exact sum of the weights in the group |
| `Exposure` | `dimension` (`instrument`, `currency`, `sector`, `geography`), `groups`, `coverage` | The groups of one dimension sum to exactly the sum of the weights (R12). Order: descending weight, then key, `unknown` last |
| `Concentration` | `n` (the setting), `covered` (min(n, holdings)), `top_n_weight: Num`, `top: tuple[Identity, ...]`, `effective_holdings: Num`, `coverage` | R12. `top` is ordered by value, then by `identity_key` |
| `ReturnTotals` | `unrealised: Money`, `cost_base: Money`, `unrealised_pct: Num`, `price_effect: Money`, `currency_effect: Money`, each with its `Coverage` | Totals over the holdings that have the figure |
| `Valuation` | `on`, `base`, `settings_hash`, `holdings: tuple[HoldingValue, ...]`, `portfolio: PortfolioValue`, `cash: tuple[CashLine, ...]`, `returns: ReturnTotals`, `exposure: tuple[Exposure, ...]`, `concentration: Concentration \| Missing`, `income: IncomeSummary`, `unavailable: tuple[UnavailableItem, ...]`, `stale_values: int` | The spec's `Valuation`. Holdings are sorted by `identity_key`. Exposure and concentration are `Missing(no_portfolio_value)` when the portfolio value is 0 or below. Every list is sorted, so two runs are identical (US6.7) |
| `UnavailableItem` | `instrument: Identity \| None`, `figure` (`value`, `value_base`, `cost`, `unrealised`, `effects`, `cash`, `income`), `missing: Missing`, `currency: str \| None` | One entry per unavailable figure, for the "to fix" list (REQ-006) |

### Functions

| Function | Rules |
| --- | --- |
| `value_portfolio(inputs: ValuationInput) -> Valuation` | Runs in `localcontext(CONTEXT)`. Sums and products use `_EXACT`, quotients use `CONTEXT` (R2) |
| `display_weights(weights: Sequence[tuple[K, Decimal]], key) -> dict[K, Decimal]` | The largest-remainder rule (REQ-009, R13). Gives percentages with two decimals |
| `round_money(value) -> Decimal`, `round_percent(value) -> Decimal` | Half-even to two decimals. Display only |

## `domain/income.py` (new)

| Name | Fields | Rules |
| --- | --- | --- |
| `IncomeRow` | `account_id`, `kind` (`realised`, `dividend`, `tax_withheld`, `trading_fee`, `fee_row`), `instrument: Identity \| None`, `trade_date`, `amount: Amount \| Missing` | Built from one `Rebuild` and its entries by `income_rows(entries, rebuilt, on)` (R9, R10). The signs are already turned: costs are positive |
| `IncomeLine` | `instrument: Identity \| None`, `realised`, `dividends`, `tax_withheld`, `trading_fees`: each `Money` with its `Coverage`; `stale_rates: tuple[StaleRate, ...]` (per currency, the oldest stale rate that converted an amount of the line; `StaleRate` is `currency` and `as_of`); `net_dividends` is gross dividends less tax withheld | Per instrument, closed positions included (US3.7). `instrument = None` is the line `not linked to an instrument` |
| `IncomeSummary` | `lines: tuple[IncomeLine, ...]`, `fee_rows: Money` and its coverage, `totals: IncomeLine` | Totals in the base currency. Each amount is converted at its trade date's rate (`RateBook.to_base`), or left out and counted (US3.6) |
| `income_rows(entries, rebuilt, on) -> tuple[IncomeRow, ...]` | Uses `rebuilt.cash_only` to leave paired and unpaired cancelled trades out of the trading fees (R9) |

## Change to spec 015's `Rebuild`

| Field | Rules |
| --- | --- |
| `cash_only: frozenset[str]` (new, default empty) | The `dedup_key`s that the pairing pre-pass applied to cash only (spec 015 R6). Additive: no existing test or caller changes |

## Application values (`application/valuation.py`, new)

| Name | Fields | Rules |
| --- | --- | --- |
| `ValuationReader` (Protocol) | `instruments() -> Mapping[Identity, InstrumentInfo]`; `stored_prices(instrument_ids, on) -> Mapping[int, tuple[PricePoint, ...]]` (the unadjusted points on the newest date on or before `on`, per instrument); `snapshot_prices(broker) -> tuple[SnapshotPrice, ...]`; `base_rates(base, on) -> tuple[FxRate, ...]` | Reads only. One query each (R17) |
| `InstrumentInfo` | `id`, `name`, `mic`, `reference: ReferenceFields` | `name` is for the terminal only |
| `SnapshotPrice` | `instrument: Identity`, `close`, `currency`, `as_of`, `imported_at` | The last price of a linked holding row of the account's current snapshot |
| `ValuationConfig` | `base`, `currencies`, `fx_source`, `fx_calendar`, `calendars` (market to calendar), `routing`, `max_age`, `top_n`, `zone` | `from_settings(settings)`. Settings are passed in as values |
| `FixItem` (valuation) | `reason: ValuationReason`, `instrument`, `name`, `detail` (the price source, the pair, the rebuild's reason) | One per holding and reason, in `ValuationReason` order (R14) |
| `ValuationStatus` | `valuation: Valuation \| None`, `names`, `to_fix`, `reconciliation_flagged: int`, `empty: bool`, `failed: bool` | What `status` prints. `counts` gives the log fields (R15) |
| `valuation_status(rebuilds, reader, calendars, config, clock, flagged, settings_hash) -> ValuationStatus` | | Builds `ValuationInput` from the shared rebuilds (R8) and calls the domain |

## Domain model doc changes (`docs/architecture/domain-model.md`)

- `DailyPosition`: `market_value_base` is in the valuation's `HoldingValue.value_base`, for the valuation date only, not stored.
- `Holding`: as built (`HoldingValue`): price used, rate used, values, weight, costs, returns, effects, each a number or unavailable with a reason.
- New rows: `Valuation`, `IncomeSummary`, `Exposure`, `Concentration`.
