---
description: "Tasks for zone strength from independent touches, breaks and rejection"
---

# Tasks: Zone strength from independent touches, breaks and rejection

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/032-zone-strength/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/cli.md`, `contracts/settings.md`, `quickstart.md`

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Synthetic data only.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: The user story the task belongs to; only in user story phases

**Reference fixtures**: one JSON file per case in `tests/fixtures/synthetic/structure/`, with bars, settings, expected values and the hand-worked steps that give them (research R8, REQ-014). Never fill an expected value from the code's output.

**Paths**: `domain/`, `application/`, `infrastructure/` and `interfaces/` are under `src/agentic_investment_research/`.

## Phase 1: Setup

Nothing to set up: no new dependency and no migration.

---

## Phase 2: Foundational

**Purpose**: Settings and values that every story needs. Strength still follows the old rule after this phase.

- [ ] T001 Add the five keys to `StrongZoneSettings` in `application/settings_models.py` with the checks of `contracts/settings.md` (REQ-002), the defaults in `config/technicals.yaml` and `SETTINGS_VERSION = 21` in `application/settings.py`. Add the five fields to `StructureParameters` in `domain/structure.py` (`data-model.md`, changed `StructureParameters`) without a default, map the settings to them, let `_parameters_of` in `infrastructure/database/structure.py` fill in `None` for a row that lacks them, and leave `None` out of `structure_parameters_key` (research R3). Test in `tests/unit/test_settings.py`: defaults, each check at its boundary naming its key and no value, a local file with only the two old keys (SC-007). Test in `tests/unit/test_structure.py`: the key of parameters without the new values equals the key stored before this change, written out in the test. Pass the five fields in every test that builds `StructureParameters`, including `tests/integration/test_structure_store.py`. Update the shared settings in `tests/unit/conftest.py` and tests that assert version 20
- [ ] T002 Generate the recordings again, because tool results now list five more parameters (research R6): `uv run python -m tests.research_agent_cases`, `uv run python -m tests.research_run_cases`, `uv run python -m tests.evaluations.record`. Check in the diff that only requests changed. Edit no answer or expectation; if one has to change, stop and report it. Verify with `uv run pytest tests/evaluations tests/unit -k "research or golden or record"`
- [ ] T003 Create `domain/zone_strength.py` with the values of `data-model.md` and their checks: `StrengthRule`, `Touch`, `StrengthReason`, `CountedTouch.rejection`, `ZoneAssessment.last_break`, `.counted`, `.typical_rejection` and `.reasons`. Add `StructureParameters.strength_rule()` and `PriceZone.assessment` with its rule against `PriceZone.strength` in `domain/structure.py` (research R1, R5). Test the checks in `tests/unit/test_zone_strength.py` and `tests/unit/test_structure.py`, including that `strength_rule()` raises on a `None` value

**Checkpoint**: Settings load, recordings match, and the values refuse invalid combinations.

---

## Phase 3: User Story 1 - `strong` ignores touches made before a break (Priority: P1)

**Goal**: The last break of a zone, and only later touches considered.

**Independent Test**: `uv run pytest tests/unit/test_zone_strength.py -k break`

- [ ] T004 [US1] TEST-FIRST: find the last break in `domain/zone_strength.py` (REQ-003; US1-AS1 to US1-AS5), comparing the margin by multiplying. Test in `tests/unit/test_zone_strength.py`: both directions, a fall and recovery, a role reversal, closes before the first touch, a close exactly at and just beyond the margin on each edge, closes inside the band leaving the side unchanged, a touch in the session of the break, a first session with both a high and a low

**Checkpoint**: Break dates match the hand-worked values.

---

## Phase 4: User Story 2 - Touches close together count once (Priority: P1)

**Goal**: The counted touches.

**Independent Test**: `uv run pytest tests/unit/test_zone_strength.py -k counted`

- [ ] T005 [US2] TEST-FIRST: select the counted touches in `domain/zone_strength.py` (REQ-004; US2-AS1 to US2-AS3). Test in `tests/unit/test_zone_strength.py`: 20, 26 and 32; gaps of 9 and 10; the restart after a break; a high and a low in one session; gaps counted in stored bars when sessions are missing

**Checkpoint**: Counted touches match the hand-worked values.

---

## Phase 5: User Story 3 - The price must have moved away (Priority: P1)

**Goal**: Rejections, the four conditions and the reasons; `find_zones` uses the new rule.

**Independent Test**: `uv run pytest tests/unit -k "structure or zone_strength"`

- [ ] T006 [US3] TEST-FIRST: measure rejections in `domain/zone_strength.py` with one division (REQ-005, research R2; US3-AS1, AS3, AS5). First take `true_range` out of `atr` in `domain/technicals.py` as a public function used by both, tested in `tests/unit/test_technicals.py` in each of its three cases, with the existing ATR references unchanged. Test in `tests/unit/test_zone_strength.py`: a low and a high, 9 and 10 sessions after, 14 and 15 sessions before, a true range that includes a gap from the previous close, a zero ATR, and a move that is exactly 2 ATR where the ATR itself does not divide evenly
- [ ] T007 [US3] TEST-FIRST: complete `assess_zone` with the conditions and reasons (REQ-006, REQ-007; US3-AS2, AS4). Test in `tests/unit/test_zone_strength.py`: each condition met and missed alone, age 120 and 121, the age taken from the newest touch after the break even when it is not a counted one, a median of an odd and an even count, the order of several reasons, no touch after the break giving `too_few_touches` only, and the window moving on: the same series without its oldest bars no longer has the break or touch that was in them. Touches given in the stored order (high before low) are judged low first and are not reordered in the zone
- [ ] T008 [US3] TEST-FIRST: call `assess_zone` from `find_zones` in `domain/structure.py` and remove the old rule. Add the fixtures of REQ-014 and the five parameters with a hand-worked assessment to the existing files; their bands, touches and roles must not change (SC-005, US2-AS4). Extend `tests/unit/test_structure_reference.py` to compare the assessment and to fail when a required case is missing. Update the parameters in `tests/unit/test_structure.py` and `tests/unit/test_structure_speed.py`, and the strong cases there
- [ ] T009 [P] [US3] Extend `tests/unit/test_structure_property.py` (US5-AS4, SC-001, SC-004): a cut series and later splits give the same assessment, no counted touch on or before the last break, counted touches at least the gap apart, strong exactly when there are no reasons
- [ ] T010 [P] [US3] Run `uv run pytest -m slow tests/unit/test_structure_speed.py` with the new rule and report the time (SC-008); change the code only if it is over the budget

**Checkpoint**: The domain part is complete and matches the references.

---

## Phase 6: User Story 5 - Stored once, with no new request (Priority: P1)

**Goal**: The assessment is stored; old rows stay readable and are never current.

**Independent Test**: The two integration files in `quickstart.md`.

- [ ] T011 [US5] TEST-FIRST: write and read `PriceZone.assessment` in `infrastructure/database/structure.py` as in `data-model.md`, stored content (REQ-008, REQ-009; US5-AS1, AS2). Test in `tests/integration/test_structure_store.py`: exact decimal round trip with an unknown and a known rejection, a seeded row of the old shape stays byte for byte the same, reads with no assessment under its own key and is not returned for the current key, storing twice adds nothing
- [ ] T012 [US5] Extend `tests/integration/test_structure_update.py` (REQ-010; US5-AS1, AS3): an update over old rows adds new current results, a changed new setting sends the same requests, indicator, swing and market state values are unchanged (SC-005, SC-006)
- [ ] T013 [P] [US5] TEST-FIRST: extend `tests/unit/test_structure_privacy.py` (REQ-013): no break date, rejection or reason in any log record or span
- [ ] T014 [P] [US5] Extend `tests/integration/test_research_tools_market.py` (REQ-012): zone items have exactly the six fields of `contracts/cli.md`, and a result of the old rule is reported as not stored

**Checkpoint**: Computing twice adds nothing, and no request or agent field is added.

---

## Phase 7: User Story 4 - See why a zone is not strong (Priority: P2)

**Goal**: Reasons and break dates in `status` and its report.

**Independent Test**: `uv run pytest tests/unit/test_structure_status.py`

- [ ] T015 [US4] Show `strong` or the reasons, and the last break, as in `contracts/cli.md` (REQ-011; US4-AS1 to US4-AS4): one function for the words in `interfaces/cli/formatting.py`, used by `structure_zones` and by `_zone` in `interfaces/cli/status_markdown.py`; update `ZONES_EXPLAINED`. Test in `tests/unit/test_structure_status.py`: each word, both forms of too few separate touches, 4 touches of which 2 are separate, `none computed` when only results of the old rule are stored, several reasons, a strong zone with a break, a zone without an assessment, the same words in both outputs, the header row unchanged (SC-002)

**Checkpoint**: Every zone says `strong` or why not.

---

## Phase 8: Polish

- [ ] T016 [P] Update `docs/brd/08-configuration.md` (keys, checks, version 21), `docs/brd/decision-log.md` (a new row with the old rule as history), `docs/architecture/domain-model.md`, `docs/guide/market-data.md`, `docs/guide/investment-settings.md` and, in `specs/021-market-structure-levels/`, `contracts/cli.md`, `contracts/settings.md` and `data-model.md` (REQ-015). Claude adds the pointer at REQ-008 in `specs/021-market-structure-levels/spec.md` in the main session
- [ ] T017 Run every fast check in `CLAUDE.md` and the automated part of `quickstart.md`; the maintainer runs the part on their own installation

---

## Dependencies & Execution Order

- T001, T002, T003, then T004 to T008 in order (one domain module).
- T009 and T010 need T008. T011 needs T008, and T012 needs T011. T013 needs T008. T014 needs T011.
- T015 needs T008. T016 needs T015. T017 is last.

## Parallel examples

- **US3**: T009 and T010 after T008.
- **US5**: T013 beside T011; T014 beside T012.
- **US4 with US5**: T015 can run beside T011 to T014.
- **US1, US2**: one task each in the same file, so they run in order.

## Implementation strategy

- **First increment**: T001 to T008: the new rule, proved in the domain.
- Then storage (T011 to T014) and output (T015).
- The slice ships as a whole: without T015, zones would lose `strong` with no reason shown.

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1 to AS5 (REQ-003) | T004 | test_zone_strength.py |
| US2-AS1 to AS3 (REQ-004) | T005 | test_zone_strength.py |
| US2-AS4 | T008 | test_structure_reference.py |
| US3-AS1, AS3, AS5 (REQ-005) | T006 | test_zone_strength.py |
| US3-AS2, AS4 (REQ-006, REQ-007) | T007 | test_zone_strength.py |
| US4-AS1 to AS4 (REQ-011) | T015 | test_structure_status.py |
| US5-AS1, AS2 (REQ-008, REQ-009) | T011, T012 | test_structure_store.py, test_structure_update.py |
| US5-AS3 (REQ-010) | T012 | test_structure_update.py |
| US5-AS4 (REQ-001) | T009 | test_structure_property.py |
| Edge case: the window moves on | T007 | test_zone_strength.py |
| Edge case: `none computed` before the first update | T015 | test_structure_status.py |
| REQ-002 | T001 | test_settings.py |
| REQ-012 | T002, T014 | recordings, test_research_tools_market.py |
| REQ-013 | T013 | test_structure_privacy.py |
| REQ-014 | T008, T011 | test_structure_reference.py, test_structure_store.py |
| REQ-015 | T016 | review |
| SC-008 | T010 | test_structure_speed.py |
