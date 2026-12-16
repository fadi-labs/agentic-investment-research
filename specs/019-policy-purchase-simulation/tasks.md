---

description: "Task list for policy checks and purchase simulation"
---

# Tasks: Policy checks and purchase simulation

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/019-policy-purchase-simulation/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/status.md, quickstart.md

**Tests**: MANDATORY. Each behavior task includes its tests. `TEST-FIRST` tasks write the test first and see it fail. All fixtures are synthetic; PostgreSQL integration tests use the throwaway test database.

## Format

- **[P]**: Tasks touching separate files that can run concurrently without incomplete dependencies
- **[Story]**: User-story label, only in story phases
- Each behavior task names the acceptance scenario or requirement and exact implementation/test paths.
- `TEST-FIRST` marks high-risk finance, freshness, privacy, and simulation behavior.

## Path Conventions

- Code: `src/agentic_investment_research/<layer>/`, following `docs/architecture/context.md`
- Tests: `tests/unit/` and `tests/integration/`; synthetic data only in `tests/fixtures/synthetic/`

## Phase 1: Setup

**Purpose**: Verify the existing project dependencies are sufficient; this slice adds no dependency.

- [X] T001 Verify the existing dependency set in `pyproject.toml` is sufficient without changes; run `uv sync` and confirm it succeeds.

---

## Phase 2: Foundational

**Purpose**: No separate foundational behavior is needed. The shared policy values are introduced in User Story 1, their earliest consumer.

---

## Phase 3: User Story 1 - Check every policy cap with the configured scope (Priority: P1)

**Goal**: Build the effective immutable policy value and evaluate held-position and opportunity-sleeve caps with exact, stable results.

**Independent Test**: Evaluate reference portfolio R in memory with default and `all_positions` settings; verify every applicable cap, exact value/limit/status/severity, null broad cap, boundary, and ETF-kind fallback. Once review evaluation is delivered in US2, also verify that changing `limit_scope` leaves review outcomes unchanged.

- [X] T002 [US1] TEST-FIRST: Write hand-calculated US1-AS1–US1-AS5 cases in `tests/unit/test_investment_policy_reference.py` using synthetic `tests/fixtures/synthetic/policy/reference.json`, then implement immutable policy/result/evaluation values and pure position/sleeve cap evaluation in `src/agentic_investment_research/domain/investment_policy.py`; define every `InvestmentPolicy.max_single_stock_weight`, `.max_broad_etf_weight`, `.max_narrow_etf_weight`, `.opportunity_sleeve_cap`, `.opportunity_sleeve_mode`, `.review_drop_threshold`, `.review_drop_basis`, `.max_data_age_trading_days`, `.limit_scope`, `.settings_hash`, and `.settings_version` field per `data-model.md#InvestmentPolicy`; define `PolicyResult.rule`, `.instrument`, `.value`, `.limit`, `.status`, `.severity`, `.reason`, `.stale`, `.provenance`, `.review_basis`, and `.note` per `data-model.md#PolicyResult`; and define `PolicyEvaluation.on`, `.settings_hash`, `.settings_version`, `.results`, `.incomplete`, `.omitted_count`, and `.to_fix` per `data-model.md#PolicyEvaluation`. Cover strict cap boundaries, both scopes, null broad cap, missing ETF kind, unknown type/sleeve, stable ordering, and the reference outcomes.
- [X] T003 [US1] TEST-FIRST: Add the effective-settings adapter in `src/agentic_investment_research/application/policy.py` and test it in `tests/unit/test_investment_policy_settings.py` (REQ-001, US1 independent test); construct every `InvestmentPolicy` field from validated settings and the existing settings hash/version, verify research-only settings are excluded, and verify the domain module does not read settings files or environment variables.

**Checkpoint**: Reference cap evaluation matches the hand-worked cases for both scopes.

---

## Phase 4: User Story 2 - Flag review drops from the configured sleeve basis (Priority: P1)

**Goal**: Calculate purchase-price and recent-high review drops from exact, split-consistent, provider-consistent evidence and preserve unavailable reasons.

**Independent Test**: Evaluate R with frozen dates, exact thresholds, open/reopened lots, split events, and complete/incomplete history; compare basis, value, status, dates, source, and unavailable reason against independent expected values.

- [X] T004 [US2] TEST-FIRST: Add hand-calculated review cases in `tests/unit/test_investment_policy_reference.py` and history cases in `tests/unit/test_investment_policy_history.py`, then implement purchase-price and recent-high rules in `src/agentic_investment_research/domain/investment_policy.py` (US1-AS6, REQ-005, REQ-007–REQ-010; US2-AS1–US2-AS7); follow `data-model.md#PolicyEvaluationInput` for each `PolicyEvaluationInput.on`, `.base_currency`, `.policy`, `.valuation`, `.positions`, `.reference_fields`, and `.recent_high_inputs` field; follow `data-model.md#ReviewBasis` for `ReviewBasis.sleeve`, `.basis`, `.basis_price`, `.current_price`, `.threshold`, `.drop`, `.entry_date`, `.basis_date`, `.current_as_of`, `.source`, and `.split_list_id`; and populate `PolicyResult.value`, `.reason`, `.provenance`, and `.review_basis` per `data-model.md#PolicyResult`. Test limit-scope independence of review results, 0% clamping, inclusive threshold, each configured sleeve basis, earliest current open-lot entry, top-ups, reopened positions, current-price inclusion, split adjustment, and every required history failure reason.
- [X] T005 [US2] TEST-FIRST: Add read-only stored-history and split evidence assembly in `src/agentic_investment_research/application/policy.py` and `src/agentic_investment_research/infrastructure/database/policy.py`, reusing the existing market-data/history tables, `split_adjust`, provider routing, and market-session calendar; test the reader/use case in `tests/unit/test_investment_policy_history.py` and `tests/integration/test_policy_history_reader.py` (US2-AS4–US2-AS7, REQ-009–REQ-010). Prove the selected series uses the current price's provider (or routed provider for export prices), newest stored split list, every expected session from entry through as-of, and no provider fetch or cross-provider mix.

**Checkpoint**: Review calculations and history availability are reproducible from stored evidence only.

---

## Phase 5: User Story 3 - Simulate a new position or top-up before and after (Priority: P1)

**Goal**: Return complete before/after evaluations for one exact candidate identity and positive base-currency amount, including affected non-candidate weights.

**Independent Test**: Run R, C, P, S, O1, F, and empty-portfolio cases without a database; verify exact expected arithmetic, stable ordered results, 200 generated portfolio invariants, and unchanged stored inputs.

- [X] T006 [US3] TEST-FIRST: Write the US3-AS1–US3-AS8 hand-calculated and property tests in `tests/unit/test_purchase_simulation.py` and `tests/unit/test_purchase_simulation_property.py`, then implement pure before/after arithmetic in `src/agentic_investment_research/domain/investment_policy.py` (REQ-011–REQ-015, REQ-020); implement each `PurchaseSimulation.candidate`, `.amount`, `.on`, `.kind`, `.before`, and `.after` field per `data-model.md#PurchaseSimulation`; verify P+A denominator, candidate V+A value, unchanged other values, exact weights, candidate/new/top-up cap status, opportunity aggregate status, empty portfolio, and at least 200 generated cases with the specified 10⁻³⁰ tolerance. Include F's exact top-up average/drop formula and prove `limit_scope` does not change review results.
- [X] T007 [US3] TEST-FIRST: Add the application simulation entry point in `src/agentic_investment_research/application/policy.py` and wiring in `src/agentic_investment_research/interfaces/composition.py`; cover `PurchaseSimulation.candidate`, `.amount`, and `.kind` per `data-model.md#PurchaseSimulation` in `tests/unit/test_purchase_simulation.py`. Reject malformed, non-positive, or wrong-base-currency amounts before evaluation; classify by rebuilt quantity of the exact identity even when a held value is unavailable; obtain only stored candidate evidence; and use fakes/spies in `tests/unit/test_purchase_simulation.py` and `tests/integration/test_policy.py` to prove no transaction, lot, position, setting, price, rate, split, or provider data is written/fetched.

**Checkpoint**: New-position, top-up, FX, empty-portfolio, and generated invariant tests pass without any persistence or external call.

---

## Phase 6: User Story 4 - Preserve stale, incomplete, and unavailable evidence (Priority: P1)

**Goal**: Mark exactly the results dependent on stale inputs and retain explicit unavailable/incomplete data without substituting numbers.

**Independent Test**: With frozen clocks and planted missing data, compare each result's status, stale provenance, source dates, coverage, omitted count, and stable reason; inspect logs/traces for sensitive values.

- [X] T008 [US4] TEST-FIRST: Add dependency-specific freshness propagation in `src/agentic_investment_research/application/policy.py` and `src/agentic_investment_research/domain/investment_policy.py`; test US4-AS1–US4-AS4 in `tests/unit/test_policy_freshness.py` (REQ-017, REQ-020). Set `PolicyResult.stale` and `.provenance` per `data-model.md#PolicyResult`; test stale numerator/shared-denominator propagation to all cap results, own-price-only review dependencies, stale FX on a simulated top-up review, a new amount-based cap that does not inherit candidate-price staleness, and an old historical high that is not stale solely due to age.
- [X] T009 [US4] TEST-FIRST: Preserve valuation omissions and map required-input failures in `src/agentic_investment_research/domain/investment_policy.py` and `src/agentic_investment_research/application/policy.py`; test US4-AS5–US4-AS6 in `tests/unit/test_policy_unavailable.py` and privacy behavior in `tests/unit/test_policy_privacy.py` (REQ-006, REQ-018, REQ-021). Populate `PolicyResult.value`, `.reason`, and `.status`, plus `PolicyEvaluation.incomplete`, `.omitted_count`, and `.to_fix`, according to `data-model.md#PolicyResult` and `data-model.md#PolicyEvaluation`; verify underlying valuation/rebuild/history reasons, missing type/sleeve/cost/price/FX cases, independent results remain present, and no missing figure is replaced by zero or another estimate. Seed identifiers and financial values and assert logs/traces contain only counts/reason codes.

**Checkpoint**: Every dependent stale result remains visible with its arithmetic; unavailable values have reasons and no number.

---

## Phase 7: User Story 5 - Show current policy in `status` (Priority: P2)

**Goal**: Add a deterministic local terminal section with every current result, provenance, coverage, and actionable missing-input information.

**Independent Test**: Run the status use case and CLI against fresh, stale, incomplete, unavailable, and empty synthetic inputs; assert exact ordering/format and count-only telemetry.

- [X] T010 [US5] Add a policy field/projection to `src/agentic_investment_research/application/status.py` and reuse shared rebuild/valuation inputs from `src/agentic_investment_research/interfaces/composition.py`; test US5-AS2–US5-AS3 and report projection in `tests/unit/test_policy_status.py` (REQ-019). Return the settings hash/version, all current results, incomplete coverage, stale/unavailable details, and one “to fix” item per missing input without rebuilding positions or valuing data twice.
- [X] T011 [US5] TEST-FIRST: Add the terminal status contract tests for US5-AS1–US5-AS4 in `tests/unit/test_policy_status.py`, then render the current-policy section in `src/agentic_investment_research/interfaces/cli/main.py` using `src/agentic_investment_research/interfaces/cli/formatting.py` and `specs/019-policy-purchase-simulation/contracts/status.md` (REQ-019, REQ-021). Assert two-decimal display-only percentages, stable rule/holding order, settings hash/version, basis and dates, above-cap informational wording, stale values retained, unavailable reasons with no numeric value, incomplete count and “to fix”, empty success, and no recommendation wording. Do not change generated research reports or `status --report`.

**Checkpoint**: The local `status` output matches `contracts/status.md` for populated and empty portfolios.

---

## Phase 8: User Story 6 - Complete the reusable synthetic demo (Priority: P2)

**Goal**: Extend the shared synthetic Nordnet portfolio to cover the slice and leave the separate examplebroker demo unchanged.

**Independent Test**: Import the extended Nordnet demo into a throwaway database, validate all documented policy and simulation outcomes at fresh/stale frozen times, and verify the examplebroker's existing counts and reconciliation difference.

- [X] T012 [US6] Extend only the Nordnet synthetic transactions/holdings and overrides in `tests/fixtures/synthetic/demo/nordnet/transactions-2026-q2-q3.csv`, `tests/fixtures/synthetic/demo/nordnet/holdings.csv`, and `config/profiles/demo.yaml` with the four specified DKK/XCSE holdings and two candidates; document each demo instrument, its type/sleeve, and the unchanged policy defaults in the profile comments. Update import-count, holdings, and profile-comment assertions in `tests/integration/test_demo_portfolio.py` and affected valuation expectations in `tests/integration/test_valuation.py` (US6-AS1–US6-AS2, US6-AS6, REQ-023). Assert 18 stored Nordnet transactions, 8 holdings, original overlap/cancellation rows intact, and no change to the separate examplebroker's 14 transactions, 2 holdings, or planted difference.
- [X] T013 [US6] Add synthetic recorded price/history/split answers in `tests/fixtures/synthetic/recordings/providers/demo/` for the four new holdings and two candidates, then implement the complete throwaway-database scenarios in `tests/integration/test_policy.py` (US6-AS3–US6-AS5, US6-AS7, REQ-022–REQ-023); assert the spec's 8,000/1,000 DKK candidate outcomes, Shipping top-up under both scopes, broad-cap override, stale results with preserved values, complete opportunity histories, and examplebroker isolation. The tests must not use a live provider, model, real database, or real portfolio data.
- [X] T014 [P] [US6] Write a documentation acceptance test in `tests/unit/test_policy_documentation.py`, then update `tests/fixtures/synthetic/demo/README.md`, `docs/architecture/domain-model.md`, `docs/guide/investment-settings.md`, and `docs/guide/reference.md` for US6-AS6 and US6-AS8 (REQ-024); map each demo case to exact fixture inputs/expected results and Phase 3/5 reuse, describe `InvestmentPolicy`, `PolicyResult`, `PolicyEvaluation`, and `PurchaseSimulation` with unavailable/provenance fields, and describe slice 9 as active without changing policy defaults or calling the feature planned. The documentation test covers the README and guides; the profile-comment check is part of T012.

**Checkpoint**: The same extended demo proves all required cases and the examplebroker fixture remains unchanged.

---

- [ ] T015 [P] [US5] Add Markdown policy-output tests in `tests/unit/test_policy_status_markdown.py` and `tests/integration/test_reconciliation.py`, then complete the policy section in `src/agentic_investment_research/interfaces/cli/status_markdown.py` and update `docs/guide/importing.md` (US5-AS5, REQ-025). Include settings version/hash, status and severity, all result values/limits, basis dates, stale provenance, unavailable reasons, incomplete coverage, “to fix”, empty success, stable escaping/formatting, and prove generated research reports are unchanged. Add the US5-AS5 fixture case and completeness assertion to `tests/fixtures/synthetic/policy/reference.json` and `tests/unit/test_investment_policy_reference.py`.
- [ ] T016 [P] [US7] Update shipped market defaults in `config/markets.yaml` to the exact REQ-026 values; update `tests/unit/test_settings.py`, `tests/unit/test_settings_loader.py`, `tests/unit/test_instruments_use_case.py`, `tests/unit/conftest.py`, `tests/integration/test_instruments.py`, and `docs/guide/investment-settings.md` (US7-AS1–US7-AS2, REQ-026). Assert the shipped lists and benchmark map exactly, update affected market-status expectations, and retain coverage for local override behavior. Add the US7-AS1–US7-AS2 cases to `tests/fixtures/synthetic/policy/reference.json` and its completeness test.

---

## Phase 9: Polish

**Purpose**: Validate the complete slice and confirm no acceptance coverage is missing.

- [ ] T017 Run the repository checks from `CLAUDE.md` (`uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`, `uv run lint-imports`, `uv run python scripts/check_broker_signatures.py`, and `uv run pytest -n auto`) and every validation command in `specs/019-policy-purchase-simulation/quickstart.md`; report failures without bypassing them.

---

## Dependencies & Execution Order

```text
T001 → T002 → T003 → T004 → T005 → T006 → T007 → T008 → T009
     → T010 → T011 → T012 → T013
                              ↘ T014 ↗
T011 → T015 ─┐
     T016 ───┴→ T017
```

- Setup and the shared cap/result model precede the dependent stories.
- Story order: US1 → US2 → US3 → US4 → US5 → US6 → US7. US2 needs the evaluation values; simulation needs cap and review evaluation; stale simulation cases need the simulation path; status needs complete results; the shared demo integration depends on the completed behaviors. T016's settings-default update is independent of T015.
- Within US6, T014 can run in parallel with T012 because its documentation/test files do not overlap the Nordnet import/profile files. T013 waits for the fixture work in T012. T015 and T016 can run in parallel; T017 waits for all implementation and documentation tasks.
- No other tasks are marked parallel because they share implementation files or require the prior story's behavior.

## Parallel Execution Examples

- **US1**: T002 then T003; no parallel pair because the settings adapter consumes the domain values.
- **US2**: T004 then T005; no parallel pair because the stored-history reader supplies the domain evidence.
- **US3**: T006 then T007; no parallel pair because the application API consumes the simulation function.
- **US4**: T008 then T009; no parallel pair because unavailable and freshness propagation share result handling.
- **US5**: T010 then T011; no parallel pair because the CLI renders the application projection.
- **US6**: Run T012 and T014 concurrently; run T013 after T012.
- **US5/US7 amendment**: Run T015 and T016 concurrently; T017 runs after both.

## Implementation Strategy

1. **MVP**: Complete US1 cap evaluation from the in-memory reference portfolio, with effective settings conversion and exact `limit_scope` behavior.
2. Add review-basis evaluation and complete, split-consistent stored history.
3. Add before/after simulation and high-risk FX/weight property tests.
4. Add stale/incomplete/unavailable propagation and privacy checks.
5. Add the terminal status projection/contract.
6. Complete the shared Nordnet demo and core documentation.
7. Add the Markdown status projection and update shipped market defaults.
8. Run the full repository validation.

Each story checkpoint must pass before starting the next dependent story.

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1 (REQ-003–REQ-005) | T002 | `tests/unit/test_investment_policy_reference.py` |
| US1-AS2 (REQ-003–REQ-005) | T002 | `tests/unit/test_investment_policy_reference.py` |
| US1-AS3 (REQ-004) | T002 | `tests/unit/test_investment_policy_reference.py` |
| US1-AS4 (REQ-003–REQ-005) | T002 | `tests/unit/test_investment_policy_reference.py` |
| US1-AS5 (REQ-003, REQ-006) | T002 | `tests/unit/test_investment_policy_reference.py` |
| US1-AS6 (REQ-005, REQ-007) | T004 | `tests/unit/test_investment_policy_reference.py` |
| US2-AS1 (REQ-007–REQ-008) | T004 | `tests/unit/test_investment_policy_reference.py` |
| US2-AS2 (REQ-007) | T004 | `tests/unit/test_investment_policy_reference.py` |
| US2-AS3 (REQ-007) | T004 | `tests/unit/test_investment_policy_reference.py` |
| US2-AS4–US2-AS6 (REQ-009–REQ-010) | T004, T005 | `tests/unit/test_investment_policy_history.py`, `tests/integration/test_policy_history_reader.py` |
| US2-AS7 (REQ-009–REQ-010, REQ-018) | T004, T005 | `tests/unit/test_investment_policy_history.py`, `tests/integration/test_policy_history_reader.py` |
| US3-AS1–US3-AS5 (REQ-011–REQ-015) | T006 | `tests/unit/test_purchase_simulation.py` |
| US3-AS6 (REQ-014) | T006 | `tests/unit/test_purchase_simulation.py` |
| US3-AS7 (REQ-011–REQ-013, REQ-015) | T006 | `tests/unit/test_purchase_simulation.py` |
| US3-AS8 (REQ-012, REQ-020) | T006 | `tests/unit/test_purchase_simulation_property.py` |
| US4-AS1–US4-AS4 (REQ-017) | T008 | `tests/unit/test_policy_freshness.py` |
| US4-AS5–US4-AS6 (REQ-006, REQ-018, REQ-021) | T009 | `tests/unit/test_policy_unavailable.py`, `tests/unit/test_policy_privacy.py` |
| US5-AS1–US5-AS4 (REQ-019, REQ-021) | T010, T011 | `tests/unit/test_policy_status.py` |
| US5-AS5 (REQ-025) | T015 | `tests/unit/test_policy_status_markdown.py` |
| US6-AS1–US6-AS2 (REQ-023) | T012 | `tests/integration/test_demo_portfolio.py`, `tests/integration/test_valuation.py` |
| US6-AS3–US6-AS5 (REQ-022–REQ-023) | T013 | `tests/integration/test_policy.py` |
| US6-AS6 (REQ-023) | T012, T014 | `tests/integration/test_demo_portfolio.py`, `tests/unit/test_policy_documentation.py` |
| US6-AS7 (REQ-023) | T012, T013 | `tests/integration/test_demo_portfolio.py`, `tests/integration/test_policy.py` |
| US6-AS8 (REQ-024) | T014 | `tests/unit/test_policy_documentation.py` |
| US7-AS1–US7-AS2 (REQ-026) | T016 | `tests/unit/test_settings_loader.py`, `tests/unit/test_policy_documentation.py` |
| REQ-001 | T002, T003 | `tests/unit/test_investment_policy_settings.py` |
| REQ-002 | T004, T008 | `tests/unit/test_investment_policy_reference.py`, `tests/unit/test_policy_freshness.py` |
| REQ-003 | T002 | `tests/unit/test_investment_policy_reference.py` |
| REQ-004 | T002 | `tests/unit/test_investment_policy_reference.py` |
| REQ-005 | T002, T006 | `tests/unit/test_investment_policy_reference.py`, `tests/unit/test_purchase_simulation.py` |
| REQ-006 | T002, T009 | `tests/unit/test_investment_policy_reference.py`, `tests/unit/test_policy_unavailable.py` |
| REQ-007 | T004 | `tests/unit/test_investment_policy_reference.py` |
| REQ-008 | T004 | `tests/unit/test_investment_policy_reference.py` |
| REQ-009 | T004, T005 | `tests/unit/test_investment_policy_history.py`, `tests/integration/test_policy_history_reader.py` |
| REQ-010 | T004, T005 | `tests/unit/test_investment_policy_history.py`, `tests/integration/test_policy_history_reader.py` |
| REQ-011 | T006, T007 | `tests/unit/test_purchase_simulation.py` |
| REQ-012 | T006 | `tests/unit/test_purchase_simulation.py`, `tests/unit/test_purchase_simulation_property.py` |
| REQ-013 | T006 | `tests/unit/test_purchase_simulation.py` |
| REQ-014 | T006 | `tests/unit/test_purchase_simulation.py` |
| REQ-015 | T006 | `tests/unit/test_purchase_simulation.py` |
| REQ-016 | T007 | `tests/unit/test_purchase_simulation.py`, `tests/integration/test_policy.py` |
| REQ-017 | T008 | `tests/unit/test_policy_freshness.py` |
| REQ-018 | T004, T009 | `tests/unit/test_investment_policy_history.py`, `tests/unit/test_policy_unavailable.py` |
| REQ-019 | T010, T011 | `tests/unit/test_policy_status.py` |
| REQ-020 | T002, T006, T008 | `tests/unit/test_investment_policy_reference.py`, `tests/unit/test_purchase_simulation_property.py`, `tests/unit/test_policy_freshness.py` |
| REQ-021 | T009, T011 | `tests/unit/test_policy_privacy.py`, `tests/unit/test_policy_status.py` |
| REQ-022 | T002, T004, T006 | `tests/fixtures/synthetic/policy/reference.json`, reference unit tests |
| REQ-023 | T012, T013, T014 | demo integration tests, `tests/fixtures/synthetic/demo/README.md` |
| REQ-024 | T014 | `tests/unit/test_policy_documentation.py` |
| REQ-025 | T015 | `tests/unit/test_policy_status_markdown.py`, `tests/integration/test_policy.py` |
| REQ-026 | T016 | `tests/unit/test_settings_loader.py` |

## Data-model Field Citation Coverage

Implementing tasks cite every constrained data-model field at its canonical definition:

- T002: all `InvestmentPolicy.*`, `PolicyResult.*`, and `PolicyEvaluation.*` fields.
- T004–T005: all `PolicyEvaluationInput.*` and `ReviewBasis.*` fields and the applicable `PolicyResult` review/provenance fields.
- T006–T007: all `PurchaseSimulation.*` fields.
- T008–T009: the stale, provenance, unavailable, coverage, omitted-count, and `to_fix` fields of `PolicyResult` and `PolicyEvaluation`.
