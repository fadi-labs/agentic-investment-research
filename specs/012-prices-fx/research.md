# Research: Prices and FX

Decisions behind [plan.md](plan.md). Each gives the decision, why, and what else was weighed. "Not a setting" marks a provider fact or technical constant, written in code with a `# not a setting` comment (principle IV).

## R1. Where the parts live

- **Decision**:
  - `domain/market_data.py`: plain values (`PricePoint`, `FxRate`, `Freshness`, `FetchState`, `Reason`, `Group`) and pure functions: `freshness`, `newer_close_due`, `fetch_order`, `current_value`, `same_value`.
  - `application/market_data.py`: the ports (`PriceProvider`, `FxProvider`, `MarketCalendars`, `MarketDataStore`, `RequestBudget`, `Sleeper`), the retry helper `send_with_retries`, the use case `update_market_data` and `market_data_status`.
  - `infrastructure/market_data/`: `http.py` (the real `ProviderTransport`), `twelvedata.py`, `eodhd.py`, `frankfurter.py`, `calendars.py`.
  - `infrastructure/database/market_data.py`: the store and the request budget on PostgreSQL.
  - Wiring is in `interfaces/composition.py`.
- **Why**: this is the layer rule in `docs/architecture/context.md` and the import-linter contracts. The domain gets session closes as values and never calls a calendar. The use case sees providers only through ports, so a paid provider is one more adapter plus a routing change (FR-013).
- **Alternatives**: putting freshness in the application layer was rejected, because it is a rule other slices reuse (slice 7 staleness, Phase 4 downgrades). One adapter per data kind instead of per provider was rejected, because routing is per provider.

## R2. HTTP transport and API keys

- **Decision**: add `httpx` (pinned) as the real `ProviderTransport`, `HttpProviderTransport`, in `infrastructure/market_data/http.py`.
  - It maps a provider name to its base address, which is a provider fact and not a setting: `https://api.twelvedata.com`, `https://eodhd.com/api`, `https://api.frankfurter.dev/v1`.
  - It adds the API key as a query parameter: `apikey` for Twelve Data, `api_token` for EODHD.
  - It uses `<provider>.timeout_seconds` as the total timeout.
  - It raises `TransportTimeout` on a timeout, and `TransportFailed(kind)` on a connection error. Neither message includes the address.
  - It turns off the `httpx` and `httpcore` loggers below WARNING, because they log the full address, key included, at INFO.
- **Why**: the Phase 1 port already says "the real transports add credentials", so replay recordings never contain a key. `domain` and `application` are already forbidden to import `httpx`.
- **Alternatives**: `urllib.request` adds no dependency, but timeouts and connection reuse take more code. `requests` has no advantage over `httpx`, which the import contracts already name.

## R3. Market calendars

- **Decision**: add `exchange-calendars` (pinned, 4.13.x), which pulls in pandas and numpy.
  - It sits behind the `MarketCalendars` port with four methods: `known(name)`, `is_session(name, day)`, `close(name, day) -> datetime` (UTC) and `closes_between(name, after, until) -> list[datetime]`.
  - The library is imported lazily, so commands that need no calendar (`config show`, `health`) start no slower.
  - The library knows the default names `XCSE`, `XNYS`, `XNAS`, `XETR` and `XFRA`. We checked this with version 4.13.4: XCSE is closed on 24, 25, 26 and 31 December 2026.
- **Why**: brd/08 already defines `markets.exchange_calendars` as names in a calendar library. Keeping holidays for four exchanges by hand is error-prone. The port keeps the dependency replaceable and out of the domain.
- **Alternatives**: `pandas_market_calendars` wraps the same data and is heavier. Hand-written exchange calendars were rejected as too much upkeep. No ADR is needed: the dependency sits behind a port and adds no structure, storage or model access. brd/08 assumed such a library.

## R4. The ECB calendar for FX (`providers.fx_calendar`)

- **Decision**: a calendar named `ECB` that we write ourselves, in `infrastructure/market_data/calendars.py`, served by the same port.
  - Sessions are Monday to Friday, except TARGET closing days: 1 January, Good Friday, Easter Monday, 1 May, 25 and 26 December. Easter comes from the Gregorian computus, written in code.
  - The daily "close" is 16:00 Europe/Berlin, when the ECB publishes its reference rates.
  - The setting `providers.fx_calendar` defaults to `ECB`. It may name any library calendar instead.
- **Why**: the library has no TARGET calendar. `XFRA` differs from it on 24 and 31 December. The TARGET closing days are fixed by the ECB and published, so six rules cover them.
- **Alternatives**: registering a custom calendar class in `exchange-calendars` couples us to its internals. Using `XFRA` would give two wrong days a year.

## R5. Freshness and "a newer close is due"

- **Decision**: two pure domain functions.
  - `freshness(as_of, closes_after_as_of_until_now, max_age)`: the age is the number of session closes that are after the as-of date's session and not later than now. The value is `stale` when the age is greater than `policy.max_data_age_trading_days`, otherwise `fresh`.
  - `newer_close_due(last_retrieved_at, closes_until_now)`: true when any close lies in the interval (last retrieval, now].
  - The caller gets the closes from `MarketCalendars.closes_between`.
  - FX pairs use `providers.fx_calendar`. Prices use the calendar of the instrument's market.
  - An as-of date that is not a session is counted as given, and the attempt notes `not_a_session` (spec, Edge Cases).
- **Why**: this reproduces User Story 3 exactly. Scenario 1 (Thursday, checked Friday 12:00) gives 0 closes, so `fresh`. Scenario 2 (Monday 20:00) gives 2, so `stale`. Holidays are not sessions, so scenario 3 gives 0. Freshness is computed on every read and never stored (REQ-013).
- **Alternatives**: counting calendar days ignores holidays. Storing freshness would go stale itself.

## R6. Provider endpoints (provider facts)

| Adapter | Symbol search | Latest price | Notes |
| --- | --- | --- | --- |
| Twelve Data | `GET /symbol_search?symbol=<ISIN>` → listings with `symbol`, `mic_code`, `currency` | `GET /time_series?symbol=<s>&exchange=<NASDAQ or NYSE>&interval=1day&outputsize=2&adjust=none` → `meta.currency`, `meta.mic_code`, `values[].datetime`, `close`, `volume`; the newest row not after the newest closed session is taken | It serves `XNYS` and `XNAS` only: a target routed to it on another market (`ARCX`, say) is `failed (symbol_not_found)` with no request. Its currency and market are checked against the instrument's. Twelve Data names a Nasdaq listing by its segment (`XNGS`, `XNMS`, `XNCM`), so these count as `XNAS`; it also gives the bar of a session still open, which is never taken |
| EODHD | `GET /search/<ISIN>?fmt=json` → listings with `Code`, `Exchange`, `Currency` | `GET /eod/<s>?fmt=json&order=d&from=<date>` → `date`, `close`, `volume` (`adjusted_close` is ignored); the newest row not after the newest closed session is taken | The response has no currency, so the currency comes from the stored symbol's listing. An override symbol has no listing: its currency is taken as the instrument's, and the attempt notes `currency_from_override` |
| Frankfurter | none | `GET /latest?base=<CCY>&symbols=<base currency>`, one request per non-base currency | Its JSON numbers are parsed as `Decimal`. No rate is inverted or crossed |

- EODHD's exchange codes map to MICs in the adapter (`CO` → `XCSE`, `US` → `XNYS`, `XNAS`, `ARCX` and `XASE`, `XETRA` → `XETR`). This is a provider fact and not a setting. A listing on an exchange code with no MIC in the map is never a match.
- `from` for EODHD is 10 calendar days before today (not a setting), enough to cover the longest holiday run. The newest row not after the newest closed session of the market is used (yesterday in the settings' time zone when the market has no calendar), so the bar of a session still open is never taken.
- Prices are stored unadjusted (`adjusted = false`) for both providers. Adjusted series are slice 5's concern.
- Every JSON body is parsed with `parse_float=Decimal`, and the closes are checked to be positive and finite.
- A row dated after the bound (the newest closed session) is left out; an answer with no row on or before it is `invalid_response`.
- **Risk**: we do not yet know whether the free plans allow ISIN search and `adjust=none`. The live smoke test (R14) checks both. If search is refused, the reason is `unauthorised`, and the `symbols` override is the way round it (User Story 10).

## R7. Retries and backoff

- **Decision**: `send_with_retries(transport, request, budget, sleeper, max_retries)` in `application/market_data.py`. It takes one budget slot before each attempt.
  - **Retried**: `TransportTimeout`, `TransportFailed` and HTTP 5xx.
  - **Not retried**: HTTP 429. It marks the provider's window as used up (`RequestBudget.exhaust`) and stops that provider for the rest of the update.
  - **Not retried**: 401 and 403 (`unauthorised`), 404 (`not_found`), other 4xx (`http_error`), and invalid bodies (`invalid_response`).
  - **Waits**: 1, 2, 4 seconds and so on (not a setting), each capped at `timeout_seconds`, through an injected `Sleeper`. Tests use a recording sleeper that never sleeps.
- **Why**: this meets NFR-020. Every attempt counts against the limit (US4.6). The waits are short enough to stay inside a command run.
- **Alternatives**: honouring `Retry-After` on 429 could wait for hours under a daily limit. A retry library adds a dependency for about 30 lines of code.

## R8. Rate limits that hold across commands

- **Decision**: table `request_windows(provider, window_start, requests)`. `RequestBudget.take(provider, limit, now)` runs one atomic statement: `insert … on conflict (provider, window_start) do update set requests = requests + 1 where request_windows.requests < :limit returning requests`.
  - No row returned means the window is full.
  - `window_start` is `now` truncated to the UTC second, minute or day of `per`.
  - When a per-second or per-minute window is full, the use case sleeps until the next window starts. When a per-day window is full, it stops that provider and reports the rest as `not fetched` with reason `rate_limit`.
  - `exhaust(provider, limit, now)` sets the count to the limit.
  - Lowered limits apply at once: `requests >= limit` already refuses.
  - Rows older than 2 days are deleted at the start of each update (not a setting).
- **Why**: a single statement is safe under concurrent commands without a lock (US4.7). `import` also holds the import lock, so two updates rarely overlap anyway.
- **Alternatives**: a counter file is not safe for concurrent runs and sits outside the database we back up. A token bucket in memory does not survive between commands.

## R9. What is fetched, and in which order

- **Decision**: the use case builds one `Target` per instrument, with its group and the routed source.
  - **Group**: `holding` if held in a current snapshot, else `benchmark`, else `watchlist`. An instrument in two groups takes the first (US7.5).
  - Past instruments and unresolved sources are not targets.
  - **Order**: `fetch_order` sorts the targets by group, then by the as-of date of the current value (missing first, oldest next), then by instrument id.
  - For each provider, targets are processed in that order. A target that is not due (R10) is skipped as `unchanged`, with no request. A target whose symbol is unknown first takes a budget slot for the search (REQ-016c).
  - Providers are processed one after another, FX first, because FX takes 2 requests and every foreign value needs it.
  - `holdings_export` targets make no request. Their point is inserted, and the unique key ignores a duplicate.
- **Why**: this gives US4.1, US4.4 and US10.7. Deciding as the update goes, rather than planning the whole budget first, handles retries and 429s without a second pass.

## R10. The cache rule and failed attempts

- **Decision**: a price target is due unless one of these holds:
  - its last successful retrieval (`fetched` or `unchanged` with a response) is less than `cache_ttl.prices_hours` old and `newer_close_due` is false;
  - its last attempt failed with `not_found`, less than `cache_ttl.reference_data_days` has passed, and the `symbols` overrides have not changed since (the hash is stored with the attempt).

  A retrieval within the TTL with no newer close still leaves the price due when the routed provider's newest stored as-of date is older than the market's latest closed session: the provider was late with the close (spec REQ-019). Markets without a calendar keep the plain TTL rule.

  Other failures are retried at the next update.
  - A failed symbol search (`symbol_not_found`, `ambiguous_symbol`) is not repeated for `cache_ttl.reference_data_days`, or until the `symbols` overrides change. The settings hash of the overrides is stored with the attempt.
  - `import --retry-failed` ignores both waits for one run (spec REQ-016e), because a fix to the code or to an override's `exchange` or `type` does not change the hash.
  - FX pairs use the same rule against `providers.fx_calendar`.
- **Why**: this saves EODHD's 20 calls a day from repeated hopeless searches. It reuses existing settings rather than adding new ones.
- **Alternatives**: a new setting for the failure back-off was rejected as unneeded for now.

## R11. Storage and point-in-time data

- **Decision**: migration `0004_market_data` adds five tables ([data-model.md](data-model.md)).
  - `price_points` and `fx_rates` are append-only: a trigger refuses update and delete.
  - Each has a unique key on its subject, as-of date, source and value, so "nothing is stored twice" is enforced by the database, and inserts use `on conflict do nothing`.
  - A changed close for the same date is a new row (REQ-010).
  - `published_at` holds the market close of the as-of date (prices) or 16:00 Berlin on the as-of date (ECB rates).
  - Numbers are `NUMERIC` without scale, read as `Decimal`, as in spec 009.
- **Why**: this meets REQ-007 to REQ-011 and ADR-0013 point-in-time data, and matches the ledger's style.

## R12. The use case inside `import`

- **Decision**: `run_import` calls `update_market_data` after `resolve_instruments`, inside the same import lock.
  - The update also runs when no file was imported (REQ-024).
  - A failure of the whole update is caught like resolution failures are. It is logged by error type and shown as `Market data could not be updated.`, and the exit code stays as the files decide (REQ-024).
  - Failures of single instruments are normal outcomes, not exceptions.
  - The use case takes a list of targets and the settings, so Phase 4's update step calls it unchanged.
  - `status` calls only `market_data_status`. It reads the database and fetches nothing.
- **Why**: one writer at a time keeps the attempts table simple. `status` stays fast and offline.

## R13. Settings version 9

- **Decision**: three settings changes, detailed in [contracts/settings.md](contracts/settings.md):
  - `providers.fx_calendar: ECB`;
  - `symbols: {twelvedata|eodhd: <text>}` on override entries, which also counts as "something to set";
  - a check of every calendar name, in `markets.exchange_calendars` and `providers.fx_calendar`, against `MarketCalendars.known`.

  The name check runs in `composition.load_settings` after the settings load, because the settings models may not import the calendar library. A failure is a `SettingsError` naming the setting and the market, never an instrument.
- **Why**: this meets REQ-015 and REQ-016b, and US3.6 to US3.8.

## R14. Live smoke tests

- **Decision**: `scripts/smoke_providers.py`, run as `uv run python scripts/smoke_providers.py --live`. It is outside pytest, because the network guard cannot be switched off from a test (test-strategy.md), and CI never runs scripts.
  - It refuses to run without `--live`, and without the key for each provider it checks.
  - It uses a fixed list of public, well-known listings written in the script: one large-cap stock on each of XNYS, XNAS and XCSE, and a broad index ETF. They are never read from settings.
  - For each provider it reports:
    - whether the search and price answers still parse with the adapter's own parser;
    - the listing found per market (Copenhagen coverage);
    - whether volume is present;
    - whether `adjust=none` and adjusted closes are available;
    - the history depth, from one full-history request per provider.
  - It prints a Markdown block for brd/05, and the maintainer pastes it in.
- **Why**: this meets REQ-028 and REQ-029 without weakening the guard.

## R15. Recordings for contract tests

- **Decision**: contract recordings live in `tests/fixtures/synthetic/recordings/providers/<adapter>/<scenario>/`. Each scenario folder is loaded by its own replay client, because the same request needs different answers in different scenarios, and one folder refuses two files with the same request.
  - The Phase 1 test `test_every_fixture_loads_with_its_folders_client` changes to load every leaf folder under `providers/` and `models/` with its kind's client. The existing flat files in `providers/` stay as they are.
  - All instruments in them are made up, with valid check digits, as in spec 010.
- **Why**: this matches REQ-027's folder and the "one request, one recording" rule.

## R16. Logs and traces

- **Decision**:
  - The event `market_data_updated` carries counts per provider and state, and durations.
  - Each provider request is one DEBUG record `market_data_request` (the application layer may not import the tracing library, so it is not a span) with the provider, the attempt number, the outcome, its reason and the duration. It never carries the path, the parameters or the symbol.
  - The new fields go into `log_fields.safe_fields`.
  - The `httpx` and `httpcore` loggers are set to WARNING (R2).
  - A test seeds a distinctive ISIN, symbol, price and fake key, runs an update with replay, and searches every log record and span for them (SC-011).
- **Why**: NFR-010. The list of instruments fetched would reveal the holdings.

## R17. Size against the 25-task line

- **Estimate**: 26 to 28 tasks if EODHD stays in this slice, and about 22 without it. EODHD adds about 4: its adapter, its search, its contract tests, and the Copenhagen coverage part of the smoke test.
- **Decision**: left to the maintainer when `/speckit-tasks` runs. The phase file allows moving EODHD and the Copenhagen check to the start of slice 5. Until then, Copenhagen would use `holdings_export`, by changing the `XCSE` routing default.
