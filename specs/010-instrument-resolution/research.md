# Research: Instruments

Decisions behind [plan.md](plan.md). Each has the decision, the reason and what else was weighed. No item was left open.

## R1. Where the parts live

- **Decision**: the entities and every rule that needs no I/O go in a new `domain/instruments.py`: `Instrument`, `Identity`, `SourceRef`, `Link`, `Unresolved`, `ReferenceFields`, the ISIN check, matching text, and the pure function `resolve(inputs) -> Resolution` (R3), plus `assign_sleeve` (R9) and `suggest_override` (R11). The use case and its port go in `application/instruments.py`: `resolve_instruments(store, settings, mappings, clock)` and `instrument_status(...)`. The PostgreSQL adapter goes in `infrastructure/database/instruments.py`, with migration `0003_instruments`. Settings changes stay in `application/settings_models.py` and `application/broker_mapping.py`.
- **Rationale**: follows `docs/architecture/context.md` and the import-linter contracts. The whole decision of which source gets which instrument is then one pure function, which the high-risk tests (identity, never guessing, idempotency) can drive test-first without a database.
- **Alternatives**: resolve row by row inside the import's database transaction. Rejected: overrides and sleeve rules change without an import, so resolution needs a run of its own anyway (spec User Story 8), and a row-by-row design cannot see "exactly one candidate" across rows.

## R2. Resolve the whole set, then write the difference

- **Decision**: each run loads every source (all holding rows, transactions that need an instrument, watchlist entries, benchmarks), the stored instruments and the stored links, computes the wanted state with `resolve`, and writes only what differs: new instruments, completed past instruments, changed reference fields, changed links, changed benchmarks. All in one database transaction.
- **Rationale**: REQ-013 "with no change it writes nothing" and SC-002 follow from the design instead of from bookkeeping. The data is small (one investor: hundreds of holding rows over time, a few thousand transactions), so a full pass takes well under a second.
- **Alternatives**: incremental resolution of new rows only. Rejected: an override or a new holding can change the answer for old transactions (past instruments being completed, `ambiguous_isin` turning into one ISIN), so incremental runs would need the same full logic plus change tracking.

## R3. The resolution function

`resolve` takes plain values and returns plain values; ids of new instruments are left to the adapter. Its steps, in order:

1. **Overrides per source.** Each holding row and transaction is matched against every override on `name`, `ticker` or `isin` (the broker's ISIN, only if valid), as matching text. Two matching overrides that set different `isin` or `exchange` give `conflicting_overrides` for that source.
2. **ISIN.** Override, then the row's own ISIN if its check digit is valid (R6), then for a holding row the fill from transactions (REQ-005). A broker ISIN that fails the check is kept as a note for `status` (`invalid_isin`), and the row continues as if it had none.
3. **Currency.** Holding: the row's currency (an override's `currency` is ignored). Transaction: the price currency; without one (or when it is not a three-capital-letter code), the `currency` of the matching overrides; without that, the currency of the one instrument with its ISIN among the listings this run knows, the stored instruments and the price currencies of the other transactions, else `missing_currency`. Never the amount's currency, which is the account's (DKK for Nordnet). **Override currency (added 2026-12-11, maintainer-approved)**: it fills a missing price currency and never replaces one the broker gave, unlike `isin` and `exchange`. Reason: a currency is part of the identity (R4), a broker's price currency is a fact about the trade, and an entry that matches by ticker or name can match transactions in several currencies, so a winning override would silently put them all on one instrument; for the ISIN and exchange the same risk is small and the replacement is shown (`override_replaced_isin`). The order is therefore price currency, override, listings and other transactions, `missing_currency`. Two matching overrides that set different currencies give `conflicting_overrides`, only for a transaction that needs one. A currency that an override gives also counts, like a price currency, as a currency of the ISIN for the other transactions without one. Identity immutability (R4) is untouched: a changed override currency makes a new instrument, as a changed exchange does. Since the price-currency fix on `main` (2026-12-10), Nordnet dividends, taxes, redemptions and cancellations often have no price, so this fallback is the common path for them.
4. **Exchange.** Override, then for a holding row the mapping's `markets` map on the row's market text (`unknown_market` when the text is not in it, `missing_market` when the row has none), then for a transaction the one listing with its ISIN and currency among the listings this run knows (holdings, watchlist, benchmarks, overrides with both `isin` and `exchange`) and the stored listings. A stored listing counts as known even when nothing in this run needs it any more, such as the instrument of a removed watchlist entry or benchmark: otherwise removing the entry would make a second, past instrument for the same transactions that no later run could merge. Two such listings give `ambiguous_exchange`; none gives a past instrument (R5).
5. **Watchlist and benchmarks** give their identity directly.
6. **Instruments.** Each distinct full identity maps to its stored instrument, or to a completed past instrument (R5), or to a new one.
7. **Reference fields**, **tracked-only mark** and **sleeves** (R8, R9) are derived per instrument.

- **Rationale**: the order is the spec's (Assumptions: override, then broker row, then inference). Every "otherwise" leads to a named reason, never a default.

## R4. Identity, ids and storage of instruments

- **Decision**: table `instruments` with a `bigint` identity id. A unique index on `(isin, mic, currency)` where `mic` is not null, and one on `(isin, currency)` where `mic` is null (past instruments). A trigger refuses deleting a row, changing `id`, `isin` or `currency`, and changing `mic` unless it goes from null to a value (completion). Reference fields, the tracked-only mark, the watchlist mark and the sleeve can change; they follow the settings.
- **Rationale**: REQ-001 and REQ-002 enforced by the database, as spec 009 did for the ledger, so a bug cannot re-point an id that later slices store.
- **Alternatives**: an id derived from the identity text (`DK…:XCSE:DKK`). Rejected: a past instrument's identity grows when it is completed, and its id must not change (spec Q3).

## R5. Past instruments

- **Decision**: a transaction with an ISIN and currency but no exchange from steps 1 and 4 links to the past instrument `(isin, currency)`, created on first need. In step 6, when the run needs a full identity `(isin, mic, currency)` that is not stored and a past instrument `(isin, currency)` exists, and that is the only full identity with this ISIN and currency the run needs, the past instrument is completed with `mic` and keeps its id. With two or more such identities, both become new instruments and the past one stays, listed with the override that would choose (spec User Story 5, scenario 8). A past instrument has no sleeve and no tracked-only mark, and is never held.
- **Rationale**: the maintainer's answer to Q3: realised results of old positions work without an override per position, and completion keeps every id stable.
- **Alternatives**: completing the past instrument with the first exchange seen. Rejected: "first" depends on order, which breaks the property test (SC-002).

## R6. ISIN check digit

- **Decision**: a valid ISIN is two capital letters, nine capital letters or digits, and a check digit by the ISO 6166 rule (letters to numbers, then the Luhn sum). The check lives in `domain/instruments.py` as `isin_is_valid`. The settings type `Isin` (watchlist, benchmarks, overrides, sleeve rule keys) uses it too, so a mistyped ISIN in settings stops start-up.
- **Synthetic ISINs**: most ISINs in the existing synthetic samples (`DK0000000001` is valid, `DK0000000002` and `US0000000001` are not) fail the check. The shared samples that resolution reads (Nordnet and examplebroker samples, the `overlap` files, the demo portfolio) get made-up ISINs with valid check digits, in one scripted change with their expected JSON; the parse-fault samples keep theirs, since they never reach resolution. The ISINs in the spec's scenarios are examples; tests use these valid equivalents:

  | In the spec | In tests |
  | --- | --- |
  | `DK0000000001` | `DK0000000019` |
  | `DK0000000002` | `DK0000000027` |
  | `DK0000000003` | `DK0000000035` |
  | `DK0000000009` | `DK0000000092` |
  | `IE0000000001` | `IE0000000012` |
  | `US0000000001` | `US0000000010` |

  An ISIN with a wrong check digit stays a planted fault (spec User Story 1, scenario 6).
- **Rationale**: the spec requires the check (US1.6, US3.4). Keeping a fake ISIN form that passes the check costs one fixture change now and avoids special cases in code.
- **Alternatives**: check only the form. Rejected by the spec.

## R7. Matching text

- **Decision**: `match_text(value)` applies Unicode NFC, `casefold()`, trims, and collapses runs of white space to one space. Two values match when their results are equal. Used for names, tickers, override keys and the mapping's `markets` keys.
- **Rationale**: NFC makes `ø` typed two ways equal; `casefold` handles Danish and German letters better than `lower`. Nothing else is normalised (spec: no fuzzy matching).

## R8. Reference fields

- **Decision**: per instrument, each of `type`, `etf_kind`, `sector`, `country`, `tags` takes the first value set by: an override matching by `isin`, which speaks for the instrument with that ISIN and for the instrument that each source it matched (by the broker's valid ISIN) is linked to, so that an override which sets both a new `isin` and a `type` gives the type to the instrument its rows move to; an override matching by `ticker`, then by `name`, any source linked to the instrument; a benchmark entry with that identity; the watchlist entry with that identity. When two overrides at the same level set different values, the field stays empty and `status` lists `conflicting_overrides`. When a value is contradicted by a source further down the list (an override by ISIN against a watchlist entry, a benchmark against the watchlist entry, an override by ISIN against one by name), the first one still wins and `status` lists the instrument and field under `Fields that two sources set differently`, naming the kinds of source (`isin override`, `ticker override`, `name override`, `benchmark`, `watchlist`) and no value. A type set by nothing stays unknown (Q1). `etf_kind` set without `type` sets `type: etf`. The name is the override's or watchlist's, else the broker name of the newest holding row, else a transaction's name or ticker. The ticker is the newest broker ticker.
- **Rationale**: spec REQ-011 (overrides, then watchlist) and the Edge Case "override wins field by field". The most specific match wins because an ISIN names exactly what the investor meant.
- **Effective type for policy**: an ETF without `etf_kind` is narrow (open question 2). The stored `etf_kind` stays empty, so `status` can list it; the effective kind is a domain function, used by the sleeve and later by slice 8.

## R9. Sleeves

- **Decision**: `assign_sleeve(instrument, rules)` for held instruments only: a rule key equal to its ISIN; else the rule keys equal to its tags (one sleeve among them, or `conflicting_sleeve_rules` naming the tags); else its type key, `stock`, `broad_etf` or `narrow_etf` (effective kind); else `no_sleeve_rule`, or `missing_type` when the type is unknown. The result is stored on the instrument (`sleeve`, `sleeve_problem`), null for instruments that are not held.
- **Settings checks**: a tag named `stock`, `broad_etf` or `narrow_etf` is refused in the watchlist and overrides, so the steps never overlap. A `sleeve_rules` key in the form of an ISIN must pass the check digit. Error messages do not name the entry (spec 002 REQ-007).
- **Rationale**: the order the phase file asked the spec to fix (spec REQ-012). The type keys are vocabulary, marked `# not a setting: sleeve rule key` for the hard-coded value test.

## R10. When resolution runs

- **Decision**: a one-row table `instrument_resolution` keeps the hash of the inputs of the last run, the highest `import_files.id` it saw and each broker's `markets` map as that run used it. The inputs hash covers the settings resolution reads (overrides, watchlist, `benchmark_per_market`, both market lists, `sleeve_rules`), each enabled mapping's `markets` map, and a `RESOLUTION_VERSION` constant (`# not a setting: identifies the rules`), so a code change to the rules also triggers a run. `import` runs resolution after the files, inside its own lock, whatever happened to the files (also with an empty folder). `status` runs it first when the hash or the last import id differs, taking the import lock without waiting; if `status` needed to resolve and an import holds the lock, `status` writes nothing and shows a fresh result, made in memory from the current settings and the stored sources, with the line `Import running: instruments may be out of date.` (the stored links and instruments may differ until that import has ended).
- **Disabled brokers**: disabling a broker stops new imports only; its history stays resolved. Only enabled mappings are opened and validated at start-up, so a disabled mapping file cannot be trusted to be valid, and resolution does not read it. Instead, the run marker keeps each broker's `markets` map as the last run used it (column `markets`, a map of broker to market text to MIC; mapping text from the settings, not holdings, so brd/09 does not restrict it). A run builds the maps that `resolve` reads as the remembered maps with the enabled brokers' own on top, so `resolve` stays pure, and records that result in the marker; a broker that is not enabled keeps its last map, and an enabled broker always uses its own map, so a text that its map lost is `unknown_market`, and stays so after the broker is disabled, since the lost map is what is remembered. This makes the answer depend on the last map used and not on the stored links, which an override or a later run could have changed. A holding row of a disabled broker that was never resolved, whose market text is in the remembered map, resolves once an override or a transaction gives it an ISIN. A row whose text is not in the remembered map, or of a broker that was never enabled in a run, is `unknown_market`. The remembered maps are not in the inputs hash, since they follow from the enabled maps of earlier runs; leaving the broker out of the enabled maps does change the hash, so the next run is made and finds nothing to change. The marker is rewritten only when its hash, its import id or its maps differ.
- **Rationale**: REQ-013 without a new command. Checking the hash first makes an unchanged run read two numbers and write nothing.
- **Alternatives**: always run in full. Harmless for the data size, but `status` would then write on every call; the hash makes "writes nothing" cheap to prove.

## R11. Links and unresolved sources

- **Decision**: table `instrument_links`: one row per holding row (`snapshot_id`, `row_number`) and per transaction that needs an instrument (`transaction_id`), with `instrument_id` or a `reason`, and `isin_source` and `exchange_source` (`broker`, `transactions`, `mapping`, `override`, `listing`). Watchlist entries and benchmarks are settings, not rows: their instruments carry `on_watchlist`, and table `benchmarks` holds `market → instrument_id`. Both follow the settings on every run.
- **Unresolved grouping**: `status` groups unresolved sources by broker, matching-text name, ticker, currency and reason, so one gap shows once with its number of rows (US7.3). The holding rows and the transactions of one gap are one group, shown with the kind `holdings` when it has a holding row and `transactions` otherwise, and with both counts. `suggest_override(group)` builds the YAML entry to copy: `match` on the name, else the ticker, else the ISIN; the missing ones as `<ISIN>`, `<MIC>`, `<CCY>` or `<stock or etf>`; a `missing_currency` group gets `currency: <CCY>`.
- **Rationale**: REQ-014: the ledger tables stay untouched and immutable; links are the only rows that change.

## R12. Settings and mapping changes (settings version 7)

The optional override key `currency` (R3) was added on 2026-12-11 without a new settings version: version 7 is this slice's own and is not released (`main` is at 6), and the key is optional, so no existing file changes meaning. The rule (spec 002, Key Entities: "Settings version") is that the version is raised when a setting is added, removed, renamed or changes meaning. Adding `currency` is such a change, but it falls inside the change that already raised the version to 7 for this slice, and that version has not been released, so version 7 already covers `currency` and no further bump is needed.

| Change | Where |
| --- | --- |
| New area `instrument_overrides` in `config/instrument_overrides.yaml`, `instruments: []` by default | `InstrumentOverridesSettings`, `Settings.instrument_overrides` |
| Entry: `match` with exactly one of `name`, `ticker`, `isin`; any of `isin`, `exchange`, `currency`, `type`, `etf_kind`, `sector`, `country`, `tags`, at least one; no two entries with the same match (as matching text) | `InstrumentOverride` |
| Watchlist entries: optional `type`, `etf_kind`, `sector`, `country` | `InstrumentSettings` |
| `benchmark_per_market`: map of market to `null` or `{name, isin, exchange, currency}` plus the optional reference fields | `BenchmarkSettings` |
| `etf_kind` with `type: stock` refused; reserved tag names refused; ISIN check digit | the models above |
| `type` must be in `markets.instrument_types` | a validator on `Settings`, the first rule across areas; its message names both settings |
| `markets` and `instrument_overrides` join `portfolio` and `watchlist` as areas whose unknown names are never shown | `_AREAS_WITH_INSTRUMENTS` in the loader |
| Broker mapping: required top-level `markets`, a map of market text to MIC, at least one entry, no two keys equal as matching text | `BrokerMapping.markets`; Nordnet mapping version 2 |

- `config show` lists the new area like the others; the hash already covers every area and mapping.
- **Nordnet's market names**: given by the maintainer on 2026-12-10 from their export (only the texts):

  | Nordnet `Market` text | MIC | In the settings today |
  | --- | --- | --- |
  | `Nasdaq` | `XNAS` (Nasdaq, US) | research market |
  | `Nasdaq Copenhagen A/S` | `XCSE` | research market |
  | `Xetra` | `XETR` | tracked-only |
  | `American Stock Exchange` | `XASE` (NYSE American) | no: `status` lists it under markets not in the settings until the maintainer adds it to a market list (with its calendar) |

  Plain `Nasdaq` is the US exchange: Nordnet names its Nordic Nasdaq exchanges in full, such as `Nasdaq Copenhagen A/S`. One row of the export has an empty market; it is `missing_market` and needs an override. Texts for other exchanges are not guessed; they are added when they first appear, which the import warning (R13) and `status` point to. Tests use a test copy of the mapping with the synthetic names (`Synthetic Copenhagen` and so on), in a temporary `brokers.mappings_folder`.
- **Rationale**: spec REQ-003, REQ-007 to REQ-009, User Story 3 scenario 4, User Story 4 scenario 6.

## R13a. Unknown market warning at import

- **Decision**: the parser, which already has the mapping, adds a `RowWarning` to a holdings row whose market text is not empty and not in the mapping's `markets` map (as matching text): `market <text> is not in the mapping; the holding has no instrument until it is added`. The text is named only when it is 1 to 60 characters, each a letter, an ASCII digit, a space or one of `.` `-` `/` `&`, with at least one letter (`# not a setting: what a warning can show`), else `unreadable market`, like the warning for an unknown transaction type. "Letter" is any alphabet (`str.isalpha()`), as spec 008 decided for types (research R11 there), so `Børs København` is named; digits are ASCII only (no superscripts or other numerals), `_` is refused, and a text of digits only, such as a shifted account number, is refused. A text with a letter and digits, such as `Nasdaq 100`, is still named: the rule keeps account-number-like text out, it cannot judge meaning. It is counted, listed and stored with the `ImportFile` exactly like the price-without-currency warning; logs keep only the count.
- **Rationale**: the maintainer asked for it in the import output. A market text is the broker's vocabulary, not the investor's data, which is why type names may be shown too. Done at parse time, the warning goes into the immutable import record with the file's other warnings; resolution runs after the files and could not add to it.
- **An empty market** gets no warning: it is a gap in one row that an override fixes, so warning on every later import would be noise. `status` lists it.
- **Alternatives**: print the warning from resolution under the `Instruments:` line. Rejected: it would not sit with its file and row, unlike every other import warning.

## R13. Logs, traces and command output

- **Decision**: one new log event, `instruments_resolved`, with counts only: instruments, new, completed, links changed, unresolved, and `skipped`, which is 1 when the run found its inputs unchanged and did nothing and 0 otherwise (six integer fields, through the same field list as the others: `LogFieldName`, `COUNT_FIELDS`, `config/logging.yaml`). The unresolved count covers the rows of current snapshots and the transactions, not rows of older snapshots, which `status` does not list either (maintainer, 2026-12-10). These counts go into the `import` span as attributes. No name, ticker, ISIN, market text or account reference reaches a log or span; a test plants distinctive values and searches the records (SC-006). The `import` summary gains one line; `status` gains the `Instruments` section ([contracts/cli.md](contracts/cli.md)).
- **Rationale**: REQ-016, as spec 009 did for imports.

## R14. No new ADR

- **Decision**: none is needed. Storage follows ADR-0003, mappings ADR-0011, deterministic rules ADR-0005. No dependency is added (Hypothesis is already a dev dependency since spec 009).
