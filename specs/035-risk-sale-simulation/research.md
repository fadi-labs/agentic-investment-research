# Research: Risk measures and sale simulation

No new dependency, setting, table or provider.

## R1. Where the arithmetic lives

- **Decision**: a new pure module `domain/risk.py` (series, alignment, measures, coverage, trade effect). `application/risk.py` reads stored data and chooses a close and a rate for each date.
- **Rationale**: ADR-0005; the same split as returns (spec 034).
- **Alternatives**: extending `domain/returns.py` (already 700 lines, different subject); numpy or pandas (floats, new dependency).

## R2. Numbers

- Decimal at the 34-digit `CONTEXT`; `CONTEXT.sqrt` for standard deviations.
- Volatility: sample standard deviation × √252 (`# not a setting` constant).
- Correlation is clamped to −1..1 against last-digit rounding. A variance of exactly 0 gives `no_variation`.

## R3. A holding's series

- Closes of one source only, the one that serves the instrument now (`current_source`, as returns and price history use). Holdings export prices are not history.
- Split-adjusted with that source's stored list (`split_adjust`), then converted with the newest rate on or before each date within `policy.max_data_age_trading_days`.
- The series starts at the first date that has both a close and a rate. After that: a session of the listing's calendar without a close is `history_incomplete`, a date without a fresh rate is `fx_rate_missing`, and both concern only gaps inside the newest `risk_window_days` returns. The series is then cut to those returns, so that no older, unchecked date reaches a comparison. A market without a configured calendar has no session check.
- Splits: the rules of returns apply to every date of the window (`splits_pending`, a missing or too old list, a list request that failed). They move from `application/returns.py` to a new public module `application/split_lists.py`, used by both (modules share only public names).
- Stale: the newest close is older than the freshness limit.

## R4. Alignment and window

- Aligned dates are the intersection of the dates of the series in one calculation, then returns between neighbours, then the newest `risk_window_days`. Each series is already cut to its window (R3), so markets with different holidays share fewer returns than the window, however long the stored history.
- Matrix: each pair has its own intersection. Portfolio: the intersection over covered holdings. Beta: with the benchmark. Fewer than `min_history_days` aligned returns: `insufficient_history` (`benchmark_history` for beta).
- `limited_by` names the covered holding with the fewest returns when the window is short because that holding is: with a full window on every series it names none.

## R5. Coverage

- Covered: the holding's own series has no gap and at least `min_history_days` returns. Weights are `value_base` over the covered total; weight left out is the uncovered share of the valued total. Unvalued holdings add the valuation's incomplete mark.
- Rest of the portfolio for X: covered holdings whose ISIN differs from X's (by identity when there is no ISIN).

## R6. Trade effect

- Both sides use one set of dates: the intersection over the covered series held before or after. So a full sale or a new candidate does not move the window between the two figures.
- Traded instrument not covered: after volatility and both correlations are unavailable with its reason.
- "Correlation to the portfolio" is against the whole portfolio of that side, the instrument included.
- A candidate that is not held is loaded as one more series. With no transactions at all no rate history is fetched (R9), so a foreign candidate reads `fx_rate_missing`.

## R7. Sale simulation

- **Decision**: build a changed `PolicyEvaluationInput` and call `evaluate_policy` again: values and weights after the sale; a sold-out holding removed; open lots reduced oldest first. Positions of a partial sale stay as they are, because the review basis is a cost per share, and scaling cost and quantity could move the last digit at exactly the threshold.
- **Rationale**: "existing holding" rules come for free (no `warn` on a cap, `limit_scope`, ISIN groups, sleeve cap), and nothing in the purchase simulation changes.
- **Alternatives**: a second rebuild with a made-up sell row (needs a fake transaction and rate); transforming results one by one as the purchase does (duplicate rules).
- **Finding**: `_Rebuilder._take` pops the oldest lots and scales the average book under both cost methods; `average_cost_trading` is always the average book. The spec was corrected.
- Code: `domain/sale_simulation.py`. `concentration_after_purchase` becomes `concentration_after_trade` (a signed amount; a group at 0 is dropped).

## R8. One place that builds policy inputs

`application/status_report._policy_status` assembles `PolicyEvaluationInput`. That assembly moves to `application/policy.py` (`policy_inputs`), used by `status` and both simulations, so current and simulated evaluation see the same data (architecture rule).

## R9. Exchange-rate history

- **Decision**: `history_start` returns the earlier of today's answer and the margin before the first session of a window of `max(technicals.history_days, analytics.risk_window_days + 1)` sessions of `providers.fx_calendar`.
- The request still starts on 1 January or continues from the last date fetched, so it reveals no transaction date (spec 034, REQ-002). Nothing is asked when there is no transaction, as today.
- One extra year request per currency at most.

## R10. Failure boundaries

- `status`: a `risk` section of its own, like returns; it shares the rebuilds and the valuation.
- Simulations: the policy result and the trade effect fail apart. A failed effect says so and keeps the policy results.
