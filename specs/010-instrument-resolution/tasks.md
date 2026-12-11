# Tasks: Instruments

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Approval note (2026-12-11)**: the maintainer directed the T021 rework in conversation (demo overrides moved from `config/instrument_overrides.yaml` to `config/profiles/demo.yaml`, which changes the T021 wording and the `status` file rule in contracts/cli.md and contracts/settings.md) and approved the whole-slice review fixes; `Status` stays `Approved`. The maintainer also approved adding an optional `currency` key to overrides (fills a transaction's missing price currency, never replaces one; no settings version change), and printing the profile-file note once per `status`; `Status` stays `Approved`.

**Input**: Design documents from `specs/010-instrument-resolution/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/settings.md](contracts/settings.md), [contracts/cli.md](contracts/cli.md), [quickstart.md](quickstart.md)

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Pure configuration with no behaviour of its own may use a named verification command instead.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: The user story this task belongs to; only in user story phases
- `US1-AS2` means User Story 1, acceptance scenario 2
- **TEST-FIRST**: High-risk behaviour, as listed in the constitution, principle II, and in the spec's Testing line: instrument identity and id stability, filling an ISIN only when exactly one candidate exists, the sleeve order, idempotent re-resolution, leaving imported rows unchanged, and keeping names, tickers, ISINs and market texts out of logs and traces

Short paths: `domain/`, `application/`, `infrastructure/` and `interfaces/` are under `src/agentic_investment_research/`. `db/` is `infrastructure/database/`. `fixtures/` is `tests/fixtures/synthetic/`. Every ISIN, name and market text in fixtures and tests is made up; ISINs have valid check digits, using the table in research R6 for the spec's examples. `resolve` is tested with plain values (data-model.md `ResolutionInputs`); the use case with an in-memory `InstrumentStore`; integration tests use a new database each, from the `settings` fixture, and the Phase 1 frozen clock. Resolution tests that go through a mapping use a test copy of the Nordnet mapping whose `markets` map holds the synthetic market names, in a temporary `brokers.mappings_folder` (research R12).

---

## Phase 1: Setup

- [X] T001 Replace the ISINs in the shared synthetic samples with made-up ISINs that have valid check digits (research R6): `fixtures/brokers/nordnet/holdings.csv` (UTF-16 with BOM, tabs, kept byte-for-byte otherwise), `transactions.csv`, the `overlap/` files, `fixtures/brokers/examplebroker/` samples, `fixtures/demo/`, and their `*.expected.json`, with a one-off script kept out of the repository. Leave `fixtures/brokers/nordnet/faults/` unchanged. Keep exactly one holding without an ISIN (the US stock) as it is (verify: `uv run pytest tests/contract tests/integration/test_demo_portfolio.py` passes and `uv run python scripts/check_broker_signatures.py` passes)

---

## Phase 2: Foundational

**Purpose**: domain types, settings, mapping key, storage and port that every story needs.

- [X] T002 [P] TEST-FIRST: add `domain/instruments.py` with the types of data-model.md "Domain": `Identity` (`Identity.mic` None only for a past instrument), `ReferenceFields` (`ReferenceFields.type`, `ReferenceFields.etf_kind` only with `etf`), `Instrument`, `SourceRef`, `Link` (exactly one of `Link.identity` and `Link.reason`), `Unresolved`, `SleeveProblem`, `ResolutionInputs`, `Resolution`; and the pure functions `isin_is_valid` (research R6), `match_text` (research R7) and `effective_etf_kind` (research R8). Mark the vocabulary `stock`, `etf`, `broad`, `narrow`, `broad_etf`, `narrow_etf` with `# not a setting: sleeve rule key` or similar. Test in `tests/unit/test_instrument_rules.py`: valid ISINs, a wrong check digit, lower case, wrong length, letters in the check position; case, surrounding and repeated spaces, `ø` in NFC and NFD; `etf` without `etf_kind` is narrow; each type's invariants (REQ-001, US1-AS6)
- [X] T003 [P] Add the required top-level `markets` map to `application/broker_mapping.py` (research R12, contracts/settings.md "Broker mapping: `markets`"): MIC values, at least one entry, no two keys equal by `match_text`, key added to `_KNOWN_KEYS`, entries never named in messages. Set it in `config/brokers/nordnet.yaml` to the four entries of research R12 with their comments, version 2, and in `fixtures/brokers/examplebroker/examplebroker.yaml` and the demo's mappings to their synthetic market names. Test in `tests/unit/test_broker_mapping.py` and `tests/unit/test_broker_mapping_files.py`: a mapping without `markets`, an empty map, a value that is not a MIC, two keys differing only in case or spaces each fail start-up naming the file and key; the shipped mappings load (REQ-003)
- [X] T004 TEST-FIRST: add the `instrument_overrides` area (contracts/settings.md): `InstrumentOverride` and `InstrumentOverridesSettings` in `application/settings_models.py`, `Settings.instrument_overrides`, `config/instrument_overrides.yaml` with `instruments: []` and its comment, the ISIN check digit in the `Isin` type (fix `tests/unit/test_settings.py` examples such as `XX0000000001` to valid ISINs), `instrument_overrides` and `markets` in `_AREAS_WITH_INSTRUMENTS` in `infrastructure/settings/loader.py`, and `SETTINGS_VERSION = 7` in `application/settings.py`. Test in `tests/unit/test_settings.py` and `tests/unit/test_settings_loader.py`: each invalid case of US3-AS4 exits with the file and key and none of the planted names, tickers or ISINs (SC-004); a local file ignored under `test` and `demo` (US3-AS6); `config show` lists the area and version 7 (US3-AS7); an unknown name inside `markets` is not shown (REQ-007)
- [X] T005 Extend `application/settings_models.py` (contracts/settings.md): optional `type`, `etf_kind`, `sector`, `country` on watchlist entries; `benchmark_per_market` values as `null` or a `BenchmarkSettings` entry (`name`, `isin`, `exchange`, `currency` and the optional reference fields), with the shipped defaults still `null` and the comment in `config/markets.yaml` and `config/watchlist.yaml` updated; tags `stock`, `broad_etf`, `narrow_etf` refused in watchlist and overrides; `sleeve_rules` keys in the form of an ISIN must pass the check digit; a `Settings` validator that every `type` in watchlist, benchmarks and overrides is in `markets.instrument_types`, naming both settings. Test in `tests/unit/test_settings.py`: each rule, the old text form of a benchmark refused (US4-AS6), a benchmark on another exchange than its market accepted (US4-AS7), no entry named in any message (REQ-008, REQ-009, REQ-012)
- [X] T006 TEST-FIRST: add the four tables of data-model.md "Tables" to `db/tables.py` and migration `db/migrations/versions/0003_instruments.py`: `instruments` with `instruments.mic` nullable, `instruments.type` and `instruments.etf_kind` checks, `instruments.tags` default empty, the two partial unique indexes and trigger `instruments_identity` (research R4); `instrument_links` with the checks on `instrument_links.snapshot_id`/`instrument_links.row_number` versus `instrument_links.transaction_id` and `instrument_links.instrument_id` versus `instrument_links.reason`, unique per source; `benchmarks` keyed by `benchmarks.market`; `instrument_resolution` with one row (`instrument_resolution.id` = 1). Test in `tests/integration/test_instrument_store.py`: the migration applies on `0002`; each check refuses a bad row; the trigger refuses delete, truncate, a change of `isin`, `currency` or `id`, a change of a set `mic`, and allows `mic` from null to a value once; two past instruments with the same ISIN and currency are refused (REQ-001, REQ-002)
- [X] T007 Add the port `InstrumentStore` to `application/instruments.py` and its PostgreSQL adapter `db/instruments.py` (research R2, R11): load every holding row with its snapshot, account broker and whether the snapshot is current; every transaction that needs an instrument (spec "Users" definitions); the stored instruments, links, benchmarks and run marker; write a `Resolution`'s difference in one transaction, returning new ids. Test in `tests/integration/test_instrument_store.py`: round trip of every instrument and link field; writing the same `Resolution` twice changes nothing; a failed write leaves nothing; every row of `import_files`, `portfolio_snapshots`, `snapshot_holdings` and `transactions` is unchanged after a write (REQ-014, SC-005)

**Checkpoint**: all existing and new tests pass; `uv run lint-imports` passes

---

## Phase 3: User Story 1 - Every holding points to an instrument (Priority: P1) MVP

**Goal**: holdings resolve to instruments through the mapping's market map, with stable ids, and unknown markets are warned about at import.

**Independent Test**: import synthetic holdings with the test mapping, read back instruments and links, resolve again and compare.

- [X] T008 [US1] TEST-FIRST: implement `resolve` in `domain/instruments.py` for holding rows (research R3 steps 2, 3, 4 and 6 without overrides or transactions): identity from the valid ISIN, the market text through the broker's `markets` map, and the row's currency; stored instruments keep their ids; `unknown_market`, `missing_market`, and an `invalid_isin` note with the row continuing as without an ISIN; `Link.isin_source` and `Link.exchange_source` set. Test in `tests/unit/test_resolve.py`: US1-AS1 to US1-AS6, and an older snapshot's rows resolved but not held (Edge Case)
- [X] T009 [P] [US1] Add the unknown market row warning to `infrastructure/brokers/mapping_importer/parser.py` (research R13a): for a holdings row whose market text is not empty and not in the mapping's `markets` map by `match_text`, warn `market <text> is not in the mapping; the holding has no instrument until it is added`, naming the text only when it matches the pattern in R13a, else `unreadable market`. Test in `tests/unit/test_broker_parser.py`: the warning text, `unreadable market`, no warning for an empty or known market or a known market in other case and spacing, the row still imported (US1-AS7)
- [X] T010 [US1] TEST-FIRST: implement `resolve_instruments` in `application/instruments.py` (plan "Resolution flow" steps 3 to 5, without the skip of step 2): build `ResolutionInputs` from the store, the settings and the enabled mappings, call `resolve`, write the difference, return `ResolutionSummary` (in use, new, completed, unresolved); add event `instruments_resolved` with counts only to `application/log_fields.py` and the counts as span attributes (research R13). Test in `tests/unit/test_instruments_use_case.py` with an in-memory store, and in `tests/unit/test_log_fields.py`, `test_logs.py` and `test_traces.py` that planted names, tickers, ISINs and market texts appear in no record or span (REQ-016, US7-AS6, SC-006)
- [X] T011 [US1] Run resolution at the end of `import` inside its lock, also with an empty import folder, in `interfaces/composition.py`; carry the `ResolutionSummary` on `ImportSummary` in `application/importing.py`; print the `Instruments:` line and the failure line of contracts/cli.md "`import`" in `interfaces/cli/main.py`, with exit code 1 when resolution fails. Test in `tests/unit/test_cli.py` (each line form) and `tests/integration/test_instruments.py`: importing the synthetic Nordnet holdings with the test mapping links every row with a market and ISIN; a second `import` with an empty folder writes nothing new (US1-AS1, US1-AS4, US8-AS1)

**Checkpoint**: User Story 1 works on its own and all tests pass

---

## Phase 4: User Story 2 - Fill a missing ISIN from transactions (Priority: P1)

**Goal**: a holding without a valid ISIN takes the one ISIN its account's transactions give for its name or ticker, or is listed.

**Independent Test**: resolve a holding without an ISIN next to transactions that do and do not match.

- [X] T012 [US2] TEST-FIRST: implement `fill_isin` in `domain/instruments.py` (REQ-005) and use it in `resolve` step 2 for holding rows, with `Link.isin_source` = `transactions`. Test in `tests/unit/test_instrument_rules.py` and `tests/unit/test_resolve.py`: US2-AS1 to US2-AS5, matching by `match_text` only, another account or currency never counts, a transaction's invalid ISIN never counts

**Checkpoint**: User Stories 1 and 2 work and all tests pass

---

## Phase 5: User Story 3 - Fix the gaps with an overrides file (Priority: P1)

**Goal**: overrides set ISIN, exchange and reference fields on the sources and instruments they match.

**Independent Test**: resolve synthetic rows before and after adding overrides.

- [X] T013 [US3] TEST-FIRST: apply overrides in `resolve` (research R3 step 1, R8): match holding rows and transactions on `name`, `ticker` or valid broker `isin` by `match_text`; an override's `isin` and `exchange` beat the row's and the fill, with `override` as source and a note when it replaces a broker ISIN; two matching overrides with different `isin` or `exchange` give `conflicting_overrides`; reference fields per R8, conflicts at one level left empty and noted; overrides that match no source noted as unused by position. Test in `tests/unit/test_resolve.py`: US3-AS1 to US3-AS3, US3-AS5, the Edge Cases "An override matches rows of several accounts or brokers" and "An override matched by name also sets `isin`", conflicting overrides

**Checkpoint**: User Stories 1 to 3 work and all tests pass

---

## Phase 6: User Story 4 - Watchlist entries and benchmarks are instruments too (Priority: P1)

**Goal**: watchlist entries and benchmarks resolve to instruments; tracked-only markets are marked.

**Independent Test**: resolve a synthetic watchlist and benchmarks, some on `XETR`.

- [X] T014 [US4] Resolve watchlist entries and benchmarks in `resolve` (research R3 step 5, R11): `Instrument.on_watchlist`, `Resolution` benchmarks per market written to the `benchmarks` table by `db/instruments.py`, reference fields from the benchmark and watchlist entries after overrides (R8), `Instrument.tracked_only` following `markets.tracked_only_markets` on every run, and a note for instruments on a MIC in neither market list. Test in `tests/unit/test_resolve.py` (US4-AS1 to US4-AS5, the Edge Cases "Two sources disagree on reference fields" and "A holding's ISIN matches a watchlist entry on another exchange") and in `tests/integration/test_instrument_store.py` (a benchmark row replaced when the setting changes and removed when it becomes `null`)

**Checkpoint**: User Stories 1 to 4 work and all tests pass

---

## Phase 7: User Story 5 - Transactions point to instruments (Priority: P1)

**Goal**: every transaction that needs an instrument links to one, including past instruments, which are completed once with an exchange and keep their ids.

**Independent Test**: resolve the synthetic Nordnet transactions next to the holdings, with and without overrides.

- [X] T015 [US5] TEST-FIRST: resolve transactions and past instruments in `resolve` (research R3 steps 3, 4 and 6, R5): currency from the price currency, else the one listing or past instrument with the ISIN, never the amount's currency (research R3 step 3; Nordnet dividends and the `transactions-corporate.csv` types often have no price); exchange from an override or the one listing with the ISIN and currency; `ambiguous_exchange`, `missing_currency`, `missing_isin`; the past instrument per ISIN and currency; completion when exactly one full identity is needed, keeping the id; no completion with two; past instruments never held, without sleeve or tracked-only mark. Test in `tests/unit/test_resolve.py`: US5-AS1 to US5-AS9, the Edge Cases "A transaction's price currency is missing", "A past instrument becomes held again" and "A past instrument's ISIN gets a listing in another currency"
- [X] T016 [US5] TEST-FIRST: add the Hypothesis property test `tests/unit/test_resolve_property.py` over generated holdings, transactions, overrides and watchlist entries: any order of the same sources gives the same identities and links; `resolve` on its own result changes nothing; a stored instrument's identity never changes except a past one's `mic` from None once (SC-002, REQ-002, REQ-017)
- [X] T017 [US5] Test the whole flow in `tests/integration/test_instruments.py`: import synthetic transactions of a sold position, then a holdings export holding it on `XCSE`; the past instrument is completed with the same id and the old transactions and the new holding link to it; an override changing a source's ISIN moves its link and the old instrument stays (US5-AS4, US5-AS6, US8-AS4)

**Checkpoint**: User Stories 1 to 5 work and all tests pass

---

## Phase 8: User Story 6 - Every held instrument gets a sleeve (Priority: P1)

**Goal**: held instruments get a sleeve by ISIN, then tag, then type, or a listed problem.

**Independent Test**: assign sleeves to synthetic held instruments under several `sleeve_rules`.

- [X] T018 [US6] TEST-FIRST: implement `assign_sleeve` in `domain/instruments.py` (research R9) and use it in `resolve` for held instruments only, setting `Instrument.sleeve` or `Instrument.sleeve_problem`, both cleared for instruments no longer held. Test in `tests/unit/test_instrument_rules.py` and `tests/unit/test_resolve.py`: US6-AS1 to US6-AS7, a held instrument with unknown type but an ISIN rule gets that sleeve, a past instrument never gets one

**Checkpoint**: User Stories 1 to 6 work and all tests pass

---

## Phase 9: User Story 7 - See what is unresolved, and how to fix it (Priority: P2)

**Goal**: `status` shows the `Instruments` section with an override to copy for each gap.

**Independent Test**: `status` on an empty database, then after importing exports with planted gaps.

- [X] T019 [US7] Implement `suggest_override` in `domain/instruments.py` and `instrument_status` in `application/instruments.py` (research R11): counts; unresolved groups by broker, kind, matched name, ticker, currency and reason with their row counts; invalid broker ISINs; held instruments without sleeve or type; ETFs without `etf_kind`; past instruments needing an exchange; conflicting, unused and broker-ISIN-replacing overrides; markets not in the settings; markets without a benchmark. Print the section in `interfaces/cli/main.py` exactly as contracts/cli.md "`status`", including `none yet` and headings left out when empty. Test in `tests/unit/test_instrument_rules.py` (`suggest_override` fills only missing fields as placeholders), `tests/unit/test_instruments_use_case.py` and `tests/unit/test_cli.py`: US7-AS1 to US7-AS5 (REQ-015)

**Checkpoint**: User Stories 1 to 7 work and all tests pass

---

## Phase 10: User Story 8 - Resolution runs by itself (Priority: P2)

**Goal**: resolution runs after every import and before `status` when its inputs changed, and writes nothing otherwise.

**Independent Test**: run `import` and `status` with and without new files and with changed overrides.

- [X] T020 [US8] TEST-FIRST: add `inputs_hash` and the skip of plan "Resolution flow" step 2 to `application/instruments.py` (research R10, with `RESOLUTION_VERSION` marked `# not a setting: identifies the rules`), and make `read_status` in `interfaces/composition.py` run resolution first when needed, taking the import lock without waiting and otherwise showing a fresh result made in memory (writing nothing) with the line `Import running: instruments may be out of date.` Test in `tests/unit/test_instruments_use_case.py` (unchanged inputs write nothing; a new import id, a changed override, watchlist entry, benchmark, market list, sleeve rule or mapping `markets` map each run again) and `tests/integration/test_instruments.py`: US8-AS1 to US8-AS3, the lock held by another session, the Edge Case "Changed `markets` map in a mapping" (REQ-013)

**Checkpoint**: all user stories work and all tests pass

---

## Phase 11: Polish

- [X] T021 Add synthetic demo overrides under `fixtures/demo/` (types, an ISIN for the stock without one, exchanges where needed) and its README note, so the demo portfolio resolves with 0 unresolved sources and a sleeve for every held instrument. The demo overrides go in the demo profile file `config/profiles/demo.yaml` (area `instrument_overrides`), not in the shipped `config/instrument_overrides.yaml`, which stays `instruments: []`; `area_file(area, profile, root)` names the file that supplies the area (the local file under `dev` and `prod`, else the profile file when it sets the area, else the shipped file), so `status` names `config/profiles/demo.yaml` under `demo`. Test in `tests/integration/test_demo_portfolio.py` (SC-001, REQ-018); also `tests/integration/test_instruments.py`: each planted gap of SC-003 is listed with its reason and override, and adding each suggested override resolves it on the next `status` (SC-003, SC-007)
- [X] T022 [P] Update documentation per plan "Documentation": `docs/brd/07-broker-import.md` (instrument mapping rules, past instruments, the `markets` key and the unknown market warning), `docs/brd/08-configuration.md` (`instrument_overrides.yaml`, watchlist fields, benchmark form, sleeve rule keys and order, hidden areas, settings version 7), `docs/architecture/domain-model.md` (`Instrument`, `InstrumentOverride`, links) and `README.md` (fixing unresolved instruments) (REQ-018). Also: list the six count log fields of `instruments_resolved` (`instruments`, `instruments_new`, `instruments_completed`, `instruments_unresolved`, `links_changed`, and `skipped`, 0 or 1) in the log field table of `docs/brd/08-configuration.md` and in the `allowed_fields` default there, and in `config/README.md` (the `logging.allowed_fields` description); the `documented` fixture in `tests/unit/conftest.py` claims to hold the brd/08 defaults, so update it to match (verify: each change matches spec.md and contracts/)
- [X] T023 Run every check listed in `CLAUDE.md` with the integration ignores of `.claude/rules/git-policy.md`, then the quickstart.md "By hand" steps with the synthetic samples (verify: all checks pass and each step gives the stated output)

---

## Dependencies & Execution Order

- **Setup (T001)** first: later tests rely on valid ISINs in the shared samples.
- **Foundational (T002 to T007)**: T002, T003 in parallel; T004 then T005 (same file); T006 then T007. All before any story.
- **US1 (T008 to T011)**: T008 and T009 in parallel; T010 after T008; T011 after T010. This is the MVP.
- **US2 to US6** extend `resolve` in `domain/instruments.py` and `tests/unit/test_resolve.py`, so they run one after another in story order: T012, T013, T014, T015, T016, T017, T018.
- **US7 (T019)** after US6, because it reports every problem the earlier stories produce.
- **US8 (T020)** after T011; it can run beside T012 to T019 (different files except `application/instruments.py`, which T019 also changes: do T020 before or after T019, not at once).
- **Polish (T021 to T023)** last; T022 can run beside T021.

## Parallel Examples

- Foundational: T002 (`domain/instruments.py`) and T003 (`application/broker_mapping.py`) at once; T006 (migration) beside T004 (settings).
- US1: T008 (`resolve` for holdings) and T009 (parser warning) at once.
- Late: T020 (skip and `status` trigger) beside T013 to T018 (domain rules).

## Implementation Strategy

1. **MVP**: Setup, Foundational and US1. Holdings resolve with stable ids, unknown markets are warned about, `import` prints the `Instruments:` line.
2. Add US2 to US6 one by one; each ends with its checkpoint and adds rules to the one `resolve` function with its own scenarios.
3. Add US7 (`status` section) and US8 (automatic runs).
4. Polish: the demo resolves fully, documents updated, all checks and the quickstart pass.
5. Build in parts if useful (for example T001 to T011, then T012 to T018, then T019 to T023), and review the whole slice once at the end (`docs/development-workflow.md`).
