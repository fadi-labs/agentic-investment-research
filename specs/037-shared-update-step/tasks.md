# Tasks: Shared Update Step

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/037-shared-update-step/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/cli.md

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. All data is synthetic, the clock is frozen and provider answers are recorded or faked (`tests/feeds_fakes.py`, `tests/filings_fakes.py`).

## Format: `[ID] [P?] [Story] Description`

Code paths below are under `src/agentic_investment_research/`. `R1` to `R10` are decisions in research.md.

## Phase 1: Setup

None. No new package. T017 adds a migration and T018 a setting field.

---

## Phase 2: Foundational

**Purpose**: the period rule and the last success that every kind reads.

- [X] T001 [P] TEST-FIRST: create domain/update.py with `UpdatePeriod` (data-model.md `UpdatePeriod.first`, `UpdatePeriod.last`, `UpdatePeriod.unchecked`), the period function of R2 and the instrument order of R5 (REQ-005, REQ-006, REQ-011, US1-AS3, US1-AS4, US2-AS3). Test in tests/unit/test_update_domain.py: every row of the R2 table, a success exactly at the limit, a UTC day boundary, 20 days with a limit of 14 gives 6 unchecked days, and holdings before watchlist, never fetched first, then oldest, then id
- [X] T002 [P] Add `last_success` of data-model.md Ports to `FilingsStore` in application/filings.py, `FeedStore` in application/feeds.py, infrastructure/database/evidence.py and the fakes (REQ-004, R3). Test in tests/integration/test_evidence_store.py and tests/integration/test_feeds_store.py: the time moves on `fetched` and `unchanged`, stays on `failed` and `not_fetched`, and is per source, section and instrument

**Checkpoint**: all tests pass

---

## Phase 3: User Story 1 - One step brings everything up to date (P1) MVP

**Goal**: `import` fetches all six kinds and names the periods.

**Independent Test**: `import` with a new synthetic file and recorded answers stores and prints every kind.

- [X] T003 [P] [US1] In application/filings_update.py, when no `first` is given take the period per instrument and section from T001 (first fetch `evidence.lookback_days`, later at most the new `FilingsConfig.max_lookback_days` in application/filings.py, data-model.md `FilingsConfig.max_lookback_days`), set `FilingsFetchResult.period` and report progress per instrument (REQ-006, US1-AS3, US1-AS4). Test in tests/unit/test_filings_update.py: first fetch 400 days, later from the last success, a failed or skipped first fetch stays 400, filings and fundamentals independent, an explicit `first` still wins
- [X] T004 [P] [US1] In application/news_update.py, take the period per instrument from T001, set `NewsResult.period` (none when nothing was due to be asked) and report progress (REQ-005, US1-AS3, US1-AS4). Test in tests/unit/test_news_update.py: never fetched, 3 days ago, disabled, not covered
- [X] T005 [P] [US1] In application/announcements_update.py, ask from the earliest first day any candidate needs, save `announcements:<id>` successes only when every feed of the provider answered, and set `AnnouncementsProviderResult.period` (REQ-004, REQ-005, R3, data-model.md `AnnouncementsProviderResult.period`). Test in tests/unit/test_announcements_update.py: a new watchlist instrument beside an old one looks back the full period with no gap, one failed feed saves no instrument success
- [X] T006 [US1] Create application/evidence_update.py with `EvidenceSummary` (data-model.md) and the run of the three use cases over held and watchlist instruments from `target_inputs()`, ordered by T001; benchmarks-only and sold instruments are left out (REQ-003, R5). Test in tests/unit/test_evidence_update.py: who is asked, the order per kind, `nothing_to_fetch`
- [X] T007 [US1] Rename application/import_run.py to application/update_step.py and `run_import` to `run_update`; run the evidence after the market data, inside the lock, and add `ImportSummary.evidence` in application/importing.py; a failed market update no longer ends the run, a failed instrument resolution still does (REQ-001, REQ-002, US1-AS1, US1-AS2, R1). In interfaces/composition.py build the three use cases before the step (R7) and in interfaces/cli/main.py catch `SettingsError`, print it and fail. Update every reference to the old names. Test the order, the lock and both failures in tests/unit/test_update_step.py, and the refused adapter in tests/unit/test_cli.py
- [X] T008 [US1] Create interfaces/cli/render/evidence.py and call it from render/import_summary.py, as contracts/cli.md except `Not checked`; add the three steps to application/progress.py and render/progress.py (REQ-009). Test in tests/unit/test_evidence_render.py and tests/unit/test_progress.py: periods, counts without zeros, off, skipped and failed by reason, nothing to fetch, no name, ticker or title
- [X] T009 [US1] End-to-end test in tests/integration/test_update_step.py (US1-AS1, US1-AS2, REQ-007, REQ-014, SC-001): a new file with a holding and a watchlist instrument gets every kind stored with source, publication and retrieval time, the new holding included; a second case with no file still fetches. Adjust tests/integration/test_import.py and test_market_data_import.py where the output or calls changed

**Checkpoint**: `import` brings everything up to date

---

## Phase 4: User Story 2 - Nothing twice, and gaps are visible (P1)

**Goal**: reruns add nothing; unchecked days are named.

**Independent Test**: run twice, move the clock past the look-back, run again.

- [X] T010 [US2] Add the `Not checked` lines to interfaces/cli/render/evidence.py: the unchecked range of T001 and the existing feed and news answer gaps, grouped by kind, provider and dates with an instrument count, none for a source that is off or does not cover (REQ-010, US2-AS3, US2-AS4, R4). Test in tests/unit/test_evidence_render.py, including a provider off and then on again
- [X] T011 [US2] In tests/integration/test_update_step.py: a second run stores no broker row, price, rate, filing, figure, announcement or news item; a newer market close is fetched and replaces the older price as current; a clock 20 days later names 6 days (REQ-008, US2-AS1, US2-AS2, US2-AS3, SC-002, SC-003)

**Checkpoint**: reruns are safe and gaps are printed

---

## Phase 5: User Story 3 - A failing or limited source does not spoil the rest (P2)

**Goal**: failures stay in their own place.

**Independent Test**: replay a failure and a rate limit for one source.

- [X] T012 [US3] TEST-FIRST: give each kind in application/evidence_update.py its own failure boundary, marking `EvidenceSummary.failed`, logging type and place only, and print `<Kind> could not be updated.` in render/evidence.py (REQ-013, US3-AS4, R6). Test in tests/unit/test_evidence_update.py: each kind raising in turn, the others still run, and no name, ticker, address, key or message text in any log record
- [X] T013 [US3] In tests/integration/test_update_step.py: news fails while the rest is stored and the exit code is unchanged; a rate-limited and a failed source keep their earlier last success and the next run asks from it (REQ-004, REQ-012, US3-AS1, US3-AS2, SC-004)
- [X] T014 [US3] In tests/integration/test_update_step.py: with a budget smaller than what is due, every holding is requested before any watchlist instrument, for filings, news and prices, and the output counts what was not fetched (REQ-011, US3-AS3, SC-005)

**Checkpoint**: all stories work

---

## Phase 6: Polish

- [X] T015 [P] Update docs/brd/03-functional-requirements.md (FR-085), docs/brd/08-configuration.md and config/README.md (`max_lookback_days`, `evidence.lookback_days`), docs/brd/05-data-sources.md, a row in docs/brd/decision-log.md, docs/architecture/context.md and domain-model.md, docs/guide/ (reference.md, importing.md, investment-settings.md) and README.md where `import` or the limits are now wrong. Verify: search for "does not fetch filings" finds nothing
- [X] T016 Run every fast check of CLAUDE.md and the single file tests/integration/test_update_step.py (quickstart.md). Verify: all pass

---

## Dependencies & Execution Order

- T001 and T002, then US1, US2, US3, Polish
- T003, T004 and T005 are parallel; T006 needs them, T007 needs T006, T008 and T009 need T007
- US2 and US3 need US1; they do not need each other, but share the integration test file

**Parallel example**: T003, T004, T005 (three separate use cases and test files).

## Implementation Strategy

US1 alone is a usable increment. US2 and US3 belong to the same pull request: the slice is not done without them.

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1, US1-AS2 (REQ-001, REQ-002, REQ-003, REQ-014) | T006, T007, T009 | tests/integration/test_update_step.py |
| US1-AS3, US1-AS4 (REQ-005, REQ-006, REQ-009) | T001, T003 to T005, T008 | tests/unit/test_update_domain.py and the use case tests |
| REQ-007 | T009 | tests/integration/test_update_step.py |
| US2-AS1, US2-AS2 (REQ-008) | T011 | tests/integration/test_update_step.py |
| US2-AS3, US2-AS4 (REQ-010) | T001, T010, T011 | tests/unit/test_evidence_render.py |
| US3-AS1, US3-AS2 (REQ-004, REQ-012) | T002, T013 | tests/integration/test_update_step.py |
| US3-AS3 (REQ-011) | T001, T006, T014 | tests/integration/test_update_step.py |
| US3-AS4 (REQ-013) | T012 | tests/unit/test_evidence_update.py |

## Added after the first build

- [X] T017 [US1] Migration infrastructure/database/migrations/versions/0012_announcement_instruments.py for the `announcements:<id>` subject (R9, data-model.md). Covered by the tests of T002 and T005
- [X] T018 [US1] TEST-FIRST: optional `ticker` on a watchlist entry (REQ-015, US1-AS5, R10; data-model.md `InstrumentSettings.ticker`, `ListedInstrument.ticker`) in application/settings_models.py, application/instruments.py and domain/instruments.py; raise `SETTINGS_VERSION` in application/settings.py to 25. Test the order broker, then watchlist, then stored, a changed watchlist ticker, and in tests/integration/test_update_step.py a US instrument only on the watchlist that gets filings and news without a ticker set by SQL
- [X] T019 [US1] Docs for T018: config/README.md, docs/brd/08-configuration.md (field and settings version), docs/brd/decision-log.md, docs/guide/ (investment-settings, watchlist-and-benchmarks, reference: replace the limit that a watchlist entry has no ticker), then the fast checks and tests/integration/test_update_step.py
