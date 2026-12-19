# Data model: SEC filings and fundamentals

Names follow `docs/architecture/domain-model.md`. Money and quantities are `Decimal`, never `float`. Times are timezone-aware (UTC stored). Nothing in a table or a type names the SEC: the SEC's words appear only as values (`source = sec_edgar`) and inside `infrastructure/filings/`.

## Domain types (`domain/filings.py`, plain Python)

| Type | Values or fields |
| --- | --- |
| `FilingsReason` | `no_contact`, `no_filings_source`, `no_ticker`, `company_not_found`, `ambiguous_company`, `text_unavailable`, `not_reported`, `unit_mismatch`, `no_acceptance_time`. Used beside the Phase 2 `Reason` (`timeout`, `http_error`, `rate_limit`, `unauthorised`, `not_found`, `invalid_response`) and `FetchState` (`fetched`, `unchanged`, `failed`, `not_fetched`), which are reused unchanged |
| `MatchBasis` | `ticker` |
| `CompanyMatch` | `instrument_id`, `source`, `company_id` (text), `company_name`, `basis`, `matched_at`; or `instrument_id`, `source` and a `reason` (`no_ticker`, `company_not_found`, `ambiguous_company`) with no company |
| `Concept` | `revenue`, `net_income`, `operating_income`, `diluted_eps`, `total_assets`, `total_liabilities`, `stockholders_equity`, `operating_cash_flow`, `shares_outstanding`. Fixed by REQ-011; adding one is a spec change |
| `PeriodType` | `annual`, `quarterly` |
| `Unit` | `currency` (`USD` for the SEC, the code is stored as text), `currency_per_share`, `shares` |
| `Fundamental` | `instrument_id`, `source`, `concept`, `value` (`Decimal`), `unit` (text), `source_tag` (text), `period_start` (date or none for an instant), `period_end`, `period_type`, `fiscal_year`, `fiscal_period`, `provider_item_id`, `published_at`, `retrieved_at` |
| `FundamentalValue` | what a read returns for one concept and period: a `Fundamental`, or `unavailable` with a reason (`not_reported`, `unit_mismatch`, `no_acceptance_time`). Never a zero |
| `Filing` | what an adapter returns for one filing before it is stored: `provider_item_id`, `filing_type`, `url`, `title`, `published_at` (or none), `filing_date`, `document_name` |
| `FilingText` | `text` (or none), `truncated`, `original_size`, `content_hash`, `reason` (`text_unavailable` or none) |
| `EvidenceItem` | see the table below; `kind` is `filing` in this slice |

Pure functions (test-first):

- `cut_text(text, limit) -> (text, truncated, original_size)`: cuts at `limit` characters, never inside a character; `truncated` is `original_size > limit`.
- `in_period(published_at, first, last) -> bool`: `first <= utc_date(published_at) <= last`, both ends inclusive.
- `fundamentals_as_of(rows, as_of) -> {(concept, period_type, period_end): FundamentalValue}`: per key the row with the latest `published_at` at or before `as_of`; rows with no `published_at` never count; ties on `published_at` are broken by the later `retrieved_at`.
- `change(current, earlier) -> Decimal | Unavailable` and `ratio(numerator, denominator) -> Decimal | Unavailable`: `unavailable` when an input is, or when a denominator is zero. Computed from stored values only (REQ-014). The slice delivers these two functions and their tests; no figure is stored.
- `clock_anomaly(published_at, retrieved_at) -> bool`: true when `retrieved_at < published_at`; the result flags it and the record does not.

## Application types (`application/filings.py`)

`FilingsProvider` (the port), `FilingsDescriptor` (`name`, `regions`, `isin_prefixes`, `needs_contact`, `rate_limit`, `types_setting`), `FilingsInstrument` (`id`, `isin`, `market`, `ticker`: what an adapter may know; never a name, quantity or value), `CompanyDirectoryResult`, `FilingListResult`, `DocumentResult`, `FactsResult`, `FilingsStore` (the port of the tables), `FilingsConfig` (the settings the use case reads, as values), `FilingsFetchResult` per instrument and section (`state`, `reason`, `stored`, `unchanged`, `none_in_period`, `clock_anomaly`).

## `evidence_items` (migration 0008)

| Column | Type | Notes |
| --- | --- | --- |
| `id` | `bigint identity` | |
| `kind` | `text` | `filing` here; check constraint lists `filing`, `announcement`, `news` (slice 4 uses the last two) |
| `instrument_id` | `bigint` references `instruments(id)` | Null allowed for later kinds; a filing always has one (check) |
| `source` | `text` not null | `sec_edgar` |
| `provider_item_id` | `text` not null | The provider's filing id (the accession number) |
| `url` | `text` not null | |
| `title` | `text` not null | Filing type and company name |
| `published_at` | `timestamptz` | The acceptance time; null only with `published_reason = no_acceptance_time` (check constraint ties the two) |
| `published_reason` | `text` | `no_acceptance_time` or null |
| `retrieved_at` | `timestamptz` not null | From the clock |
| `content_hash` | `text` not null | SHA-256 hex of the document as received |
| `filing_type` | `text` | Null for other kinds |
| `text` | `text` | Plain text up to the limit; null with `text_reason` |
| `text_reason` | `text` | `text_unavailable` or null |
| `truncated` | `boolean` | Null when there is no text |
| `original_size` | `integer` | Characters of plain text before the cut |

- **Unique**: `(instrument_id, source, provider_item_id)`. The same accession for another instrument of the same company is another row with the same hash (edge case).
- **Check**: `kind <> 'filing' or (instrument_id is not null and filing_type is not null)`; `(text is null) = (text_reason is not null)`; `(published_at is null) = (published_reason is not null)`.
- **Append-only**: trigger `evidence_items_append_only` (update, delete) and `evidence_items_not_truncated` (truncate) call `evidence_append_only()`.
- **Index**: `(instrument_id, kind, published_at desc)` for slice 5's reads.

## `fundamentals` (migration 0008)

| Column | Type | Notes |
| --- | --- | --- |
| `id` | `bigint identity` | |
| `instrument_id` | `bigint` not null references `instruments(id)` | |
| `source` | `text` not null | |
| `concept` | `text` not null | Check: one of the nine |
| `value` | `numeric` not null | Written as text through `Decimal`, never `float` |
| `unit` | `text` not null | As reported, such as `USD`, `USD/shares`, `shares` |
| `source_tag` | `text` not null | The provider's own name of the figure that was read |
| `period_start` | `date` | Null for an instant |
| `period_end` | `date` not null | |
| `period_type` | `text` not null | `annual`, `quarterly` |
| `fiscal_year` | `integer` | As the reporting filing gave it (it describes the filing, not the period) |
| `fiscal_period` | `text` | `FY`, `Q1`, `Q2`, `Q3`, as the reporting filing gave it |
| `provider_item_id` | `text` not null | The filing that reported it |
| `published_at` | `timestamptz` | The acceptance time of that filing; null with `published_reason` |
| `published_reason` | `text` | `no_acceptance_time` or null |
| `retrieved_at` | `timestamptz` not null | |

- **Unique**: `(instrument_id, concept, period_type, period_end, provider_item_id)`; a restatement carries a later `provider_item_id`, so it is a new row. An unchanged repeat of a value in a later filing is not stored (research R5).
- **Append-only** like `evidence_items`. **Index**: `(instrument_id, concept, period_end, published_at)`.
- A figure that is unavailable is **not stored**: `unavailable` is what a read returns for a concept and period that has no row, with the reason the last fetch recorded. The reason for a concept that has no row (`not_reported`, or `unit_mismatch` for a tag reported in another unit) is kept in `fundamental_gaps` (below), because a row needs a value. `FilingsStore.fundamental(...)` returns the row of the as-of read, else `Unavailable` with `no_acceptance_time` (a row exists but its filing has no time), else the reason recorded in `fundamental_gaps`, else `not_reported` (the concept has rows, none for that period), else `Unavailable` with no reason (never fetched). One rule: `domain.filings.fundamental_value`.

## `fundamental_gaps` (migration 0009)

| Column | Type | Notes |
| --- | --- | --- |
| `instrument_id` | `bigint` references `instruments(id)` | Primary key with `source` and `concept` |
| `source` | `text` | |
| `concept` | `text` | One of the nine concepts |
| `reason` | `text` not null | `not_reported` or `unit_mismatch` |
| `recorded_at` | `timestamptz` not null | |

The state of the last successful facts fetch of a company: replaced whole per `(instrument_id, source)` by the next one, so a concept that is read later loses its reason. A failed facts section changes nothing. Not evidence and not append-only, like `fetch_attempts`.

## `company_directory`

| Column | Type | Notes |
| --- | --- | --- |
| `source` | `text` | Primary key with `ticker` and `company_id` |
| `ticker` | `text` | Normalised (research R2) |
| `company_id` | `text` | |
| `company_name` | `text` not null | |
| `fetched_at` | `timestamptz` not null | |

Replaced as a whole per source inside one transaction. Public data; no instrument or holding appears in it. Not append-only (it is a cache, rule 4 of brd/05 allows refreshing reference data).

## `company_matches`

| Column | Type | Notes |
| --- | --- | --- |
| `instrument_id` | `bigint` references `instruments(id)` | Primary key with `source` |
| `source` | `text` | |
| `company_id` | `text` not null | Only found matches are stored; a reason is returned, not stored, and is worked out again from the stored list |
| `company_name` | `text` not null | |
| `basis` | `text` not null | `ticker` |
| `matched_at` | `timestamptz` not null | The TTL starts here |
| `ticker` | `text` | The ticker the instrument had when matched (migration 0009), as the app held it. A stored match whose ticker differs from the instrument's, or has none (made before 0009), is made again |

Upserted when the match is made again after the TTL or its ticker changes (the stored `basis` and company are replaced).

## Attempts

`fetch_attempts` (Phase 2) gets rows with subject `filings:<instrument id>:<section>` and `sec_edgar:company_list`, source `sec_edgar`: state, reason and retrieval time of the latest attempt. This gives "none in period with the fetch time" without a new table.

## State transitions

- A filing: not stored, then stored once with or without text. Never changed or deleted (database refuses).
- A fundamental: not stored, then stored once; a restatement adds a row.
- A match: none, then found (stored), then replaced after the TTL. A reason is never stored.
