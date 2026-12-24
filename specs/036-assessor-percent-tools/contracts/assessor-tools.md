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

## Which listing the result names

`instrument` is the listing of research R4: the one held listing that matches, else the one known one. `check_policy` without a weight covers every listing, so more than one match is not an error there: `instrument` is then the listing spec 026 would show (a listed one before a past one, then the oldest) among those that match `exchange`.

## Stale marks

`portfolio.stale` marks every result whose portfolio value rests on a stale price or rate. Exposure groups, listings, policy results, the risk rows and the two sides of a trade carry their own `stale`.

## Errors

The codes of spec 026. No message repeats a value.

| Condition | Code | Argument |
| --- | --- | --- |
| Unknown name | `unknown_tool` | |
| Missing, extra, wrongly typed or out of range | `invalid_arguments` | the argument |
| Sale of more than the listing's weight | `invalid_arguments` | `weight_pct` |
| Sale of an instrument not held | `invalid_arguments` | `isin` |
| Listing not found, or ambiguous (not for `check_policy` without a weight) | `invalid_arguments` | `exchange` |
| ISIN unknown to the app | `unknown_instrument` | `isin` |
| A read fails | `read_failed` | |
| A field outside the allowlist | `blocked_by_allowlist` | |

No portfolio value is not an error: the result carries `portfolio.unavailable.reason` = `no_portfolio_value`. A sale of a held listing that has no value, while other holdings give a portfolio value, is not an error either: it carries that listing's valuation reason there, such as `price_missing`, and nothing is simulated, because its weight cannot be turned into a share.

With `weights` off, holding rows, their listings, risk rows and correlation pairs are ordered by ISIN and exchange, not by weight. A result limit keeps the same holdings either way.
