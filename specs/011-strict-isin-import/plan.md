# Implementation Plan: ISIN required on import

**Branch**: `feat/spec-011-strict-isin-import` | **Date**: 2026-12-11 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/011-strict-isin-import/spec.md`

## Summary

`import` gets a read pass before it stores anything: every file is recognised, read and parsed first, then one pure function finds the ISIN gaps of all parsed files at once (transactions of the five types that must carry an ISIN; holdings after spec 010's override match and ISIN fill, counting the batch's accepted transactions). Files with gaps are held back in the import folder with a new reason, nothing stored; the rest are stored as today. The terminal lists each gap with the override to paste, the file to paste it into, and a configurable list of lookup links (`brokers.lookup_links`, settings version 8). Logs get one count field. No table changes.

The reasons are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv`

**Primary Dependencies**: Pydantic 2 (settings), SQLAlchemy 2 Core (ADR-0003). No new dependency

**Storage**: PostgreSQL 16; no migration. One new read query (stored fill candidates, research R5)

**Testing**: pytest. Unit tests on the pure gap functions (test-first), the import use case with fakes, settings and CLI; integration tests against the PostgreSQL container (NFR-055)

**Target Platform**: Windows 11 locally, `ubuntu-24.04` in CI

**Project Type**: CLI application, single package

**Performance Goals**: none in the spec. The read pass holds the batch's files in memory (each capped by `brokers.max_file_mb`)

**Constraints**: nothing stored from a held file; no name, ticker, ISIN or file name in logs or spans; no guessed ISIN; cash rows never block

**Scale/Scope**: 3 pure functions, 1 held reason, 1 port method, 1 setting, 1 log count field, 1 command output change

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. The gap rules are pure code reusing spec 010's ISIN check and fill; ambiguity is refused, never guessed (R2) |
| II. Tested behaviour | Pass. Each scenario has a test below. Held files storing nothing, cash rows never blocking, overrides and the fill unblocking, and the log privacy are test-first |
| III. Private by default | Pass. Names and tickers only in the terminal; logs and spans get counts (R9); fixtures synthetic |
| IV. Configuration over constants | Pass. Lookup links are a setting (R8). The type set is a brd/07 rule marked `# not a setting` (R2) |
| V. Layered modular monolith | Pass. Rules in `domain/instruments.py`, the read pass in `application/importing.py`, the query in `infrastructure/database`, output in `interfaces/cli` |
| VI. Evidence with provenance | Pass. A gap is shown, never filled; the export is never edited |
| VII. Untrusted input | Pass. Broker names and tickers are compared and printed as text only |
| VIII. Bounded and idempotent | Pass. A held file leaves no record, so the next run handles it as new; nothing is stored twice |
| IX. One slice at a time | Pass. No exchange or currency requirement at import; resolution and `status` unchanged |

ADR-0003 and ADR-0005 are followed as written. No ADR is contradicted, and none is needed (R11).

## Design

### Parts

| File | Responsibility |
| --- | --- |
| `domain/instruments.py` | `IsinGapReason`, `IsinGap`, `FillCandidate`, `MUST_CARRY_ISIN`; `transaction_gaps`, `holding_gaps`, `group_gaps` ([data-model.md](data-model.md)) |
| `application/importing.py` | `_handle` split into `_read` (steps 1 to 7, no writes but the duplicate record) and `_store`; `import_exports` runs all reads, finds gaps (transactions first, then holdings with the accepted batch rows and stored candidates, R4), holds files with gaps, then asks the snapshot date and stores the rest; `HeldReason.ISIN_GAPS`; `FileOutcome.isin_gaps`; new arguments `overrides`, `markets` |
| `application/importing.py` (`LedgerSession`) | `fill_candidates(account)` |
| `application/settings_models.py` | `LookupLink`; `BrokersSettings.lookup_links` with the defaults of R8 |
| `application/settings.py` | `SETTINGS_VERSION = 8` |
| `application/log_fields.py`, `config/logging.yaml` | Count field `isin_gaps` |
| `infrastructure/database/ledger.py` (the `LedgerSession` adapter) | `fill_candidates` query |
| `interfaces/composition.py` | Passes overrides and mapping `markets` maps into `import_exports`, and `StatusFiles` and the links to the CLI |
| `interfaces/cli/main.py` | The held-file lines, gap groups, closing lines and links ([contracts/cli.md](contracts/cli.md)) |
| `config/brokers.yaml` | `lookup_links` defaults with a comment |
| `tests/conftest.py` or `tests/brokers.py` | `SAMPLE_OVERRIDES` for tests that import the samples for other reasons (R10) |

### Import flow

1. Prepare the folder; for each file, `_read`: too large, unrecognised, no account, unreadable, duplicate, invalid rows and other account end the file as today. A readable, valid, new file becomes a `_Parsed`.
2. Transactions: `transaction_gaps` per parsed transactions file. Files with gaps become held (`isin_gaps`).
3. Holdings: for each broker with a parsed holdings file that has a row without a valid ISIN, load `fill_candidates` once and add the rows of that broker's accepted transactions files; `holding_gaps` per file. Files with gaps become held.
4. In folder order, store each remaining parsed file as today (holdings ask for the date here), then retention, then resolution (spec 010).
5. Each file's event is logged as today; held files with gaps add the `isin_gaps` count.

### Test design

| File | Covers |
| --- | --- |
| `tests/unit/test_isin_gaps.py` (new) | `transaction_gaps`: each of the five types blocks; interest, deposit, withdrawal, fee, tax, transfers never block even with a ticker; an override by name or ticker with `isin` unblocks, one without `isin` does not; invalid ISIN is a gap (US2.1 to US2.5). `holding_gaps`: blank, invalid, two ISINs fit, filled from candidates, override wins (US1.1, US1.3 to US1.5, edge cases). `group_gaps` grouping and order. Test-first |
| `tests/unit/test_import_use_case.py` (or the existing import unit tests) | With fakes: a held file stores nothing and is not moved (US1.1, US2.2); other files in the batch still import (US1.6); a batch transactions file fills a holding (US1.4); a held transactions file fills nothing (edge case); duplicates not checked; the date is not asked for a held holdings file; all gaps listed in one run (US1.7, SC-004). Test-first |
| `tests/unit/test_settings.py`, `test_settings_loader.py` | `lookup_links` defaults, `[]`, each invalid entry stops start-up naming the key; version 8; `config show` (US3.4, US3.5) |
| `tests/unit/test_cli.py` | The held-file lines and groups, the suggestion forms, the overrides file per profile with the profile-file line, the links block and its absence (US3.1 to US3.5) |
| `tests/unit/test_log_fields.py`, `test_logs.py`, `test_traces.py` | `isin_gaps` count; planted names, tickers, ISINs and file names appear in no record or span (US4.1, SC-005). Test-first |
| `tests/integration/test_isin_gaps.py` (new) | `import` with the Nordnet samples: both files held, nothing stored, files stay, exit 1 (SC-001); with the suggested overrides imported (US1.2, SC-002); cash-only gaps import (SC-003); a holding filled by a transactions file in the same batch; rows stored before are not re-checked (REQ-008) |
| `tests/integration/test_import.py`, `test_ledger.py`, `test_instruments.py`, `test_demo_portfolio.py` and other importers of the samples | Use `SAMPLE_OVERRIDES` so they keep testing what they tested; the demo imports with 0 held files (SC-006) |

- Planted values are distinctive, as in specs 008 to 010, and the tests search logs and spans for them.
- Integration tests use a new database each and the Phase 1 frozen clock.

### Documentation

| File | Change |
| --- | --- |
| `docs/brd/07-broker-import.md` | The ISIN requirement at import, the five types, held files, overrides as the fix |
| `docs/brd/08-configuration.md`, `config/README.md` | `brokers.lookup_links`; settings version 8; field table gets `isin_gaps` |
| `README.md` | "Fixing unresolved instruments": a held import and the links |
| `docs/phases/phase-02-data-foundation.md` | A row for this spec once approved (spec assumption) |

## Project Structure

### Documentation (this feature)

```text
specs/011-strict-isin-import/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── cli.md
│   └── settings.md
├── checklists/requirements.md
└── tasks.md             # /speckit-tasks
```

### Source Code (repository root)

```text
src/agentic_investment_research/
├── domain/instruments.py
├── application/{importing.py,settings_models.py,settings.py,log_fields.py}
├── infrastructure/database/<ledger adapter>
└── interfaces/{composition.py,cli/main.py}

config/{brokers.yaml,logging.yaml}

tests/
├── unit/{test_isin_gaps.py,test_cli.py,test_settings.py,test_settings_loader.py,...}
└── integration/{test_isin_gaps.py,...}
```

**Structure Decision**: the existing single package and its layers; one new unit and one new integration test file.

## Open input

- **Lookup link addresses** (R8): the ESMA, Nasdaq Nordic and Xetra addresses are best known, not checked in a browser. Please confirm or replace them before approving the plan.
- **Depends on spec 010 being merged**: this slice uses its overrides, ISIN fill, `StatusFiles` and count fields.

## Complexity Tracking

No violations.
