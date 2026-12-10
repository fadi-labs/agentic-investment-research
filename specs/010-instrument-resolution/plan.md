# Implementation Plan: Instruments

**Branch**: `feat/spec-010-instrument-resolution` | **Date**: 2026-12-10 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/010-instrument-resolution/spec.md`

## Summary

Add instruments to `domain` as plain values with one pure function, `resolve`, that turns every source (holding rows, transactions that need an instrument, watchlist entries, benchmarks) plus the overrides, mapping market maps and stored instruments into the wanted instruments, links and sleeves. An `application` use case loads the sources through one port, calls `resolve`, and writes only the difference in one database transaction; it runs at the end of `import` and before `status` when its inputs changed. Migration `0003` adds `instruments` (identity guarded by a trigger, past instruments completed once), `instrument_links`, `benchmarks` and a one-row run marker. Settings version 7 adds `config/instrument_overrides.yaml`, reference fields on watchlist entries, benchmark entries in watchlist form, and a required `markets` map in each broker mapping. `status` gains an `Instruments` section with an override to copy for each gap.

The reasons are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv`

**Primary Dependencies**: Pydantic 2 (settings), SQLAlchemy 2 Core, Alembic, psycopg 3 (ADR-0003). No new dependency; Hypothesis is already a dev dependency

**Storage**: PostgreSQL 16, migration `0003_instruments` with four tables ([data-model.md](data-model.md)); the spec 009 tables are unchanged

**Testing**: pytest. Unit tests on the pure functions (test-first) and the use case with an in-memory store; a Hypothesis property test on `resolve`; integration tests against the PostgreSQL container (NFR-055)

**Target Platform**: Windows 11 locally, `ubuntu-24.04` in CI

**Project Type**: CLI application, single package

**Performance Goals**: none in the spec. A full pass over one investor's data (thousands of rows) in well under a second; an unchanged run reads one row and writes nothing (R10)

**Constraints**: no name, ticker, ISIN, market text or account reference in logs or spans; stored import rows never change; no guessed ISIN, exchange or type; ids never change

**Scale/Scope**: 1 pure resolution function and 6 helpers, 1 use case, 1 port, 4 tables, 1 new settings area, 4 changed settings models, 1 mapping key, 2 command outputs

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. Identity, ISIN fill, exchange choice, reference fields and sleeves are pure code with no model call; every "otherwise" is a named reason, never a default (R3) |
| II. Tested behaviour | Pass. Each scenario has a test below. Identity and id stability, the one-candidate rule, the sleeve order, idempotency, untouched ledger rows and the absence of names in logs are test-first |
| III. Private by default | Pass. Instruments and links stay in the local database; overrides in git-ignored `config/local/`; `status` prints names to the terminal only; logs and spans get counts (R13); fixtures are synthetic, with made-up valid ISINs (R6) |
| IV. Configuration over constants | Pass. Overrides, sleeve rules, market lists and benchmarks are settings; the mapping holds the market map. The type keys and `RESOLUTION_VERSION` are marked `# not a setting` (R9, R10) |
| V. Layered modular monolith | Pass. Rules in `domain/instruments.py`, use case and port in `application/instruments.py`, adapter in `infrastructure/database/instruments.py`, wiring in `composition.py` (R1) |
| VI. Evidence with provenance | Pass. Links record where each ISIN and exchange came from; gaps are listed, never filled (R11) |
| VII. Untrusted input | Pass. Broker names and market texts are compared as text only; they never select code or files |
| VIII. Bounded and idempotent | Pass. Resolution writes only differences and skips when its inputs hash is unchanged; it runs under the import lock (R2, R10) |
| IX. One slice at a time | Pass. No provider reference data, prices, positions, exposure or policy checks |

ADR-0003, ADR-0005 and ADR-0011 are followed as written. No ADR is contradicted, and none is needed (R14).

## Design

### Parts

| File | Responsibility |
| --- | --- |
| `domain/instruments.py` (new) | Types and pure functions in [data-model.md](data-model.md): `isin_is_valid`, `match_text`, `fill_isin`, `resolve`, `effective_etf_kind`, `assign_sleeve`, `suggest_override` |
| `application/instruments.py` (new) | Port `InstrumentStore` (load sources, stored instruments, links, benchmarks and the run marker; write a `Resolution`'s difference); `inputs_hash(settings, mappings)`; `resolve_instruments(...) -> ResolutionSummary`; `instrument_status(...) -> InstrumentStatus` |
| `application/settings_models.py` | `InstrumentOverride`, `InstrumentOverridesSettings`, `BenchmarkSettings`; reference fields on `InstrumentSettings`; ISIN check digit in `Isin`; reserved tags; ISIN-form `sleeve_rules` keys; the `Settings` validator for `type` in `markets.instrument_types` (R12) |
| `application/settings.py` | `SETTINGS_VERSION = 7` |
| `application/broker_mapping.py` | Required `markets` map; key added to `_KNOWN_KEYS` |
| `application/log_fields.py` | Event `instruments_resolved` and its counts (R13) |
| `application/importing.py` | `ImportSummary` carries the `ResolutionSummary` |
| `infrastructure/brokers/mapping_importer/parser.py` | Row warning for a holding whose market text is not in the `markets` map (R13a) |
| `infrastructure/settings/loader.py` | `markets` and `instrument_overrides` in `_AREAS_WITH_INSTRUMENTS` |
| `infrastructure/database/instruments.py` (new) | `InstrumentStore` on PostgreSQL |
| `infrastructure/database/tables.py` | The four new tables |
| `infrastructure/database/migrations/versions/0003_instruments.py` (new) | Tables, indexes, checks and the `instruments_identity` trigger (R4) |
| `interfaces/composition.py` | `run_import` resolves after the files, inside the lock; `read_status` resolves first when needed, without waiting for the lock (R10) |
| `interfaces/cli/main.py` | The `Instruments:` line of `import`; the `Instruments` section of `status` ([contracts/cli.md](contracts/cli.md)) |
| `config/instrument_overrides.yaml` (new), `config/markets.yaml`, `config/watchlist.yaml`, `config/brokers/nordnet.yaml` | Defaults and comments; Nordnet `markets` map and version 2 (R12) |
| `tests/fixtures/synthetic/...` | Valid check digits in the shared samples (R6); a test mapping folder with the synthetic market names; demo overrides so the demo resolves fully |

### Resolution flow

1. The caller holds the import lock (`import` already does; `status` tries it without waiting).
2. `resolve_instruments` computes `inputs_hash` and reads the run marker. Same hash and same last import id: return "unchanged".
3. Load the sources and stored state through `InstrumentStore`, build `ResolutionInputs`, call `resolve`.
4. In one database transaction: insert new instruments, complete past ones, update changed instrument fields, upsert changed links, replace changed benchmark rows, write the run marker.
5. Log `instruments_resolved` with counts; return the `ResolutionSummary`.

### Test design

| File | Covers |
| --- | --- |
| `tests/unit/test_instrument_rules.py` (new) | `isin_is_valid` (valid, wrong digit, lower case, wrong length), `match_text` (case, spaces, NFC), `fill_isin` (US2.1 to US2.5), `effective_etf_kind`, `assign_sleeve` (US6.1 to US6.7), `suggest_override` (US7.2). Test-first |
| `tests/unit/test_resolve.py` (new) | `resolve` with plain inputs: US1.1 to US1.6, US3.1 to US3.3, US4.1 to US4.5, US5.1 to US5.9, US8.4, every Edge Case, conflicting overrides, unused overrides. Test-first |
| `tests/unit/test_resolve_property.py` (new) | Hypothesis: any order of the same sources gives the same identities and links; a second run on its own result changes nothing; no identity of a stored instrument changes except a past one's completion (SC-002) |
| `tests/unit/test_instruments_use_case.py` (new) | The use case with an in-memory store: unchanged hash writes nothing (US8.3), new import id or changed settings run again (US8.1, US8.2), summary counts, status grouping and sections (US7.1 to US7.5) |
| `tests/unit/test_settings.py`, `test_settings_loader.py` | Overrides file: valid and each invalid case of US3.4, no entry named in messages (SC-004); local file ignored under `test` and `demo` (US3.6); `config show` and version 7 (US3.7); watchlist reference fields; benchmark entries and the old text form refused (US4.6, US4.7); reserved tags; ISIN-form sleeve keys; `type` against `instrument_types`; unknown names hidden in `markets` |
| `tests/unit/test_broker_mapping.py` | `markets` required, MIC values, keys equal as matching text refused |
| `tests/unit/test_broker_parser.py` | Unknown market warning with the text, `unreadable market`, no warning for an empty or known market, matching text (US1.7) |
| `tests/unit/test_cli.py` | The `import` line and the `status` section, including empty database and the lock note |
| `tests/unit/test_log_fields.py`, `test_logs.py`, `test_traces.py` | `instruments_resolved` counts; planted names, tickers, ISINs and market texts appear in no record or span (US7.6, SC-006). Test-first |
| `tests/integration/test_instrument_store.py` (new) | Migration `0003` on `0002`; round trip; unique indexes; the trigger refuses delete, ISIN or currency change and a second `mic` change, and allows completion; ledger rows unchanged after resolution (SC-005) |
| `tests/integration/test_instruments.py` (new) | `import` then `status` with the synthetic samples and the test mapping: planted gaps listed (SC-003), suggested overrides resolve them (SC-007), re-run writes nothing (SC-002), past instrument completed by a later holding keeps its id |
| `tests/integration/test_demo_portfolio.py` | The demo resolves with 0 unresolved and every held instrument has a sleeve (SC-001) |
| `tests/contract/test_broker_mappings.py` | Unchanged samples still parse after the ISIN change; expected JSON updated with them |

- Planted values are distinctive, as in specs 008 and 009, and the tests search logs, spans and settings error messages for them.
- Integration tests use a new database each and the Phase 1 frozen clock.

### Documentation

| File | Change |
| --- | --- |
| `docs/brd/07-broker-import.md` | Instrument mapping rules: identity, past instruments, the ISIN fill, the order of sources; the `markets` key in the mapping table |
| `docs/brd/08-configuration.md` | `instrument_overrides.yaml`; watchlist reference fields; benchmark entry form; sleeve rule keys and order; hidden areas; settings version 7 |
| `docs/architecture/domain-model.md` | `Instrument` (past instruments, reference fields, sleeve), `InstrumentOverride`, `Transaction` and holdings linked through `instrument_links` |
| `README.md` | Fixing unresolved instruments with the overrides file |
| `docs/phases/phase-02-data-foundation.md` | Status column only, per the workflow |

## Project Structure

### Documentation (this feature)

```text
specs/010-instrument-resolution/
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
├── application/{instruments.py,settings_models.py,settings.py,broker_mapping.py,log_fields.py,importing.py}
├── infrastructure/
│   ├── settings/loader.py
│   └── database/{instruments.py,tables.py,migrations/versions/0003_instruments.py}
└── interfaces/{composition.py,cli/main.py}

config/{instrument_overrides.yaml,markets.yaml,watchlist.yaml,brokers/nordnet.yaml}

tests/
├── unit/{test_instrument_rules.py,test_resolve.py,test_resolve_property.py,test_instruments_use_case.py}
├── integration/{test_instrument_store.py,test_instruments.py}
└── fixtures/synthetic/{brokers,demo}/
```

**Structure Decision**: the existing single package and its layers; new modules only where `docs/architecture/context.md` places them.

## Open input

- None. The Nordnet market names were given on 2026-12-10 (R12). `XASE` is not in the market lists; adding it is the maintainer's choice and outside this slice.

## Complexity Tracking

No violations.
