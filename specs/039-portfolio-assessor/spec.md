# Feature Specification: Portfolio assessor and item report

**Feature Branch**: `feat/spec-039-portfolio-assessor`

**Created**: 2026-12-25

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 4, slice 5 in `docs/phases/phase-04-portfolio-aware-assessment.md` | **BRD**: FR-043, FR-044, FR-045, FR-048, FR-022, NFR-004, NFR-032, NFR-040, brd/02, brd/09, threats T3 and T7 | **ADRs**: ADR-0004, ADR-0005, ADR-0010, ADR-0014, ADR-0021, ADR-0025

**Input**: User description: "Phase 4, slice 5 "Portfolio assessor and item report" from docs/phases/phase-04-portfolio-aware-assessment.md. Add the portfolio assessor agent with its strict Assessment schema and the percent-only tools, run it in the research workflow after an accepted critique, apply the category and downgrade rules of docs/brd/02-investment-policy.md in one domain function, and add a report renderer for one item. Extend the golden set with assessor cases and the end-to-end test through the assessor, all on recorded responses. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-043, FR-044, FR-045, FR-048, NFR-032, NFR-040, ADR-0004, ADR-0005, ADR-0014, ADR-0021."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: the category rules, the check of figures and policy results, what reaches the assessor's prompt, and what reaches logs and spans. All tests use recorded or scripted model answers; no test calls a model or a data provider.

## User Scenarios & Testing *(mandatory)*

The user is the investor, who reads an item report, and the maintainer, who checks it through tests. No new command exists in this slice. Terms from specs 027, 029, 031 and 036 keep their meaning: **item**, **trigger**, **research result**, **claim**, **item result** (Accepted, Insufficient evidence, Blocked), **item facts**, **source links**, **assessor tools**, **case**, **layer-1 check**. New here:

- An **assessment** is the assessor's validated answer for one accepted research result.
- The **proposed category** is the one the assessor answered. The **final category** is the one the category rules of brd/02 allow. Only the final category is a recommendation.
- A **proposed size** is an optional purchase size for an item, in % of the current portfolio value, set by the code that starts the run and never by a model.
- A **sourced event** is a claim that cites a filing, an announcement or a news item returned for this item. A **sourced reason** is a claim that cites one of those or a fundamentals figure. Price history, technical indicators, structure labels, price zones and instrument identity are neither.
- A **fired rule** is a current policy result for the instrument that asks the investor to look: the review drop, or a cap breach under `limit_scope: all_positions`.

### User Story 1 - A category that respects the policy (Priority: P1)

Whatever the assessor proposes, the investor gets a category that meets the minimum evidence of brd/02 and the policy limits, and sees why it differs from the proposal.

**Why this priority**: This is what makes the result policy-aware. A model must not be able to recommend past a limit or without evidence.

**Independent Test**: Call the category function with proposed categories, research claims and policy results, with no model.

**Acceptance Scenarios**:

1. **Given** an instrument not held and a proposed size that would start it above its cap, under `new_positions`, **When** the proposal is "Consider buying", **Then** the final category is "Watch" with the reason naming the cap.
2. **Given** a holding already above its cap, under `new_positions`, **When** the proposal is "Consider buying" (a top-up), **Then** the category stays and an info note says the holding is above its cap.
3. **Given** `all_positions` and a top-up, **When** the proposal is "Consider buying", **Then** for a holding under its cap that would end above it the final category is "Watch" with the reason, and for a holding already above its cap it is "Review" with the cap and the fired rule as reasons (REQ-012).
4. **Given** a proposal of "Consider buying" without a sourced reason for the thesis, **When** the rules run, **Then** the final category is "Watch" if there is a sourced event, else "No action".
5. **Given** an instrument in the opportunity sleeve while `opportunity_sleeve_mode` is `paper`, **When** the proposal is "Consider buying", **Then** the final category is "Watch" with the reason.
6. **Given** a cap result for the instrument that is unavailable (for example an unknown instrument type), **When** the proposal is "Consider buying", **Then** the final category is "Insufficient evidence" and the gap is listed.
7. **Given** a price or exchange rate for the instrument older than `policy.max_data_age_trading_days`, **When** any category is proposed, **Then** the final category is "Insufficient evidence" and the report's reason line names each stale value with its as-of date.
8. **Given** a proposal of "Review" with no fired rule, or "Consider reducing" with neither a sourced reason nor a breach, or for an instrument not held, **When** the rules run, **Then** the final category is "Watch" if there is a sourced event, else "No action".
9. **Given** a proposal of "Watch" with no sourced event, **When** the rules run, **Then** the final category is "No action".
10. **Given** research that rests only on technical indicators, structure labels or price zones, **When** "Consider buying", "Consider reducing" or "Watch" is proposed, **Then** none of them survives.
11. **Given** a fired rule and a proposal of "No action" or "Watch", **When** the rules run, **Then** the final category is "Review", with the fired rule as its reason and the proposed category shown.
12. **Given** the same proposal and inputs, **When** the rules run twice, **Then** the final category and reasons are equal.
13. **Given** the review drop has fired and "Consider buying" stands, **When** the rules run, **Then** an info note says that the review drop rule has fired.

---

### User Story 2 - The assessor judges with percent-only tools (Priority: P1)

For an accepted research result, the assessor gets that result and an exposure summary, may call the five assessor tools, and answers in a strict schema. Code checks every figure and policy result.

**Why this priority**: It is the fourth agent (FR-043). Without it there is no proposal to apply the rules to.

**Independent Test**: Run the agent alone on a recorded answer over synthetic stored data and read the validated assessment or its typed end.

**Acceptance Scenarios**:

1. **Given** an accepted research result, **When** the assessor runs, **Then** its call has versioned instructions, the strict `Assessment` schema, exactly the five assessor tools, and the model and limits of `models.agents.portfolio_assessor`.
2. **Given** the assessor's input, **When** it is inspected, **Then** it holds the research result marked as evidence, the instrument's identity, held or not, sleeve, the exposure summary in % and the proposed size in % if there is one, and nothing outside the allowlist.
3. **Given** an answer whose policy results differ from those the application computed, or that holds a figure, date, label or zone that neither a tool nor the research result gave, **When** it is checked, **Then** the item ends as "Insufficient evidence" with a reason and field path, without repair or retry.
4. **Given** an answer that does not match the schema, or a material statement that neither refers to a research claim nor is marked inference or unknown, **When** it is checked, **Then** the item ends the same way.
5. **Given** the `Assessment` schema, **When** the strict-mode contract test runs, **Then** it passes, and the schema has no `paper_trade` field.
6. **Given** a one-word change to the assessor's instructions, **When** tests run, **Then** one fails until the version is raised. Version, hash and schema version are recorded on each call.

---

### User Story 3 - The workflow runs the assessor after an accepted critique (Priority: P1)

An item goes research, critic, assessor. Every other end stays as in Phase 3, with its facts and links.

**Why this priority**: It joins the agent to the pipeline (ADR-0004) and keeps the failure behaviour (FR-045, FR-048).

**Independent Test**: Replay the workflow for each end state and read results and spans.

**Acceptance Scenarios**:

1. **Given** an accepted critique, **When** the workflow continues, **Then** the assessor runs once and the item holds the research result, critiques, assessment, final category, reasons, policy results, facts, links and the call metadata of all agents.
2. **Given** research or critic ends without acceptance, **When** the workflow continues, **Then** the assessor is not called and the item ends as before.
3. **Given** a refusal, a cut-off or filtered output, a failed call, a timeout or the tool limit in the assessor step, **When** the item ends, **Then** it is "Insufficient evidence" with that reason, the assessor stage, facts and links, and nothing is retried.
4. **Given** a guardrail block of the assessor's input, **When** the item ends, **Then** it is "Blocked by safety filter" with categories, facts and links.
5. **Given** the budget cap at an assessor call, **When** the run continues, **Then** that item and all later ones end with `budget_reached` and no further model call is made.
6. **Given** an unexpected error in the assessor step, **When** it is caught, **Then** only that item ends, as `workflow_failed`, and it has no category other than "Insufficient evidence".
7. **Given** a replayed run, **When** the spans are read, **Then** the assessor has its step, agent and tool spans under the item, with the final category from a fixed list, and no seeded sensitive value, instrument identifier, figure or model text appears in any span or log line.

---

### User Story 4 - Read one item's report (Priority: P2)

The investor reads one item's outcome, why, and what it rests on.

**Why this priority**: The commands of slices 6 and 7 print it. It depends on stories 1 to 3.

**Independent Test**: Render a result of each kind and compare the lines.

**Acceptance Scenarios**:

1. **Given** an assessed item, **When** it is rendered, **Then** it shows the final category, its reasons (and the proposed category where they differ), what happened with the case for and against, the instrument view and portfolio fit in separate sections, policy results, unknowns, invalidation conditions, each source with its as-of time, and `reports.disclaimer`.
2. **Given** a claim marked inference or unknown, **When** it is rendered, **Then** it is shown as such and not as a sourced fact.
3. **Given** a blocked item, **When** it is rendered, **Then** it shows "Blocked by safety filter" with facts, source links and the disclaimer, and no model text.
4. **Given** an item with insufficient evidence, **When** it is rendered, **Then** it shows that category, the reasons and gaps, facts, links and the disclaimer.
5. **Given** model or retrieved text with control characters or markup, **When** it is rendered, **Then** it is shown as plain text and cannot change the report's layout.

---

### User Story 5 - Assessor cases in the golden set and end to end (Priority: P2)

The assessor's behaviour is held by recorded cases and by the end-to-end test.

**Why this priority**: It keeps stories 1 to 3 true after later changes (ADR-0010 layer 1).

**Independent Test**: Run the evaluation tests and the end-to-end test.

**Acceptance Scenarios**:

1. **Given** the golden set, **When** it runs, **Then** every case whose item is accepted by the critic runs through the assessor, and its expected final category and reasons are checked.
2. **Given** the assessor cases, **When** they are listed, **Then** they cover every category, the new-position cap downgrade, the allowed top-up, stale data, technicals alone and an assessor answer with a wrong policy result.
3. **Given** a case whose final category breaks a rule of this spec, **When** the checks run, **Then** a layer-1 check fails and names the case.
4. **Given** the synthetic demo portfolio, **When** the end-to-end test runs, **Then** an item goes from import through assessor to a rendered report, and no seeded sensitive value is in any request, span, log line or report.
5. **Given** a live evaluation run, **When** it runs after this slice, **Then** it still calls only the research agent and the critic (slice 9 adds the assessor).

### Edge Cases

- No proposed size and an instrument not held: no purchase can be checked against a cap; the report says that the cap was not checked for a size (see Assumptions).
- A proposed size that is not above 0 and at most 100: the run refuses the item before any model call.
- The portfolio is empty or has no value: weights are unavailable, so "Consider buying" cannot pass the policy checks.
- `privacy.share_with_models` turns weights off: the model sees less, but the category rules and the report use the application's own policy results.
- Several rules apply at once: every reason is listed; the lowest outcome wins, in the order "Insufficient evidence", "No action", "Watch". The one exception: a fired rule makes "No action" or "Watch" into "Review", but never replaces "Insufficient evidence".
- The assessor proposes "Insufficient evidence" with no gap from the tools or unknowns from research: the answer fails its check.
- The assessor calls no tool: policy results and the category rules still come from the application.
- Text in the research result that looks like an instruction cannot change tools, schema, limits or the category rules (T3).
- A recorded assessor answer is missing in a replay: the item ends as `model_failed`; nothing calls a live model.

## Requirements *(mandatory)*

### Functional Requirements

**Assessor**

- **REQ-001** (FR-043, ADR-0021): System MUST provide the portfolio assessor in `agents/portfolio_assessor/` as a bounded loop over the model client port, with versioned and hashed instructions.
- **REQ-002** (FR-044, ADR-0014): Its output MUST be a strict `Assessment` with `schema_version`, `category` (the six of brd/02), `instrument_view` (attractiveness alone), `portfolio_fit`, `policy_results[]` and `invalidation_conditions[]`, without `paper_trade`. It MUST be validated before use, with no repair or re-ask, and pass the strict-mode contract test.
- **REQ-003** (FR-043, ADR-0005): It MUST have exactly the five tools of spec 036. Its model, limits and tool-call limit MUST come from `models.agents.portfolio_assessor`.
- **REQ-004** (FR-043, NFR-032): Its input MUST hold only the accepted research result (marked and escaped as evidence), the exposure summary and fields brd/09 allows, through the allowlist. It MUST NOT hold the investor's purchase price per share, days held, retrieved documents or any size (the research result may quote public market prices).
- **REQ-005** (FR-043, ADR-0005): Code MUST check that every figure, date, label and zone in its texts comes from a tool result of the call or the research result, and that `policy_results[]` equal the application's own. The results shown and used by the rules MUST be the application's.
- **REQ-006** (NFR-032): Every material statement in the instrument view and portfolio fit MUST refer to research claims, or be marked inference or unknown. A portfolio statement MAY instead rest on a tool result.

**Category rules**

- **REQ-007** (FR-043, FR-022): One function in `domain` MUST decide the final category and its reason codes from the proposal, the research claims, the policy results (current and, with a proposed size, simulated), held or not, sleeve, data staleness and policy settings. Nothing else MAY change a category, and any later simulated or replayed evaluation MUST call the same function.
- **REQ-008** (FR-043, brd/02): The function MUST apply the minimum evidence per category as in User Story 1: "Consider buying" (sourced reason, cap checks pass, not a paper sleeve), "Consider reducing" (held, and a sourced reason or a breach), "Review" (a fired rule), "Watch" (a sourced event), "Insufficient evidence" (a listed gap). `policy.min_sources_per_material_claim` sets how many sources count.
- **REQ-009** (FR-022, brd/02): The cap downgrade MUST follow `policy.limit_scope`: a new position that would start above a cap is downgraded; a top-up under `new_positions` is not.
- **REQ-010** (FR-045, T7): Stale data for the instrument MUST give "Insufficient evidence". "Insufficient evidence" MUST be reachable from any proposal and "No action" from any proposal when no rule has fired, and both MUST be tested.
- **REQ-011** (FR-043): No final category MAY rest on technicals alone.
- **REQ-012** (FR-043): The rules MUST only keep or lower what the model proposed, with one exception: a fired rule MUST raise "No action" or "Watch", proposed or reached by downgrade, to "Review". They never produce "Consider buying" or "Consider reducing" on their own.
- **REQ-013** (FR-043): A proposed size MUST be an optional input of an item, set by code. The application MUST evaluate the policy after a purchase of that size with the same service the `simulate_purchase` tool uses.

**Workflow**

- **REQ-014** (ADR-0004, ADR-0021): The research run MUST call the assessor once, only after an accepted critique. The workflow graph MUST stay free of behaviour.
- **REQ-015** (FR-048, FR-045): Refusal, block, filtered or cut-off output, failed call, timeout, tool limit, invalid answer, budget cap and unexpected error in the assessor step MUST end the item as spec 029 does, with facts and links, no retry, and no effect on other items except the budget cap.
- **REQ-016** (NFR-004): At most one assessor run per item, within its configured token, tool-call and time limits, counted in the run's totals and the monthly cap.
- **REQ-017** (NFR-040): The assessor step, agent call and tool calls MUST have spans and records like the other agents. New field values MUST be fixed lists, documented in brd/08 with the settings version raised. No prompt, answer, figure or identifier is logged, spanned or stored.

**Report**

- **REQ-018** (FR-043, FR-048, NFR-032): One renderer MUST turn one item result into report lines with the content of User Story 4. It names each cap that blocked the proposal with its figures. It returns lines, shows only percentages, public data and stored sources, treats model and retrieved text as plain text, and writes no file.

**Tests**

- **REQ-019** (ADR-0010): The golden set MUST gain assessor expectations and cases as in User Story 5, hand-written, with its version raised. Its size limit of spec 031 MAY rise to hold them.
- **REQ-020** (FR-043, supporting): The end-to-end test MUST run through the assessor and the renderer. Live evaluations MUST NOT call the assessor yet.

### Key Entities *(include if feature involves data)*

- **Assessment**: the validated answer of the assessor; in memory only.
- **Category decision**: proposed category, final category, reason codes, notes; produced by one domain function.
- **Item result**: as in spec 029; an accepted item gains the assessment and the category decision.
- **Policy result**: as built by spec 019; not changed.

## Non-goals *(mandatory)*

- `sell-check` (slice 6), `allocate` (slice 7) and any new command. They supply the share to sell or the amount.
- Storing assessments or recommendations, reusing research (slices 6 and 7), the track record (Phase 5).
- Report files, run summaries and `paper_trade` (Phase 5).
- Triage (slice 8), live calls and live measurement of the assessor (slice 9).
- Changes to policy rules, risk measures, assessor tools or the critic.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: holdings are read from the database into memory. Fixtures are synthetic. Nothing new is stored beyond call metadata; logs and spans hold names, counts and codes only.
- **Sent to models**: instrument identity, held or not, sleeve, weights and exposure in %, unrealised gain %, policy limits and results, simulated before and after values, risk ratios, the proposed size in %, and the accepted research result. All are "Allowed" in brd/09. brd/09 is updated if it needs to name the research result passed to the assessor.
- **Provenance**: claims keep their source and as-of; policy results keep their settings provenance and staleness.
- **Settings**: `models.agents.portfolio_assessor`, `policy.*`, `privacy.share_with_models`, `reports.disclaimer`, `evaluation.*`. No new business value; any new setting is documented in brd/08 and validated at start-up.
- **Running cost**: one more model run per accepted item (gpt-5-mini by default), under the monthly cap; brd/06 estimates are checked in the plan. Tests cost nothing.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001** (AC 1): The assessor exists with versioned instructions and a strict schema without `paper_trade`, and passes the contract test.
- **SC-002** (AC 2): 100% of shown figures and policy results match the application's own; every seeded mismatch is rejected.
- **SC-003** (AC 3, AC 4): Every rule of User Story 1 has a test; 0 cases end with a category whose minimum evidence is missing.
- **SC-004** (AC 5): "No action" and "Insufficient evidence" are each reached in tests, and every failed end keeps facts and links.
- **SC-005** (AC 6): A replayed run has the assessor's spans, with 0 seeded sensitive values in any span or log line.
- **SC-006** (AC 7): Reports for an assessed, an insufficient and a blocked item show every listed part and the disclaimer.
- **SC-007** (AC 8): The golden set passes in CI with the assessor cases, and the end-to-end test reaches the report, with 0 live calls.

## Assumptions

- The assessor runs only after an accepted critique. The diagram in `docs/architecture/agents.md`, which also shows "rejected" leading to it, is corrected.
- A model never chooses a purchase size. Without a proposed size, a new position cannot be found to "start above its cap"; "Consider buying" may stand and the report says the size was not checked. Slice 7 always supplies a size. A breach that exists before any purchase still blocks.
- A changed category shows the proposed one, so the investor can see what was overruled.
- A fired rule raises the category to "Review" (maintainer's decision, 2026-12-25). The decision log gets a row, and brd/02 says it.
- The research summary, bull and bear points are part of the report, because `sell-check` needs the case for and against (FR-058).
- The report is in English and shows percentages only, although it is read locally.
- New assessor instructions are checked on recordings only until slice 9 measures them (NFR-052, roadmap note).
- Agents on request (phase open question 3) and storing research (open question 2) belong to slice 6.
