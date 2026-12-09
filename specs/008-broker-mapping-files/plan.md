# Implementation Plan: Broker mapping files

**Branch**: `feat/spec-008-broker-mapping-files` | **Date**: 2026-12-09 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/008-broker-mapping-files/spec.md`

## Summary

Add the canonical row types to `domain`, a Pydantic model of a mapping file to `application`, and two infrastructure parts: a loader that validates every enabled mapping at start-up, and one parser that turns the bytes of a delimited export into canonical rows. Ship `config/brokers/nordnet.yaml`, a made-up `examplebroker` mapping in the test fixtures, synthetic samples with expected rows, and contract tests. Add the environment-only `brokers.account_hash_key` for a keyed hash of account numbers. Add a script that finds broker header signatures outside `tests/fixtures/synthetic/`, run in CI and by a git pre-commit hook.

The reasons and tested library behaviour are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv` 0.13.10

**Primary Dependencies**: none new. Standard library `csv`, `codecs`, `hmac`, `hashlib` and `decimal`; Pydantic and PyYAML as in the settings layer

**Storage**: none. YAML mapping files in `config/brokers/` and `config/local/brokers/`; samples in `tests/fixtures/synthetic/brokers/`

**Testing**: pytest. Unit tests with temporary folders, contract tests on the synthetic samples, and a temporary git repository for the hook

**Target Platform**: Windows 11 locally, `ubuntu-24.04` in CI

**Project Type**: CLI application, single package

**Performance Goals**: none in the spec. A file is at most `brokers.max_file_mb` (20 MB, enforced in slice 2), so reading it whole into memory is fine

**Constraints**: no database or network; no cell content or mapping value in any message, log or trace; no `float`; the account number never leaves the parser in clear

**Scale/Scope**: 2 mappings, 2 export kinds, 13 canonical types, two canonical row types, 1 new setting, no new command

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. Every number goes from text to `Decimal` through one pattern check; nothing is converted or rounded (R8) |
| II. Tested behaviour | Pass. Each scenario has a test in the table below. Numbers, signs, currencies, FX direction, hashing and the absence of values in messages are written test-first |
| III. Private by default | Pass. Samples are synthetic. The account number is hashed with a key from `.env` (R9). Messages carry no cell content. The T5 check guards git (R13) |
| IV. Configuration over constants | Pass. Broker formats live in mapping files; the new key is a setting; fixed numbers in code are marked `# not a setting` (R16) |
| V. Layered modular monolith | Pass. Rows in `domain`, the mapping model in `application`, file reading in `infrastructure`, reached only through `composition.py` (R1) |
| VI. Evidence with provenance | Pass. Each result names the broker, kind and mapping version |
| VII. Untrusted input | Pass. Exports are only decoded and split; nothing in them is run, evaluated or shown (T13) |
| VIII. Bounded and idempotent | Pass. Parsing is a pure function of the bytes, mapping and key; `dedup_key` is stable (R10) |
| IX. One slice at a time | Pass. No port, no command, no storage, no logging of imports (R2, R12) |

ADR-0011 is followed as written. No ADR is contradicted. No new ADR is needed: the new secret follows the pattern of spec 003, and the hook adds no dependency.

## Design

### Parts

| File | Responsibility |
| --- | --- |
| `domain/broker_export.py` (new) | `ExportKind`, `TransactionType`, `FxDirection`, `Amount`, `HoldingRow`, `TransactionRow`, `RowError`, `RowWarning`, `ParseResult`, and the field sets and row rules ([data-model.md](data-model.md)) |
| `application/broker_mapping.py` (new) | `BrokerMapping` and its parts, with every within-file rule of User Story 2 as a validator |
| `application/settings_models.py` | `BrokersSettings.account_hash_key` |
| `application/settings.py` | `SETTINGS_VERSION = 6`, `LoadedMapping`, `LoadedSettings.broker_mappings`, `settings_hash(settings, mappings=())` |
| `infrastructure/brokers/mapping_files.py` (new) | Finds, reads and validates enabled mappings; local replaces shipped under `dev` and `prod`; signature subsets across files; problems as `SettingsError` lines |
| `infrastructure/brokers/mapping_importer/decoding.py` (new) | Byte-order mark detection and strict decoding (R6) |
| `infrastructure/brokers/mapping_importer/values.py` (new) | Number, date and currency parsing; sign rules (R8) |
| `infrastructure/brokers/mapping_importer/parser.py` (new) | `parse_export()`: header check, column resolution, rows, hashing, `dedup_key`, `pair_ref`, errors and warnings |
| `interfaces/composition.py` | `load_settings()` also loads the mappings |
| `interfaces/cli/main.py` | `config show` prints a line per mapping; hash with mappings |
| `application/health.py`, `infrastructure/telemetry/logs.py`, `infrastructure/telemetry/traces.py` | Pass `loaded.broker_mappings` to `settings_hash` |
| `scripts/check_broker_signatures.py` (new), `.githooks/pre-commit` (new) | The T5 check and its hook ([contracts/signature-check.md](contracts/signature-check.md)) |
| `config/brokers/nordnet.yaml` (new) | The Nordnet mapping ([contracts/mapping-files.md](contracts/mapping-files.md)) |

### Start-up flow

1. `main._run()` calls `composition.load_settings()`.
2. The settings load as now. If they are invalid, the command stops there.
3. `mapping_files.load_mappings(root, settings.brokers, profile)` lists `brokers.mappings_folder` and, under `dev` and `prod`, `config/local/brokers/`. A `.yml` file in either is a problem. For each broker in `brokers.enabled` it takes the local file if there is one, otherwise the shipped one, or reports that none exists.
4. Each file is read with `parse_yaml` and validated as `BrokerMapping`. The file-name rule and the cross-file signature rule run on the valid ones.
5. All problems go into one `SettingsError`. Otherwise `LoadedSettings` is returned with `broker_mappings`.

Mappings that are not enabled are never opened (User Story 2.5).

### Parser flow

1. Check that the kind exists in the mapping, and that the key is set if the kind hashes a column.
2. Decode the bytes (R6). Split off the lines before `header_row` (R7).
3. Read the header row, trim each name, and resolve every column the kind reads: signature headers, `columns`, `pair_on`, `sensitive.hash`. A missing name, a repeated name bound by name, a position whose header differs, or two fields on one column fail the file (REQ-006). No data row is read before this succeeds.
4. For each record: skip it if empty; check its field count; take the bound cells, trimmed; drop the rest. Hash the `sensitive.hash` cells at once, so the clear account number is never held in a row or an error.
5. Parse numbers, dates and currencies; build each `Amount` from `currency_of`; map the type, or make it `unclassified` with a warning; apply sign rules; apply the row rules from data-model.md. Each failure is a `RowError` with the kind, row and column.
6. Compute `pair_ref` and `dedup_key` (R10).
7. Return `ParseResult`: rows only if there are no errors.

### Test design

| File | Covers |
| --- | --- |
| `tests/unit/test_broker_values.py` (new) | Numbers in each style, the rejected forms, dates and impossible dates, currencies, sign rules (Edge Cases; US1.3, US1.5, US3.2). Test-first |
| `tests/unit/test_broker_mapping.py` (new) | Every within-file rule of US2.2, on a valid mapping with one change each |
| `tests/unit/test_broker_mapping_files.py` (new) | Shipped and local folders, profiles, `.yml` files, missing enabled mapping, mapping not enabled, signature subsets, one message for two files, no mapping values in messages: US2.1 to US2.5, US4.1 to US4.3 |
| `tests/unit/test_broker_parser.py` (new) | Decoding, quotes, header row, header checks, row errors and warnings, hashing, missing key, `dedup_key`, `pair_ref`, no cell content or account number in any error, warning, log record or span: US1.6 to US1.8, US3.3, US3.4, US5.1 to US5.6. Test-first for hashing and the absence of values |
| `tests/contract/test_broker_mappings.py` (new) | Every sample against its expected rows, field by field, for Nordnet and examplebroker; that every Nordnet type is covered; that the samples have the encodings, byte-order marks and line endings in the contract: US1.1, US1.2, US3.1, US3.5, REQ-015 |
| `tests/unit/test_signature_check.py` (new) | Hits in UTF-8 and UTF-16 files, fixtures and mapping files left out, prose that names the headers, unreadable mapping, `--staged` in a temporary git repository, a refused commit through the hook, a local mapping: US6.1 to US6.5 |
| `tests/unit/test_settings.py`, `tests/unit/test_cli.py`, `tests/unit/test_env_example.py` | New setting, version 6, hash with mappings (US4.4), `config show` lines, a broken mapping stops `health` and `config show`, `--help` still works (US2.6) |

- Unit tests build mappings as Python dictionaries from one valid base, so each test changes one key. The contract tests use the real files.
- The fault samples in `nordnet/faults/` are small files with one planted fault each. Each planted cell value is distinctive, such as `9876,54321`, and the test checks that it appears nowhere in the result's errors and warnings.
- The account number in the samples is synthetic, such as `12345678`, and tests check that it appears in no row, error, warning, log record or span, also as part of a longer text.
- The hook test runs `git init` in a temporary folder, copies the script, hook and a mapping, sets `core.hooksPath`, and checks that `git commit` exits non-zero. It is skipped if `git` is missing.
- `tests/unit/test_hard_coded_values.py` must still pass with the new modules (R16).

### Documentation

| File | Change |
| --- | --- |
| `docs/brd/07-broker-import.md` | Keys as in the spec; canonical fields (REQ-019); Nordnet type table and case rule; five `Valuta` columns; price currency; the keyed hash |
| `docs/brd/08-configuration.md` | `brokers.account_hash_key` as the tenth environment-only setting; mapping key table as in the spec; settings version 6 |
| `docs/phases/phase-02-data-foundation.md` | "six" to "five" `Valuta` columns in slice 1 and open question 5 |
| `docs/architecture/threat-model.md` | T5 names the script, the hook and the CI step |
| `.env.example` | `AIR_BROKERS__ACCOUNT_HASH_KEY=` with a comment on how to create it and why it must never change |
| `README.md` | How to add a mapping, how to create the key, how to install the hook |
| `CLAUDE.md` | Add the signature check to the list of checks |
| `config/README.md` | `brokers/` and `local/brokers/` |
| `.gitattributes` | `tests/fixtures/synthetic/brokers/**/*.csv -text` (R15) |
| `pyproject.toml` | `scripts/**` ignores `INP001`, like `tests/**` |

## Project Structure

### Documentation (this feature)

```text
specs/008-broker-mapping-files/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── contracts/
│   ├── mapping-files.md
│   └── signature-check.md
├── quickstart.md
├── checklists/requirements.md
└── tasks.md             # from /speckit-tasks
```

### Source Code (repository root)

```text
.githooks/pre-commit                                   # new
scripts/check_broker_signatures.py                     # new
config/brokers/nordnet.yaml                            # new
src/agentic_investment_research/
├── domain/broker_export.py                            # new
├── application/
│   ├── broker_mapping.py                              # new
│   ├── settings.py, settings_models.py, health.py     # change
├── infrastructure/
│   ├── brokers/
│   │   ├── __init__.py                                # new
│   │   ├── mapping_files.py                           # new
│   │   └── mapping_importer/
│   │       ├── __init__.py, decoding.py, values.py, parser.py   # new
│   └── telemetry/logs.py, telemetry/traces.py         # change
└── interfaces/composition.py, interfaces/cli/main.py  # change
tests/
├── contract/test_broker_mappings.py                   # new
├── fixtures/synthetic/brokers/nordnet/, examplebroker/   # new
└── unit/test_broker_*.py, test_signature_check.py     # new; test_settings.py, test_cli.py, test_env_example.py change
.env.example, .gitattributes, pyproject.toml, .github/workflows/ci.yml, README.md, CLAUDE.md, config/README.md   # change
docs/brd/07-broker-import.md, docs/brd/08-configuration.md, docs/phases/phase-02-data-foundation.md, docs/architecture/threat-model.md   # change
```

**Structure Decision**: the layout in `docs/architecture/context.md`, which already names `infrastructure/brokers/mapping_importer/`. The check is a developer script outside the package, because the six layers have no place for repository tooling.

## Notes for later slices

- **Slice 2** adds an `ExportParser` port in `application`, calls `parse_export()` from the `import` use case, picks the mapping and kind by header signature (the subset rule makes that unambiguous), and adds log fields for broker, kind, mapping version and counts.
- **Slice 2** compares `account_ref` with the stored account hash. A changed key looks like a second account and stops the import with a message that mentions the key.
- **Slice 3** adds market-to-MIC maps to each mapping, which raises `version` in `nordnet.yaml`.
- **Slice 6** pairs rows by `pair_ref` and handles `reversal`.

## Complexity Tracking

No violations.
