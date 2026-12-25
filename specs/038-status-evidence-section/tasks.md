# Tasks: News, Filings and Announcements in Status

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/038-status-evidence-section/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/cli.md

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. All data is synthetic, the clock is frozen and no test sends a request.

## Format: `[ID] [P?] [Story] Description`

Code paths below are under `src/agentic_investment_research/`. `R1` to `R7` are decisions in research.md.

## Phase 1: Setup

None. No new package, setting or migration.

---

## Phase 2: Foundational

**Purpose**: the state rule, the standings and the stored reads that every row needs.

- [X] T001 [P] Create domain/evidence_status.py with `EvidenceState` and the state rule of data-model.md "State rule" (`EvidenceRow.state`, `EvidenceRow.reason`), taking `rules.max_lookback_days` as a value (REQ-004, R2). Table test in tests/unit/test_evidence_status_domain.py: every row of the table, the order between rows, and a success exactly at and one day past the limit
- [X] T002 Add public `standing` of data-model.md `Standing` to application/filings_update.py, application/news_update.py and application/announcements_update.py, and make each `run()` use it, so the rule exists once (R1). Test in tests/unit/test_filings_update.py, test_news_update.py and test_announcements_update.py: each blocked reason (no source, no contact, off, no key, market not served, no ticker) and none sends a request; the existing run tests still pass
- [X] T003 [P] Create the `EvidenceStatusReader` port and `ItemSummary` in application/evidence_status.py (data-model.md "Ports", `ItemSummary.count`, `ItemSummary.oldest`, `ItemSummary.newest`) and implement it in infrastructure/database/evidence.py (R3, R4). Test in tests/integration/test_evidence_status.py: attempts of every subject, summaries per instrument and kind, items without a publication time, UTC days, a fixed number of queries
- [X] T004 [P] Make the choice of instruments in application/evidence_update.py public and use it there (REQ-001). Test in tests/unit/test_evidence_update.py: held and watched once, with the holdings; benchmarks and sold instruments left out

**Checkpoint**: all tests pass

---

## Phase 3: User Story 1 - See what each instrument has, and why not (P1) MVP

**Goal**: `status` shows a row per instrument and kind with source, state, date and reason.

**Independent Test**: stored synthetic attempts, then `status`.

- [X] T005 [US1] Build the rows in application/evidence_status.py from the standings, attempts and instruments (data-model.md `EvidenceRow.*`, `EvidenceStatus.rows`, "Order"; R2, R3). Test in tests/unit/test_evidence_status.py: US1-AS1 to US1-AS7 and the edge cases never fetched, no ticker, failed shared feed, instrument added since the last run, changed setting, and a failed filings match with older section attempts
- [X] T006 [US1] TEST-FIRST: add the section to application/status.py and application/status_report.py with its own failure boundary (REQ-007, REQ-008, data-model.md `EvidenceStatus.failed`) and wire reader and standings in interfaces/composition.py. Test in tests/unit/test_status.py: a reader that raises marks only this section, and the log holds no name, ticker or message text (US3-AS2)
- [X] T007 [US1] Create interfaces/cli/render/evidence_status.py per contracts/cli.md and print it from interfaces/cli/render/status.py. Test in tests/unit/test_evidence_status_render.py: columns, reasons, the setting named for `off`, "Nothing to show", "Could not be read", and escaped names
- [X] T008 [US1] End-to-end test in tests/integration/test_evidence_status.py: stored data for a US and a Danish instrument, `status` shows the rows of quickstart.md, sends no request and writes nothing but what `status` wrote before (REQ-006, SC-001 to SC-003)

**Checkpoint**: the section works in the terminal

---

## Phase 4: User Story 2 - See how far back the history goes (P1)

**Goal**: each row shows oldest, newest and count.

**Independent Test**: stored items with known dates.

- [X] T009 [US2] Put `ItemSummary` into the rows (data-model.md `EvidenceRow.history`) and the History column in interfaces/cli/render/evidence_status.py (REQ-005). Test in tests/unit/test_evidence_status.py and test_evidence_status_render.py: US2-AS1 to US2-AS3, undated items alone and mixed with dated ones

---

## Phase 5: User Story 3 - The same section in the report (P2)

**Goal**: `status --report` writes the same rows.

**Independent Test**: compare the report with the terminal.

- [X] T010 [US3] Add the section to interfaces/cli/status_markdown.py from the same rows, with names escaped as elsewhere in the report. Test beside the existing report tests: US3-AS1, the failed section, and a name holding `|` (SC-004)

---

## Phase 6: Polish

- [X] T011 Docs: docs/brd/03-functional-requirements.md (a new FR with the next free number), docs/brd/decision-log.md, docs/guide/importing.md and reference.md (`status`), docs/architecture/context.md where its `status` description changes
- [X] T012 Run the fast checks of CLAUDE.md and tests/integration/test_evidence_status.py

## Dependencies & Execution Order

- T001 to T004 first; T001, T003 and T004 can run in parallel, T002 touches the update use cases alone.
- T005 needs T001 to T004; T006 needs T005; T007 needs T005; T008 needs T006 and T007.
- T009 needs T007; T010 needs T009.
- T011 and T012 last.

## Parallel Example

T001, T003 and T004 together: each has its own files.

## Implementation Strategy

MVP is Phases 2 and 3: the terminal section answers which instrument has a problem and why. History and the report follow, each testable on its own.

## Added after the first build

- [X] T013 [US1] TEST-FIRST: no company filings for an ETF (REQ-009, US1-AS8, US1-AS9, R7, data-model.md `Standing`, `FilingsInstrument`) in domain/filings.py, application/filings.py, application/filings_update.py, application/evidence_update.py and application/evidence_status.py. Test in tests/unit/test_filings_update.py (no request, the reason, an instrument without a type unchanged) and test_evidence_status.py (the row, winning over a stored "company not found")
- [X] T014 [US1] Docs for T013: docs/guide/importing.md and reference.md, docs/brd/decision-log.md, then the fast checks and tests/integration/test_evidence_status.py
- [X] T015 [US1] One table per kind, without a kind column, in interfaces/cli/render/evidence_status.py and interfaces/cli/status_markdown.py (REQ-001, REQ-002, US1-AS1, R6, contracts/cli.md). Change tests/unit/test_evidence_status_render.py, the tests of the rows' order and the report tests to match, and update docs/guide/importing.md; then the fast checks
