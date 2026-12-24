# Contract: assessor tools

`AssessorTools.definitions()` returns five strict definitions. `AssessorTools.call(name, arguments)` returns a `ToolResult` or a `ToolError` and never raises, as in spec 026.

## Arguments

All listed fields are required; "nullable" ones may be null. No other field is allowed.

| Tool | Arguments | Result parts |
| --- | --- | --- |
| `get_exposure` | none | `exposure`, `holdings` |
| `check_policy` | `isin`, `exchange` (nullable), `weight_pct` (nullable) | `policy` |
| `get_risk` | `isin` (nullable), `exchange` (nullable) | `analytics` |
| `simulate_purchase` | `isin`, `exchange` (nullable), `weight_pct` | `simulation`, `analytics.before`, `analytics.after` |
| `simulate_sale` | `isin`, `exchange` (nullable), `weight_pct` | as above, and `journeys.journey_c` |

`weight_pct` is a percentage of the current portfolio value. `get_risk` with a null `isin` and a non-null `exchange` is `invalid_arguments`.

## Which policy results

- With a weight, or from a simulation: the results for the traded listing and the portfolio-wide ones, after buying or selling that much.
- Without a weight: the current results for every listing of the ISIN and the portfolio-wide ones. For an instrument not held, only the portfolio-wide ones.

## Errors

The codes of spec 026. No message repeats a value.

| Condition | Code | Argument |
| --- | --- | --- |
| Unknown name | `unknown_tool` | |
| Missing, extra, wrongly typed or out of range | `invalid_arguments` | the argument |
| Sale of more than the listing's weight | `invalid_arguments` | `weight_pct` |
| Sale of an instrument not held | `invalid_arguments` | `isin` |
| Listing ambiguous or not found | `invalid_arguments` | `exchange` |
| ISIN unknown to the app | `unknown_instrument` | `isin` |
| A read fails | `read_failed` | |
| A field outside the allowlist | `blocked_by_allowlist` | |

No portfolio value is not an error: the result carries `portfolio.unavailable.reason` = `no_portfolio_value`.
