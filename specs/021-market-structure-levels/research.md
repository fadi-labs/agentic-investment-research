# Research: Market structure and technical levels

No item was left as NEEDS CLARIFICATION. These are the design decisions, found by reading the code of spec 013.

## R1. Where the code lives

- **Decision**: new `domain/structure.py` (pure functions) and `application/structure.py` (step, store port, status). `application/price_history.py` exposes its series reader as `read_series`.
- **Rationale**: `domain/technicals.py` and `price_history.py` are already about 650 to 700 lines.
- **Alternatives**: add to the technicals modules: rejected, two separate responsibilities.

## R2. Split events are cut at the as-of date

- **Decision**: structure adjusts the window itself with `split_adjust(points, events with ex_date <= D)`, D being the newest bar's date. It does not use the indicator step's adjusted bars.
- **Rationale**: REQ-009. The indicator step applies every event of the list, including one with a later ex-date, which changes past prices before the split happens.
- **Alternatives**: reuse the adjusted bars: rejected, it breaks US1 scenario 8.
- **Note**: indicator behaviour does not change (REQ-012).

## R3. Comparisons and percentages

- **Decision**: `Decimal` in the same fixed 34-digit context as the indicators. Tolerances are compared by multiplying (`|a - b| * 100 <= t * ref`), not by dividing.
- **Reference price**: the earlier swing for labels; the lowest price of the group for equality and zones; for "close beyond a level by more than t", that level (band top, band bottom or newest swing). The spec says "the earlier or lower price named"; the level is the price its rules name.

## R4. Series key and store-once

- **Decision**: SHA-256 over provider, adjustment, the split events applied, and date, close, high and low of each bar in the window. Unique on instrument, as-of date, kind, parameters key and series key; insert with `on conflict do nothing`.
- **Rationale**: REQ-012. Volume is not an input of any definition, so a volume revision adds nothing. Provider is included so that a change of routing is a new source series.
- **Alternatives**: reuse `series_key`: rejected, it hashes volume and not the provider.
- **Known limit**: if a series changes and later changes back, nothing is added, and the current result stays the one computed last (indicators behave the same).

## R5. Content as JSON

- **Decision**: one `structure_results` table; `content` is JSONB with prices as canonical decimal strings, built and read through typed domain values.
- **Rationale**: results are written once, read whole and never queried by their parts.
- **Alternatives**: child tables for swings, zones and touches: rejected, three more tables with no reader. A JSON number: rejected, it could be read as a float.

## R6. Parameters key

- **Decision**: canonical JSON of all eleven `technicals.structure` values, decimals normalised (`1.0` and `1` are the same).
- **Rationale**: REQ-011, REQ-012. `history_days` is not a parameter; its effect is in the series key.

## R7. Failures and order of the reasons

- **Decision**: the step runs after the indicator step, in its own `try`, and also catches per instrument, counting `failed` and logging the error type and place only.
- **Reason order**: `adjustment_off`, `splits_pending`, `no_history`, `insufficient_history`, `missing_high_low`; then `insufficient_swings` for the market state only.
- **As-of with no bars**: as the indicator step: the latest closed session of the market, else the closed day.

## R8. Staleness

- **Decision**: `status` uses `value_freshness` with the market's calendar and `policy.max_data_age_trading_days`, as prices do.

## R9. Reference values

- **Decision**: hand-worked synthetic fixtures in `tests/fixtures/synthetic/structure/`, each with its bars, its settings and the steps that give each expected value. No library computes these definitions, so no script is used.
