# Data model: Instruments

Entities, pure functions and tables for [spec.md](spec.md). Reasons are in [research.md](research.md).

## Domain (`domain/instruments.py`)

| Type | Fields | Rules |
| --- | --- | --- |
| `Identity` | isin, mic (None for a past instrument), currency | Equal identities are the same instrument |
| `ReferenceFields` | type (`stock`, `etf` or None), etf_kind (`broad`, `narrow` or None), sector, country, tags | `etf_kind` only with `etf` |
| `Instrument` | id (None until stored), identity, name, ticker, reference fields, isin_source, exchange_source, tracked_only, on_watchlist, sleeve, sleeve_problem | Identity never changes, except `mic` from None once (R4) |
| `SourceRef` | `HoldingRef(snapshot_id, row_number)` or `TransactionRef(transaction_id)` | |
| `Link` | source, identity or None, reason or None, isin_source, exchange_source | Exactly one of identity and reason |
| `Unresolved` (reason) | `missing_isin`, `ambiguous_isin`, `missing_market`, `unknown_market`, `ambiguous_exchange`, `missing_currency`, `conflicting_overrides` | |
| `SleeveProblem` | `missing_type`, `no_sleeve_rule`, `conflicting_sleeve_rules` (with the tags) | |
| `ResolutionInputs` | holding sources (ref, broker, account, name, isin, ticker, market text, currency, is_current), transaction sources (ref, broker, account, type, name, isin, ticker, price currency), overrides (position, match, `isin`, `exchange`, `currency`, reference fields), watchlist entries, benchmarks, markets maps per broker, market lists, sleeve rules, stored instruments | Plain values; no settings object |
| `Resolution` | instruments (stored ones changed, new ones, completed past ones), links, benchmarks, notes (`invalid_isin`, override replaced broker ISIN (also when the broker's was not valid), conflicts, unused overrides, `reference_disagrees` with the kinds of source that differ) | |

Pure functions, each test-first:

| Function | Does |
| --- | --- |
| `isin_is_valid(text)` | Form and ISO 6166 check digit (R6) |
| `match_text(text)` | NFC, casefold, trim, collapse spaces (R7) |
| `fill_isin(row, transactions)` | One ISIN, `ambiguous_isin` or `missing_isin` (REQ-005) |
| `resolve(inputs)` | The steps of R3 and R5 |
| `effective_etf_kind(fields)` | `narrow` for an ETF without `etf_kind` |
| `assign_sleeve(instrument, rules)` | R9 |
| `suggest_override(group)` | The entry to copy (R11) |

## Tables (migration `0003_instruments`)

### `instruments`

| Column | Type | Notes |
| --- | --- | --- |
| `id` | bigint identity, primary key | Never reused |
| `isin` | char(12), not null | |
| `mic` | char(4) | Null for a past instrument |
| `currency` | char(3), not null | |
| `name`, `ticker` | text | |
| `type`, `etf_kind`, `sector`, `country` | text | Checked: `type` in (`stock`, `etf`); `etf_kind` in (`broad`, `narrow`) |
| `tags` | text[] not null default `{}` | |
| `isin_source`, `exchange_source` | text | `exchange_source` null while past |
| `tracked_only`, `on_watchlist` | boolean not null | |
| `sleeve`, `sleeve_problem` | text | Null unless held |
| `created_at`, `updated_at` | timestamptz not null | |

Unique `(isin, mic, currency)` where `mic` is not null; unique `(isin, currency)` where `mic` is null. Trigger `instruments_identity`: refuses delete and truncate, and any update that changes `id`, `isin`, `currency`, or `mic` other than from null to a value.

### `instrument_links`

| Column | Type | Notes |
| --- | --- | --- |
| `id` | bigint identity, primary key | |
| `snapshot_id`, `row_number` | bigint, integer | Foreign key to `snapshot_holdings` |
| `transaction_id` | bigint | Foreign key to `transactions` |
| `instrument_id` | bigint | Foreign key to `instruments` |
| `reason` | text | |
| `isin_source`, `exchange_source` | text | |

Check: exactly one of (`snapshot_id` with `row_number`) and `transaction_id`; exactly one of `instrument_id` and `reason`. Unique on each source.

### `benchmarks`

`market` char(4) primary key, `instrument_id` bigint not null, foreign key. A market with a `null` benchmark has no row.

### `instrument_resolution`

One row (`id` = 1, checked): `inputs_hash` char(64), `last_import_file_id` bigint, `resolved_at` timestamptz, `markets` jsonb not null (checked to be an object): broker to market text to MIC, as the last run used each broker's map. A broker that is not enabled keeps its last map here (research R10). It is mapping text from the settings, not holdings. Migration `0003` is not on `main` yet, so it holds this column and no `0004` was added.

## Unchanged

`accounts`, `import_files`, `portfolio_snapshots`, `snapshot_holdings` and `transactions` and their immutability trigger (spec 009). Nothing is added to them.

## Settings (version 7)

The keys and their checks are in [contracts/settings.md](contracts/settings.md).
