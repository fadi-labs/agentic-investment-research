# Tasks: Assessor tools in percent

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/036-assessor-percent-tools/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/assessor-tools.md

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. All data is synthetic. Unit tests use in-memory ports as `tests/unit/test_simulation_use_case.py` does.

## Format: `[ID] [P?] [Story] Description`

Code paths below are under `src/agentic_investment_research/`. `R2` to `R10` are decisions in research.md.

## Phase 1: Setup

- [X] T001 [P] Add the setting `research_tools.max_holdings` (default 50, a positive whole number; R9) in application/settings_models.py, the `research_tools` file under config/, config/README.md and docs/brd/08-configuration.md. Test the default and the refusal of 0 beside the existing `research_tools` settings tests
- [X] T002 [P] Make the input assembly in application/simulation.py public as `portfolio_inputs`, with no change of behaviour (R2). Verify: `uv run pytest tests/unit/test_simulation_use_case.py` passes

---

## Phase 2: Foundational

**Purpose**: the allowlist and the one entry that every tool goes through.

- [X] T003 TEST-FIRST: add the fields of data-model.md to `ALLOWED` and the narrowing paths of R6, nested holding and listing paths included, in domain/allowlist.py (REQ-008, REQ-009, US4-AS2). Name the result metadata in docs/brd/09-data-sent-to-models.md. Test in tests/unit/test_allowlist.py: each new field accepted, each `NEVER_SENT` name refused under the new groups, each turned-off path refused, and no setting adds a field
- [X] T004 Add application/assessor_tool_names.py (the five names, once) and the `assessor_tool_call` event with those names in application/log_fields.py (REQ-012, R10). Test that the log fields accept the names and nothing else, beside the existing log field tests
- [X] T005 TEST-FIRST: create application/assessor_tools.py with `AssessorTools.definitions()` and `call()`: strict argument models for data-model.md Validation (`isin`, `exchange`, `weight_pct`), listing resolution (R4), the envelope with the chosen listing's identity, `enforce` as the last step, the errors of contracts/assessor-tools.md and the log event (REQ-001, REQ-010, REQ-011, REQ-012, US4-AS2, US5-AS1, US5-AS2). Import `ToolDefinition`, `ToolResult` and `ToolError` from application/research_tools.py. Test in tests/unit/test_assessor_arguments.py: strict definitions, no argument that can carry a size, every bad argument of the spec's edge cases, unknown tool and ISIN, ambiguous listing, a failed read, a refused field, no value in any message or log

**Checkpoint**: the five definitions exist, bad calls give errors, nothing is returned unchecked

---

## Phase 3: User Story 1 - Exposure and policy results (P1) MVP

**Goal**: `get_exposure` and `check_policy` in percent.

**Independent Test**: call both on portfolio R and compare with the spec.

- [X] T006 [US1] TEST-FIRST: create application/assessor_results.py with the policy result serializer: `weight_pct` or `drop_pct`, `limit_pct`, reason code only, never `note`, `to_fix`, `provenance`, prices or entry dates; two-decimal text; narrowing omits fields (REQ-005, REQ-007, R6, R8, US4-AS3, US4-AS4). Test every rule and status in tests/unit/test_assessor_results.py, and that every reason has the form of a code
- [X] T007 [US1] Implement `get_exposure` in application/assessor_results.py and application/assessor_tools.py: currency, sector and geography groups, holdings grouped by ISIN with their listings, `max_holdings` with `shortened`, unknown, stale, incomplete and empty portfolio (REQ-002, REQ-007, US1-AS1, US1-AS4, US1-AS5, US1-AS6). Test on R in tests/unit/test_assessor_results.py
- [X] T008 [US1] Implement `check_policy` without a weight: `evaluate_policy` over `portfolio_inputs`, the results picked as contracts/assessor-tools.md "Which policy results" says (REQ-002, US1-AS2, US1-AS6). Test on R, for a held, a two-listing and a not-held instrument, in tests/unit/test_assessor_results.py

**Checkpoint**: User Story 1 works on its own

---

## Phase 4: User Story 2 - Simulate a purchase or a sale (P1)

**Goal**: trades given in percent, with policy results, concentration and risk before and after.

**Independent Test**: the reference trades on R.

- [X] T009 [US2] TEST-FIRST: convert `weight_pct` to a base-currency amount or a sale share in application/assessor_tools.py with `Decimal` only (REQ-004, R3, data-model.md Validation `weight_pct`, US2-AS1 to US2-AS4). Test in tests/unit/test_assessor_arguments.py: 10% of R is 10,000; 5% of D is a share of 0.5; the shown weight sells all; above it, or not held, is an error and nothing is evaluated; a weight that rounds up; no portfolio value gives `no_portfolio_value`
- [X] T010 [US2] Implement `simulate_purchase` and `simulate_sale`, their serializers for before and after results, trade effect, `journey_c` and `analytics.failed` (REQ-006, US2-AS1, US2-AS2, US2-AS3, US2-AS5, US2-AS6, US2-AS7). With weights off, `part_of_holding_pct` is left out (R6). Test in tests/unit/test_assessor_results.py: after weights 9.09% and 5.26%, part of holding 50.00%, a correlated candidate raising volatility, an uncovered candidate, a failed effect
- [X] T011 [US2] Implement `check_policy` with `weight_pct` over `policy.simulate_purchase` (US1-AS3, R2). Test in tests/unit/test_assessor_results.py that it equals the after results of `simulate_purchase`, held and not held

**Checkpoint**: User Stories 1 and 2 work

---

## Phase 5: User Story 4 - Nothing about size or identity (P1)

**Independent Test**: seeded values searched in every output.

- [X] T012 [US4] Add `make_assessor_tools` in interfaces/composition.py, wiring only, with the same stored-only sources as a simulation. Then write tests/integration/test_assessor_tools_privacy.py (REQ-005, REQ-013, US4-AS1, US4-AS3, US4-AS4): seed account number and label, quantities, values, cost totals, realised gain, dividends, fees and cash; call every tool in every form, errors included; assert that no seeded value is in any result or log, and that each narrowing setting leaves out its fields

**Checkpoint**: the tools may be given to a model

---

## Phase 6: User Story 3 - Read risk (P2)

**Independent Test**: `get_risk` with and without an instrument.

- [X] T013 [US3] Implement `get_risk` without an instrument over `risk_status` and the valuation's concentration: portfolio and holding measures, each pair of the matrix once, window, weight left out, unavailable reasons, `max_holdings` (REQ-006, REQ-007, US3-AS1, US3-AS3, R9). Test in tests/unit/test_assessor_results.py
- [X] T014 [US3] Implement `get_risk` for an instrument, held or not (US3-AS2, R4, R5). Test in tests/unit/test_assessor_results.py that the portfolio figures are identical with and without a candidate that has a shorter history, and that a value of 0 is accepted

**Checkpoint**: all five tools answer

---

## Phase 7: User Story 5 - Strict, read-only tools (P2)

**Independent Test**: count writes and network calls.

- [X] T015 [US5] Write tests/integration/test_assessor_tools.py (REQ-002, REQ-003, US2-AS8, US5-AS3): on stored synthetic R, every tool agrees with what `status` computes, two runs are equal apart from `generated_at`, row counts are unchanged and no network call is made
- [X] T016 [US5] Add an import contract in pyproject.toml for the three new application modules that forbids the writing and fetching modules, as the research tools' contract does (REQ-003), and assert in tests/unit/test_assessor_arguments.py that the research tools are still the six of `TOOL_NAMES` (US5-AS4). Verify: `uv run lint-imports` passes

---

## Phase 8: Polish

- [X] T017 [P] Update docs/architecture/agents.md (arguments with `exchange`, code location) and docs/architecture/threat-model.md (T2: the limit of R7), and fix anything else `.claude/rules/docs-sync.md` finds for the new names and setting
- [X] T018 Run the fast checks of CLAUDE.md and the quickstart.md runs, the two new integration files by path

---

## Dependencies & Execution Order

- T001 and T002 first, in any order
- T003 and T004 before T005; T005 before every story
- US1 (T006 to T008) before US2 (T009 to T011): the trades reuse the policy serializer
- US4 (T012) after US2; extend it when T013 and T014 add `get_risk`
- US3 (T013, T014) after US1; US5 (T015, T016) after all tools
- Within a story, finish each task, with its tests passing, before the next

## Parallel Opportunities

Only T001 with T002, and T017 with T018's checks. The story tasks share `assessor_tools.py` and `assessor_results.py`, so they run one at a time.

## Implementation Strategy

MVP: phases 1 to 3. The tools are not given to a model before T012 passes, and slice 5 is the first to do so.

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1, AS4, AS5 | T007 | test_assessor_results.py |
| US1-AS2 | T008 | test_assessor_results.py, T015 |
| US1-AS3 | T011 | test_assessor_results.py |
| US1-AS6 | T007, T008 | test_assessor_results.py |
| US2-AS1 to AS4 | T009, T010 | test_assessor_arguments.py, test_assessor_results.py |
| US2-AS5 to AS7 | T010 | test_assessor_results.py |
| US2-AS8 | T015 | test_assessor_tools.py |
| US3-AS1, AS3 | T013 | test_assessor_results.py |
| US3-AS2 | T014 | test_assessor_results.py |
| US4-AS1 | T012 | test_assessor_tools_privacy.py |
| US4-AS2 | T003, T005 | test_allowlist.py, test_assessor_arguments.py |
| US4-AS3, AS4 | T006, T012 | test_assessor_results.py, test_assessor_tools_privacy.py |
| US5-AS1, AS2 | T005 | test_assessor_arguments.py |
| US5-AS3 | T015 | test_assessor_tools.py |
| US5-AS4 | T016 | test_assessor_arguments.py |
| REQ-001, REQ-010, REQ-011 | T005 | test_assessor_arguments.py |
| REQ-002 | T007, T008, T015 | test_assessor_tools.py |
| REQ-003 | T015, T016 | test_assessor_tools.py, `lint-imports` |
| REQ-004 | T009 | test_assessor_arguments.py |
| REQ-005, REQ-013 | T006, T012 | test_assessor_tools_privacy.py |
| REQ-006 | T010, T013 | test_assessor_results.py |
| REQ-007 | T006, T007, T013 | test_assessor_results.py |
| REQ-008, REQ-009 | T003 | test_allowlist.py |
| REQ-012 | T004, T005 | test_assessor_arguments.py |
