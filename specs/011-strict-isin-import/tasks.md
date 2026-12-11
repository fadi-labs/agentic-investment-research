# Tasks: ISIN required on import

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Approval note (2026-12-11)**: the maintainer approved changes made after approval: shared-sample coverage of every gap kind (REQ-009; invalid and ambiguous ISIN rows added to the example broker samples), the contract's held-file and group lines matching the code (spec 009 form), and two Assumptions added to `spec.md` (Nordnet blank holding ISIN never filled; gap before account mismatch). Also approved after the whole-slice review: the closing-lines placement in contracts/cli.md (after the held files, before the instruments and summary lines), the account-mismatch fill fix (a batch transactions file whose account references disagree with the stored one or with another file of the broker fills nothing), and conflicting overrides as an ISIN gap (`conflicting_overrides`). Status stays Approved.

**Input**: Design documents from `specs/011-strict-isin-import/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/cli.md](contracts/cli.md), [contracts/settings.md](contracts/settings.md), [quickstart.md](quickstart.md). Spec 010 merged to `main` first (plan, open input).

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Pure configuration with no behaviour of its own may use a named verification command instead.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: The user story this task belongs to; only in user story phases
- `US1-AS2` means User Story 1, acceptance scenario 2
- **TEST-FIRST**: High-risk behaviour, as listed in the constitution, principle II, and in the spec's Testing line: a held file storing nothing and staying in the import folder, a cash row never blocking, an override or the ISIN fill unblocking a row, and keeping names, tickers, ISINs and file names out of logs and traces

Short paths: `domain/`, `application/`, `infrastructure/` and `interfaces/` are under `src/agentic_investment_research/`. `db/` is `infrastructure/database/`. `fixtures/` is `tests/fixtures/synthetic/`. Every ISIN, name and ticker in fixtures and tests is made up, with valid check digits (spec 010 research R6). The gap functions are tested with plain values; `import_exports` with the fakes of `tests/unit/test_importing.py`; integration tests use a new database each, from the `settings` fixture, the test mapping folder of spec 010 and the Phase 1 frozen clock.

---

## Phase 1: Setup

- [X] T001 Add `SAMPLE_OVERRIDES` (synthetic overrides that close every ISIN gap of the shared Nordnet and examplebroker samples: the US stock without ISIN, the `SYNSP` corporate action, the invalid ISIN; extend spec 010's `SC001_OVERRIDES`) and a helper that writes them into a test settings copy, in `tests/brokers.py` (research R10). No behaviour yet (verify: `uv run pytest tests/integration/test_instruments.py` still passes)

---

## Phase 2: Foundational

- [X] T002 [P] TEST-FIRST: add `IsinGapReason`, `IsinGap`, `FillCandidate` and `MUST_CARRY_ISIN` (`# not a setting: brd/07 rule`) to `domain/instruments.py`, per data-model.md `IsinGap.row`, `IsinGap.reason`, `IsinGap.name`, `IsinGap.ticker`, `IsinGap.currency`, `IsinGap.market_known`, `FillCandidate.name`, `FillCandidate.ticker`, `FillCandidate.isin`, `FillCandidate.price_currency` and `MUST_CARRY_ISIN`; and `group_gaps` (grouped by name, ticker and currency as matching text, row count, first-row order; research R7). Test in `tests/unit/test_isin_gaps.py`: the types' invariants, grouping, order
- [X] T003 [P] Add `LookupLink` and `BrokersSettings.lookup_links` to `application/settings_models.py` per data-model.md `brokers.lookup_links` and contracts/settings.md, the five defaults of research R8 in `config/brokers.yaml` with a comment, and `SETTINGS_VERSION = 8` in `application/settings.py`. Test in `tests/unit/test_settings.py` and `tests/unit/test_settings_loader.py`: defaults load; `[]` accepted; a label too long or with a control character, a non-`https` or relative address, an unknown key and a 21st entry each stop start-up naming the file and key; `config show` lists the setting and version 8 (US3-AS4, US3-AS5)
- [X] T004 [P] Add `LedgerSession.fill_candidates(account)` to `application/importing.py` and its PostgreSQL query in `db/ledger.py`: name, ticker, ISIN and price currency of the account's stored transactions with a valid ISIN (research R5; data-model.md `FillCandidate`). Test in the ledger integration tests (`tests/integration/test_ledger.py`): only that account's rows, only valid ISINs, empty when none
- [X] T005 [P] TEST-FIRST: add the integer count field `isin_gaps` to `LogFieldName` and the count fields in `application/log_fields.py` and `config/logging.yaml` (spec 010 count mechanism; research R9). Test in `tests/unit/test_log_fields.py`, `test_logs.py` and `test_traces.py`: accepted as an int 0 to 1,000,000 only; text refused (US4-AS1)

**Checkpoint**: types, setting, query and log field ready.

---

## Phase 3: User Story 2 - Cash movements never block a transactions export (Priority: P1)

**Goal**: only buy, sell, dividend, split and corporate_action rows without an ISIN block a transactions file.

**Independent Test**: `transaction_gaps` on rows of every canonical type; then `import` of a transactions export with cash rows without ISIN.

- [X] T006 [US2] TEST-FIRST: implement `transaction_gaps(rows, overrides)` in `domain/instruments.py` (research R2): a gap for a row whose type is in `MUST_CARRY_ISIN`, with no valid ISIN, and no override matching it by name or ticker (matching text) that sets `isin`; reason `missing_isin` or `invalid_isin`. Test in `tests/unit/test_isin_gaps.py`: each of the five types blocks; interest, deposit, withdrawal, fee, tax, transfer_in, transfer_out and unclassified never block, also with a ticker and a name (US2-AS1, US2-AS5); a buy without ISIN blocks (US2-AS2); a corporate action with ticker `SYNSP` blocks and an override `{match: {ticker: SYNSP}, isin: …}` unblocks (US2-AS3); an override without `isin` does not unblock (Edge Case); the decision uses the canonical type only (US2-AS4)

---

## Phase 4: User Story 1 - A holdings export with a missing ISIN is refused until fixed (Priority: P1) 🎯 MVP

**Goal**: a file with an ISIN gap is held back, nothing stored; after the suggested override it imports.

**Independent Test**: import a holdings export with a blank-ISIN row, check nothing stored and the file stays; add the override, import again.

- [X] T007 [US1] TEST-FIRST: implement `holding_gaps(rows, overrides, candidates, markets)` in `domain/instruments.py` (research R2, R7): a row without a valid ISIN, no override by name or ticker setting `isin`, and `fill_isin` over `candidates` giving no single ISIN; reasons `missing_isin`, `invalid_isin`, `ambiguous_isin`; `IsinGap.market_known` from the broker's `markets` map. Test in `tests/unit/test_isin_gaps.py`: blank (US1-AS1), invalid check digit (US1-AS3), filled by one candidate in the row's currency (US1-AS4), two ISINs fit (US1-AS5), override wins over candidates, empty market with a valid ISIN not a gap (Edge Cases)
- [X] T008 [US1] TEST-FIRST: split `_Importer._handle` in `application/importing.py` into a read pass and a store pass and hold files with gaps (research R1, R3, R4; plan "Import flow"): `HeldReason.ISIN_GAPS`; `FileOutcome.isin_gaps` (data-model.md `FileOutcome`); new arguments `overrides` and `markets` on `import_exports`; transactions gaps first, then holdings with `fill_candidates` plus the rows of the batch's transactions files that will be stored; the snapshot date asked only for files that will be stored; duplicates and failed files handled as before. Test in `tests/unit/test_importing.py` with the fakes: a held file stores nothing, writes no import record and is not moved (US1-AS1, US2-AS2); the other files of the batch import and the summary counts the held one (US1-AS6); a transactions file in the batch fills a holding (US1-AS4); a held transactions file fills nothing; a duplicate is not checked; the date is never asked for a held holdings file; every gap of every file is in the outcomes of one run (US1-AS7, SC-004); `succeeded` is false
- [X] T009 [US1] Wire it in `interfaces/composition.py`: pass the overrides (`ResolutionConfig.from_settings(...).overrides`) and each enabled mapping's `markets` map to `import_exports`, and `StatusFiles` and `brokers.lookup_links` to the CLI. Test in `tests/unit/test_cli.py` that `import` builds them from the loaded settings
- [X] T010 [US1] Add the `import` output of contracts/cli.md to `interfaces/cli/main.py`: the held-file line `held back: <N> row(s) need(s) an ISIN`, one group per instrument with reason, row count and, for transactions, the type; `ambiguous_isin` with `<N> ISINs fit; the override decides`; the suggestion via spec 010 `suggest_override` (only missing fields; `exchange: <MIC>` when `market_known` is false; the no-name-no-ticker hint); exit code 1. Test in `tests/unit/test_cli.py`: each line form (US3-AS1)
- [X] T011 [US1] Integration test in `tests/integration/test_isin_gaps.py` (new): `import` of the Nordnet holdings and transactions samples without overrides holds both files, stores nothing, leaves them in the import folder, exits 1 (SC-001); with the overrides the message suggests, filled with the sample ISINs, the next `import` imports both (US1-AS2, SC-002); a transactions export whose only rows without ISIN are cash rows imports (SC-003); rows stored before are not re-checked (REQ-008)
- [X] T012 [US1] Keep existing tests testing what they tested: tests that import the shared samples for other behaviour use `SAMPLE_OVERRIDES` (T001) in `tests/integration/test_import.py`, `test_ledger.py`, `test_instruments.py`, `test_demo_portfolio.py` and any other importer of the samples; the demo imports with 0 held files (SC-006); add a sample row only if a kind of gap of REQ-009 is missing (verify: `uv run pytest -n auto --ignore tests/integration/test_stack.py --ignore tests/integration/test_image.py --ignore tests/integration/test_compose.py` passes)

---

## Phase 5: User Story 3 - The message helps find the missing ISIN (Priority: P2)

**Goal**: the message names the file to add the override to and lists the lookup links.

**Independent Test**: trigger a refusal and compare with contracts/cli.md under each profile and link setting.

- [X] T013 [US3] Add the closing lines of contracts/cli.md to `interfaces/cli/main.py`: once per run after all held files with gaps, `Add these to <file> and run import again.` with the file from `StatusFiles` for the active profile and, for a profile file, the `Entries added to <file> go under instrument_overrides: instruments:` line; the `Where to look up an ISIN or exchange:` block from `brokers.lookup_links` (data-model.md `brokers.lookup_links`), left out when the list is empty. Test in `tests/unit/test_cli.py`: the file under `dev`, `demo` and `test` (US3-AS2); each link once, in order, after all gaps (US3-AS3); the shipped defaults (US3-AS4); a changed or empty list (US3-AS5)

---

## Phase 6: User Story 4 - Nothing private reaches the logs (Priority: P2)

**Goal**: a held import logs counts only.

- [X] T014 [US4] TEST-FIRST: log `isin_gaps` on `import_file_held` for a file held with gaps and add the run's total to the import span, in `application/importing.py` and `interfaces/composition.py` (research R9). Test in `tests/unit/test_importing.py` and `tests/integration/test_isin_gaps.py`: planted names, tickers, ISINs and file names appear in no log record or span of a held `import` (US4-AS1, SC-005)

---

## Phase 7: Polish & Cross-Cutting Concerns

- [X] T015 [P] Update the documents (REQ-010): `docs/brd/07-broker-import.md` (the ISIN requirement at import, the five types, held files, overrides as the fix); `docs/brd/08-configuration.md` and `config/README.md` (`brokers.lookup_links`, settings version 8, `isin_gaps` in the log field table and the `allowed_fields` default); the `documented` fixture in `tests/unit/conftest.py` to match; `README.md` "Fixing unresolved instruments" (a held import and the links) (verify: `uv run pytest tests/unit/test_settings_loader.py tests/unit/test_log_fields.py` passes)
- [X] T016 Run quickstart.md steps 1 to 5 against a throwaway database, and the full checks of `CLAUDE.md`, including `tests/integration/test_stack.py` and `test_compose.py` (settings version 8) (verify: every check passes and each quickstart step gives its expected result)

---

## Dependencies & Execution Order

- **Setup (T001)** first: later integration tests use the sample overrides.
- **Foundational (T002 to T005)**: all four in parallel (different files). All before any story.
- **US2 (T006)** before US1: T008 calls `transaction_gaps`.
- **US1 (T007 to T012)**: T007, then T008, then T009 and T010 (different files, can run together), then T011 and T012.
- **US3 (T013)** after T010 (same file).
- **US4 (T014)** after T008.
- **Polish (T015, T016)** last.

## Parallel Opportunities

- Foundational: T002 (`domain/instruments.py`), T003 (settings), T004 (ledger query), T005 (log fields) at once.
- US1: T009 (`composition.py`) and T010 (`cli/main.py`) at once.
- Polish: T015 beside T014.

## Implementation Strategy

1. Setup and Foundational (T001 to T005).
2. US2 then US1 (T006 to T012): the MVP. A file with a gap is held and the suggested override unblocks it. Stop and validate with quickstart steps 1 to 3.
3. US3 (T013): the file to edit and the lookup links.
4. US4 (T014): log privacy.
5. Polish (T015, T016). Review the whole slice once at the end (`docs/development-workflow.md`).
