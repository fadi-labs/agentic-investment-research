---

description: "Tasks for concentration and caps across listings"
---

# Tasks: Concentration and caps across listings

**Status**: Draft

**Input**: Design documents from `specs/020-concentration-across-listings/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/status.md`, `quickstart.md`

**Tests**: MANDATORY. Every acceptance scenario has automated coverage. Write high-risk finance, weight, cap, simulation and privacy tests first and see them fail. Use synthetic fixtures only; integration tests use the throwaway PostgreSQL database.

## Format

- **[P]**: Tasks touching separate files that can run concurrently without incomplete dependencies.
- **[Story]**: User-story label for traceability to `spec.md`.
- `TEST-FIRST` marks high-risk behavior that must be tested before implementation.

## Path Conventions

- Code: `src/agentic_investment_research/<layer>/`, following `docs/architecture/context.md`.
- Tests: `tests/unit/` and `tests/integration/`; synthetic fixtures only in `tests/fixtures/synthetic/`.

## Phase 1: Setup

**Purpose**: Confirm this is a derived analytics change using existing dependencies and storage.

- [X] T001 Verify the existing `pyproject.toml` dependencies and current valuation/policy readers support this slice without a migration, setting change, provider call or model call; record any missing listing metadata as an implementation dependency in `research.md`.

---

## Phase 2: Foundational

**Purpose**: Establish a shared, immutable grouping primitive before concentration, policy and presentation consume it.

- [ ] T002 [P] TEST-FIRST: Add synthetic multi-listing examples and fixed expected groups in `tests/fixtures/synthetic/valuation/listings.json`; add `tests/unit/test_listing_groups.py` for non-null ISIN grouping across MIC/currency, no-ISIN singleton behavior, stable group/listing order, exact sums, and unavailable-member coverage (REQ-001, REQ-003, REQ-008).
- [X] T003 Implement immutable `ExposureGroupKey`, `ListingExposure` and `InstrumentExposureGroup` plus a pure deterministic grouping function in `src/agentic_investment_research/domain/valuation.py` (or a small domain module if needed); preserve component `HoldingValue`s, provenance and omitted reasons exactly as defined in `data-model.md` (REQ-001, REQ-003, REQ-008, REQ-009).

**Checkpoint**: Grouping tests prove that listings group by non-null ISIN and unresolved identities remain singletons.

---

## Phase 3: User Story 1 - See instrument exposure consolidated by ISIN (Priority: P1)

**Goal**: Instrument exposure has one ISIN row while other exposure dimensions remain listing-based.

**Independent Test**: Value the synthetic multi-listing portfolio and compare instrument exposure, child listing values, incomplete coverage and trading-currency exposure with hand-calculated expectations.

- [ ] T004 [US1] TEST-FIRST: Add reference cases to `tests/unit/test_valuation_reference.py` for instrument exposure by ISIN, exact summed base value/weight, per-listing child details, a partially unavailable ISIN group, and no-ISIN regression (US1-AS1, US1-AS3, US1-AS4; REQ-001, REQ-003).
- [X] T005 [US1] Use grouped exposure values in `src/agentic_investment_research/domain/valuation.py` for the instrument dimension only; keep currency, sector and geography calculations listing-based and retain existing denominator/rounding behavior (US1-AS2; REQ-001, REQ-003).
- [X] T006 [US1] TEST-FIRST: Extend terminal and Markdown status assertions in `tests/unit/test_status.py` and `tests/unit/test_policy_status_markdown.py`; render each ISIN exposure group with its unchanged component listing identities and per-listing values, unavailable reasons and incomplete marker in `src/agentic_investment_research/interfaces/cli/main.py` and `src/agentic_investment_research/interfaces/cli/status_markdown.py` (US1-AS1, US1-AS3, US1-AS4; REQ-001, REQ-008).
- [X] T007 [US1] Add integration assertions in `tests/integration/test_valuation.py` using synthetic stored listings; prove the `status` valuation projection shows one instrument row and preserves separate trading-currency exposure (US1-AS1, US1-AS2; REQ-001, REQ-003).

**Checkpoint**: Status shows one exposure row per ISIN (the listing rows first built under it were removed on 2026-12-22); currency exposure is unchanged.

---

## Phase 4: User Story 2 - Measure concentration by economic holding (Priority: P1)

**Goal**: Top-N and effective holdings use one weight per ISIN group.

**Independent Test**: Calculate the fixed multi-listing case by hand and compare top-N, effective holdings, ties, omissions and display results; generate at least 200 portfolios for invariants.

- [X] T008 [US2] TEST-FIRST: Add hand-calculated two-currency multi-listing concentration and tied-N cases in `tests/unit/test_valuation_reference.py`, plus at least 200 Hypothesis examples in `tests/unit/test_valuation_property.py` for grouped weight conservation, effective-number bounds and order independence (US2-AS1, US2-AS2; REQ-002, REQ-009).
- [X] T009 [US2] Calculate top-N selection, top holdings and effective holdings over grouped weights in `src/agentic_investment_research/domain/valuation.py`; sort by exact unrounded weight and stable group key, preserve covered count and incomplete coverage, and use existing display-only rounding (US2-AS1â€“US2-AS3; REQ-002, REQ-003, REQ-009).
- [X] T010 [US2] Add a reference fixture assertion in `tests/unit/test_valuation_reference.py` and status coverage assertions in `tests/unit/test_status.py` for displayed top holdings and effective holdings after ISIN grouping (US2-AS1â€“US2-AS3; REQ-002).

**Checkpoint**: Group-level concentration matches hand calculations and generated invariants.

---

## Phase 5: User Story 3 - Apply position caps to combined ISIN weight (Priority: P1)

**Goal**: Stock/ETF position caps act on combined group weight and conflicting listing classifications are explicit.

**Independent Test**: Evaluate a synthetic group whose individual listings are below a cap but combined weight is above it; compare both scopes and mixed type/ETF-kind cases.

- [X] T011 [US3] TEST-FIRST: Add synthetic reference cases to `tests/fixtures/synthetic/policy/reference.json` and `tests/unit/test_investment_policy_reference.py` for combined stock/ETF exposure over cap, exact boundary, both `limit_scope` values, conflicting stock/ETF type and broad/narrow kind, null caps, unknown ETF-kind narrow-cap fallback, and an unavailable member (US3-AS1â€“US3-AS3; REQ-004, REQ-005).
- [X] T012 [US3] Group position cap evaluation by ISIN in `src/agentic_investment_research/domain/investment_policy.py`; evaluate each applicable non-null rule on group weight, retain each rule result, choose strictest governing limit with stable tie order, preserve incomplete/unavailable and stale provenance, and leave per-listing review results/sleeves unchanged (US3-AS1â€“US3-AS4; REQ-004, REQ-005, REQ-007, REQ-008).
- [X] T013 [US3] TEST-FIRST: Extend policy status tests in `tests/unit/test_policy_status.py` and `tests/unit/test_policy_status_markdown.py`; display the group cap, component listing classifications, disagreement marker, applicable cap outcomes and selected strictest limit in `src/agentic_investment_research/application/status.py`, `src/agentic_investment_research/interfaces/cli/main.py` and `src/agentic_investment_research/interfaces/cli/status_markdown.py` (US3-AS2, US3-AS4; REQ-008).
- [X] T014 [US3] Add synthetic database-backed policy coverage in `tests/integration/test_policy.py` for combined weight, conflicting metadata, both scopes, incomplete group coverage, listing-level review results and deterministic order (US3-AS1â€“US3-AS4; REQ-004â€“REQ-008).

**Checkpoint**: Position-cap statuses use combined ISIN weight; conflict explanation and listing-level reviews remain visible.

---

## Phase 6: User Story 4 - Simulate a purchase on another listing (Priority: P1)

**Goal**: A candidate listing of an already-held ISIN is a top-up; the simulated amount changes only that listing while group-level caps/concentration are recomputed.

**Independent Test**: Simulate an exact positive base-currency amount on a different-MIC/currency listing; compare kind, listing values, group weights, all cap outcomes and unchanged review results.

- [X] T015 [US4] TEST-FIRST: Extend `tests/unit/test_purchase_simulation.py` with cross-listing top-up, unheld ISIN new-position, both `limit_scope` values, amount FX conversion, unavailable candidate inputs and candidate-listing-only value mutation (US4-AS1â€“US4-AS4; REQ-006, REQ-007).
- [X] T016 [US4] Update `src/agentic_investment_research/domain/investment_policy.py` purchase classification to detect any positive rebuilt position sharing the candidate's non-null ISIN; apply the simulation only to the exact candidate listing and recompute after-state ISIN groups, concentration and caps (US4-AS1â€“US4-AS4; REQ-005â€“REQ-007).
- [X] T017 [US4] Add at least 200 generated simulation cases in `tests/unit/test_purchase_simulation_property.py` for candidate listing-only value changes, group-weight recomputation, correct top-up/new classification, stable output and `limit_scope` behavior; prove simulation remains read-only with spies in `tests/integration/test_policy.py` (US4-AS1â€“US4-AS4; REQ-006, REQ-007, REQ-009).
- [X] T018 [US4] TEST-FIRST: Extend `tests/unit/test_policy_privacy.py` with seeded ISINs, listing identities, prices, weights and purchase amounts; assert logs/traces remain counts/reasons only and simulation performs no persistence/provider/model call (REQ-010).

**Checkpoint**: A second-listing purchase is a top-up and returns complete before/after group outcomes without side effects.

---

## Phase 7: Polish and cross-cutting documentation

**Purpose**: Keep architecture, BRD and user-facing documentation aligned with the implemented behavior.

- [X] T019 [P] Add acceptance coverage in `tests/unit/test_policy_documentation.py` and update `docs/architecture/domain-model.md`, `docs/guide/reference.md` and `docs/guide/investment-settings.md` for derived ISIN groups, listing children, group-level caps/concentration, strictest-cap conflict resolution and unchanged listing-level measures (REQ-008, REQ-009).
- [X] T020 [P] Verify `docs/brd/02-investment-policy.md`, `docs/brd/03-functional-requirements.md` and `docs/phases/phase-02-data-foundation.md` record the same semantics as `specs/020-concentration-across-listings/spec.md`; update only wording required to align them (REQ-001â€“REQ-009).
- [X] T021 Reconcile every acceptance scenario and requirement against this task list; run repository validations from `CLAUDE.md` and focused commands in `quickstart.md`, and report failures without bypassing them.

## Remaining blockers

- T002 and T004 remain open for their no-ISIN singleton cases. The current domain `Identity` requires a valid non-null ISIN, and the approved plan says not to change `Identity` or instrument storage. No valid no-ISIN `HoldingValue` can be created for these tests; the added grouping and valuation tests cover the representable multi-listing cases.
- The approved plan's no-ISIN singleton requirement is not representable under the current identity/storage invariant. Resolving that inconsistency requires an approved change to the domain and persistence contract.
- The final full suite and the repository checks passed after the final code correction; details are recorded in the implementation handoff.

---

## Dependencies & Execution Order

```text
T001 â†’ T002 â†’ T003 â†’ T004 â†’ T005 â†’ T006 â†’ T007
                                â””â†’ T008 â†’ T009 â†’ T010
                                      T011 â†’ T012 â†’ T013 â†’ T014
                                                       â””â†’ T015 â†’ T016 â†’ T017
T018 may run alongside T015â€“T017 after policy logging behavior is available.
T019, T020 â†’ T021
```

- Setup precedes implementation. T002/T003 establish the grouping primitive used by all stories.
- US1 establishes grouped exposure and rendering. US2 reuses the group values; US3 reuses group keys/weights; US4 depends on group policy evaluation from US3.
- Tests marked `TEST-FIRST` are written and observed failing before the corresponding behavior implementation.
- T019 and T020 touch separate documentation/test files and can proceed in parallel after the semantics stabilize. T021 is last.
- No schema, settings, dependencies, provider/model access or trade execution tasks are in scope.

## Coverage

| Scenario / requirement | Task | Evidence |
| --- | --- | --- |
| US1-AS1, US1-AS3, US1-AS4 | T002â€“T006 | Group unit tests and terminal/Markdown output assertions |
| US1-AS2 | T005, T007 | Currency exposure remains listing-based in unit and integration tests |
| US2-AS1â€“US2-AS3 | T008â€“T010 | Hand cases, 200+ generated portfolios, coverage and ordering tests |
| US3-AS1â€“US3-AS4 | T011â€“T014 | Cap boundary/scope/conflict/incomplete cases and listing-level review checks |
| US4-AS1â€“US4-AS4 | T015â€“T017 | Cross-listing simulation reference and property/integration assertions |
| REQ-001 | T002â€“T007 | Grouped instrument exposure and child listing projection |
| REQ-002 | T008â€“T010 | Group-level top-N and effective holdings |
| REQ-003 | T002â€“T005, T009 | Exact aggregation, listing currency exposure and omitted reasons |
| REQ-004â€“REQ-005 | T011â€“T014 | Group caps, strict boundary and scope semantics |
| REQ-006â€“REQ-007 | T015â€“T017 | ISIN top-up and listing-specific simulation behavior |
| REQ-008 | T006, T013â€“T014, T019â€“T020 | Stable status output and cap disagreement details |
| REQ-009 | T003, T008â€“T012, T017, T019 | Decimal arithmetic, generated invariants and documentation |
| REQ-010 | T018 | Seeded privacy assertions for logs and traces |
