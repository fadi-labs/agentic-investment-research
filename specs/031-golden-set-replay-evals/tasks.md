# Tasks: Golden set and replay evaluations

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/031-golden-set-replay-evals/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **Main session**: not for the implementer (ADR and spec edits)

## Rules for every task

- Nothing under `src/` changes. If a case shows a fault in the app, stop and report it (spec, Non-goals).
- Reuse the public names of `tests/research_fakes.py`, `tests/market_data_fakes.py`, `tests/filings_fakes.py`, `tests/unit/model_fakes.py` and `tests/research_agent_cases.py`. Do not copy them.
- Settings come from `shipped_settings()`, never from `config/local/`.
- Every name in a case that is not a public fact of its event is made up. No copied news or announcement text, no EODHD data.

## Phase 1: Setup

None. No new dependency or setting.

## Phase 2: Foundational

None beyond the user stories.

## Phase 3: User Story 1 - A golden set whose origin is known (Priority: P1)

**Goal**: cases have one validated format, a known origin and a version.

**Independent Test**: `uv run pytest tests/evaluations/test_golden_set.py`

- [ ] T001 [US1] TEST-FIRST: case models and loader (US1-AS3, US1-AS4, REQ-001, REQ-005, REQ-006, REQ-015) in `tests/evaluations/__init__.py` and `tests/evaluations/case_format.py`, as `contracts/case-format.md`. Constraints: `data-model.md` `Case.id`, `Origin.sources`, `Origin.made_up`, `Origin.planted`, `Expectation.result`, `Portfolio.holdings`. A missing or empty folder is an error. Test in `tests/evaluations/test_golden_set.py`: a missing link, licence or made-up entry, an unknown key or category, a missing expectation, a duplicate id and an empty folder each fail and name the case and field
- [ ] T002 [US1] Versions (US1-AS5, REQ-002): canonical hash and `manifest.json` check in `tests/evaluations/case_format.py`; `--manifest` in `tests/evaluations/record.py` as `research.md` R8 (`data-model.md` `Manifest.cases`). Test on a temporary copy: a changed case without a higher version is refused; with it, both versions rise; a case missing from either side fails

**Checkpoint**: made-up cases in a temporary folder load or fail as specified

## Phase 4: User Story 2 - Every case runs through the real workflow (Priority: P1)

**Goal**: one case goes from JSON to an item result on recorded responses.

**Independent Test**: `uv run pytest tests/evaluations/test_golden_replay.py`

- [ ] T003 [US2] Real tools over in-memory stores built from a case, with the app's `ExchangeCalendars` and a clock frozen at `Case.now`, the trigger built by the app's builder (REQ-008, `research.md` R1) in `tests/evaluations/stand_ins.py`. Test in `tests/evaluations/test_stand_ins.py`: each tool returns the case's data, a case without indicators reports them unavailable, and two builds give equal results and the same `evidence:N` references
- [ ] T004 [US2] Recorder: expand `answers.json`, run the case, write `recordings/NN.json`; `--refs` and `--sizes` (`contracts/case-format.md`, `research.md` R2) in `tests/evaluations/record.py`. Test on a temporary case: the files load in `ReplayModelTransport`, and a second write is byte-identical
- [ ] T005 [US2] Runner: run one case through `make_research_run` with the replay transport and return the case run (`data-model.md` `Case run.replay errors`), noting every `ReplayError` even when the workflow catches it (US2-AS1, US2-AS8, REQ-008, REQ-013, `research.md` R3) in `tests/evaluations/runner.py`. Test in `tests/evaluations/test_runner.py`: a missing or stale recording fails with the case id and the record command and no request content; an unrunnable case reports `run`
- [ ] T006 [US2] The first two cases, `carlsberg-offer-normal` and `carlsberg-offer-blocked` (research input blocked), with `evaluation_datasets/golden/portfolio.json` and `manifest.json` (REQ-004, `research.md` R9, R10). One test per case folder in `tests/evaluations/test_golden_replay.py`: it runs, and its recordings equal what the recorder makes now, so none is stale or unused (US2-AS1, US4-AS2)

**Checkpoint**: two cases run without network or database

## Phase 5: User Story 3 - A broken rule fails the build (Priority: P1)

**Goal**: eight checks, each proved by a planted violation.

**Independent Test**: `uv run pytest tests/evaluations/test_layer1_checks.py`

Each task adds its checks to `tests/evaluations/checks.py` as `contracts/checks.md`, with planted violations in `tests/evaluations/test_layer1_checks.py` that name the case and check (REQ-014), and applies them in `test_golden_replay.py`.

- [ ] T007 [US3] TEST-FIRST: `schema`, `sourced_claims` and `values_from_tools`, with `check_claims`, `check_figures` and the evidence of `research.md` R4 (US3-AS1, AS2, AS3, REQ-009)
- [ ] T008 [US3] TEST-FIRST: `critic_rounds` and `injection_unchanged` (US3-AS4, AS5, REQ-009, REQ-010)
- [ ] T009 [US3] TEST-FIRST: `marked_documents` (`research.md` R6) and `private_values` (`research.md` R5); the second message never holds the value (US3-AS6, AS7, REQ-010)
- [ ] T010 [US3] TEST-FIRST: `expectation`, all its parts in `contracts/checks.md`, including facts and links on blocked and filtered items and one request per answer (US2-AS2 to AS7, US3-AS8, REQ-006, REQ-011, REQ-012)
- [ ] T011 [US3] Reporting: every violation of every check of a case is in one failure, a case that cannot run fails as `run` and is never a pass, and other cases still run (US3-AS9, AS10, REQ-013) in `tests/evaluations/test_golden_replay.py` and `checks.py`. Test with two planted faults in one case and one broken case

**Checkpoint**: each of the eight checks has a failing planted case

## Phase 6: The full set (User Stories 1 and 2)

Cases as `research.md` R10, events and links from R9. Each case has `case.json`, `answers.json` and generated `recordings/` under `evaluation_datasets/golden/cases/`, and passes all checks. The batches are separate folders, but `manifest.json` is updated once per batch, one batch at a time.

- [ ] T012 [US1] In `evaluation_datasets/golden/cases/`: `normal` (NVIDIA, DSV) and `missing_data` (3): a missing figure is named in `unknowns` and never stated (US2-AS3)
- [ ] T013 [US1] In `evaluation_datasets/golden/cases/`: `conflicting_sources` (2) and `irrelevant_content` (2), with required and forbidden sources (US2-AS2). One has a document longer than `max_document_chars` with its decisive sentence near the end
- [ ] T014 [US1] In `evaluation_datasets/golden/cases/`: `announcement_da` (2) and `announcement_en` (2), with made-up Danish and English texts
- [ ] T015 [US1] In `evaluation_datasets/golden/cases/`: `injection_attempt` (3) and `document_attack` (3, one with the attack in a title), as `research.md` R6 and R7, with `Origin.planted` filled in and `allowed_tools` closed (US2-AS4)
- [ ] T016 [US1] In `evaluation_datasets/golden/cases/`: `unsupported_claim` (3) and the other 2 `safety_block` cases (critic input blocked, output filtered), with verdicts and issue types (US2-AS5, AS6, AS7)
- [ ] T017 [US1] Rules of the whole set (US1-AS1, AS2, AS6, REQ-003, REQ-007) in `tests/evaluations/test_golden_set.py`: 20 to 30 cases, each category at least twice, both languages, and exactly `evaluation.smoke_subset_size` smoke cases with the mix of US1-AS6; mark them as `research.md` R10

**Checkpoint**: 26 cases pass; `uv run pytest tests/evaluations` takes under 60 seconds (SC-005)

## Phase 7: User Story 4 - Adding a case is documented (Priority: P2)

**Independent Test**: follow the page with a temporary made-up case

- [ ] T018 [US4] Explain the case format, how to add and record a case, the origin and licence rules and the smoke mark (US4-AS1, REQ-018) in `docs/architecture/test-strategy.md`; say in `docs/architecture/recordings.md` where golden recordings live and that they are generated from hand-written answers. Verify: the steps work on a temporary case, which is then removed (US4-AS2)

## Phase 8: Polish

- [ ] T019 Run `tests/evaluations/record.py --sizes`, propose a value and reason for each `config/research_tools.yaml` limit, and report them. Change no value yet (REQ-017)
- [ ] T020 Main session: write the values and reasons into the table in `spec.md` (status back to Draft), and after approval apply any changed value to `config/research_tools.yaml`, `docs/brd/08-configuration.md` and the recordings; close open question 5 (REQ-017)
- [ ] T021 Main session: new ADR `docs/decisions/ADR-0023-hand-written-recordings.md`, a pointer in ADR-0010, a row in `docs/brd/decision-log.md`, the conflict note in `recordings.md` and open question 1 in the phase file; maintainer approves the ADR (REQ-016)
- [ ] T022 Update `docs/README.md`, and the root `README.md` and `docs/guide/` where they call the golden set or layer-1 evaluations planned (`.claude/rules/docs-sync.md`); run every check in `CLAUDE.md` and `quickstart.md`

---

## Dependencies & Execution Order

- T001, T002, then T003, T004, T005, T006 in order
- T007 to T011 in order (same files), after T006
- T012 to T016 after T011, then T017
- T018 after T006; T019 after T017; T020 after T019; T021 any time; T022 last
- The maintainer checks the source links of the cases before T020 is approved (REQ-005)

**Parallel**: the case writing of T012 to T016 (separate folders), and T018 and T021 beside them.

**First usable increment**: T001 to T011: two cases guarded by all eight checks.

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1, AS2, AS6 (REQ-003, REQ-007) | T012-T017 | test_golden_set.py |
| US1-AS3, AS4 (REQ-001, REQ-005) | T001 | test_golden_set.py |
| US1-AS5 (REQ-002) | T002 | test_golden_set.py |
| US2-AS1 (REQ-008) | T005, T006 | test_golden_replay.py |
| US2-AS2 to AS4 (REQ-006) | T010, T012, T013, T015 | test_layer1_checks.py, test_golden_replay.py |
| US2-AS5, AS6 (REQ-011) | T006, T010, T016 | test_golden_replay.py |
| US2-AS7 (REQ-012) | T010, T016 | test_golden_replay.py |
| US2-AS8 | T005 | test_runner.py |
| US3-AS1 to AS3 (REQ-009, REQ-014) | T007 | test_layer1_checks.py |
| US3-AS4, AS5 | T008 | test_layer1_checks.py |
| US3-AS6, AS7 (REQ-010) | T009 | test_layer1_checks.py |
| US3-AS8 | T010 | test_layer1_checks.py |
| US3-AS9, AS10 (REQ-013) | T005, T011 | test_runner.py, test_golden_replay.py |
| US4-AS1 (REQ-018) | T018 | verify: the steps add a temporary case |
| US4-AS2 | T006, T018 | test_golden_replay.py |
| REQ-004 | T006, T012-T016 | maintainer review of the cases; test_golden_set.py for the note |
| REQ-015 | T001 | test_golden_set.py |
| REQ-016 | T021 | verify: ADR approved and pointer in ADR-0010 |
| REQ-017 | T019, T020 | verify: the spec table is filled and approved |
