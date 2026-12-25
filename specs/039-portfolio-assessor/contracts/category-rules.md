# Contract: `decide_category`

Pure and deterministic. A **fired rule** is a current result for the instrument with `review_drop` = `warn`, or a cap = `breach`. An **applicable cap** is the instrument's position cap, plus the opportunity sleeve cap when its sleeve is `opportunity`. It is read from `after` when there is a proposed size, else from `current`.

Apply in this order.

1. `stale` or `price_missing` → `insufficient_evidence` (`stale_data` / `missing_data`). Stop.
2. Lower the proposal when its minimum is not met. "Fallback" is `watch` with a sourced event, else `no_action`.

| Proposed | Condition that fails | Result (reason) |
| --- | --- | --- |
| `consider_buying` | buy reason refs < `min_sources` | fallback (`no_sourced_reason`) |
| `consider_buying` | an applicable cap is `warn` or `breach` | `watch` (`cap_blocks_purchase`) |
| `consider_buying` | sleeve `opportunity` and mode `paper` | `watch` (`paper_sleeve`) |
| `consider_buying` | an applicable cap is `unavailable`, or none exists | `insufficient_evidence` (`cap_unavailable`) |
| `consider_reducing` | not held | fallback (`not_held`) |
| `consider_reducing` | no breach and reduce reason refs < `min_sources` | fallback (`no_sourced_reason`) |
| `review` | no fired rule | fallback (`no_fired_rule`) |
| `watch` | event refs < `min_sources` | `no_action` (`no_sourced_event`) |
| `insufficient_evidence` | none (the agent check needs a gap) | stays |
| `no_action` | none | stays |

When several conditions fail, every reason is listed and the lowest result wins: `insufficient_evidence`, then `no_action`, then `watch`.

3. A fired rule and a result of `no_action` or `watch` → `review` (`rule_fired`).

Notes: `above_cap` when an applicable cap is `over_limit_existing`; `cap_not_checked_for_size` when not held, no `after`, the proposal was `consider_buying` and no size was given; `review_drop_fired` when the review drop has fired and the category is `consider_buying`.

A given size that could not be simulated (the portfolio has no value) counts as an expected cap, so `cap_unavailable`.

The decision also holds the cap results that blocked the proposal (`blocking`, with `after_purchase`) and the stale values with their dates (`stale_data`), for the report.

Under `limit_scope: new_positions` a new position above its cap is `warn` in `after` and a top-up is `over_limit_existing`, so the table needs no scope of its own.
