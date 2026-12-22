# Data model: Policy checks and purchase simulation

All values below are immutable domain/application values calculated on demand. No table or migration is added. Money, quantities, weights, rates, and percentages use `Decimal`; the domain uses the existing 34-significant-digit working context. Existing terms from specs 010, 013, 015, and 016 retain their meanings.

## Policy configuration

### `InvestmentPolicy` (`domain/investment_policy.py`)

An immutable snapshot of effective policy settings passed into the domain.

| Field | Type | Rules |
| --- | --- | --- |
| `max_single_stock_weight` | `Decimal` | Fraction of portfolio value; compare exact weight |
| `max_broad_etf_weight` | `Decimal \| None` | `None` means no broad ETF cap |
| `max_narrow_etf_weight` | `Decimal` | Applies to narrow ETFs and ETFs with missing `etf_kind` |
| `opportunity_sleeve_cap` | `Decimal` | Applies to the aggregate opportunity sleeve |
| `opportunity_sleeve_mode` | configured mode | Carried from settings; does not change policy arithmetic |
| `review_drop_threshold` | `Decimal` | Inclusive threshold for review `warn` |
| `review_drop_basis` | immutable per-sleeve mapping | `purchase_price` or `recent_high` for `core`, `core_stock`, and `opportunity` |
| `max_data_age_trading_days` | `int` | Used by application freshness calculation |
| `limit_scope` | `new_positions \| all_positions` | Changes cap outcomes only, never review outcomes |
| `settings_hash`, `settings_version` | `str`, settings version type | Effective configuration provenance |

The settings adapter copies these values from validated settings. Research-only settings are excluded. This does not add a setting key or change the settings version.

## Evaluation inputs

### `PolicyEvaluationInput`

An in-memory bundle assembled by the application; it contains the same valuation date and settings snapshot throughout.

| Field | Type | Rules |
| --- | --- | --- |
| `on` | `date` | Valuation date |
| `base_currency` | `str` | Portfolio base currency |
| `policy` | `InvestmentPolicy` | Immutable effective policy |
| `valuation` | spec 016 `Valuation` | Valued subset, weights, price/rate used, freshness, and incomplete coverage |
| `positions` | ordered position evidence | Rebuilt positive-quantity positions and current open lots, with average cost and rebuild availability |
| `reference_fields` | per-identity reference values | Type, ETF kind, sleeve and existing resolution warnings; unknown fields are not guessed |
| `recent_high_inputs` | per-identity stored history evidence | Selected source, stored closes, session dates, newest split-list state/events, and as-of date; no provider call |

The domain receives values only. Database records, Pydantic settings, clocks, calendars, and file access stay outside it.

## Result values

### `ReviewBasis`

The evidence needed to reproduce a review-drop result.

| Field | Type | Rules |
| --- | --- | --- |
| `sleeve` | `str \| None` | Missing/conflicting sleeve makes dependent review unavailable |
| `basis` | `purchase_price \| recent_high \| None` | Selected from the effective per-sleeve policy |
| `basis_price`, `current_price` | `Decimal \| None` | Trading-currency prices, current-share basis; absent when unavailable |
| `threshold`, `drop` | `Decimal \| None` | Drop is `max(0, (B-C)/B)`; compare unrounded |
| `entry_date`, `basis_date`, `current_as_of` | `date \| None` | Entry/high/current evidence dates when applicable |
| `source`, `split_list_id` | `str \| None`, `int \| None` | Recent-high provider and selected stored split-list provenance |

For purchase-price review, the basis is the rebuilt average book cost per current share, including purchase fees, in the trading currency. For recent-high review, entry is the earliest original trade date among current open lots; use the maximum of the split-adjusted closes and current price from that entry through current price as-of, inclusive.

### `PolicyResult`

One deterministic rule result.

| Field | Type | Rules |
| --- | --- | --- |
| `rule` | `single_stock_cap \| broad_etf_cap \| narrow_etf_cap \| opportunity_sleeve_cap \| review_drop` | Rule identifier |
| `instrument` | `Identity \| None` | Present for position/review rules; absent for aggregate sleeve result |
| `value`, `limit` | `Decimal \| None` | Exact fractional value/limit; unavailable results have no value; no broad limit is `None` with `ok` |
| `status` | `ok \| warn \| breach \| over_limit_existing \| unavailable` | Calculated status is independent of staleness |
| `severity` | defined display severity | `over_limit_existing` is informational; `warn` is a flag; `breach` is a breach; `unavailable` is explicitly unavailable |
| `reason` | stable reason code \| `None` | E.g. `missing_type`, `no_sleeve`, `price_missing`, `cost_unavailable`, `invalid_basis`, `insufficient_history`, `history_incomplete`, `splits_pending` |
| `stale` | `bool` | True only when an input on which this result depends is stale |
| `provenance` | ordered input-source/as-of values | Caps retain numerator and shared-denominator price/rate inputs, each with its holding (`HoldingEvidence`); reviews retain own current price and basis inputs |
| `review_basis` | `ReviewBasis \| None` | Populated only for review rules |
| `note` | `str \| None` | Informational explanation such as a top-up allowed above cap; never recommendation wording |

Cap comparisons are strict (`value > limit`); review comparisons are inclusive (`drop >= threshold`). `limit_scope` changes cap statuses only. An existing over-cap result under `new_positions` is `over_limit_existing` with informational severity. A simulated new position over its position cap is `warn`; a top-up above cap is `over_limit_existing` with an allowed-with-info note; under `all_positions`, either is `breach`.

### `PolicyEvaluation`

| Field | Type | Rules |
| --- | --- | --- |
| `on` | `date` | Evaluation date |
| `settings_hash`, `settings_version` | `str`, settings version type | Same policy provenance |
| `results` | `tuple[PolicyResult, ...]` | Stable identity/rule order; one position cap and review per held instrument plus aggregate opportunity cap when non-empty |
| `incomplete`, `omitted_count` | `bool`, `int` | Retains spec 016 valuation coverage |
| `to_fix` | ordered missing-input summaries | Reasons and affected items for terminal display; no substituted figures |

Unknown type makes only the position cap unavailable. Missing/conflicting sleeve makes the affected review and aggregate opportunity result unavailable. Unvalued holdings retain an unavailable own-cap result with the underlying valuation reason. Other independent results remain present.

### `PurchaseSimulation`

| Field | Type | Rules |
| --- | --- | --- |
| `candidate` | `Identity` | Exact ISIN + exchange + currency identity; no cross-listing aggregation |
| `amount` | base-currency `Amount` | Must be finite and strictly positive; wrong currency is rejected before evaluation |
| `on` | `date` | Valuation date |
| `kind` | `new_position \| top_up` | Top-up iff rebuilt quantity for this exact identity is above zero |
| `before`, `after` | `PolicyEvaluation` | Complete current and simulated policy evaluations |

For available candidate value `V` and valued-subset portfolio `P`, simulation uses candidate after-value `V + A` and portfolio after-value `P + A`; other values stay unchanged. A missing top-up value remains unavailable. Weights and opportunity exposure are recomputed without display rounding. A top-up purchase-price review uses the valuation's execution price and rate and the spec's exact single-quotient formulas. A new position's review drop is zero when execution price is available; it remains unavailable when required price evidence is missing.

## Non-persistent state

No policy result, purchase simulation, transaction, position, lot, cash movement, order, recommendation, or provider answer is stored by this feature.
