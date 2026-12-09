# Tasks: Broker mapping files

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/008-broker-mapping-files/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/mapping-files.md](contracts/mapping-files.md), [contracts/signature-check.md](contracts/signature-check.md), [quickstart.md](quickstart.md)

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Pure configuration with no behaviour of its own may use a named verification command instead.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: The user story this task belongs to; only in user story phases
- `US1-AS2` means User Story 1, acceptance scenario 2
- **TEST-FIRST**: High-risk behaviour, as listed in the constitution, principle II: amounts, currencies, signs, FX, the account-number hash, and keeping values out of messages, logs and traces

Short paths: `domain/`, `application/`, `infrastructure/` and `interfaces/` are under `src/agentic_investment_research/`. `importer/` is `infrastructure/brokers/mapping_importer/`. `fixtures/` is `tests/fixtures/synthetic/brokers/`. Every account number, amount and instrument in fixtures and tests is made up. The test hash key is `synthetic-hash-key-for-tests-only-0001` (research R9). Unit tests build mappings as Python dictionaries from one valid base, changing one key per test (plan, "Test design").

---

## Phase 1: Setup

- [ ] T001 Add `tests/fixtures/synthetic/brokers/**/*.csv -text` to `.gitattributes` (research R15), and `"scripts/**" = ["INP001"]` to the ruff per-file ignores in `pyproject.toml` (verify: `git check-attr text -- tests/fixtures/synthetic/brokers/nordnet/holdings.csv` prints `unset`, and `uv run ruff check .` passes)

---

## Phase 2: Foundational

**Purpose**: the row types, value parsing, decoding, the mapping model and the new setting, which every story needs.

- [ ] T002 [P] Add `domain/broker_export.py` with the types and constants in data-model.md "Domain": `ExportKind`, `TransactionType`, `FxDirection`, `Amount` (`Amount.value`, `Amount.currency`), `HoldingRow`, `TransactionRow`, `RowError` (`RowError.row`, `RowError.column`), `RowWarning`, `ParseResult` (`ParseResult.rows` is empty whenever `ParseResult.errors` is not, enforced in `__post_init__`), and the field sets `REQUIRED_FIELDS`, `AMOUNT_FIELDS`, `CURRENCY_FIELDS`, `DATE_FIELDS`, `NEEDS_QUANTITY_AND_PRICE`, `NEEDS_INSTRUMENT`. Test the `ParseResult` rule and that the enums hold exactly the values in data-model.md in `tests/unit/test_broker_export.py`
- [ ] T003 [P] TEST-FIRST: add `importer/values.py` (research R8): numbers in each `decimal` and `thousands` style to exact `Decimal`, `iso` and pattern dates, currency codes (`Amount.currency`), and the four sign rules. Test in `tests/unit/test_broker_values.py`: `-12.345,67` and `1,234.56`; a leading `+`; every rejected form in the spec's Edge Cases (`1.23,4`, `1,2,3`, `12-`, `(5)`, `1e3`, `NaN`, empty text); `2026-02-30` and single-digit days rejected; `as_is`, `negate`, `positive` and `negative` on positive, negative and zero values; that no result is a `float` (US1-AS3, US1-AS5, US3-AS2, REQ-005, REQ-007, REQ-008)
- [ ] T004 [P] Add `importer/decoding.py` (research R6): `auto` with UTF-8, UTF-16 LE and UTF-16 BE byte-order marks and UTF-8 without one; `utf-8` removing a byte-order mark; `utf-16` without a byte-order mark and bad bytes failing with the kind and encoding and no content. Test in `tests/unit/test_broker_decoding.py` (US5-AS5, REQ-005)
- [ ] T005 Add `application/broker_mapping.py` with the models in data-model.md "Application": `ColumnByPosition.position`, `ColumnByPosition.header`, `Detect.headers`, `Detect.file_name`, `TypeTarget`, `Sensitive.hash`, `Sensitive.drop`, `Fingerprint.fingerprint`, `Cancellation.pair_on`, `HoldingsMapping.encoding`, `TransactionsMapping.dedup`, `TransactionsMapping.signs`, `TransactionsMapping.fx_direction`, `BrokerMapping.broker`, `BrokerMapping.version`, with the value lists of the spec's "Mapping keys". Add within-kind validators 1 to 3 from data-model.md (canonical and required fields, `currency_of`, `thousands`). Test each accepted and rejected value, unknown keys, and that no message contains a value from the mapping, in `tests/unit/test_broker_mapping.py` (US2-AS2 first part, REQ-003)
- [ ] T006 Add within-kind validators 4 to 9 from data-model.md to `application/broker_mapping.py` (same column bound twice, `account_ref` and `sensitive`, `types` case folding, `fx_direction`, `dedup`, `signs`), each error located at the key the spec names, with research R5's reading of `pair_on` and `drop`. Test one break per rule, and that a duplicate broker type is named in the message, in `tests/unit/test_broker_mapping.py` (US2-AS2 second part, REQ-003)
- [ ] T007 [P] Add `BrokersSettings.account_hash_key` (data-model.md "Settings changes", at least 32 characters) to `application/settings_models.py`, environment-only and so not in `config/brokers.yaml`; in `application/settings.py` set `SETTINGS_VERSION = 6`, add `LoadedMapping` (`LoadedMapping.source`) and `LoadedSettings.broker_mappings`, and give `settings_hash` a `mappings` argument (research R14); pass `loaded.broker_mappings` from `application/health.py`, `infrastructure/telemetry/logs.py`, `infrastructure/telemetry/traces.py` and `interfaces/cli/main.py`; add the variable to `.env.example` with a comment on creating it and keeping it. Test in `tests/unit/test_settings.py` and `tests/unit/test_env_example.py`: masked in `config show`, rejected in YAML, too short rejected without the value, left out of the hash, and that the hash changes with a mapping change but not with its source file (US4-AS4, REQ-012, REQ-018)

**Checkpoint**: all existing tests pass, with the settings version and hashes updated

---

## Phase 3: User Story 1 - Read Nordnet exports into canonical rows (Priority: P1)

**Goal**: both Nordnet exports parse into canonical rows with exact amounts, their own currencies and a hashed account number.

**Independent Test**: `uv run pytest tests/contract/test_broker_mappings.py -k nordnet`.

- [ ] T008 [US1] TEST-FIRST: add `parse_export()` in `importer/parser.py` (contracts/mapping-files.md, "Parser entry point"; plan, "Parser flow" steps 1 to 5 and 7): header row, header check, columns by name and position, field count, building each `Amount` from `currency_of` (`TransactionRow.price`, `TransactionRow.amount`, `HoldingRow.avg_cost`), sign rules, `fx_rate` kept as written with `TransactionRow.fx_direction`, and `ParseResult.broker`, `ParseResult.kind`, `ParseResult.mapping_version`. Test with dictionary mappings in `tests/unit/test_broker_parser.py`: holdings and transactions; a USD price with a DKK amount; a sale's quantity made negative; quoted fields with the separator, a line break and a doubled quote; preamble lines skipped; empty lines skipped; extra columns not kept (US1-AS3 to US1-AS6, REQ-005 to REQ-008, REQ-014)
- [ ] T009 [US1] TEST-FIRST: in `importer/parser.py`, hash every `sensitive.hash` cell with HMAC-SHA256 as soon as it is read (research R9, `TransactionRow.account_ref`), and fail the kind before reading any row when it hashes a column and the key is `None`, naming `AIR_BROKERS__ACCOUNT_HASH_KEY`. Test in `tests/unit/test_broker_parser.py`: the expected HMAC computed with `hmac` directly; the same number gives the same value and another key a different one; a synthetic account number appears in no row, error, warning, `repr` of the result, log record or span, also inside a longer text (US1-AS7, REQ-012, Edge Cases "Hash key missing")
- [ ] T010 [US1] In `importer/parser.py`, match broker types after trimming and case folding; give an unlisted type `unclassified` and a `RowWarning` that names it only within research R11's limits; mark `reversal` types (`TransactionRow.reversal`); build `TransactionRow.pair_ref` from `cancellation.pair_on`. Test in `tests/unit/test_broker_parser.py`: `KØBT` and `Købt`; an unlisted type kept with all fields; a long or odd type shown as `unreadable type`; a purchase and its cancellation with the same `pair_ref` (US1-AS8, US5-AS3, REQ-009, REQ-010)
- [ ] T011 [US1] Add `config/brokers/nordnet.yaml` exactly as in contracts/mapping-files.md, and the synthetic samples and expected rows in `fixtures/nordnet/` as listed there (holdings: UTF-16 LE with a byte-order mark, tab, CRLF; transactions: UTF-8, tab, LF). Compute the expected `account_ref` with the quickstart command, never with the code under test. Add `tests/contract/test_broker_mappings.py`: each sample against its expected rows field by field; the samples' encoding, byte-order mark and line endings; every type in the mapping present in the transactions sample (US1-AS1, US1-AS2, US1-AS4, REQ-004, REQ-015)

**Checkpoint**: User Story 1 works on its own and all tests pass

---

## Phase 4: User Story 2 - Stop on a broken mapping (Priority: P1)

**Goal**: every command validates the enabled mappings first and stops on any mistake, with the file and key and no values.

**Independent Test**: step 3 of `quickstart.md`.

- [ ] T012 [US2] Add `infrastructure/brokers/mapping_files.py` (plan, "Start-up flow" steps 3 to 5, for `brokers.mappings_folder` only): read each enabled mapping with `parse_yaml`, validate it as `BrokerMapping`, check `BrokerMapping.broker` against the file name and the signature-subset rule across kinds and files, report `.yml` files and an enabled broker without a file, and never open a mapping that is not enabled. Return `LoadedMapping` values or raise one `SettingsError` with every problem, in the formats of contracts/mapping-files.md "Start-up messages". Test in `tests/unit/test_broker_mapping_files.py` with temporary folders: the shipped mapping loads; each US2-AS2 mistake gives its file and key; YAML syntax, duplicate keys and empty values; two broken files in one message; a missing enabled mapping; a broken mapping that is not enabled; no header name, position or pattern in any message (US2-AS2 to US2-AS5, REQ-001, REQ-002, REQ-003)
- [ ] T013 [US2] In `interfaces/composition.py`, make `load_settings()` load the mappings after the settings; in `interfaces/cli/main.py`, print `# broker mapping: <broker>, version <n>, <source>` after the settings hash in `config show` (contracts/mapping-files.md, "config show"). Test in `tests/unit/test_cli.py`: `config show` and `health` exit 0 with the shipped mapping and print the line; a broken enabled mapping makes both exit 1 with the message and nothing else; `--help` still prints (US2-AS1, US2-AS6, REQ-003, REQ-018)

**Checkpoint**: User Stories 1 and 2 work and all tests pass

---

## Phase 5: User Story 3 - Add a broker without code (Priority: P1)

**Goal**: a made-up broker with a different format parses through its mapping alone.

**Independent Test**: `uv run pytest tests/contract/test_broker_mappings.py -k examplebroker`.

- [ ] T014 [US3] In `importer/parser.py`, compute `TransactionRow.dedup_key` (research R10): `<broker>:id:<broker_txn_id>`, or a SHA-256 fingerprint of the listed fields after signs and hashing plus the occurrence number among rows with the same fingerprint. Test in `tests/unit/test_broker_parser.py`: two identical rows get keys that differ only in the occurrence number; a change in any fingerprint field changes the key; `10,0` and `10,00` give the same key; the same file parsed twice gives the same keys; a Nordnet-style row uses its id (US3-AS3, US3-AS4, REQ-011)
- [ ] T015 [US3] Add `fixtures/examplebroker/examplebroker.yaml`, its samples and expected rows, with the formats in the spec's User Story 3 table and contracts/mapping-files.md (holdings: `utf-8` without a byte-order mark, header on row 3; transactions: UTF-16 BE with a byte-order mark read by `auto`; `;` with quoted fields; `1,234.56`; `%d/%m/%Y`; unsigned amounts; `price_per_amount`; fingerprint). Extend `tests/contract/test_broker_mappings.py` to parse it through the same `parse_export()` call and helper as Nordnet, with no examplebroker-specific code under `src/` (US3-AS1, US3-AS2, US3-AS5, REQ-015, REQ-016)

**Checkpoint**: User Story 3 works on its own and all tests pass

---

## Phase 6: User Story 5 - See what went wrong in a row (Priority: P1)

**Goal**: malformed exports give errors with kind, row and column, and no values anywhere.

**Independent Test**: `uv run pytest tests/unit/test_broker_parser.py -k "error or fault"`.

- [ ] T016 [US5] TEST-FIRST: in `importer/parser.py`, apply the row rules in data-model.md "Validation on a row" (`RowError.row`, `RowError.column`), collect every error, and return no rows when there is one. Add fault samples in `fixtures/nordnet/faults/`, each with one distinctive planted value. Test in `tests/unit/test_broker_parser.py`: a bad number, a bad date, an empty required field, a bad currency, an amount without a currency, too many and too few fields, `buy` without quantity or price, `dividend` without an instrument; each error's kind, row and column; no planted value in any error or warning; no log record and no span during any parse (US5-AS1, US5-AS2, US5-AS6, REQ-013, REQ-014)
- [ ] T017 [US5] In `importer/parser.py`, fail the file before any data row (plan, "Parser flow" step 3): a missing signature or name-bound header, a different header at a bound position, a repeated header bound by name, two fields resolving to one column, a quoting error, a decoding error. Header names in these errors come from the mapping. Test in `tests/unit/test_broker_parser.py`, including a crafted header text that must not appear in the error (US5-AS4, US5-AS5, REQ-006)

**Checkpoint**: User Story 5 works and all tests pass

---

## Phase 7: User Story 6 - Keep real exports out of git (Priority: P1)

**Goal**: a file with a broker header signature outside the synthetic fixtures fails CI and the pre-commit hook.

**Independent Test**: step 6 of `quickstart.md`.

- [ ] T018 [US6] TEST-FIRST: add `scripts/check_broker_signatures.py` without `--staged` (contracts/signature-check.md; research R13): mappings from `config/brokers/` and `config/local/brokers/` or `--mappings`, the files `git ls-files` lists, byte-order mark decoding, the hit rule, the files left out, the output and exit codes. Test in `tests/unit/test_signature_check.py` with a temporary git repository: a UTF-16 and a UTF-8 copy of a sample outside the fixtures fail and name file, broker and kind and no content; the same under `tests/fixtures/synthetic/` passes; prose that names every header passes; a mapping file is skipped; an unreadable mapping exits 2; the delivered repository passes (US6-AS1 to US6-AS3, REQ-017)
- [ ] T019 [US6] Add `--staged` to `scripts/check_broker_signatures.py` (staged content via `git show :<path>`), and `.githooks/pre-commit` (contracts/signature-check.md, committed with the executable bit). Test in `tests/unit/test_signature_check.py`: a staged file with a signature fails while the working-tree copy is clean, and the reverse passes; with `core.hooksPath` set, `git commit` of such a file exits non-zero and commits nothing; a signature from a mapping only in `config/local/brokers/` is caught. Skip when `git` is missing (US6-AS4, US6-AS5, REQ-017)
- [ ] T020 [US6] Add the "Broker export headers" step to `.github/workflows/ci.yml` as in contracts/signature-check.md, and the check to the list in `CLAUDE.md` (verify: `uv run python scripts/check_broker_signatures.py` exits 0 locally, and the step appears after Lint with `if: ${{ !cancelled() }}`) (US6-AS3, REQ-017)

**Checkpoint**: User Story 6 works and all tests pass

---

## Phase 8: User Story 4 - Use a mapping of my own (Priority: P2)

**Goal**: a mapping in `config/local/brokers/` loads under `dev` and `prod` and replaces a shipped one whole.

**Independent Test**: step 5 of `quickstart.md`.

- [ ] T021 [US4] Extend `infrastructure/brokers/mapping_files.py` with `config/local/brokers/` under `dev` and `prod` only (plan, "Start-up flow" step 3): a local file replaces the shipped one whole, without merging, and `LoadedMapping.source` names it. Test in `tests/unit/test_broker_mapping_files.py` and `tests/unit/test_cli.py`: examplebroker enabled from `config/local/brokers.yaml` loads and `config show` lists both; under `demo` and `test` the folder is not read; a local `nordnet.yaml` with one key missing gives an error, proving no merge; the hash changes when the local mapping is enabled (US4-AS1 to US4-AS4, REQ-001)

**Checkpoint**: all user stories work and all tests pass

---

## Phase 9: Polish

- [ ] T022 [P] Update `docs/brd/07-broker-import.md` (keys and canonical fields as in the spec and REQ-019, the Nordnet type table and case rule, five `Valuta` columns, the price currency, the keyed hash), `docs/brd/08-configuration.md` (tenth environment-only setting, mapping keys, settings version 6), `docs/phases/phase-02-data-foundation.md` ("six" to "five" in slice 1 and open question 5), `docs/architecture/threat-model.md` (T5 names the script, hook and CI step) and `config/README.md` (`brokers/` and `local/brokers/`) (verify: each change matches the spec, and `uv run python scripts/check_broker_signatures.py` still exits 0) (REQ-019)
- [ ] T023 [P] Update `README.md`: how to add a mapping, how to create `AIR_BROKERS__ACCOUNT_HASH_KEY` and why it must not change, and how to install the hook with `git config core.hooksPath .githooks` (verify: the steps work as written in a clean clone) (REQ-017, REQ-019)
- [ ] T024 Run every check listed in `CLAUDE.md`, including the signature check
- [ ] T025 Run the `quickstart.md` validation, steps 1 to 6

---

## Dependencies & Execution Order

- Setup, then Foundational, then user stories in the order above, then Polish
- T002, T003, T004 and T007 can run in parallel. T005 needs T002; T006 needs T005
- T008 needs T002 to T006. T009, T010, T014, T016 and T017 extend `parser.py`, so they run one after another after T008
- T011 needs T008 to T010. T012 needs T006 and T007; T013 needs T012; T021 needs T013
- T015 needs T011 and T014. T018 needs T011 (it uses the Nordnet mapping and sample); T019 needs T018; T020 needs T019
- T022 and T023 can run once their behaviour exists; T024 and T025 come last
- Within a story, finish each task, with its tests passing, before starting the next

### Parallel examples

```text
Foundational:  T002 domain types | T003 values.py | T004 decoding.py | T007 setting and hash
Polish:        T022 docs | T023 README
```

## Implementation Strategy

- **MVP**: Phases 1 to 3 (T001 to T011). Nordnet exports parse into canonical rows, proved by the contract test.
- Then User Story 2 (start-up validation), 3 (second broker), 5 (row errors), 6 (T5 check) and 4 (local mappings), each tested on its own.
- 25 tasks, the limit in the template; the slice does not need splitting.

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1, US1-AS2 (REQ-004, REQ-015) | T011 | tests/contract/test_broker_mappings.py |
| US1-AS3 (REQ-007) | T003, T008 | tests/unit/test_broker_values.py, tests/unit/test_broker_parser.py |
| US1-AS4 (REQ-005) | T008, T011 | tests/unit/test_broker_parser.py, tests/contract/test_broker_mappings.py |
| US1-AS5 (REQ-008) | T003, T008 | tests/unit/test_broker_values.py, tests/unit/test_broker_parser.py |
| US1-AS6 (REQ-008) | T008 | tests/unit/test_broker_parser.py |
| US1-AS7 (REQ-012) | T009 | tests/unit/test_broker_parser.py |
| US1-AS8 (REQ-010) | T010 | tests/unit/test_broker_parser.py |
| US2-AS1 (REQ-003) | T013 | tests/unit/test_cli.py |
| US2-AS2 (REQ-003) | T005, T006, T012 | tests/unit/test_broker_mapping.py, tests/unit/test_broker_mapping_files.py |
| US2-AS3, US2-AS4, US2-AS5 (REQ-002, REQ-003) | T012 | tests/unit/test_broker_mapping_files.py |
| US2-AS6 | T013 | tests/unit/test_cli.py |
| US3-AS1, US3-AS2, US3-AS5 (REQ-016) | T015 | tests/contract/test_broker_mappings.py |
| US3-AS3, US3-AS4 (REQ-011) | T014 | tests/unit/test_broker_parser.py |
| US4-AS1, US4-AS2, US4-AS3 (REQ-001) | T021 | tests/unit/test_broker_mapping_files.py, tests/unit/test_cli.py |
| US4-AS4 (REQ-018) | T007, T021 | tests/unit/test_settings.py, tests/unit/test_broker_mapping_files.py |
| US5-AS1, US5-AS2, US5-AS6 (REQ-013, REQ-014) | T016 | tests/unit/test_broker_parser.py |
| US5-AS3 (REQ-009) | T010 | tests/unit/test_broker_parser.py |
| US5-AS4 (REQ-006) | T017 | tests/unit/test_broker_parser.py |
| US5-AS5 | T004, T017 | tests/unit/test_broker_decoding.py, tests/unit/test_broker_parser.py |
| US6-AS1, US6-AS2, US6-AS3 (REQ-017) | T018, T020 | tests/unit/test_signature_check.py; verify: CI step runs |
| US6-AS4, US6-AS5 (REQ-017) | T019 | tests/unit/test_signature_check.py |
| REQ-001 | T012, T021 | tests/unit/test_broker_mapping_files.py |
| REQ-002 | T012 | tests/unit/test_broker_mapping_files.py |
| REQ-003 | T005, T006, T012, T013 | tests/unit/test_broker_mapping.py, tests/unit/test_broker_mapping_files.py, tests/unit/test_cli.py |
| REQ-004 | T011 | tests/contract/test_broker_mappings.py |
| REQ-005 | T003, T004, T008 | tests/unit/test_broker_values.py, tests/unit/test_broker_decoding.py, tests/unit/test_broker_parser.py |
| REQ-006 | T008, T017 | tests/unit/test_broker_parser.py |
| REQ-007, REQ-008 | T003, T008 | tests/unit/test_broker_values.py, tests/unit/test_broker_parser.py |
| REQ-009, REQ-010 | T010 | tests/unit/test_broker_parser.py |
| REQ-011 | T014 | tests/unit/test_broker_parser.py |
| REQ-012 | T007, T009 | tests/unit/test_settings.py, tests/unit/test_broker_parser.py |
| REQ-013 | T016 | tests/unit/test_broker_parser.py |
| REQ-014 | T008, T016 | tests/unit/test_broker_parser.py |
| REQ-015 | T011, T015 | tests/contract/test_broker_mappings.py |
| REQ-016 | T015 | tests/contract/test_broker_mappings.py |
| REQ-017 | T018, T019, T020, T023 | tests/unit/test_signature_check.py; verify: CI step and README |
| REQ-018 | T007, T013 | tests/unit/test_settings.py, tests/unit/test_cli.py |
| REQ-019 | T022, T023 | verify: documents match the spec |
| Edge Cases (numbers, dates, quotes, empty lines, encodings, hash key, repeated headers) | T003, T004, T008, T009, T017 | the test files above |
