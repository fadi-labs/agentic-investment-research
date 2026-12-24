# Data model: Assessor tools in percent

Nothing is stored. These are the shapes of a result. Percentages, betas and correlations are text with two decimals, because the allowlist refuses floats and decimals.

## Envelope

`tool`, `generated_at`, `as_of` (valuation date), `instrument` (when one was named, as in spec 026), `portfolio`, `journeys`, `notes`, `shortened`.

## `portfolio`

| Field | Content |
| --- | --- |
| `incomplete`, `omitted_count` | the valuation's marks |
| `unavailable` | `reason`, when nothing can be measured |
| `exposure.by_currency`, `by_sector`, `by_region` | `name`, `weight_pct` |
| `holdings[]` | `isin`, `name` (escaped), `sector`, `weight_pct` (all listings of the ISIN), `listings[]` |
| `holdings[].listings[]` | `exchange`, `currency`, `held`, `sleeve`, `weight_pct`, `unrealised_gain_pct`, `as_of`, `stale`, `reason` |
| `policy.results[]` | `rule`, `isin`, `exchange`, `status`, `weight_pct` or `drop_pct`, `limit_pct`, `reason`, `stale`, `as_of` |
| `simulation` | `kind`, `before`, `after` (each: policy results and `before_weight_pct` or `after_weight_pct`) |
| `analytics` | `top_n`, `top_n_weight_pct`, `effective_holdings`, `volatility_pct`, `max_drawdown_pct`, `betas[]`, `weight_left_out_pct`, `left_out[]`, window (`returns_used`, `window_asked`, `first`, `last`), `stale`, `holdings[]`, `correlations[]` |
| `analytics.before`, `analytics.after` | `volatility_pct`, `to_portfolio`, `top_n_weight_pct`, `effective_holdings`, `weight_left_out_pct`, `stale` |
| `analytics.failed` | true when the trade effect could not be worked out |

A figure is either its value or `unavailable` with the reason code of spec 035, never both.

## `journeys.journey_c` (sale only)

`part_of_holding_pct`, `part_of_portfolio_pct`.

## Validation

- `isin`: a valid ISIN. `exchange`: null or a four-character market code.
- `weight_pct`: a finite number above 0 and at most 100; for a sale at most the listing's weight (R3).

## Allowlist

The fields above are added under the existing `portfolio` and `journeys` groups. Identity, position and analytics fields are brd/09 categories. `as_of`, `stale`, `reason`, `incomplete`, `omitted_count`, `left_out`, the window fields and `failed` are result metadata that brd/09 will name. The narrowing paths of research R6 cover the new nested paths.
