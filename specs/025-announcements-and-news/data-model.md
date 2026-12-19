# Data model: Announcements and news

Names follow `docs/architecture/domain-model.md` and slice 3's `specs/024-sec-filings-fundamentals/data-model.md`. Times are timezone-aware (UTC stored). Nothing in a table or a type names a provider: provider words appear only as values (`source = nasdaq_nordic_rss`, `finnhub`) and inside `infrastructure/feeds/`. No number here is money, so no `Decimal` is needed.

## Domain types (`domain/feeds.py`, plain Python)

| Type | Values or fields |
| --- | --- |
| `FeedReason` | `no_announcements_source`, `no_news_source`, `no_ticker`, `market_not_served`, `plan_not_covered`, `disabled`, `no_publication_time`. Used beside the Phase 2 `Reason` (`timeout`, `http_error`, `rate_limit`, `unauthorised`, `not_found`, `invalid_response`, `no_api_key`) and `FetchState` (`fetched`, `unchanged`, `failed`, `not_fetched`), reused unchanged |
| `MatchReason` | `no_instrument`, `ambiguous_instrument`. Counted, never stored |
| `MatchBasis` | `ticker` (slice 3), `name_in_title` (added here) |
| `Language` | `da`, `en`, `unknown` |
| `Coverage` | `status`: `covered`, `not_covered`, `disabled`, `not_fetched`; `reason`: a `FeedReason` or Phase 2 `Reason`, none when `covered`. `not_covered` has `market_not_served` or `plan_not_covered`; `disabled` has `disabled`; `not_fetched` has a Phase 2 reason |
| `FeedItem` | what an adapter returns before storing: `provider_item_id`, `title`, `url`, `published_at` (or none) with `published_reason`, `text` (or none), `truncated`, `original_size`, `language`, `content_hash`, `category_entity` (announcements only: the exchange entity, used for the market filter and never stored) |
| `NoticeMatch` | `instrument_id` and `basis`, or a `MatchReason` |
| `FeedGap` | `first` and `last` (dates, inclusive), the part of a period that the source did not hold |
| `FeedWindow` | `oldest` and `newest` (`published_at` of the items read), or none when no item had a time |

`EvidenceItem` (slice 3) is generalised, not copied: `instrument_id: int` stays (an announcement or news item always has an instrument), `filing_type: str | None` (none for these kinds), a new `language: Language | None` (none for filings), and `published_reason` takes a `FilingsReason` or a `FeedReason` (the two `no_*_time` values). A validation rule ties each kind to its fields: a `filing` has a `filing_type` and no language; an `announcement` or `news` has a language and no `filing_type`. Slice 3's tests keep passing because filings are built as before.

Pure functions (test-first):

- `normalise_name(text) -> str`: NFKC, `casefold`, non-letters and non-digits to one space, collapsed, trimmed (R3).
- `match_notice(title, instruments) -> NoticeMatch`: the rule of R3. Never similarity, never a partial token.
- `feed_window(items) -> FeedWindow` and `feed_gap(first, last, window) -> FeedGap | None`: R9. No window gives the whole period; `first` after the oldest day gives none.
- `finnhub_gap(first, last, today, history_days) -> FeedGap | None`: the part of the period older than `today - history_days`.
- `changed_upstream(stored_hash, new_hash) -> bool`.
- `clock_anomaly` is slice 3's function, reused.

## Application types (`application/feeds.py`)

- `AnnouncementsProvider` and `NewsProvider` (the ports, [contracts/feeds-provider.md](contracts/feeds-provider.md)); `FeedsDescriptor` (`name`, `regions`, `isin_prefixes` none here, `needs_key`, `rate_limit`, `history_days`, `feeds`).
- `ANNOUNCEMENT_REGIONS`: the region of each market for announcements, once (`XCSE` to `dk`). News uses slice 3's `FILINGS_REGIONS` through its public `region_of` for the US markets, so the set of US markets is still listed once.
- `FeedStore` (the port of the tables), `FeedConfig` (settings as values: the provider per region, rules per provider, enabled names, key presence, `text_limit_chars`, `title_limit_chars`, `max_response_bytes`, `lookback_days`).
- Results: `AnnouncementsResult` (per provider: per feed a state and reason, `coverage`, counts of `stored`, `unchanged`, `unmatched`, `ambiguous`, `other_market`, `malformed`, `changed_upstream`, `none_in_period`, `gaps`, `clock_anomaly`, and per instrument `stored` and `unchanged`) and `NewsResult` (per instrument: state, reason, `coverage`, the same counts, `gap`).

## `evidence_items` (migration 0010 changes only)

| Change | Detail |
| --- | --- |
| New column `language` | `text`, null for filings. Check: `language in ('da','en','unknown')` when not null |
| Widen `published_reason_known` | adds `no_publication_time` (kept: `no_acceptance_time`) |
| New check `feed_kinds_have_instrument_and_language` | `kind not in ('announcement','news') or (instrument_id is not null and language is not null and filing_type is null)` |
| New check `filing_has_no_language` | `kind <> 'filing' or language is null` |

Everything else is slice 3's as built: `kind` already lists `announcement` and `news`; unique `(instrument_id, source, provider_item_id)`; `content_hash` 64 hex; `(text is null) = (text_reason is not null)`; append-only and not-truncatable triggers; index `(instrument_id, kind, published_at desc)`. The existing rows are valid under the new checks.

Field use by kind:

| Column | `announcement` (Nasdaq) | `news` (Finnhub) |
| --- | --- | --- |
| `source` | `nasdaq_nordic_rss` | `finnhub` |
| `provider_item_id` | the `id` of the `guid` address | the integer `id` as text |
| `url` | the item's `link` (stored, never requested) | the `url` of the item (stored, never requested) |
| `title` | the notice title, plain text | the `headline`, plain text |
| `published_at` | `pubDate` in UTC | `datetime` (Unix seconds) in UTC |
| `text` | title, line break, description, plain text, cut at `evidence.text_limit_chars` | `summary`, plain text, cut likewise; none with `text_unavailable` when empty |
| `content_hash` | SHA-256 of the item's canonical raw fields (R4) | SHA-256 of the item's canonical raw JSON object |
| `language` | the channel language, else `unknown` | `en` (adapter constant) |

An item whose time cannot be read has `published_at` null and `published_reason = no_publication_time` (kept; excluded from point-in-time reads, as filings with no acceptance time are).

## `fetch_attempts` (migration 0010 widening)

- `subject_form` also accepts `announcements:<provider>:feed` and `news:<instrument id>`.
- `reason_known` also accepts `no_announcements_source`, `no_news_source`, `no_ticker`, `market_not_served`, `plan_not_covered`, `disabled`. (`no_instrument`, `ambiguous_instrument` and `no_publication_time` are counts or record reasons, never attempt reasons.)
- The latest attempt per subject is kept, as for filings. It holds no body, address, title or key.

No other table is added. A gap is computed per run and not stored (R9).

## State and result rules

- A provider off in `evidence.enabled_providers`: `not_fetched`, coverage `disabled`, nothing sent or stored.
- A key needed and not set: `not_fetched` with `no_api_key`, nothing sent.
- A market with no provider: `not_fetched` with `no_announcements_source` or `no_news_source`, nothing sent.
- A market the provider does not serve: coverage `not_covered`, `market_not_served`, nothing sent. A plan refusal: `not_covered`, `plan_not_covered`.
- `none_in_period` is true only when coverage is `covered`, the request succeeded and no item fell in the period. It is a different field from every coverage status.
- An answer that cannot be parsed, or was cut: `failed`, `invalid_response`. A bad item inside a good answer: counted `malformed`, the rest stored.
