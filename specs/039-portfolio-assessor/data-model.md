# Data model: Portfolio assessor and item report

All in memory. Nothing new is stored; `agent_calls` records the calls as for the other agents.

## Assessment (`agents/portfolio_assessor/schema.py`, strict)

See [contracts/assessment.md](contracts/assessment.md).

## Domain (`domain/policy/recommendation.py`)

- `Category`: `no_action`, `watch`, `review`, `consider_buying`, `consider_reducing`, `insufficient_evidence`.
- `CategoryReason`: `stale_data`, `missing_data`, `cap_blocks_purchase`, `cap_unavailable`, `paper_sleeve`, `no_sourced_reason`, `no_sourced_event`, `no_fired_rule`, `not_held`, `rule_fired`.
- `CategoryNote`: `above_cap`, `cap_not_checked_for_size`, `review_drop_fired`.
- `StaleData`: `name` (`price` or `exchange rate`) and `as_of`.
- `CategoryInputs`: `proposed`; `held`; `sleeve`; `current: PolicyEvaluation`; `after: PolicyEvaluation | None` (with a proposed size); `listing: Identity`; `stale`; `price_missing`; `event_refs`, `buy_reason_refs`, `reduce_reason_refs` (sets of references); `min_sources`; `opportunity_mode`; `has_gap`; `size_given`; `stale_data`.
- `CategoryDecision`: `proposed`, `category`, `reasons`, `notes`, `rules: tuple[PolicyRule, ...]` (the fired or blocking rules), `blocking: tuple[PolicyResult, ...]` (the cap results that blocked the proposal), `after_purchase`, `stale_data`.

## Application (`application/assessor/assessment_context.py`)

- `AssessmentContext`: listing, held, sleeve, current and after `PolicyEvaluation`, stale, price_missing, the as-of date, the input payload and its evidence, `size_given` and `stale_data`.
- `AssessmentContextReader.context(profile, proposed_weight_pct)`: builds it from the database. A failed read raises and ends the item as `workflow_failed`.

## Item results (`domain/research/item_results.py`)

- `Stage` gains `ASSESSOR`.
- `ItemAccepted` gains `assessment` (hidden from `repr`), `decision: CategoryDecision`, `policy_results: tuple[PolicyResult, ...]` (hidden from `repr`) and `assessed_on: date`.
- `ItemInsufficient` and `ItemBlocked` are unchanged; a report shows them as "Insufficient evidence" or "Blocked by safety filter".

## Research item (`orchestration/research_run/steps.py`)

- `ResearchItem.proposed_weight_pct: Decimal | None`, default `None`. Set by code. Above 0 and at most 100, else the item ends before any model call as `invalid_trigger` (research R8).

## Reasons (`domain/research/research.py`)

`Reason` gains `policy_mismatch`. Other assessor failures reuse the existing reasons with the field path.

## Item states

```text
research -> critic -> (send back) ... -> accept -> assess -> finish
any end that is not an accept -> finish
assess: assessed | insufficient | blocked -> finish
```
