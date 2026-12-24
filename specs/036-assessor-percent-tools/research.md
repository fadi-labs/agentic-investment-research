# Research: Assessor tools in percent

## R1 A separate tool set

**Decision**: `AssessorTools` with its own name list, apart from `ResearchTools`.
**Rationale**: the research agent must not get portfolio tools, and slice 5 chooses which set it offers.
**Alternatives**: adding five handlers to `HANDLERS` would give them to the research agent.

## R2 One assembly of inputs

**Decision**: make `simulation._inputs` public and use it for `get_exposure`, `check_policy` and `get_risk`. Trades call `simulate_sale_with_effect`, `simulate_purchase_with_effect`, or `policy.simulate_purchase` for `check_policy` with a weight. Current results come from `evaluate_policy`.
**Rationale**: `status` uses the same `policy_inputs`, so the figures agree (REQ-002).

## R3 From `weight_pct` to a trade

**Decision**: purchase amount = portfolio value × `weight_pct` / 100. Sale share = portfolio value × `weight_pct` / 100 / listing value. When `weight_pct` equals the listing's weight rounded half up to two decimals, the share is 1; so it is for a value above the exact weight and below the rounded one. A value above the rounded one is an error, even when it is below the exact weight. Every percentage of a result is rounded half up, so that the shown weight is the one compared. The argument is a JSON number, converted to `Decimal` from its text; booleans, text, NaN and infinity are refused.
**Rationale**: a shown weight must sell the whole holding (spec, edge cases).

## R4 Naming a listing

**Decision**: `isin` plus nullable `exchange`. With `exchange` null: the one held listing of the ISIN, else the one known listing, else `invalid_arguments` on `exchange`. `check_policy` without a weight returns the results of every listing of the ISIN.
**Rationale**: the services work on listings; a model knows ISINs.

## R5 Risk of an instrument not held

**Decision**: portfolio figures come from the held input only. The candidate's own measures and correlation to the portfolio come from a second `risk_result` with it added at value 0, from which only its row is read.
**Rationale**: adding it to the first run could shorten the aligned dates and change the portfolio figures.
**To verify by test**: a value of 0 is accepted, and the portfolio figures equal those of `status`.

## R6 Separate fields so narrowing can be by field

**Decision**: a policy value is `weight_pct` for a cap rule and `drop_pct` for the review rule, never a shared `pct`. The serializer leaves out what is turned off, and `enforce` refuses it if the serializer forgets.

| Turned off | Fields left out |
| --- | --- |
| `weights` | every `weight_pct` (holding, listing, exposure, policy result), `before_weight_pct`, `after_weight_pct`, `top_n_weight_pct`, `weight_left_out_pct`, `part_of_holding_pct` |
| `unrealised_gain_pct` | `unrealised_gain_pct`, `drop_pct` |

`part_of_holding_pct` is turned off with weights because the weight is the traded percentage divided by it. `purchase_price_per_share` and `days_held` change nothing: no tool returns either.

## R7 What a sale can still reveal with weights off

`simulate_sale` refuses a `weight_pct` above the holding's weight (spec, User Story 2). A model could narrow down a weight by trying values, within its tool-call limit. Policy statuses give bounds in the same way. No size or identity is revealed.
**Decision**: keep the spec's behaviour and record the limit in the threat model. The alternative, refusing `simulate_sale` while weights are not shared, needs a spec change.

## R8 No free text from policy results

**Decision**: return rule, status, reason code, values and as-of only. `note`, `to_fix`, `provenance`, review prices and dates are never read into a payload. A test asserts that every reason has the form of a code.

## R9 Result limit

**Decision**: `research_tools.max_holdings`, default 50, limits holding rows and the matrix, largest weight first, with `shortened` saying how many were left out. The matrix holds each pair once. With `weights` off, the rows kept, their listings and the pairs are written in ISIN and exchange order, so the order shows no size; the limit still keeps the largest.
**Rationale**: the existing limits are for bars, documents and text. The spec expected no new setting, but none of them fits.

## R10 Logs and spans

**Decision**: one `assessor_tool_call` log event with tool, outcome, count and refused path. No span is added here: the traced wrapper comes with the agent in slice 5.
