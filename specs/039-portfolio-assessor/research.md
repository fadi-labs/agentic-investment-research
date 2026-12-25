# Research: Portfolio assessor and item report

Decisions made while reading the code on 2026-12-25. No open unknowns remain.

## R1. Where the category rules live

**Decision**: `domain/policy/recommendation.py`, one pure function `decide_category` ([contracts/category-rules.md](contracts/category-rules.md)).

**Rationale**: The architecture rule wants one function for current and simulated evaluation. Pure inputs make every rule testable without a model.

**Alternatives**: Inside the agent or the workflow step (mixes a business rule with sequencing). Inside `investment_policy.py` (already large, and it decides policy results, not categories).

## R2. Where the policy results come from

**Decision**: The application computes them itself for each item, with `portfolio_inputs`, `evaluate_policy` and, with a proposed size, the purchase simulation that the `simulate_purchase` tool uses. It never takes them from the model or from the model's tool calls.

**Rationale**: The rules and the report must not depend on what the model chose to call or on `privacy.share_with_models`.

**Note**: A missing price or rate for the instrument counts like a stale one ("Insufficient evidence"). It is older than any allowed age, and brd/02 names missing inputs there.

## R3. The assessor's input

**Decision**: Code builds it from the assessor tools themselves (`get_exposure`, `check_policy` without a size, and `simulate_purchase` when a size is given), and passes the research result as a second, marked and escaped message, as `critic_input` does for the critic. These calls are not the model's and do not count against `max_tool_calls`.

**Rationale**: One serializer and one allowlist. The model can copy the policy results it must return.

**Alternatives**: A second serializer for the prompt (a second place for a size to leak).

## R4. `policy_results[]` in the answer

**Decision**: The answer must list exactly the current results in its input (rule, ISIN, exchange, status, weight or drop %, limit %), in any order. `reason`, `stale` and `as_of` are not in the schema. Results after a proposed purchase are not copied.

**Rationale**: "Equal to the application's own" needs a defined set. The input defines it.

## R5. Checking figures in the assessor's texts

**Decision**: A new walker, `application/assessor/assessor_evidence.py`, turns assessor tool payloads into `ToolEvidence` (`*_pct` fields are percentages, betas and correlations plain, counts counts, dates dates). Research evidence is added, cut to the references the research claims and key metrics cite. `research_checks` gets a public `check_texts` that `check_figures` also uses, and a public forward-looking check over given texts.

**Rationale**: `collect_evidence` only walks the research payload shapes. Modules share public names only.

**Alternatives**: Allowing every figure the research tools returned (the assessor never saw the uncited ones).

## R6. What makes a claim a sourced event or reason

**Decision**: By the tool that returned its source: filings, announcements and news make an event; those and the fundamentals summary make a reason. The thesis for buying rests on claims cited by bull points; the reason for reducing on claims cited by bear points. Each needs `policy.min_sources_per_material_claim` distinct references. The trigger, price history, technicals and instrument identity never count.

**Rationale**: It gives "no recommendation on technicals alone" without a separate rule.

## R7. Workflow

**Decision**: One new executor, `assess`, between `decide` and `finish`; a new stage `assessor`. The step logic is in `orchestration/research_run/steps.py`. The superstep margin already covers one more step.

## R8. Proposed size

**Decision**: `ResearchItem.proposed_weight_pct: Decimal | None`, set by the caller. A value outside (0, 100] ends the item before any model call as `invalid_trigger` with the path `proposed_weight_pct`. The candidate listing is the profile's ISIN, market and currency.

## R9. Logging and stored names

**Decision**: `AgentName.PORTFOLIO_ASSESSOR`, span name `assessor`, a new field `category` with the six categories as its fixed list, `TracedTools` accepting assessor tool names, settings version 26. No migration: `agent_calls.agent` only checks the form of a name.

## R10. Live evaluations

**Decision**: Nothing to change. `evals live` is not built (Phase 3 slice 9 is in progress), so no live path calls the research run. Slice 9 of this phase adds the assessor to it. REQ-020's second sentence holds by absence; no code or flag is added for it.

## R11. Golden set

**Decision**: Existing accepted cases get an assessor answer and an expected category. About nine new cases, category `assessment`. The size limit in the test rises from 30 to 40. A new layer-1 check, `category_rules`. Answers stay hand-written (ADR-0023).

## R12. Cost

**Decision**: No new setting and no new limit. brd/06 gives 0.2 DKK for an item that needs new research. The build checks that this covers one assessor run (gpt-5-mini, `max_output_tokens` 4000: at most 0.008 USD of output per model request) and corrects the text if not. Triggered items are bounded by `models.run.max_research_items` from slice 8.
