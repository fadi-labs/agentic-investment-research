# Tasks: Portfolio assessor and item report

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/039-portfolio-assessor/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. All holdings are synthetic. No test calls a model or a data provider.

## Format: `[ID] [P?] [Story] Description`

Code paths below are under `src/agentic_investment_research/`. `R1` to `R12` are decisions in research.md.

## Phase 1: Setup

No setup task: no new dependency and no new setting.

---

## Phase 2: Foundational

- [X] T001 Create domain/policy/recommendation.py with the enums of data-model.md: `Category`, `CategoryReason`, `CategoryNote` (R1). Add `Reason.POLICY_MISMATCH` in domain/research/research.py (data-model.md, Reasons). Test the exact values in tests/unit/policy/test_recommendation.py; `uv run lint-imports` passes
- [X] T002 Add the names of R9 (REQ-017): `AgentName.PORTFOLIO_ASSESSOR` and the field `category` (the values of `Category`) in application/log_fields.py, the span name `assessor` in application/models/spans.py, assessor tool names in `TracedTools` (application/models/traced.py), `SETTINGS_VERSION` 26 in application/settings/settings.py, config/logging.yaml and the field table of docs/brd/08-configuration.md. Test in tests/unit/platform/test_log_fields_extended.py and tests/unit/research/test_run_spans.py: each new value accepted, any other refused, an assessor tool span carries its tool name
- [X] T003 [P] Add public `check_texts` (path, text, cited days) and a public forward-looking check over given texts in domain/research/research_checks.py, used by `check_figures` and `check_forward_looking` (R5). No change of behaviour: tests/unit/research/test_research_checks.py passes unchanged, plus one direct test of each new function
- [X] T004 [P] Make the escaping of a research result public in application/research/critic_input.py (R3). No change of behaviour: tests/unit/research/test_critic_input.py passes

**Checkpoint**: all tests pass

---

## Phase 3: User Story 1 - A category that respects the policy (P1) MVP

**Goal**: one function gives the final category and its reasons.

**Independent Test**: call it with constructed inputs, no model and no database.

- [X] T005 [US1] TEST-FIRST: implement `CategoryInputs`, `CategoryDecision` and `decide_category` in domain/policy/recommendation.py as in contracts/category-rules.md: the lowering table, the applicable caps (`after` with a proposed size, else `current`), the order when several conditions fail, stale or missing inputs, and `min_sources` (data-model.md `CategoryInputs.min_sources`, `CategoryDecision.category`) (REQ-007 to REQ-011, US1-AS1 to US1-AS10). Test every row in tests/unit/policy/test_recommendation.py, with caps built by the real `evaluate_policy` and `simulate_purchase` under both `limit_scope` values: new position above its cap, allowed top-up, sleeve cap only for an opportunity candidate
- [X] T006 [US1] TEST-FIRST: add the fired-rule raise and the notes to `decide_category` (data-model.md `CategoryDecision.reasons`, `CategoryDecision.notes`, `CategoryDecision.rules`) (REQ-012, US1-AS11, US1-AS12). Test in tests/unit/policy/test_recommendation.py: raise from a proposal and from a downgrade, never over "insufficient evidence", no other raise for any input combination, both notes, equal output for equal input
- [X] T007 [US1] TEST-FIRST: add the function that gives `event_refs`, `buy_reason_refs` and `reduce_reason_refs` from a research result shape and its `ToolEvidence`, in domain/policy/recommendation.py (R6, data-model.md `CategoryInputs`). Test in tests/unit/policy/test_recommendation.py: trigger, price history, technicals and instrument references never count; duplicates count once; inference claims do not count

**Checkpoint**: User Story 1 works on its own

---

## Phase 4: User Story 2 - The assessor judges with percent-only tools (P1)

**Goal**: a validated assessment or a typed end.

**Independent Test**: run the agent on scripted answers over synthetic stored holdings.

- [X] T008 [P] [US2] Create agents/portfolio_assessor/schema.py with the strict `Assessment` and `Statement` of contracts/assessment.md, `category` from `Category` (data-model.md `CategoryDecision.proposed`), no `paper_trade` (REQ-002, US2-AS5). Test with the existing strict-mode contract test under tests/contract/, unchanged
- [X] T009 [P] [US2] Write agents/portfolio_assessor/instructions.md and instructions.py with `INSTRUCTIONS_VERSION` and `instructions_hash()`, saying what contracts/assessment.md "Instructions" lists (REQ-001, US2-AS6). Test the held hash in tests/unit/assessor/test_assessor_instructions.py
- [X] T010 [US2] TEST-FIRST: create application/assessor/assessor_evidence.py: assessor tool payloads to `ToolEvidence`, and research evidence cut to cited references (R5, REQ-005). Test in tests/unit/assessor/test_assessor_evidence.py over real payloads of all five tools: units, dates, unavailable and stale marks, escaped names not evidence, uncited research figures left out
- [X] T011 [US2] TEST-FIRST: create application/assessor/assessment_context.py with `AssessmentContext` and `AssessmentContextReader.context` (R2, R3, R4; data-model.md `AssessmentContext`): application policy results current and after a proposed size, stale and missing price or rate, the input payload from the assessor tools, `journey_b`, enforced by `allowed_for_assessor` (REQ-004, REQ-013, US2-AS2). Test in tests/unit/assessor/test_assessment_context.py: held and candidate, with and without a size, weights turned off (rules still get them), and no seeded account, quantity, value, cost, cash, price per share or days held in the payload
- [X] T012 [US2] TEST-FIRST: create agents/portfolio_assessor/checks.py with every check of contracts/assessment.md "Checks" (REQ-005, REQ-006, US2-AS3, US2-AS4). Test each row in tests/unit/assessor/test_assessment_checks.py, including a new figure in `invalidation_conditions`, `portfolio` basis in `instrument_view`, a dropped or altered policy entry and entries in another order (accepted)
- [X] T013 [US2] Create agents/portfolio_assessor/agent.py: the bounded loop over `ModelClient` with the five tools, two messages, `models.agents.portfolio_assessor` limits, `end_state`, call metadata and content-free logs (REQ-001, REQ-003, REQ-016, US2-AS1). Test in tests/unit/assessor/test_assessor_agent.py: request shape, a tool round, each end reason, tool limit, deadline, no model text or figure in logs or `repr`

**Checkpoint**: the assessor runs on its own

---

## Phase 5: User Story 3 - The workflow runs the assessor (P1)

**Goal**: research, critic, assessor, with typed ends.

**Independent Test**: replay the workflow for each end.

- [X] T014 [US3] Add `Stage.ASSESSOR` and the new `ItemAccepted` fields (data-model.md `ItemAccepted.assessment`, `.decision`, `.policy_results`, `.assessed_on`) in domain/research/item_results.py; `ResearchItem.proposed_weight_pct` (data-model.md `ResearchItem.proposed_weight_pct`); the step in orchestration/research_run/steps.py, the `assess` executor in framework.py, run.py, and the wiring in interfaces/composition.py, which only builds (REQ-014, US3-AS1, US3-AS2). Update tests/support/research_run_fakes.py and research_run_cases.py. Test in tests/unit/research/test_research_run.py: assessor once after accept, never after another end, send-back then accept, a size outside (0, 100] ends before any model call, one category function called
- [X] T015 [US3] Keep the golden set and the end-to-end test green with the new step: assessor answers in tests/evaluations/case_format.py and record.py, stored holdings for the assessor in stand_ins.py, a scripted assessor answer for every accepted case in evaluation_datasets/golden/ with case and set versions raised, and in tests/integration/research/test_research_run_e2e.py (US5-AS1). Verify: `uv run pytest tests/evaluations` and the end-to-end file pass
- [X] T016 [US3] Make every assessor failure a typed end (REQ-015, US3-AS3 to US3-AS6). Test in tests/unit/research/test_research_run_ends.py and test_research_run_budget.py: refusal, cut-off, filtered, failed call, timeout, tool limit, invalid answer, block, budget cap ending later items, a failed context read as `workflow_failed`, other items unaffected, facts and links kept
- [X] T017 [US3] TEST-FIRST: assessor spans and log fields, with `category` on the step span (REQ-017, US3-AS7). Test in tests/unit/research/test_run_spans.py: span tree, run totals include the assessor, no seeded value, ISIN, figure or model text in any span or log line

**Checkpoint**: the run gives a category for each accepted item

---

## Phase 6: User Story 4 - Read one item's report (P2)

**Goal**: report lines for any item result.

**Independent Test**: render constructed results.

- [X] T018 [US4] Create interfaces/cli/render/item_report.py with `item_report_lines` for an assessed item, in the sections and order of contracts/workflow-report.md, with a sentence for each `CategoryReason` and `CategoryNote` (REQ-018, US4-AS1, US4-AS2). Test in tests/unit/interfaces/test_item_report.py: every section, proposed category when changed, inference and unknown marked, disclaimer from `reports.disclaimer`, percentages only
- [X] T019 [US4] Add the insufficient and blocked reports and plain-text handling of model and retrieved text to interfaces/cli/render/item_report.py (US4-AS3 to US4-AS5). Test in tests/unit/interfaces/test_item_report.py: facts, links, gaps, no model text when blocked, control characters and markup that would change the layout

**Checkpoint**: each kind of result has a report

---

## Phase 7: User Story 5 - Golden set and end to end (P2)

**Goal**: the assessor's behaviour is held by recorded cases.

**Independent Test**: run the evaluations and the end-to-end test.

- [X] T020 [US5] Add the expected category and reasons to `Expectation`, `proposed_weight_pct` to `Case`, and the layer-1 check `category_rules` using `decide_category`, in tests/evaluations/case_format.py and checks.py (REQ-019, US5-AS3). Set the expectations of the existing accepted cases. Test in tests/evaluations/test_layer1_checks.py that a planted rule break and a wrong expectation each fail and name the case
- [X] T021 [US5] Add about nine cases of category `assessment` in evaluation_datasets/golden/: the six categories, new-position cap downgrade, allowed top-up, stale price, technicals alone, a fired rule raised to "Review", a wrong policy result. Raise the size limit to 40 in tests/evaluations/test_golden_set.py and the manifest (REQ-019, US5-AS2, R11). Verify: `uv run pytest tests/evaluations` passes, with origin and licence notes on each case
- [X] T022 [US5] Extend tests/integration/research/test_research_run_e2e.py from import through assessor to the rendered report (REQ-020, US5-AS4): assert the final category, and no seeded value in any request, span, log line or report line

**Checkpoint**: CI proves the whole path on recordings

---

## Phase 8: Polish

- [X] T023 Update the documents listed in plan.md "Documents the build must update", following .claude/rules/docs-sync.md, and search for "assessor" with "not built", "planned" and "later". Do not edit spec.md, plan.md or ADRs
- [X] T024 Run every fast check of CLAUDE.md and the steps of quickstart.md, including the one end-to-end file

---

## Dependencies & Execution Order

- Foundational, then US1, US2, US3, then US4 and US5 in either order, then Polish
- US1 needs only Foundational. US2 needs US1 (the category enum and reference sets). US3 needs US2. US4 needs the item results of T014. US5 needs US3, and T022 needs US4
- T014 and T015 are one unit: the golden set and the end-to-end test fail between them

## Parallel Opportunities

- T003 and T004
- T008 and T009
- US1: none (one file). US3: none (shared files)
- US4 (T018, T019) beside US5 (T020, T021)

## Implementation Strategy

MVP is Foundational and US1: the policy-aware category rules, proven without a model. US2 and US3 then give the working pipeline, US4 and US5 the report and the recorded proof. The slice ships as one pull request.

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1 to AS10 (REQ-007 to REQ-011) | T005, T007 | tests/unit/policy/test_recommendation.py |
| US1-AS11, AS12 (REQ-012) | T006 | tests/unit/policy/test_recommendation.py |
| US1-AS13 (REQ-012) | T006 | tests/unit/policy/test_recommendation.py |
| US2-AS1 (REQ-001, REQ-003, REQ-016) | T013 | tests/unit/assessor/test_assessor_agent.py |
| US2-AS2 (REQ-004, REQ-013) | T011 | tests/unit/assessor/test_assessment_context.py |
| US2-AS3, AS4 (REQ-005, REQ-006) | T010, T012 | tests/unit/assessor/ |
| US2-AS5 (REQ-002) | T008 | tests/contract/ |
| US2-AS6 (REQ-001) | T009 | tests/unit/assessor/test_assessor_instructions.py |
| US3-AS1, AS2 (REQ-014) | T014 | tests/unit/research/test_research_run.py |
| US3-AS3 to AS6 (REQ-015) | T016 | tests/unit/research/ |
| US3-AS7 (REQ-017) | T002, T017 | tests/unit/research/test_run_spans.py |
| US4-AS1, AS2 (REQ-018) | T018 | tests/unit/interfaces/test_item_report.py |
| US4-AS3 to AS5 | T019 | tests/unit/interfaces/test_item_report.py |
| US5-AS1 (REQ-019) | T015, T020 | tests/evaluations/ |
| US5-AS2 | T021 | tests/evaluations/test_golden_set.py |
| US5-AS3 | T020 | tests/evaluations/test_layer1_checks.py |
| US5-AS4 (REQ-020) | T022 | tests/integration/research/test_research_run_e2e.py |
| US5-AS5 (REQ-020) | T023 | verify: no live path calls the research run (R10) |
