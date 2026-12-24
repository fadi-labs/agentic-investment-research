# Data model: Assessor tools in percent

Nothing is stored. These are the shapes of a result. Percentages, betas and correlations are text with two decimals, because the allowlist refuses floats and decimals.

## Envelope

`tool`, `generated_at`, `as_of` (valuation date), `instrument` (when one was named, as in spec 026), `portfolio`, `journeys`, `notes`, `shortened`.

## `portfolio`

| Field | Content |
| --- | --- |
| `incomplete`, `omitted_count` | the valuation's marks |
| `stale` | true when a price or rate behind the portfolio value is stale, also that of a holding cut from the result: every weight depends on it |
| `unavailable` | `reason`, when nothing can be measured |
| `exposure.by_currency`, `by_sector`, `by_region` | `name`, `weight_pct`, `stale` (a holding of the group is stale) |
| `holdings[]` | `isin`, `name` (escaped), `sector`, `weight_pct` (all listings of the ISIN), `listings[]` |
| `holdings[].listings[]` | `exchange`, `currency`, `held`, `sleeve`, `weight_pct`, `unrealised_gain_pct`, `as_of`, `stale`, `reason` |
| `policy.results[]` | `rule`, `isin`, `exchange`, `status`, `weight_pct` or `drop_pct`, `limit_pct`, `reason`, `stale`, `as_of` |
| `simulation` | `kind`, `before`, `after` (each: policy results and `before_weight_pct` or `after_weight_pct`) |
| `analytics` | `top_n`, `top_n_weight_pct`, `effective_holdings`, `volatility_pct`, `max_drawdown_pct`, `betas[]`, `weight_left_out_pct`, `left_out[]`, window (`returns_used`, `window_asked`, `first`, `last`), `stale`, `holdings[]`, `correlations[]` |
| `analytics.before`, `analytics.after` | `volatility_pct`, `to_portfolio`, `top_n_weight_pct`, `effective_holdings`, `weight_left_out_pct`, `stale` |
| `analytics.failed` | true when the trade effect could not be worked out |

`analytics.stale`, and `before.stale` and `after.stale` of a trade, are true when a return series behind the risk figures, or a value behind `top_n_weight_pct` and `effective_holdings`, is stale. No policy result of an assessor tool has `name` or `pct`.

A figure is either its value or `unavailable` with the reason code of spec 035, never both: the field is left out, and the object that would hold it names it under `unavailable`, as `{"unavailable": {"volatility_pct": "insufficient_history"}}`.

The rows of `analytics` are:

| Field | Content |
| --- | --- |
| `betas[]` | `exchange`, `beta`, `window` |
| `left_out[]` | `isin`, `exchange`, `reason` |
| `holdings[]` | `isin`, `exchange`, `volatility_pct`, `max_drawdown_pct`, `beta`, `to_rest` (correlation to the rest of the portfolio), `window`, `stale` |
| `correlations[]` | `first` and `second` (`isin`, `exchange`), `value`, `returns_used` |

With a named instrument, `holdings[]` holds its row only and there is no `correlations[]`.

## `journeys.journey_c` (sale only)

`part_of_holding_pct`, `part_of_portfolio_pct`.

## Validation

- `isin`: a valid ISIN. `exchange`: null or a four-character market code.
- `weight_pct`: a finite number above 0 and at most 100; for a sale at most the listing's weight (R3).

## Allowlist

The fields above are added under the existing `portfolio` and `journeys` groups. Identity, position and analytics fields are brd/09 categories. `as_of`, `stale`, `reason`, `incomplete`, `omitted_count`, `left_out`, the window fields and `failed` are result metadata that brd/09 will name. The narrowing paths of research R6 cover the new nested paths.
