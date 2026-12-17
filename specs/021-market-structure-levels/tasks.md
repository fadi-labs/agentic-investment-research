---
description: "Tasks for market structure and technical levels"
---

# Tasks: Market structure and technical levels

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/021-market-structure-levels/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/cli.md`, `contracts/settings.md`, `quickstart.md`

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Synthetic data only.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: The user story the task belongs to; only in user story phases

**Reference fixtures** (all domain tasks): one JSON file per case in `tests/fixtures/synthetic/structure/`, holding the bars, the settings, the expected values and the hand-worked steps that give them (research R9, REQ-016). `tests/unit/test_structure_reference.py` runs every file in the folder. Never fill an expected value from the code's output.

## Phase 1: Setup

Nothing to set up: no new dependency.

---

## Phase 2: Foundational

**Purpose**: Settings and domain values that every story needs.

- [ ] T001 Add `StructureSettings` as `technicals.structure` in `src/agentic_investment_research/application/settings_models.py`, with the checks of `contracts/settings.md` (REQ-002, REQ-003), the defaults in `config/technicals.yaml`, and `SETTINGS_VERSION = 13` in `application/settings.py`. Test in `tests/unit/test_settings.py`: the defaults pass, each check fails at its boundary and names its keys and no values, and a `config/local/` override applies (SC-001). Update tests that assert version 12
- [ ] T002 Create `src/agentic_investment_research/domain/structure.py` with `StructureParameters`, `SwingPoint.kind`/`.label`, `MarketState.label`, `PriceZone.role`/`.strength`, `StructureResult.status`/`.reason`/`.needed`/`.available`/`.content` and their invariants, as in `data-model.md`; map the settings of T001 to `StructureParameters`. Test the invariants in `tests/unit/test_structure.py` and add the fixture runner `tests/unit/test_structure_reference.py`

**Checkpoint**: Settings load and the domain values refuse invalid combinations.

---

## Phase 3: User Story 1 - Swing points and market state, without look-ahead (Priority: P1)

**Goal**: Swing points with confirmation dates and labels, and the market state.

**Independent Test**: `uv run pytest tests/unit -k structure` on series with known turning points.

- [ ] T003 [US1] TEST-FIRST: implement swing points and their labels in `domain/structure.py` (REQ-004, REQ-005; US1-AS6, US1-AS7). Test in `tests/unit/test_structure.py`: 4 and 5 following sessions, ties 3 and 6 or more apart, one session that is both a high and a low, the tolerance exactly at and above 1%, missing sessions counted as stored bars. Use the 34-digit context and compare by multiplying (research R3)
- [ ] T004 [US1] TEST-FIRST: implement the market state in `domain/structure.py` (REQ-006; US1-AS1 to US1-AS5), with the reference prices of research R3 and `insufficient_swings`. Fixtures: uptrend, downtrend, range, higher highs with lower lows, broken uptrend and downtrend; also `swing_comparisons: 2`, a range narrower than the minimum and a close exactly at the tolerance
- [ ] T005 [US1] TEST-FIRST: add `compute_structure` in `domain/structure.py`, returning the three results (zones empty until T006), and no look-ahead (REQ-009; US1-AS8). Test in `tests/unit/test_structure.py` that results from a series cut at D equal those computed at D before later bars existed

**Checkpoint**: Swings and states match the hand-worked values.

---

## Phase 4: User Story 2 - Support and resistance zones (Priority: P1)

**Goal**: Zones with band, touches, role, strength and confirmation date.

**Independent Test**: Series with planted turning points at known levels.

- [ ] T006 [US2] TEST-FIRST: implement zones in `domain/structure.py` and return them from `compute_structure` (REQ-007, REQ-008; US2-AS1 to US2-AS6). Fixtures: support, resistance, `at_price` inside and on an edge, mixed highs and lows, the 100 / 101.4 / 102.8 anchoring case, strong and each way of not being strong (age exactly 120 and 121), no zones with `ok`, all touches at one price, confirmation date of the `zones.min_touches`-th confirmed touch

**Checkpoint**: Bands, touches, roles and strength match the hand-worked values.

---

## Phase 5: User Story 3 - "Unavailable", never estimated (Priority: P1)

**Goal**: Each shortfall gives a reason and no content.

**Independent Test**: Histories one short of each need and exactly at it.

- [ ] T007 [US3] TEST-FIRST: implement the reasons and their order in `compute_structure` (REQ-010, research R7; US3-AS1 to US3-AS5). Test in `tests/unit/test_structure.py`, with an insufficient-history fixture: 59 and 60 sessions, too few swings with `ok` swings and zones, a bar with no high or low, no bars, splits pending, adjustment off, two causes at once, and that no `unavailable` result has content

**Checkpoint**: The domain part is complete.

---

## Phase 6: User Story 4 - Stored once, recomputed from stored data only (Priority: P1)

**Goal**: The update stores results with parameters and source series, adds nothing for the same input, and sends no request.

**Independent Test**: Run the update twice, after a setting change and after a split, counting rows and requests.

- [ ] T008 [US4] TEST-FIRST: add the series key and parameters key to `domain/structure.py` (research R4, R6). Test in `tests/unit/test_structure.py`: provider, adjustment, split events, date, close, high or low change the key; volume and order do not; `1.0` and `1` give one parameters key
- [ ] T009 [US4] Add table `structure_results` in `infrastructure/database/tables.py` and `migrations/versions/0006_structure_results.py` (`data-model.md`, columns `structure_results.kind`, `.status`, `.reason`, `.needed`, `.available`, `.content`, `.series_key`, unique key, index, append-only triggers), the `StructureStore` port in `application/structure.py` and `PostgresStructureStore` in `infrastructure/database/structure.py` (REQ-011, REQ-012). Test in `tests/integration/test_structure_store.py`: exact decimal round trip, each check, append-only, store once (US4-AS1), the current rule including adjustment and a setting changed back. Update tests that assert the head revision
- [ ] T010 [US4] TEST-FIRST: add the structure step in `application/structure.py` (REQ-001, REQ-009; research R2, R7). Rename `_series` to `read_series` in `application/price_history.py`; adjust with only the split events up to the newest bar. Test in `tests/unit/test_structure_use_case.py`: held, benchmark and watchlist targets, a later-dated split ignored, `no_history`, `splits_pending`, `adjustment_off`, as-of with no bars, a shorter history than `history_days`, one failing instrument does not stop the others
- [ ] T011 [US4] Run the step from `update_market_data` in `application/market_data.py` after the indicators, with `StructureSummary` and `structure_failed` in `MarketDataSummary`, and wire the store and parameters in `interfaces/composition.py` and every caller (REQ-013; US4-AS2 to US4-AS4). Test in `tests/integration/test_structure_update.py` with replay and a frozen clock: same requests with and without the step and after a setting change, a new split gives new current results and keeps the old, indicator values unchanged, a failed step leaves prices stored
- [ ] T012 [US4] TEST-FIRST: log `structure_computed` per source with counts only (REQ-015, `contracts/settings.md`); add the event in `application/log_fields.py`. Test in `tests/unit/test_structure_privacy.py` that no seeded ISIN, symbol, price, swing date, band or label appears in any log record or span after a successful and a failed update; extend `tests/unit/test_log_fields.py`

**Checkpoint**: Computing twice adds nothing and no request is added.

---

## Phase 7: User Story 5 - Results match independent references (Priority: P1)

**Goal**: Every definition is proved against references and generated series.

**Independent Test**: The reference and property tests pass.

- [ ] T013 [P] [US5] Add Hypothesis tests in `tests/unit/test_structure_property.py` (US5-AS3, US1-AS8): confirmation exactly `right_bars` sessions after the swing, zone width, no swing in two zones, cut series and later splits give the same result
- [ ] T014 [P] [US5] Check `tests/fixtures/synthetic/structure/` covers every case of US5-AS1 and that each file shows its steps (US5-AS2); add a test in `tests/unit/test_structure_reference.py` that fails when a required case or its steps are missing
- [ ] T015 [P] [US5] Add the speed test `tests/unit/test_structure_speed.py`, marked `slow`: 100 instruments of 260 sessions in under 5 seconds (SC-008)

**Checkpoint**: References match exactly.

---

## Phase 8: User Story 6 - See the structure in `status` (Priority: P2)

**Goal**: The counts in `import` and the values in `status`.

**Independent Test**: Seed results and run `status`.

- [ ] T016 [US6] Print the `Structure:` block of `import` in `interfaces/cli/main.py`, carried through `application/importing.py`, as in `contracts/cli.md` (REQ-013; US6-AS4). Test in `tests/unit/test_cli.py` and `tests/integration/test_structure_update.py`: counts per source, also with no file imported, and the exit code unchanged on a failure
- [ ] T017 [US6] Add the structure status reader in `application/structure.py` and `application/status.py`, with staleness by `value_freshness` (research R8), and the `Market structure` section in `interfaces/cli/main.py`, `cli/formatting.py` and `cli/status_markdown.py`, as in `contracts/cli.md` (REQ-014; US6-AS1 to US6-AS3). Wire in `interfaces/composition.py`. Test in `tests/unit/test_structure_status.py`: each state, zones, shared and state-only reasons, stale, none computed, no targets, both outputs, and that nothing is written

**Checkpoint**: `status` shows current results for every target.

---

## Phase 9: Polish

- [ ] T018 [P] Update `docs/brd/08-configuration.md` (keys and defaults, slice 11 instead of 10, settings version 13), `docs/architecture/domain-model.md` (the structure result), `docs/guide/market-data.md` and `docs/guide/investment-settings.md` (REQ-017, SC-001)
- [ ] T019 Run every check in `CLAUDE.md` and the automated part of `specs/021-market-structure-levels/quickstart.md`; the maintainer runs the part on their own installation

---

## Dependencies & Execution Order

- T001, T002, then T003 to T007 in order (one domain module), then T008 to T012 in order, then T016 and T017.
- US2 needs the swings of US1. US3 completes `compute_structure`. US4 needs US1 to US3. US6 needs US4.
- T013 to T015 need T007 (T013 cut-series cases also use T008's inputs only through bars, so no wait). T018 needs T017. T019 is last.

## Parallel examples

- **US5**: T013, T014 and T015 touch separate files and can run together after T007.
- **US5 with US4**: T013 to T015 can run beside T008 to T012.
- **US1 to US4, US6**: tasks within each share files or depend on the one before, so they run in order.

## Implementation strategy

- **First increment**: T001 to T005 (US1): swings and market state, proved in the domain, with no storage or output.
- Then zones (T006), "unavailable" (T007), storage and update (T008 to T012), output (T016, T017).
- The slice ships as a whole: the investor sees nothing until T017.

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1 to AS5 (REQ-006) | T004 | test_structure.py, test_structure_reference.py |
| US1-AS6, AS7 (REQ-004, REQ-005) | T003 | test_structure.py |
| US1-AS8 (REQ-009, SC-002) | T005, T010, T013 | test_structure.py, test_structure_use_case.py, test_structure_property.py |
| US2-AS1 to AS6 (REQ-007, REQ-008, SC-003) | T006 | test_structure.py, test_structure_reference.py |
| US3-AS1 to AS5 (REQ-010) | T007, T010 | test_structure.py, test_structure_use_case.py |
| US4-AS1 (REQ-011, REQ-012, SC-004, SC-006) | T008, T009 | test_structure_store.py |
| US4-AS2 to AS4 (REQ-013, SC-007) | T011 | test_structure_update.py |
| US5-AS1 to AS3 (REQ-016, SC-005) | T003 to T007, T013, T014 | test_structure_reference.py, test_structure_property.py |
| US6-AS1 to AS3 (REQ-014) | T017 | test_structure_status.py |
| US6-AS4 (REQ-013) | T016 | test_cli.py, test_structure_update.py |
| REQ-001 | T010 | test_structure_use_case.py |
| REQ-002, REQ-003, SC-001 | T001, T018 | test_settings.py |
| REQ-015 | T012 | test_structure_privacy.py |
| REQ-017 | T018 | review of the documents |
| SC-008 | T015 | test_structure_speed.py |
