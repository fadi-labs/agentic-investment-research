# 02 Investment policy

All rules here are implemented as deterministic code (`domain/policy/investment_policy`), not as model instructions. **Every value below is a default setting** in `config/policy.yaml` (see 08-configuration.md); the user changes them without code changes.

## Horizons and sleeves

| Sleeve | Holdings | Horizon | Cap |
| --- | --- | --- | --- |
| Core | Broad ETFs and large companies | Long term (years) | None at sleeve level |
| Core stocks | Other individual stocks | Weeks to months | Single-stock cap applies |
| Opportunity | Short-term ideas targeting 6 to 10%+ within days to a week (default) | Days to a week | 15% of portfolio value (default) |

The opportunity sleeve is **paper-only** in the first release: ideas are logged and tracked, no real allocation is recommended until at least 8 to 12 weeks of paper results exist and the user switches `opportunity_sleeve_mode` to `live`.

## Limits

| Rule (setting) | Default | Applies to |
| --- | --- | --- |
| Max single stock weight (`max_single_stock_weight`) | 7% of portfolio value | Every individual stock |
| Max single ETF weight (`max_broad_etf_weight`, `max_narrow_etf_weight`) | None for broad, diversified ETFs; 15% for narrow/sector/thematic ETFs | ETFs |
| Opportunity sleeve (`opportunity_sleeve_cap`) | 15% of portfolio value | Sum of opportunity positions |
| Review flag (`review_drop_threshold`, `review_drop_basis`) | Drop of 10% | Core: from average purchase price (GAK). Opportunity: from highest close since entry |

### How the caps apply (`limit_scope`)

The setting `limit_scope` decides what the single-stock, ETF and opportunity-sleeve caps act on. The review flag is not affected.

| Value | New position (instrument not held) | Top-up of an existing holding | Existing holding above a cap |
| --- | --- | --- | --- |
| `new_positions` (default) | A suggestion that would start above its cap is downgraded to "Watch" with the reason | Allowed; an info note says when the holding is, or would end, above its cap | Shown as info ("above cap") in `status` and the report; no Review, no "Consider reducing" |
| `all_positions` | Downgraded to "Watch" with the reason | Downgraded to "Watch" if it would end above the cap | A breach: "Review" or "Consider reducing" |

A holding that grows above a cap through price gains is treated the same as any other existing holding above a cap.

For concentration and the single-stock and ETF position caps, listings with the same non-null ISIN count as one holding. The combined weight is checked against the applicable cap; if listings disagree on stock/ETF type or ETF kind, the strictest applicable configured cap governs and the disagreement is shown. Listing-level costs, returns, review flags and currency exposure remain separate.

## Style

Blended for diversification: quality, value, growth, momentum and event perspectives may all be used. Each perspective is reported separately with its evidence. No single opaque combined score.

## Recommendation categories

| Category | Meaning | Minimum evidence |
| --- | --- | --- |
| No action | Nothing material, or nothing actionable | Default outcome |
| Watch | Material but not yet actionable | One sourced event |
| Review | A rule fired (drop; concentration only with `limit_scope: all_positions`) and the user should look | The rule result |
| Consider buying | Attractive and fits the portfolio | Sourced thesis, critic passed, policy checks pass |
| Consider reducing | Thesis weakened, or a limit breached with `limit_scope: all_positions` | Sourced reason or rule breach |
| Insufficient evidence | Data missing, stale or conflicting | Explicit list of gaps |

"Consider buying" that the caps block under `limit_scope` (above) is downgraded to "Watch" with the reason shown.

Code decides the category (`domain/policy/recommendation.py`): the assessor only proposes one. A proposal that misses its minimum evidence is lowered, and when a rule fired (the review drop, or a cap breach under `all_positions`) a result of "No action" or "Watch" is raised to "Review" (spec 039). Stale data or a missing price gives "Insufficient evidence" whatever was proposed.

## How recommendations are scored (track record)

Each recommendation is scored at every horizon in `track_record.horizons` (default 5, 20 and 60 trading days) on its excess return: the instrument's return minus the market benchmark's return over the same days (FR-075). Both are measured from the instrument's first market close after the recommendation was made, so a move that had already happened never counts. A large move is an absolute excess return above `track_record.large_move_pct` (default 5%).

| Category | Counts as a hit when |
| --- | --- |
| Consider buying | Excess return is positive |
| Consider reducing | Excess return is negative |
| Watch | A large move followed (the item deserved attention) |
| Review | A large move followed, or the rule condition still holds at the horizon |
| No action | No large move followed |
| Insufficient evidence | Not scored; counted separately |

The scorecard is information for the investor. It never changes policy limits, settings or recommendations automatically.

Technical analysis (trend, momentum, volatility, relative strength, market structure, ranges and support/resistance) is one of these perspectives, shown on its own. **No recommendation rests on technical indicators, structure labels or price zones alone; they add context and timing to sourced fundamental or event evidence.**

## When the system must decline

- Price or FX data older than `max_data_age_trading_days` (default 1) for the instrument.
- Fewer than one independent source for a material claim.
- The critic rejects the research twice.
- The model or data budget for the run is exhausted.

## Boundary

Research and decision support for the investor running their own installation. No trade execution, no tax advice, no guarantees. Every report carries a short disclaimer.
