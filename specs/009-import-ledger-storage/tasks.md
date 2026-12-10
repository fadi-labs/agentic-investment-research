# Tasks: Import command and ledger storage

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/009-import-ledger-storage/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/cli.md](contracts/cli.md), [contracts/error-report.md](contracts/error-report.md), [quickstart.md](quickstart.md)

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Pure configuration with no behaviour of its own may use a named verification command instead.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: The user story this task belongs to; only in user story phases
- `US1-AS2` means User Story 1, acceptance scenario 2
- **TEST-FIRST**: High-risk behaviour, as listed in the constitution, principle II, and in the spec's Testing line: de-duplication and idempotency, all-or-nothing per file, keeping the current snapshot, exact amounts through storage, the account check, retention, and keeping values, file names and account numbers out of the database, reports, logs and traces

Short paths: `domain/`, `application/`, `infrastructure/` and `interfaces/` are under `src/agentic_investment_research/`. `db/` is `infrastructure/database/`. `fixtures/` is `tests/fixtures/synthetic/`. Every account number, amount and instrument in fixtures and tests is made up; planted values in fault samples are distinctive, as in spec 008. Unit tests of the use case use in-memory fakes of the ports (research R2) and the Phase 1 frozen clock. Integration tests use a new database each, from the `settings` fixture in `tests/integration/conftest.py`.

---

## Phase 1: Setup

- [X] T001 Add Hypothesis to the `dev` dependency group in `pyproject.toml`, pinned to an exact version like the other tools, and update `uv.lock` (research R15) (verify: `uv sync` succeeds and `uv run python -c "import hypothesis"` exits 0)

---

## Phase 2: Foundational

**Purpose**: entities, storage, ports, detection and folder handling that every story needs.

- [X] T002 [P] TEST-FIRST: add `domain/portfolio.py` with the enums and entities in data-model.md "Domain": `ImportStatus`, `FailureReason`, `AsOfSource`, `Account` (`Account.account_ref`), `ImportFile` (with the rules on `ImportFile.reason`, `ImportFile.file_hash`, `ImportFile.broker`, `ImportFile.kind`, `ImportFile.mapping_version`, `ImportFile.rows_new`, `ImportFile.rows_duplicate`, enforced in `__post_init__`), `PortfolioSnapshot` (`PortfolioSnapshot.as_of`, `PortfolioSnapshot.as_of_source`), `Transaction` (`Transaction.row`), and the pure functions `snapshot_as_of`, `check_account`, `changed_fields`, `repeated_ids`, `current_snapshot`, `is_expired`. Test every case in the data-model.md "Pure functions" table, and each `ImportFile` rule, in `tests/unit/test_portfolio.py` (REQ-001)
- [X] T003 TEST-FIRST: add `db/tables.py` and migration `db/migrations/versions/0002_import_ledger.py` with the five tables of data-model.md "Tables": `accounts.broker` unique and `accounts.account_ref`; `import_files.status`, `import_files.reason`, `import_files.kind`, `import_files.file_hash` and the partial unique index; `portfolio_snapshots.import_file_id` unique and `portfolio_snapshots.as_of_source`; `snapshot_holdings.last_price` with `snapshot_holdings.last_price_currency`; `transactions.dedup_key` unique with `transactions.account_id`, `transactions.type`, `transactions.fx_direction` with `transactions.fx_rate`, each amount with its currency column, and the "Immutability" trigger (research R9, R10). No file-name column anywhere. Test in `tests/integration/test_ledger.py`: the migration applies on `0001`; each check constraint refuses a bad row; update and delete are refused on the four immutable tables; `accounts.account_ref` can be set once from null and not changed (REQ-001, REQ-010, US2-AS6)
- [X] T004 TEST-FIRST: add `db/ledger.py` implementing `LedgerStore` (research R2, R5, R11): `exclusive()` with `pg_try_advisory_lock` on its own key, `unit_of_work()` as one transaction, `account`, `create_account`, `set_account_ref`, `imported_hash_exists`, `add_import_file`, `add_snapshot`, `stored_transactions`, `add_transactions`. Test in `tests/integration/test_ledger.py`: every holding and transaction field round-trips exactly, including `Decimal` scale (`1.50` stays `1.50`), each currency, `pair_ref`, `reversal` and `fx_direction` (SC-001); a unit of work that raises leaves no row; a second session cannot take the lock; `imported_hash_exists` ignores `failed` and `duplicate` records (REQ-001, REQ-008, REQ-016)
- [X] T005 [P] Add the ports `ImportFolder`, `ExportReader` and `LedgerStore`, and the result types `FileOutcome` and `ImportSummary`, to `application/importing.py` (research R2, plan "Parts"), and the events of research R13 to `Event` in `application/log_fields.py`. Test in `tests/unit/test_log_fields.py` that the new events are accepted and that no new log field exists (REQ-010)
- [X] T006 [P] TEST-FIRST: add `infrastructure/brokers/mapping_importer/detect.py` (research R3) and `infrastructure/brokers/export_reader.py` (`ExportReader` over `detect` and `parse_export`). Test in `tests/unit/test_detect.py`: each spec 008 sample of both brokers is recognised with its kind; a text file, a file of a mapping that is not enabled, a header row past the 64 KiB prefix and a cut-off UTF-16 character at the prefix end; that `detect` receives no more than the prefix (US3-AS2, REQ-002, REQ-003)
- [X] T007 [P] Add `infrastructure/brokers/import_folder.py` implementing `ImportFolder` without retention (research R12): list files directly in the import folder in name order, skipping subfolders and hidden files; size; header prefix; whole read; modification time; create missing folders; move with ` (1)`, ` (2)` suffixes on a name clash and `os.utime` to the clock's now; write `<moved name>.error.txt` as in contracts/error-report.md. Test in `tests/unit/test_import_folder.py` with temporary folders (REQ-009, Edge Cases "Missing folders", "Name clash on move")

**Checkpoint**: all existing and new tests pass; `uv run lint-imports` passes

---

## Phase 3: User Story 1 - Import my Nordnet exports (Priority: P1)

**Goal**: Nordnet exports become a snapshot and ledger rows, and move to `processed/`.

**Independent Test**: `uv run pytest tests/integration/test_import.py -k nordnet_samples`.

- [X] T008 [US1] Add `import_exports(...)` to `application/importing.py`, following research R4 steps 2, 4, 6, 8 and 9 for a good file: recognise, read and hash, parse, resolve the snapshot date with `snapshot_as_of` and the `confirm_as_of` callback (research R8), store the `ImportFile` (`ImportFile.received_at`, counts, warnings) with its snapshot or transactions in one unit of work, then move to processed; a `None` answer holds the file back with nothing stored. Log one event per file. Test with fakes in `tests/unit/test_importing.py`: outcomes and counts; `PortfolioSnapshot.as_of_source` is `export`, `file_time` or `user`; a header-only holdings export gives an empty snapshot and a warning; an older export is stored and reported as not current; `unclassified` rows stored with their warning (US1-AS1, US1-AS3, US1-AS5 to US1-AS7, US1-AS9, REQ-004, REQ-009, REQ-012, Edge Cases "Header-only holdings export", "Older holdings export imported later")
- [X] T009 [US1] Wire `import` (contracts/cli.md): in `interfaces/composition.py`, build the folder, reader and store from the settings and clock and run the use case inside `exclusive()`, stopping before any file when the lock is taken or the hash key is needed and missing; in `interfaces/cli/main.py`, move `import` out of `_STUBS`, add `--as-of` and `--yes` (exclusive, ISO, not after today in `markets.timezone`, else exit 2), prepare the database first, prompt in a terminal with the file date as default and ask again on a bad or future date, treat end of input as no answer, print the per-file lines, warnings, summary and retention line, and set the exit code. Test in `tests/unit/test_cli.py`: each option and usage error; Enter, a typed date, a bad date, a future date, end of input, no terminal; summary text and exit codes 0 and 1; `Nothing to import`; database down and lock taken stop with exit 1 and touch no file (US1-AS4 to US1-AS6, REQ-015, Edge Cases "Empty import folder", "A date in the future", "Hash key missing", "Two imports at once", "Database down")
- [X] T010 [US1] Add `tests/integration/test_import.py` with the spec 008 Nordnet samples in a temporary import folder and one Nordnet account: run the whole import through `composition`, then read back every stored holding and transaction and compare it with `parse_export`'s rows field by field, including the cancelled purchase and its partner, the `unclassified` row, instrument hints as given, and the `ImportFile` with its hash and no file name (US1-AS1 to US1-AS3, US1-AS8, US1-AS9, SC-001)

**Checkpoint**: User Story 1 works on its own and all tests pass

---

## Phase 4: User Story 2 - Import again without double counting (Priority: P1)

**Goal**: no row is ever stored twice, whatever the order of exports.

**Independent Test**: `uv run pytest tests/unit/test_import_ledger_property.py tests/integration/test_import.py -k "duplicate or overlap or order"`.

- [X] T011 [US2] TEST-FIRST: in `application/importing.py`, add research R4 step 5 and research R6: a file whose hash has an `imported` record becomes `duplicate` with 0 counts and moves to processed; only new `Transaction.row.dedup_key` values per account are added; a stored row that differs gives a duplicate with a `changed row: <fields>` warning from `changed_fields`; a repeated `broker_txn_id` in one file is an `invalid_rows` error from `repeated_ids`. Test with fakes in `tests/unit/test_importing.py`, and against PostgreSQL in `tests/integration/test_import.py`: byte-identical copy; January to March then February to April; identical fingerprint rows (2 then 3 gives 3); `cancelled_on` set in a later export keeps the stored row and names only `cancelled_on`; a failed file's hash does not block a later import; a store that succeeds and a move that fails, then a second run that records `duplicate` and moves the file (US2-AS1 to US2-AS4, US2-AS6 to US2-AS8, US3-AS5, REQ-005, REQ-006, REQ-008, SC-002, SC-008, Edge Case "Move fails after storing")
- [X] T012 [US2] TEST-FIRST: add the property test in `tests/unit/test_import_ledger_property.py` (research R15): generated histories with both de-duplication styles, split into overlapping exports and imported in generated orders through the use case with fakes, give the same ledger as one import of the whole history. Add three overlapping synthetic Nordnet transactions exports in `fixtures/brokers/nordnet/overlap/`, and a test in `tests/integration/test_import.py` that imports them in all six orders into new databases and compares the ledgers (US2-AS5, REQ-006, REQ-016, SC-003)

**Checkpoint**: User Stories 1 and 2 work and all tests pass

---

## Phase 5: User Story 3 - Reject a bad file without harm (Priority: P1)

**Goal**: bad files move to `failed/` with a report, and nothing stored changes.

**Independent Test**: `uv run pytest tests/unit/test_importing.py tests/integration/test_import.py -k "failed or fault"`.

- [X] T013 [US3] TEST-FIRST: in `application/importing.py`, add research R4 steps 1, 2 and 6 for failures: `too_large` read not at all, `unrecognised` read no further than the prefix, `invalid_rows` with nothing stored; each records an `ImportFile` with `ImportFile.reason`, `ImportFile.file_hash` and `ImportFile.broker` as data-model.md allows, moves to failed and writes the report of contracts/error-report.md; other files go on. Test with fakes in `tests/unit/test_importing.py` (a fake folder that counts bytes read), and against PostgreSQL in `tests/integration/test_import.py` with each spec 008 fault sample: the database is unchanged, including the current snapshot; every error's row and column is in the report; no planted value is in the report; one good and one bad file give exit 1 and both outcomes (US3-AS1 to US3-AS4, US3-AS6, REQ-003, REQ-007, SC-004)
- [X] T014 [US3] TEST-FIRST: in `tests/integration/test_import.py`, import the Nordnet samples and every fault sample while capturing log records and spans, then search the records, spans, every database column outside the canonical row columns, and every error report for the synthetic account number, each file name and each planted cell value. Fix any leak found in the code that wrote it (US3-AS7, REQ-010, SC-005)

**Checkpoint**: User Stories 1 to 3 work and all tests pass

---

## Phase 6: User Story 4 - One account per broker (Priority: P1)

**Goal**: every file goes to its broker's one account; the account number is kept only as its hash.

**Independent Test**: `uv run pytest tests/unit/test_settings.py tests/unit/test_importing.py tests/integration/test_import.py -k account`.

- [X] T015 [P] [US4] Add the validator "must not repeat a broker" to `PortfolioSettings.accounts` in `application/settings_models.py` (research R7), and a comment on one account per broker to `config/portfolio.yaml`. Test in `tests/unit/test_settings.py` that two accounts with one broker fail with a message naming `portfolio.accounts` and no value (US4-AS5, REQ-011)
- [X] T016 [US4] TEST-FIRST: in `application/importing.py`, add research R4 steps 3 and 7 with `check_account`: find the account in `portfolio.accounts` by broker, create its stored row on first use, store `Account.account_ref` from the first export that has one, hold a file back with the contracts/cli.md message when there is no account or another account (also two refs in one file), and keep the stored rows when the settings id changes. Test with fakes in `tests/unit/test_importing.py`, and against PostgreSQL in `tests/integration/test_import.py` with examplebroker files carrying two different synthetic account numbers: nothing stored for the held file, which stays in the import folder, and no number or hash in the message (US4-AS1 to US4-AS4, US4-AS6, REQ-009, REQ-011)

**Checkpoint**: User Stories 1 to 4 work and all tests pass

---

## Phase 7: User Story 5 - See what was imported (Priority: P2)

**Goal**: `status` shows the last import per account and kind.

**Independent Test**: `uv run pytest tests/unit/test_status.py tests/integration/test_ledger.py -k status`.

- [X] T017 [US5] Add `application/status.py` with the port `StatusReader` and `import_status(...)` (research R14), implement `StatusReader` in `db/ledger.py`, wire it in `interfaces/composition.py`, and move `status` out of `_STUBS` in `interfaces/cli/main.py` with the output in contracts/cli.md, preparing the database first. Test in `tests/unit/test_status.py` with a fake reader (no imports yet; last import with age, counts and `as_of`; failed since; files with no broker; no accounts configured; output holds no account hash, amount or quantity), in `tests/integration/test_ledger.py` for the queries on an empty database and after imports, and in `tests/unit/test_cli.py` for exit 1 with the `health` database text when the database is down (US5-AS1 to US5-AS5, REQ-014, SC-007)

**Checkpoint**: all tests pass

---

## Phase 8: User Story 6 - Old exports are deleted (Priority: P2)

**Goal**: exports are deleted from `processed/` and `failed/` after `retention.imports_days`.

**Independent Test**: `uv run pytest tests/unit/test_import_folder.py -k retention`.

- [X] T018 [US6] TEST-FIRST: add retention to `infrastructure/brokers/import_folder.py` and call it at the end of `import_exports` (research R12), using `is_expired` with the clock's now and `retention.imports_days`. Test in `tests/unit/test_import_folder.py`: files and reports just over the limit deleted, just under and exactly at it kept; files in the import folder and in subfolders of `processed/` and `failed/` untouched; an undeletable file counted while the others go; runs with nothing to import. Test in `tests/integration/test_import.py` that the database rows of deleted exports remain (US6-AS1 to US6-AS4, REQ-013, SC-006)

**Checkpoint**: all tests pass

---

## Phase 9: User Story 7 - A synthetic demo portfolio (Priority: P2)

**Goal**: a realistic synthetic portfolio that later slices import.

**Independent Test**: `uv run pytest tests/integration/test_demo_portfolio.py`.

- [X] T019 [US7] Add the demo portfolio in `fixtures/demo/` as research R16 lists, with a `README.md` giving the two accounts and their `portfolio.accounts` entries, instruments, currencies and periods. Cover stocks and ETFs in DKK, USD and EUR, deposits, dividends with tax withheld, a sale, a cancelled purchase and its partner, and two overlapping Nordnet transactions exports; the holdings equal what the transactions add up to. Add `tests/integration/test_demo_portfolio.py`: the demo and the spec 008 examplebroker samples import into a new database with no errors, the examplebroker rows de-duplicated on the fingerprint, and the examplebroker mapping given from the fixtures, never from `config/`. Check that `uv run python scripts/check_broker_signatures.py` still passes (US7-AS1 to US7-AS4, REQ-017)

**Checkpoint**: all tests pass

---

## Phase 10: Polish

- [X] T020 [P] Update the documentation in the plan's "Documentation" table: `docs/brd/07-broker-import.md`, `docs/brd/08-configuration.md`, `docs/architecture/domain-model.md`, `docs/architecture/threat-model.md`, `README.md` (REQ-018) (verify: each change matches spec.md and contracts/cli.md)
- [X] T021 Run every check listed in `CLAUDE.md` (verify: all pass, including `uv run lint-imports` and `uv run python scripts/check_broker_signatures.py`)
- [X] T022 Run the quickstart.md steps by hand with the synthetic samples (verify: each step gives the stated result)

---

## Dependencies & Execution Order

- Setup, then Foundational, then user stories in the order above, then Polish.
- T002, T005, T006 and T007 can run in parallel; T003 then T004 need T002. T015 can run beside any task after Phase 2.
- US1 (T008 to T010) comes before every other story, which each extend `import_exports`. US2, US3 and US4 touch the same use case, so they run one after another. US5 needs US1's stored data; US6 needs T007; US7 needs US1 and US4.
- Within a story, finish each task, with its tests passing, before starting the next.

## Implementation strategy

- **MVP**: Phases 1 to 3. Nordnet exports import end to end.
- Then US2 and US3 make it safe to use with real exports, and US4 makes it private and correct per account. US5 to US7 complete the slice.
- If the slice is built in parts, review once at the end (development workflow, "Tips").

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1 | T008, T010 | tests/unit/test_importing.py, tests/integration/test_import.py |
| US1-AS2 | T004, T010 | tests/integration/test_ledger.py, tests/integration/test_import.py |
| US1-AS3 | T008, T010 | tests/unit/test_importing.py, tests/integration/test_import.py |
| US1-AS4 | T009 | tests/unit/test_cli.py |
| US1-AS5 | T008, T009 | tests/unit/test_importing.py, tests/unit/test_cli.py |
| US1-AS6 | T008, T009 | tests/unit/test_importing.py, tests/unit/test_cli.py |
| US1-AS7 | T008 | tests/unit/test_importing.py |
| US1-AS8 | T010 | tests/integration/test_import.py |
| US1-AS9 | T008, T010 | tests/unit/test_importing.py, tests/integration/test_import.py |
| US2-AS1 | T011 | tests/unit/test_importing.py, tests/integration/test_import.py |
| US2-AS2 | T011 | tests/integration/test_import.py |
| US2-AS3 | T011 | tests/unit/test_importing.py |
| US2-AS4 | T011 | tests/unit/test_importing.py |
| US2-AS5 | T012 | tests/unit/test_import_ledger_property.py, tests/integration/test_import.py |
| US2-AS6 | T003 | tests/integration/test_ledger.py |
| US2-AS7 | T011 | tests/unit/test_importing.py, tests/integration/test_import.py |
| US2-AS8 | T011 | tests/unit/test_importing.py |
| US3-AS1 | T013 | tests/unit/test_importing.py |
| US3-AS2 | T006, T013 | tests/unit/test_detect.py, tests/unit/test_importing.py |
| US3-AS3 | T013 | tests/integration/test_import.py |
| US3-AS4 | T013 | tests/unit/test_importing.py |
| US3-AS5 | T011 | tests/unit/test_importing.py |
| US3-AS6 | T013 | tests/unit/test_importing.py |
| US3-AS7 | T014 | tests/integration/test_import.py |
| US4-AS1 | T016 | tests/unit/test_importing.py, tests/integration/test_import.py |
| US4-AS2 | T016 | tests/unit/test_importing.py |
| US4-AS3 | T016 | tests/unit/test_importing.py, tests/integration/test_import.py |
| US4-AS4 | T016 | tests/unit/test_importing.py |
| US4-AS5 | T015 | tests/unit/test_settings.py |
| US4-AS6 | T016 | tests/integration/test_import.py |
| US5-AS1 to US5-AS4 | T017 | tests/unit/test_status.py, tests/integration/test_ledger.py |
| US5-AS5 | T017 | tests/unit/test_cli.py |
| US6-AS1 to US6-AS3 | T018 | tests/unit/test_import_folder.py |
| US6-AS4 | T018 | tests/integration/test_import.py |
| US7-AS1 to US7-AS3 | T019 | tests/integration/test_demo_portfolio.py |
| US7-AS4 | T019 | verify: `uv run python scripts/check_broker_signatures.py` passes |
| Edge Cases | T007, T008, T009, T011 | as named in each task |
| REQ-001 | T002, T003, T004 | tests/unit/test_portfolio.py, tests/integration/test_ledger.py |
| REQ-002 | T006 | tests/unit/test_detect.py |
| REQ-003 | T006, T013 | tests/unit/test_detect.py, tests/unit/test_importing.py |
| REQ-004 | T008, T009 | tests/unit/test_importing.py, tests/unit/test_cli.py |
| REQ-005 | T011 | tests/unit/test_importing.py |
| REQ-006 | T011, T012 | tests/unit/test_import_ledger_property.py, tests/integration/test_import.py |
| REQ-007 | T013 | tests/integration/test_import.py |
| REQ-008 | T004, T011 | tests/integration/test_ledger.py, tests/unit/test_importing.py |
| REQ-009 | T007, T008, T016 | tests/unit/test_import_folder.py, tests/unit/test_importing.py |
| REQ-010 | T003, T005, T014 | tests/integration/test_ledger.py, tests/unit/test_log_fields.py, tests/integration/test_import.py |
| REQ-011 | T015, T016 | tests/unit/test_settings.py, tests/unit/test_importing.py |
| REQ-012 | T008 | tests/unit/test_importing.py |
| REQ-013 | T018 | tests/unit/test_import_folder.py |
| REQ-014 | T017 | tests/unit/test_status.py |
| REQ-015 | T009 | tests/unit/test_cli.py |
| REQ-016 | T004, T012 | tests/integration/test_ledger.py, tests/unit/test_import_ledger_property.py |
| REQ-017 | T019 | tests/integration/test_demo_portfolio.py |
| REQ-018 | T020 | verify: documentation matches spec.md |
