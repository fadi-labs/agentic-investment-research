# Implementation Plan: Import command and ledger storage

**Branch**: `feat/spec-009-import-ledger-storage` | **Date**: 2026-12-09 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/009-import-ledger-storage/spec.md`

## Summary

Add the import entities and their pure rules to `domain`, an `import` use case and a `status` use case with their ports to `application`, and three adapters to `infrastructure`: the import folder, header detection over the spec 008 parser, and PostgreSQL repositories with migration `0002`. Each file is checked by size, recognised from its header row, de-duplicated by hash, parsed, checked against the broker's one account, and stored in one database transaction before it moves to `processed/`; bad files move to `failed/` with an error report, and setup problems leave the file where it is. `import` deletes old exports, and `status` shows the last import per account and kind. A synthetic demo portfolio with a Nordnet and an examplebroker account is imported by an integration test.

The reasons are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv` 0.13.10

**Primary Dependencies**: SQLAlchemy 2 Core, Alembic, psycopg 3 (ADR-0003, already installed). New dev dependency: Hypothesis, pinned exactly (R15)

**Storage**: PostgreSQL 16, migration `0002_import_ledger` with five tables ([data-model.md](data-model.md)); exports in the git-ignored `data/imports/`

**Testing**: pytest. Unit tests with in-memory fakes and temporary folders; a Hypothesis property test; integration tests against the PostgreSQL container from `tests/conftest.py` (NFR-055)

**Target Platform**: Windows 11 locally, `ubuntu-24.04` in CI

**Project Type**: CLI application, single package

**Performance Goals**: none in the spec. A file is at most `brokers.max_file_mb` (20 MB) and is read whole after detection

**Constraints**: no cell content, file name, account number or account hash in the database (outside canonical fields), logs, traces or error reports; no `float`; each file all or nothing; nothing stored is updated or deleted

**Scale/Scope**: 2 commands, 5 tables, 3 ports plus a reader for `status`, 1 settings rule, no new setting, about 30 synthetic fixture files

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. Amounts go from the parser to `numeric` and back as exact `Decimal` with their currency; nothing is converted or rounded (R10) |
| II. Tested behaviour | Pass. Each scenario has a test in the table below. De-duplication, all-or-nothing, the account check, immutability, retention and the absence of values are test-first |
| III. Private by default | Pass. Only the file hash and the keyed account hash are stored. Error reports come from `RowError`, which holds no cell. Logs gain events only (R13). Fixtures are synthetic and under the T5 check |
| IV. Configuration over constants | Pass. Folders, size limit, retention and accounts come from settings. The detection prefix and lock keys are marked `# not a setting` |
| V. Layered modular monolith | Pass. Rules in `domain`, use cases and ports in `application`, adapters in `infrastructure`, wired only in `composition.py` (R1, R2) |
| VI. Evidence with provenance | Pass. Every snapshot and transaction points to its `ImportFile` with broker, kind, mapping version, hash and time; `as_of_source` says where the date came from |
| VII. Untrusted input | Pass. Exports are only read as delimited text; the header is checked before the body is read; oversized files are not read (T13) |
| VIII. Bounded and idempotent | Pass. A repeated file or row changes nothing; a crash between storing and moving is repaired by the next run (R5); one import at a time (R11); database calls use the existing connect timeout |
| IX. One slice at a time | Pass. No instrument resolution, positions, prices, update step or stale warning |

ADR-0003 and ADR-0011 are followed as written. No ADR is contradicted, and none is needed (R17).

## Design

### Parts

| File | Responsibility |
| --- | --- |
| `domain/portfolio.py` (new) | `Account`, `ImportFile`, `ImportStatus`, `FailureReason`, `AsOfSource`, `PortfolioSnapshot`, `Transaction`, and the pure functions in [data-model.md](data-model.md) |
| `application/importing.py` (new) | Ports `ImportFolder`, `ExportReader`, `LedgerStore`; `import_exports(...) -> ImportSummary`, following the steps in R4; `FileOutcome` per file |
| `application/status.py` (new) | Port `StatusReader`; `import_status(...) -> StatusReport` (R14) |
| `application/settings_models.py` | `PortfolioSettings.accounts`: "must not repeat a broker" (R7) |
| `application/log_fields.py` | New events (R13) |
| `infrastructure/brokers/mapping_importer/detect.py` (new) | `detect(prefix, mappings)` (R3) |
| `infrastructure/brokers/export_reader.py` (new) | `ExportReader` over `detect` and `parse_export` |
| `infrastructure/brokers/import_folder.py` (new) | `ImportFolder` on the file system: list, size, prefix, read, move with suffix and `utime`, report, retention (R12) |
| `infrastructure/database/tables.py` (new) | SQLAlchemy Core table definitions |
| `infrastructure/database/migrations/versions/0002_import_ledger.py` (new) | Tables, indexes, checks and the immutability trigger (R9) |
| `infrastructure/database/ledger.py` (new) | `LedgerStore` and `StatusReader` on PostgreSQL: advisory lock, unit of work, Decimal round trip |
| `interfaces/composition.py` | Builds the folder, reader and store from the settings, with the clock |
| `interfaces/cli/main.py` | `import` with `--as-of` and `--yes`, the prompt callback, the summary and exit codes; `status`; both leave `_STUBS` |
| `tests/fixtures/synthetic/demo/` (new) | Demo portfolio and README (R16) |

### Import flow

1. `main` loads settings, prepares the database, and calls `composition.run_import(loaded, confirm_as_of)`.
2. Inside `store.exclusive()` (R11), stop if the hash key is needed and missing. Create missing folders.
3. For each file, in name order, apply R4. Each outcome is a `FileOutcome` (`imported`, `duplicate`, `failed`, `held`) with counts, warnings and the report path.
4. Run retention (R12).
5. Return `ImportSummary`; `main` prints it ([contracts/cli.md](contracts/cli.md)) and sets the exit code.

### Test design

| File | Covers |
| --- | --- |
| `tests/unit/test_portfolio.py` (new) | Each pure function in data-model.md. Test-first |
| `tests/unit/test_importing.py` (new) | The use case with fakes: every outcome and its folder (US1.1, US1.4 to US1.7, US3.1 to US3.6, US4.2 to US4.4), duplicate by hash only against `imported` (US2.1, US3.5), crash between store and move (US2.8), held files create no `ImportFile`, the hash key and lock stops, exit outcome. Test-first for all-or-nothing and the account check |
| `tests/unit/test_import_ledger_property.py` (new) | Hypothesis: any split and order gives the same ledger, both de-duplication styles (US2.4, US2.5, SC-003) |
| `tests/unit/test_detect.py` (new) | Each sample recognised; unknown text, a disabled broker's file, a header past the prefix, a UTF-16 header; reads no more than the prefix (US3.2) |
| `tests/unit/test_import_folder.py` (new) | Listing skips subfolders and hidden files; moves with name clashes; `utime` on move; report content with no planted values; retention boundaries, untouched files, an undeletable file (US6.1 to US6.3) |
| `tests/unit/test_settings.py` | Two accounts with one broker fail (US4.5) |
| `tests/unit/test_cli.py` | `--as-of`/`--yes` parsing and the usage errors; prompt with Enter, a date, a bad date, end of input; summary lines; exit codes; `status` output and "no imports yet" (US1.4 to US1.6, US5.1 to US5.4) |
| `tests/unit/test_log_fields.py`, `test_logs.py`, `test_traces.py` | New events; a whole import's records and spans hold no file name, hash, account number or planted cell (US3.7, SC-005). Test-first |
| `tests/integration/test_ledger.py` (new) | Migration `0002` applies on the `0001` baseline; every column round-trips exactly (US1.2, US1.3, SC-001); unique keys; the immutability trigger refuses update and delete (US2.6); account ref set once; current snapshot; status queries on an empty database (US5.1) and after imports; lock held by another session |
| `tests/integration/test_import.py` (new) | The whole command against PostgreSQL and temporary folders: Nordnet samples (US1.1 to US1.3, US1.8, US1.9), re-import (US2.1, SC-002), three overlapping files in every order (US2.2, US2.5), changed row (US2.7), faulty files leave the database unchanged (US3.3, SC-004), other account (US4.3), renamed account id (US4.6), retention keeps database rows (US6.4), `status` after import (US5.2, US5.3), database down (US5.5) |
| `tests/integration/test_demo_portfolio.py` (new) | Imports the demo portfolio and the examplebroker samples with no errors (US7.1 to US7.3, SC-007) |
| `tests/unit/test_signature_check.py` | The demo files pass the T5 check (US7.4) |

- Planted values in fault samples are distinctive, as in spec 008, and the tests search the database (outside canonical columns), reports, log records and spans for them.
- Integration tests use a new database each, from the existing `settings` fixture, so the trigger needs no test-only bypass.
- The clock is the Phase 1 frozen clock in tests, so received times, file dates and retention ages are fixed.

### Documentation

| File | Change |
| --- | --- |
| `docs/brd/07-broker-import.md` | Import folder: recognition, held-back files, error reports, one account per broker, snapshot date with `--as-of` and `--yes`, changed rows kept as first stored |
| `docs/brd/08-configuration.md` | `portfolio.accounts`: at most one account per broker, for now |
| `docs/architecture/domain-model.md` | `ImportFile` reason and error count; `PortfolioSnapshot.as_of_source`; `Transaction` with every canonical field; `Account` by broker |
| `docs/architecture/threat-model.md` | T13: header-only detection, error reports without values, the immutability trigger |
| `README.md` | How to import: the folder, the account in `portfolio.accounts`, the snapshot date, `status` |
| `config/portfolio.yaml` | Comment: one account per broker for now |

## Project Structure

### Documentation (this feature)

```text
specs/009-import-ledger-storage/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── cli.md
│   └── error-report.md
├── checklists/requirements.md
└── tasks.md             # /speckit-tasks
```

### Source Code (repository root)

```text
src/agentic_investment_research/
├── domain/portfolio.py
├── application/{importing.py,status.py,settings_models.py,log_fields.py}
├── infrastructure/
│   ├── brokers/{import_folder.py,export_reader.py,mapping_importer/detect.py}
│   └── database/{tables.py,ledger.py,migrations/versions/0002_import_ledger.py}
└── interfaces/{composition.py,cli/main.py}

tests/
├── unit/{test_portfolio.py,test_importing.py,test_import_ledger_property.py,test_detect.py,test_import_folder.py}
├── integration/{test_ledger.py,test_import.py,test_demo_portfolio.py}
└── fixtures/synthetic/demo/
```

**Structure Decision**: the existing single package and its six layers; new modules only where `docs/architecture/context.md` places them.

## Complexity Tracking

No violations.
