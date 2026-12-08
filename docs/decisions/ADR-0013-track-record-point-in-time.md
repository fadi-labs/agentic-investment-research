# ADR-0013: Track record and point-in-time data

- Status: Accepted (2026-12-05); amended by ADR-0018 (scores start at the first market close after the recommendation; benchmark prices are fetched in the update step)
- Context: The product's value depends on whether its recommendations are any good. Judging that by impression is unreliable, and a generic scheduled chat agent keeps no history to check itself against. Scoring every recommendation needs the price and benchmark at the moment it was made, and any later backtest (extension E8) needs to know exactly what was public at each moment. That history cannot be reconstructed afterwards, so it must be captured from the start.

## Decision

- **Store everything needed to score, at decision time.** Every recommendation keeps its category, trigger rule, agent versions and models, the instrument's price and the market benchmark's level at the as-of time (FR-074). Recommendations are immutable and never deleted.
- **Score in code at fixed horizons.** Default 5, 20 and 60 trading days; return, benchmark return, excess return, and hit or miss by the category rules in brd/02 (FR-075). "Insufficient evidence" is counted but not scored.
- **Compare with two baselines** (FR-076):
  - rules-only: the category the deterministic rules alone would give (a breach gives Review, but an `over_limit_existing` holding gives no category by itself, a drop flag gives Review, any other trigger gives Watch, no trigger gives No action; the exact table is fixed in the Phase 5 spec);
  - holding the benchmark (excess return zero).
- **Be honest about small numbers.** Every figure shows its number of cases and a bootstrap confidence interval; below `track_record.min_cases` it is shown as "too few cases" (FR-076).
- **Inform, never self-adjust.** The scorecard never changes settings, limits or recommendations automatically, and agents never see scores (no feedback gaming).
- **Point-in-time data from day one.** Every stored price, rate, filing, announcement and news item records when it became public (`published_at` or market close time) as well as when it was retrieved (FR-012). Benchmark prices are fetched daily like holdings.

## Alternatives considered

- **Score only the opportunity paper log:** already planned (FR-070 to FR-072), but it says nothing about the core of the product, the daily recommendations.
- **Let the model grade its own past recommendations:** not reproducible, and the model would be judging with hindsight.
- **Add timestamps later when backtesting starts:** the history before that point would be unusable.

## Consequences

- The first 60-day scores exist only about three months after daily use begins; early scorecards mostly show "too few cases".
- Scores depend on benchmark choice; the benchmark per market is a setting (`markets.benchmark_per_market`).
- A small amount of extra storage per item; no model cost.
- Extension E8 can replay the same rules on stored history and score them with the same code, so live and backtest results are comparable.
