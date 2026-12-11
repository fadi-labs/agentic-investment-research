# Data model: Prices and FX

Terms are from [spec.md](spec.md). The reasons are in [research.md](research.md).

## Domain values (`domain/market_data.py`, plain Python)

| Type | Fields | Rules |
| --- | --- | --- |
| `PricePoint` | instrument_id, as_of (date), close (Decimal), volume (int or None), currency, adjusted (bool), source, retrieved_at (UTC), published_at (UTC) | close > 0. `published_at` is the market close of `as_of` (REQ-007) |
| `FxRate` | base, quote, as_of, rate (Decimal), source, retrieved_at, published_at | rate > 0. base ≠ quote. `quote` is `portfolio.base_currency` |
| `FetchState` | `fetched`, `unchanged`, `failed`, `not_fetched` | `unchanged`: the provider answered with a value already stored, or the target was not due (no request) |
| `Reason` | `timeout`, `http_error`, `rate_limit`, `unauthorised`, `not_found`, `invalid_response`, `currency_mismatch`, `no_api_key`, `no_source`, `symbol_not_found`, `ambiguous_symbol` | Set only with `failed` or `not_fetched` |
| `Note` | `not_a_session`, `currency_from_override` | Optional, informational |
| `Group` | `holding` < `benchmark` < `watchlist` | Fetch order (REQ-017) |
| `Freshness` | `fresh`, `stale`, `missing`, plus status-only labels `not_chosen`, `no_rate_configured` | `failed` and `not fetched` are shown from the attempt, beside the freshness of the stored value (US3.5) |
| `Target` | instrument_id, group, market, currency, source, symbol_override (or None), current_as_of (or None) | Built by the use case |

Pure functions:

| Function | Result |
| --- | --- |
| `freshness(as_of, closes_after, max_age)` | `fresh` or `stale`; `closes_after` = session closes after the `as_of` session and up to now (R5) |
| `newer_close_due(last_retrieved_at, closes_until_now)` | bool (R5) |
| `fetch_order(targets)` | Targets sorted by group, then missing or oldest current value, then id (R9) |
| `current_value(points, routed_source)` | Latest `as_of`; on a tie, the routed source, then latest `retrieved_at` (REQ-011) |
| `same_value(a, b)` | Same subject, as_of, source, close or rate, volume, currency and adjusted |

## Ports (`application/market_data.py`)

| Port | Methods |
| --- | --- |
| `PriceProvider` | `descriptor` (name, markets covered, freshness `end_of_day`, rate limit); `search(isin) -> request`, `parse_search(response, instrument) -> SymbolResult`; `latest(symbol, instrument, today) -> request`, `parse_latest(response, instrument, symbol_listing) -> PriceResult` |
| `FxProvider` | `descriptor`; `latest(base, quote) -> request`; `parse_latest(response, base, quote) -> RateResult` |
| `MarketCalendars` | `known(name)`, `is_session(name, day)`, `close(name, day)`, `closes_between(name, after, until)` |
| `RequestBudget` | `take(provider, limit, now) -> bool`, `exhaust(provider, limit, now)`, `next_window(limit, now) -> datetime`, `prune(now)` |
| `MarketDataStore` | `targets_input()` (held, benchmark and watchlist instruments with market, currency and current as-of), `symbol(instrument_id, provider)`, `save_symbol(...)`, `attempt(subject, source)`, `save_attempt(...)`, `add_price(point) -> bool`, `add_rate(rate) -> bool`, `holdings_export_price(instrument_id)`, `current_prices()`, `current_rates()` |
| `Sleeper` | `sleep(seconds)` |

Adapters build `ProviderRequest`s and parse `Response`s. Sending, retrying and counting are done by the use case (`send_with_retries`, R7), so every adapter gets the same timeout, retry and budget rules.

## Tables (migration `0004_market_data`)

### `price_points` (append-only)

| Column | Type | Notes |
| --- | --- | --- |
| id | bigint PK | |
| instrument_id | bigint FK `instruments.id`, not null | |
| as_of | date, not null | |
| close | numeric, not null | Check > 0 |
| volume | bigint | |
| currency | char(3), not null | |
| adjusted | boolean, not null | |
| source | text, not null | `twelvedata`, `eodhd`, `holdings_export`, or a later adapter |
| retrieved_at | timestamptz, not null | |
| published_at | timestamptz, not null | |
| note | text | `not_a_session`, `currency_from_override` |

- Unique `(instrument_id, as_of, source, close, coalesce(volume, -1), currency, adjusted)`. Inserts use `on conflict do nothing` (REQ-010).
- Index `(instrument_id, as_of desc, retrieved_at desc)` for the current value.
- Trigger `market_data_append_only` refuses update and delete.

### `fx_rates` (append-only)

| Column | Type | Notes |
| --- | --- | --- |
| id | bigint PK | |
| base, quote | char(3), not null | Check base ≠ quote |
| as_of | date, not null | |
| rate | numeric, not null | Check > 0 |
| source | text, not null | |
| retrieved_at, published_at | timestamptz, not null | |

- Unique `(base, quote, as_of, source, rate)`. Same trigger.

### `fetch_attempts` (one row per subject and source, upserted)

| Column | Type | Notes |
| --- | --- | --- |
| subject | text PK part | `instrument:<id>` or `fx:<base>/<quote>` |
| source | text PK part | |
| attempted_at | timestamptz, not null | |
| state | text, not null | `FetchState` |
| reason | text | `Reason`; null when `fetched` or `unchanged` |
| retrieved_at | timestamptz | Last successful answer; drives the cache rule (R10) |
| overrides_hash | text | For a failed symbol search or a `not_found` price (R10) |

No response body, URL, symbol or value is stored here (REQ-012).

### `provider_symbols`

| Column | Type | Notes |
| --- | --- | --- |
| instrument_id | bigint FK, PK part | |
| provider | text, PK part | |
| symbol | text, not null | |
| listing_currency | char(3) | From the search; null for an override |
| origin | text, not null | `search` or `override` |
| found_at | timestamptz, not null | |

- An override symbol is not stored: it is read from settings each run and beats this table (REQ-016b). The row is kept, so removing the override falls back to the found symbol.

### `request_windows`

| Column | Type | Notes |
| --- | --- | --- |
| provider | text, PK part | |
| window_start | timestamptz, PK part | UTC, truncated to second, minute or day |
| requests | integer, not null | Check ≥ 0 |

Rows older than 2 days are pruned (R8).

## State of one target in one update

```text
not a target ──(past instrument, unresolved)──> listed by status, no attempt row
target ─┬─ source holdings_export ─┬─ row in current snapshot ─> fetched / unchanged
        │                          └─ none ─────────────────────> not_fetched (no_source)
        ├─ no API key ─────────────────────────────────────────> not_fetched (no_api_key)
        ├─ not due (R10) ──────────────────────────────────────> unchanged (no request)
        ├─ budget full (day) / 429 earlier ───────────────────> not_fetched (rate_limit)
        ├─ symbol needed ─ search ─┬─ one match ─> stored, continue to price
        │                          ├─ none ──────> failed (symbol_not_found)
        │                          └─ several ───> failed (ambiguous_symbol)
        └─ price request ─┬─ new value ──────────> fetched (point stored)
                          ├─ same value ─────────> unchanged (retrieved_at updated)
                          ├─ other currency ─────> failed (currency_mismatch)
                          └─ error after retries ─> failed (timeout, http_error, …)
```

## Changes to existing documents

- `docs/architecture/domain-model.md`: `PricePoint` gains `published_at` and `note`, and `FxRate` gains `published_at`. Add `FetchAttempt`, `ProviderSymbol` and `RequestWindow`.
- `InstrumentOverride` gains `symbols` ([contracts/settings.md](contracts/settings.md)).
