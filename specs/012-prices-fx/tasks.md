# Tasks: Prices and FX

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Scope note (2026-12-11)**: the maintainer kept the EODHD adapter and the Copenhagen coverage check in this slice and waived the 25-task line for it (plan, "Open point"). The list has 31 tasks.

**Change (2026-12-11)**: after the first live import, the maintainer approved a spec change: the wait rule of a failed attempt (REQ-016d), `import --retry-failed` (REQ-016e), and two edge cases found live (a session still open, Twelve Data's Nasdaq segment codes). T032 and T033 were added; the list has 33 tasks.

**Change (2026-12-11, terms check)**: Twelve Data's free plan does not allow displaying its data, even privately, so the US markets are routed to EODHD by default (spec US1, US7-AS3). NYSE Arca (`ARCX`) and NYSE American (`XASE`) become research markets routed to EODHD (spec US1-AS7, edge case "US exchanges at EODHD"). T034 and T035 were added; the list has 35 tasks.

**Change (2026-12-11, review)**: the spec review found defects, and the maintainer approved a spec change: a `symbols` override also ends a `not_found` wait (REQ-016d); a price is due while its newest stored date is older than its market's latest closed session (REQ-019, edge case "Provider late after the close"); a future row is left out and an older one taken (edge case "Clock behind the provider"); the `ARCX` and `XASE` benchmark entries are recorded as a limitation; and `health` shows `not needed` for a price provider nothing is routed to (REQ-024a). T036 and T037 were added; the list has 37 tasks.

**Change (2026-12-11, re-review)**: the re-review passed with minor points, and the maintainer approved: a market the routed provider does not serve is `not fetched (no_source)` with a routing hint (REQ-021), and REQ-019 counts only the routed provider's own prices. T038 was added; the list has 38 tasks.

**Input**: Design documents from `specs/012-prices-fx/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/settings.md](contracts/settings.md), [contracts/cli.md](contracts/cli.md), [quickstart.md](quickstart.md)

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Pure configuration with no behaviour of its own may use a named verification command instead.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: The user story this task belongs to; only in user story phases
- `US1-AS2` means User Story 1, acceptance scenario 2
- **TEST-FIRST**: high-risk behaviour, as listed in the constitution (principle II) and in the spec's Testing line:
  - freshness from market calendars;
  - the rate-limit budget across commands and the fetch order when it binds;
  - the cache rule;
  - never inventing or carrying forward a value;
  - storing each value once;
  - keeping identifiers, prices, addresses and keys out of logs and traces.

**Conventions**:

- **Short paths**: `domain/`, `application/`, `infrastructure/` and `interfaces/` are under `src/agentic_investment_research/`. `db/` is `infrastructure/database/`. `md/` is `infrastructure/market_data/`. `fixtures/` is `tests/fixtures/synthetic/`. `rec/` is `fixtures/recordings/providers/`.
- **Made-up data**: every instrument, ISIN (valid check digits), symbol and price in fixtures and tests is made up.
- **Recordings**: hand-written in the format of `docs/architecture/recordings.md`. Each scenario is a folder `rec/<adapter>/<scenario>/`, loaded by its own `ReplayProviderTransport` (research R15).
- **Unit tests** use in-memory fakes of the ports, a `FrozenClock` and a recording `Sleeper` that never sleeps.
- **Integration tests** use a new database each (the `settings` fixture), the frozen clock and replay.
- **No network**: no test calls the network. The guard stays on.

---

## Phase 1: Setup

- [X] T001 Add `httpx` and `exchange-calendars` (4.13.x), pinned, to `pyproject.toml` and `uv.lock` (research R2, R3). Verify: `uv sync` succeeds, `uv run lint-imports` passes, and `uv run python -c "import exchange_calendars, httpx"` exits 0

---

## Phase 2: Foundational

**Purpose**: domain rules, calendars, settings, storage, budget, transport and retries that every story needs.

- [X] T002 [P] TEST-FIRST: add `domain/market_data.py` with the values of data-model.md "Domain values" and the pure functions:
  - Values:
    - `PricePoint`, with `PricePoint.close` > 0 and `PricePoint.published_at`;
    - `FxRate`, with `FxRate.rate` > 0 and `FxRate.base` ≠ `FxRate.quote`;
    - `FetchState`, `Reason`, `Note`, `Group`, `Freshness` and `Target`.
  - Functions:
    - `freshness` and `newer_close_due` (research R5);
    - `fetch_order` (research R9);
    - `current_value` (REQ-011);
    - `same_value`.
  - Tests in `tests/unit/test_market_data_rules.py`:
    - freshness for US3-AS1, US3-AS2 and US3-AS3, given the closes as values;
    - two markets with different close times (US3-AS4);
    - an as-of date that is not a session (Edge Cases);
    - `newer_close_due` for US5-AS1 to US5-AS3;
    - order by group, then missing or oldest first, then id (US4-AS4, US7-AS5);
    - `current_value` on a correction and after a routing change (US5-AS5, Edge Cases).
  - Hypothesis test in `tests/unit/test_market_data_property.py`: the order is total and stable; holdings come before benchmarks, and benchmarks before the watchlist.
- [X] T003 [P] Add the `MarketCalendars` port to `application/market_data.py`, and `md/calendars.py` with `ExchangeCalendars`.
  - `ExchangeCalendars` imports the library lazily (research R3) and serves the `ECB` calendar (research R4): TARGET closing days with Easter by the Gregorian computus, and a 16:00 Europe/Berlin close.
  - Tests in `tests/unit/test_calendars.py`:
    - `known` for XCSE, XNYS, XNAS, XETR and ECB, and an unknown name;
    - XCSE closed on 24, 25, 26 and 31 December 2026;
    - the XCSE and XNYS close times in UTC, in winter and summer;
    - ECB: Good Friday and Easter Monday in 2026 and 2027, 1 May, 25 and 26 December and weekends are not sessions; 24 and 31 December are sessions;
    - the ECB close is 15:00 UTC in winter and 14:00 UTC in summer;
    - `closes_between` across a weekend and a holiday.
- [X] T004 Settings version 9 (contracts/settings.md):
  - Add `providers.fx_calendar` to `ProvidersSettings` in `application/settings_models.py`, with `fx_calendar: ECB` and its comment in `config/providers.yaml`.
  - Add `InstrumentOverride.symbols` (keys `twelvedata` or `eodhd`; value rules; counts as something to set), and a commented example in `config/instrument_overrides.yaml`.
  - Check every name in `markets.exchange_calendars` and `providers.fx_calendar` against `MarketCalendars.known` in `interfaces/composition.py` `load_settings`, raising `SettingsError`.
  - Set `SETTINGS_VERSION = 9` in `application/settings.py`.
  - Tests in `tests/unit/test_settings.py` and `tests/unit/test_settings_loader.py`:
    - an unknown calendar for a market (US3-AS6);
    - an unknown `fx_calendar` (US3-AS8);
    - `symbols` with an unknown provider, empty, with an invalid character, or alone (valid) (US10-AS6), with no planted name, ISIN or symbol in any message;
    - a routing value naming an unknown provider names `providers.prices.routing` and the market (US1-AS4);
    - `config show` lists `fx_calendar` and version 9 (REQ-015, REQ-016b).
- [X] T005 [P] TEST-FIRST: add the five tables of data-model.md "Tables" to `db/tables.py`, and migration `db/migrations/versions/0004_market_data.py`:
  - `price_points` with the checks on `price_points.close` and its unique key including `price_points.volume` and `price_points.currency`;
  - `fx_rates` with the checks on `fx_rates.rate` and `fx_rates.base`/`fx_rates.quote`, and its unique key;
  - `fetch_attempts`, keyed by `fetch_attempts.subject` and `fetch_attempts.source`;
  - `provider_symbols`, keyed by `provider_symbols.instrument_id` and `provider_symbols.provider`;
  - `request_windows`, with `request_windows.requests` ≥ 0;
  - the `market_data_append_only` trigger on `price_points` and `fx_rates`.

  Tests in `tests/integration/test_market_data_store.py`: the migration applies on `0003`; each check refuses a bad row; the trigger refuses update, delete and truncate; a duplicate under the unique key is refused (REQ-010).
- [X] T006 Add the `MarketDataStore` port to `application/market_data.py`, and `PostgresMarketDataStore` in `db/market_data.py` with the methods in data-model.md "Ports".
  - Inserts use `on conflict do nothing` and return whether a row was added.
  - The holdings-export price is read from the latest snapshot that holds the instrument (REQ-004).
  - Tests in `tests/integration/test_market_data_store.py`:
    - a round trip of every field, with exact decimals such as `6.8123` and `101.25` (US2-AS3);
    - the same point twice adds one row;
    - a changed close for the same date adds a second row, and the first is unchanged (US5-AS5);
    - an attempt upsert keeps `fetch_attempts.retrieved_at` when the new state is `failed`;
    - symbols save and load;
    - the current prices and rates follow `current_value` (REQ-007 to REQ-012).
- [X] T007 [P] TEST-FIRST: add the `RequestBudget` port to `application/market_data.py`, and `PostgresRequestBudget` in `db/market_data.py` (research R8): `take` as one atomic statement, plus `exhaust`, `next_window` and `prune`, with UTC window starts.
  - Tests in `tests/integration/test_market_data_store.py`:
    - `take` refuses at the limit;
    - two connections taking at once never exceed the limit (US4-AS7);
    - a new UTC second, minute or day starts empty (US4-AS3);
    - a limit lowered below the count refuses (Edge Cases);
    - `exhaust` fills the window;
    - `prune` removes rows older than 2 days (REQ-016).
- [X] T008 [P] Add `TransportFailed` to `application/transport.py`, and `HttpProviderTransport` in `md/http.py` (research R2):
  - the base address per provider (`# not a setting`);
  - the key added as `apikey` or `api_token` from `providers.<name>_api_key`;
  - `<provider>.timeout_seconds` as the timeout;
  - a timeout becomes `TransportTimeout`, and a connection error becomes `TransportFailed`, with no address or key in either message;
  - the `httpx` and `httpcore` loggers set to WARNING.

  Tests in `tests/unit/test_http_transport.py`, with `httpx.MockTransport` and no network: the key and parameters reach the address; Frankfurter gets no key; the timeout and the error mapping work; a fake key and a planted path appear in no exception text and no log record (REQ-006, REQ-026).
- [X] T009 TEST-FIRST: add `send_with_retries` and the `Sleeper` port to `application/market_data.py` (research R7).
  - Each attempt first takes a budget slot.
  - Retry `TransportTimeout`, `TransportFailed` and 5xx up to `max_retries`, with waits of 1, 2, 4 seconds and so on, each capped at `timeout_seconds`.
  - On 429: `exhaust`, then return `rate_limit`.
  - 401 and 403 give `unauthorised`, 404 gives `not_found`, other 4xx give `http_error`; none is retried.
  - Tests in `tests/unit/test_retries.py`: 4 attempts on timeouts with growing waits (US6-AS1); 500 then 200 sends 2 (US6-AS2); 429 (US6-AS3); 401, 403 and 404 (US6-AS5); every attempt counted (US4-AS6); a full budget sends nothing (REQ-020).
- [X] T010 [P] Allow recording scenario sub-folders (research R15).
  - Change `test_every_fixture_loads_with_its_folders_client` in `tests/unit/test_recordings.py` to load every leaf folder under `fixtures/recordings/providers/` and `models/` with its kind's client.
  - Document scenario folders in `docs/architecture/recordings.md`, "Files".
  - Verify: `uv run pytest tests/unit/test_recordings.py tests/unit/test_replay.py` passes.

**Checkpoint**: all existing and new tests pass. `uv run lint-imports` and `uv run mypy src` pass.

---

## Phase 3: User Story 1 - Current prices for holdings, from the right provider (Priority: P1) MVP

**Goal**: held instruments get stored end-of-day prices from the routed provider, or from the holdings export.

**Independent Test**: with synthetic holdings on XNYS, XCSE and XETR, symbol overrides and replay recordings, run the update and read back the price points.

- [X] T011 [P] [US1] Add the Twelve Data price part in `md/twelvedata.py` (research R6):
  - a descriptor (covers XNYS and XNAS, end of day, rate limit from settings);
  - `latest` builds `GET /time_series` with `adjust=none` and `outputsize=1`;
  - `parse_latest` parses with `Decimal` and returns `PricePoint` fields with `PricePoint.adjusted` false. It refuses the following as `invalid_response`: a missing close, a close that is not positive, a future date, a malformed body, and an empty `values`. Another `meta.currency` gives `currency_mismatch`.

  Recordings in `rec/twelvedata/{price-ok,price-other-currency,price-malformed,price-empty,price-future,price-timeout,price-500-then-ok,price-429,price-401,price-404}/`. Contract tests in `tests/contract/test_twelvedata.py` cover each one and check that the requests carry no key and only allowed parameters (US1-AS5, US6-AS4, REQ-002, REQ-006, REQ-027).
- [X] T012 [P] [US1] Add the EODHD price part in `md/eodhd.py` (research R6):
  - a descriptor (covers XCSE);
  - `latest` builds `GET /eod/<symbol>` with `order=d` and `from` 10 days back (`# not a setting`);
  - `parse_latest` takes the newest row on or before today, ignores `adjusted_close`, checks the currency against the listing's, and notes `currency_from_override` for an override symbol.

  Recordings in `rec/eodhd/` for the same scenarios as T011, except other-currency, which comes from the listing. Contract tests in `tests/contract/test_eodhd.py` (US1-AS5, US6-AS4, REQ-002, REQ-027).
- [X] T013 [US1] TEST-FIRST: implement `build_targets` (held instruments only) and `update_market_data` in `application/market_data.py` (plan, "Update flow" step 3, using override symbols only for now):
  - routing by market with `fallback`;
  - the `holdings_export` source (REQ-004);
  - `no_api_key` with no request;
  - the currency check;
  - a failure for one target never stops the others;
  - one attempt saved per target;
  - `MarketDataSummary` counts per source and state;
  - the event `market_data_updated`, with counts and durations only, added to `application/log_fields.py`.

  Never store a value that the provider did not give, and never re-date one. Tests in `tests/unit/test_market_data_use_case.py` with fakes and adapter parsers: US1-AS1 to US1-AS3, US1-AS5, US1-AS6, US6-AS4 and US6-AS6; a past instrument and an unresolved holding get no request (REQ-001, REQ-003, REQ-004, REQ-021).

**Checkpoint**: User Story 1 works on its own, and all tests pass.

---

## Phase 4: User Story 10 - Each provider finds its own symbol (Priority: P1)

**Goal**: symbols come from an ISIN search, stored once, and an override beats them.

**Independent Test**: contract tests on search recordings with one, none, several and other-exchange listings, then the use case with and without a `symbols` override.

- [X] T014 [P] [US10] Add the Twelve Data search in `md/twelvedata.py`: `search` builds `GET /symbol_search` with the ISIN, and `parse_search` keeps only listings whose `mic_code` and currency equal the instrument's. Recordings in `rec/twelvedata/{search-one,search-none,search-several,search-other-exchange,search-401}/`. Contract tests in `tests/contract/test_twelvedata.py` (US10-AS1, US10-AS3, US10-AS4, REQ-016a)
- [X] T015 [P] [US10] Add the EODHD search in `md/eodhd.py`: `GET /search/<ISIN>`, mapping exchange codes to MICs (`# not a setting`), and matching on MIC and currency. The listing's currency becomes `provider_symbols.listing_currency`. Recordings and contract tests as in T014, in `rec/eodhd/` and `tests/contract/test_eodhd.py` (US10-AS1, US10-AS3, US10-AS4, REQ-016a)
- [X] T016 [US10] Extend `update_market_data` in `application/market_data.py` so the symbol comes from the override, then the store, then a search.
  - A search takes one budget slot, follows the fetch order, and stores its result with `provider_symbols.origin`.
  - A failed search sets `symbol_not_found` or `ambiguous_symbol`, and is not repeated for `cache_ttl.reference_data_days` unless the overrides' hash changes (research R10).
  - Two overrides with different symbols for one instrument and provider give `ambiguous_symbol`.
  - Tests in `tests/unit/test_market_data_use_case.py`:
    - US10-AS1 to US10-AS5 and US10-AS7;
    - a stored symbol is used without a search;
    - removing the override falls back to the stored symbol;
    - the back-off and its reset (REQ-016a, REQ-016b, REQ-016c, SC-012).

- [X] T033 [US10] Fix what the first live import found, in `md/twelvedata.py` and `application/market_data.py` (spec edge cases "A session still open" and "A provider that names a market by its segment"):
  - the search and the price answer accept the Nasdaq segment codes `XNGS`, `XNMS` and `XNCM` as `XNAS`; a price answer from another market is `symbol_not_found`, and one without `meta.mic_code` is `invalid_response`;
  - the price request names the exchange (`exchange=NASDAQ` or `NYSE`) and asks for 2 rows;
  - `parse_latest` gets the newest date whose session has closed, not today, so a bar of a session still open is never stored; both price adapters take the newest row not after it;
  - recordings in `rec/twelvedata/` and `rec/demo/` changed to the new request; tests in `tests/contract/test_twelvedata.py` and `tests/unit/test_market_data_use_case.py`.
- [X] T032 [US10] TEST-FIRST: add `import --retry-failed` (spec REQ-016d, REQ-016e, US10-AS8, US10-AS9; contracts/cli.md):
  - `interfaces/cli/main.py`: the option on `import`, passed through `run_import` in `interfaces/composition.py` to `update_market_data` as `retry_failed: bool`, default `False`;
  - `application/market_data.py`: with `retry_failed`, `_is_backing_off` waits for nothing; the cache rule, the budget, the fetch order and stored or overridden symbols are unchanged;
  - `status`: a failure that is still waiting adds the line of contracts/cli.md with the day the wait ends;
  - tests first, and seen failing:
    - US10-AS8, including an override that changes only `exchange` or `type` (`tests/unit/test_market_data_use_case.py`);
    - US10-AS9: the failed search and the `not_found` price are sent, a price within the TTL is not, the budget and order hold, and the next run without the option waits again (`tests/integration/test_market_data_update.py`);
    - the option parsed and passed on, and the status line shown only for a waiting failure (`tests/unit/test_cli.py`, `tests/unit/test_market_data_status.py`);
  - `README.md`: the option, next to the `symbols` override.

- [X] T034 [US1] Route `XNYS` and `XNAS` to EODHD by default (spec US1, US1-AS1, US7-AS3, brd/05 terms check):
  - `config/providers.yaml`, `docs/brd/08-configuration.md` and `config/README.md`: `routing: {XNYS: eodhd, XNAS: eodhd, XCSE: eodhd, fallback: holdings_export}`;
  - `tests/unit/conftest.py` (`documented`): the same routing. Tests that rely on US going to Twelve Data by default either expect `eodhd` (US1-AS1, US7-AS3) or set the Twelve Data route themselves, so the Twelve Data adapter keeps its use-case and contract coverage;
  - the demo: `config/profiles/demo.yaml` gives the two US instruments `eodhd` symbols, with new recordings in `rec/demo/`, so the offline demo follows the default routing;
  - US1-AS3 now routes `XNYS` to `twelvedata` and expects Twelve Data;
  - `README.md` and `specs/012-prices-fx/quickstart.md`: US prices come from EODHD, and a Twelve Data key is only needed for a market routed to it.
- [X] T035 [US1] Add NYSE Arca (`ARCX`) and NYSE American (`XASE`) (spec US1-AS7, edge case "US exchanges at EODHD"):
  - `config/markets.yaml`, `docs/brd/08-configuration.md` and `config/README.md`: `exchange_calendars` gains `ARCX: XNYS` and `XASE: XNYS`;
  - `config/providers.yaml` and the same docs: `routing` gains `ARCX: eodhd` and `XASE: eodhd`;
  - `md/eodhd.py`: the `US` code stands for `XNYS`, `XNAS`, `ARCX` and `XASE`; contract tests in `tests/contract/test_eodhd.py` for an `ARCX` and an `XASE` instrument, and for two US listings in the instrument's currency giving `ambiguous_symbol`;
  - `tests/unit/conftest.py` (`documented`) and a use-case test for US1-AS7, with freshness on the NYSE calendar and `status` not listing the markets as missing;
  - `research_markets` gains `ARCX` and `XASE`, and `benchmark_per_market` gets `ARCX: null` and `XASE: null`, as spec 010 requires for a research market (spec edge case "Benchmarks of NYSE Arca and NYSE American").

- [X] T036 [US8] `health` shows a price provider's key as `not needed (no market is routed to <provider>)` when the key is empty and no market is routed to it (spec REQ-024a; amends `specs/006-health-compose-stack/contracts/health.md`). Code in `application/health.py`; tests in `tests/unit/test_health.py`, `test_cli.py` and `tests/integration/test_stack.py`; README health table.
- [X] T037 Fix the spec review findings of 2026-12-11. TEST-FIRST for each behaviour: write the test, see it fail, then fix.
  1. A target whose market the routed provider does not declare (`descriptor.markets`) is recorded `failed (symbol_not_found)` and the update goes on; never a `KeyError` that stops it (REQ-021). Use-case test with `ARCX: twelvedata` and a `symbols` override, plus a later `XCSE` target still fetched.
  2. With `--retry-failed`, a waiting failure that is not sent (budget used up) keeps its stored attempt and is only counted as `not fetched (rate_limit)`; a plain run the next day still waits (REQ-016d, REQ-016e). Correct `tests/integration/test_market_data_update.py` where it asserts the overwrite.
  3. A `not_found` price stores the overrides hash, and its wait ends when the `symbols` entries change or the instrument gains a `symbols` override for that provider (REQ-016d). The `status` hint stays.
  4. Start-up cost: the calendar-name check no longer imports the calendar library. `known()` uses a frozen set of the pinned library's calendar names, aliases included (`# not a setting: a library fact`), with a unit test that it equals `exchange_calendars.get_calendar_names(include_aliases=True)`. `load_settings` must not import pandas (test it); the timing tests in `tests/unit/test_database_startup.py` stay as they are.
  5. FX cache rule, close side: a rate retrieved at 13:00 UTC is fetched again at 15:30 UTC, after the ECB close and within the TTL (REQ-019).
  6. A market with no calendar takes yesterday, in the settings' time zone, as the newest date (edge case "A session still open").
  7. A price whose newest stored as-of date is older than its market's latest closed session is due, within the TTL too (REQ-019, edge case "Provider late after the close"); the same for FX rates against their calendar. Tests: a retrieval after the close that still gives the previous session is requested again at the next update; one that gives the latest session is not.
  8. Docs: `quickstart.md` test names and `--env-file .env`; `scripts/smoke_providers.py` docstring with `--env-file .env`, and the script runs each provider whose key is set, skipping the other with a note, instead of refusing; `research.md` R6 (routing, newest row not after the bound) and R16 and T026 (a DEBUG record `market_data_request`, not a span).

- [X] T038 Fix the re-review's minor points (2026-12-11):
  - a market the routed provider does not serve is `not fetched (no_source)`, and `status` reads `no_source: <provider> does not serve <MIC>, route <MIC> to another provider in providers.prices.routing` with no override hint (REQ-021, contracts/cli.md). Tests: `tests/unit/test_market_data_use_case.py`, `tests/unit/test_cli.py`;
  - REQ-019 uses the newest as-of date stored from the routed provider: `TargetInput.as_of_by_source` and `Target.routed_as_of`, filled by both stores. Tests: a newer `holdings_export` point leaves the late provider due (`test_market_data_use_case.py`); the store gives the date per source (`tests/integration/test_market_data_store.py`);
  - the no-calendar test runs at 23:30 UTC, so the settings' time zone decides the date;
  - docs: research R6 and R10, `data-model.md` (`overrides_hash`), `specs/006-health-compose-stack/data-model.md` (`not needed`), and the quickstart's demo run with both keys blanked.

**Checkpoint**: prices fetch with searched symbols, and all tests pass.

---

## Phase 5: User Story 2 - Daily FX rates (Priority: P1)

**Goal**: one daily rate from each configured currency to the base currency.

**Independent Test**: with default currencies and Frankfurter recordings, run the update and read back the stored rates.

- [X] T017 [P] [US2] Add `md/frankfurter.py` (research R6):
  - a descriptor;
  - `latest` builds `GET /latest?base=<CCY>&symbols=<base currency>`;
  - `parse_latest` parses JSON numbers as `Decimal` and refuses a wrong base, a missing quote, a rate that is not positive, and a future date.

  Recordings in `rec/frankfurter/{usd-ok,eur-ok,timeout,500-then-ok,malformed}/`. Contract tests in `tests/contract/test_frankfurter.py`: `6.8123` stays exactly `6.8123` (US2-AS3); no key is sent (REQ-005, REQ-027).
- [X] T018 [US2] Add the FX step to `update_market_data` in `application/market_data.py` (plan, "Update flow" step 2):
  - one request per currency in `portfolio.currencies` other than `portfolio.base_currency`;
  - due under `providers.fx_calendar` and the cache rule;
  - `FxRate.published_at` from the calendar close;
  - no pair `DKK→DKK`;
  - no inverted, crossed or re-dated rate;
  - FX failures do not stop prices.

  Tests in `tests/unit/test_market_data_use_case.py`: US2-AS1 and US6-AS7; an instrument currency outside `portfolio.currencies` fetches nothing (US2-AS2) (REQ-005, REQ-008, REQ-014).

**Checkpoint**: FX rates are stored, and all tests pass.

---

## Phase 6: User Story 3 - Know how fresh every value is (Priority: P1)

**Goal**: `status` shows date, source and freshness per instrument and per pair.

**Independent Test**: with a frozen clock and stored points of known dates, run `status` and compare the freshness column.

- [X] T019 [US3] TEST-FIRST: implement `market_data_status` in `application/market_data.py`, and carry `MarketDataStatus` on `StatusReport` in `application/status.py`.
  - One row per held, benchmark and watchlist instrument, with current value, source, freshness from the calendar closes, and the last attempt when it was `failed` or `not fetched`.
  - The FX pairs judged against `providers.fx_calendar`.
  - Lists of benchmarks not chosen, currencies without a configured rate, and missing API keys.
  - No fetching.

  Tests in `tests/unit/test_market_data_use_case.py`: US3-AS1 to US3-AS5 and US3-AS7 through the status rows; a stale value is never shown as current; `missing`; an empty database (REQ-013, REQ-014, REQ-025).
- [X] T020 [US3] Print the `Market data` section of contracts/cli.md "`status`" in `interfaces/cli/main.py`, and wire `read_status` in `interfaces/composition.py`. Tests in `tests/unit/test_cli.py`:
  - each row form, the override hint for `symbol_not_found` and `not_found`, the `no_source` text, `Benchmarks not chosen`, `Currencies without a configured rate` and `Missing API keys`;
  - headings left out when empty, and `none yet` (REQ-025).

**Checkpoint**: `status` shows market data, and all tests pass.

---

## Phase 7: User Story 4 - Stay within free rate limits, across commands (Priority: P1)

**Goal**: limits hold across runs, and leftovers are reported in priority order.

**Independent Test**: frozen clock, a small test limit, more targets than the limit, two runs.

- [X] T021 [US4] TEST-FIRST: connect `RequestBudget` to `update_market_data` in `application/market_data.py`:
  - a full day window, or an earlier 429, marks every remaining target of that provider `not_fetched (rate_limit)`;
  - a full second or minute window sleeps until `next_window` through the `Sleeper`;
  - windows are pruned at the start.

  Tests in `tests/integration/test_market_data_update.py`, with PostgreSQL, replay, override symbols and `eodhd.rate_limit` set to `{requests: 3, per: day}`:
  - US4-AS1 and US4-AS2;
  - the next UTC day (US4-AS3);
  - rotation over three days (US4-AS4);
  - `{requests: 10, per: minute}` with 12 targets (US4-AS5);
  - a 429 mid-run (US6-AS3) (REQ-017, REQ-018, SC-004).

**Checkpoint**: limits hold across runs, and all tests pass.

---

## Phase 8: User Story 5 - Do not fetch what is already known (Priority: P1)

**Goal**: no repeat fetch within the TTL unless a newer close is due, and no duplicate rows.

**Independent Test**: frozen clock, run, advance within and across the TTL and a close, and count requests and rows.

- [X] T022 [US5] TEST-FIRST: apply the cache rule in `update_market_data` in `application/market_data.py` (research R10): not due when retrieved within `cache_ttl.prices_hours` and no close since; `not_found` waits `reference_data_days`; a same-value answer saves `unchanged` with a new `fetch_attempts.retrieved_at`. Tests in `tests/integration/test_market_data_update.py`: US5-AS1 to US5-AS7; a weekend run sends nothing (Edge Cases); a second update stores 0 rows and sends 0 requests (SC-005) (REQ-010, REQ-019)

**Checkpoint**: reruns are free and idempotent, and all tests pass.

---

## Phase 9: User Story 6 - Fail visibly, never invent (Priority: P1)

**Goal**: every failure kind leaves an explicit state and no value, and the rest of the update goes on.

**Independent Test**: the use case on replay folders that time out, answer 429, 500, 401 or 404, or send a malformed body or an empty result.

- [X] T023 [US6] TEST-FIRST: an end-to-end failure matrix in `tests/integration/test_market_data_update.py`. For each failure recording of T011, T012 and T017, mixed with healthy targets, check that:
  - the failed target has the right state and reason;
  - nothing is stored for it;
  - the stored earlier value keeps its date and shows `stale` with `last attempt failed` (US3-AS5);
  - the healthy targets are fetched.

  This covers US6-AS1, US6-AS2, US6-AS4, US6-AS5, US6-AS7 and SC-006. Fix any gap in `application/market_data.py` (REQ-012, REQ-020, REQ-021).

**Checkpoint**: all failure kinds are visible, and all tests pass.

---

## Phase 10: User Story 7 - Benchmarks and the watchlist are fetched like holdings (Priority: P2)

**Goal**: set benchmarks and watchlist instruments get prices after holdings.

**Independent Test**: run the update with benchmarks set and unset, and a synthetic watchlist.

- [X] T024 [US7] Extend `build_targets` in `application/market_data.py` with benchmarks (from the stored benchmark rows) and watchlist instruments, in their groups. An instrument held and on the watchlist is one `holding` target. An unheld XETR watchlist instrument gets `not_fetched (no_source)`. Tests in `tests/unit/test_market_data_use_case.py`: US7-AS1 to US7-AS5 (REQ-022, REQ-023, SC-008)

**Checkpoint**: benchmarks and the watchlist are fetched, and all tests pass.

---

## Phase 11: User Story 8 - The update runs from `import` (Priority: P2)

**Goal**: `import` runs the update after resolution, under its lock, and reports it.

**Independent Test**: `import` end to end on the demo portfolio with replay recordings and a frozen clock.

- [X] T025 [US8] Run `update_market_data` in `run_import` in `interfaces/composition.py`, after `resolve_instruments` inside the import lock, also with an empty folder.
  - `run_import` takes an optional `ProviderTransport` and `Sleeper`. The defaults are `HttpProviderTransport` and real sleep.
  - Carry `MarketDataSummary` and `market_data_failed` on `ImportSummary` in `application/importing.py`.
  - Print the `Market data:` lines of contracts/cli.md "`import`" in `interfaces/cli/main.py`.
  - A whole-update failure prints `Market data could not be updated.`, is logged by type only, and leaves the exit code unchanged.
  - Add synthetic demo recordings under `rec/demo/` for the demo portfolio's instruments, with symbols set through the demo profile's overrides.
  - Tests in `tests/unit/test_cli.py` (each line form) and `tests/integration/test_market_data_import.py`: US8-AS1 and US8-AS2, US6-AS8 and SC-009 (REQ-024).
- [X] T026 [US8] TEST-FIRST: privacy tests in `tests/unit/test_market_data_privacy.py` and `tests/unit/test_log_fields.py`.
  - Seed a distinctive ISIN, name, symbol, price, request path and fake key.
  - Run an update, a failed update and a settings error.
  - Check every log record, every span, and the `SettingsError` text: none of the seeded values appears, and the fields of `market_data_updated` and of the per-request DEBUG record `market_data_request` are only provider, attempt, outcome, reason, counts and durations.
  - The per-request record is written by the request observer (`infrastructure/market_data/observer.py`), not a span, because the application layer may not import the tracing library.
  - Covers US8-AS3 and SC-011 (REQ-026).

**Checkpoint**: `import` fetches market data end to end, and all tests pass.

---

## Phase 12: User Story 9 - Record the provider terms and coverage check (Priority: P2)

**Goal**: a manual live smoke test per price provider, and its results in brd/05.

**Independent Test**: the script refuses without `--live` or keys, and CI never runs it.

- [X] T027 [US9] Add `scripts/smoke_providers.py` (research R14):
  - it refuses to run without `--live` and without each provider's key, naming the setting;
  - it uses a fixed list of public listings in the script, never read from settings;
  - it calls the real `HttpProviderTransport` and the adapters' own parsers;
  - it reports per provider: parse status, the listing per market, whether volume is present, whether `adjust=none` is accepted, adjusted closes, and the history depth from one full-history request;
  - it prints a Markdown block for brd/05.

  Tests in `tests/unit/test_smoke_script.py`, run without network: refusal without `--live`; refusal without keys; the listings are constants; the Markdown block is built from canned results. Covers US9-AS1 (shape) and US9-AS2 (REQ-028, SC-007).
- [X] T028 [US9] MAINTAINER, by hand, with their own keys:
  - read each shortlisted provider's terms;
  - run `uv run python scripts/smoke_providers.py --live`;
  - update `docs/brd/05-data-sources.md`: terms read (date, what they allow) per shortlisted provider; Copenhagen coverage, adjusted prices, volume and history depth for Twelve Data and EODHD; news and announcements kept "to verify in Phase 3";
  - confirm or correct the rate limits in `config/providers.yaml` and brd/08.

  Verify: brd/05 has every item and no holding or watchlist entry. Covers US9-AS3, US9-AS4, REQ-029 and SC-010. The slice is not done until this is done (phase open question 4).

---

## Phase 13: Polish

- [X] T029 [P] Update the documentation:
  - `docs/brd/08-configuration.md`: `providers.fx_calendar`, `symbols` on overrides, calendar names checked, settings version 9;
  - `docs/architecture/domain-model.md`: `PricePoint`, `FxRate`, `FetchAttempt`, `ProviderSymbol`, `RequestWindow`;
  - `docs/architecture/test-strategy.md`: live smoke tests as a script outside pytest, and recording scenario folders;
  - `README.md`: provider keys in `.env`, the `Market data` section of `status`, the `symbols` override.
- [X] T030 Run every check listed in `CLAUDE.md` (ruff check, ruff format --check, mypy, lint-imports, `scripts/check_broker_signatures.py`, `pytest -n auto` without the stack, image and compose tests), and fix what fails.
- [X] T031 Run the `quickstart.md` validation: the automated table and the offline demo run.

---

## Dependencies & Execution Order

- **Setup (T001)** comes before everything.
- **Foundational**:
  - T002, T003, T005, T007, T008 and T010 can run in parallel after T001.
  - T004 needs T003.
  - T006 needs T005 and T002.
  - T009 needs T007's port (the in-memory fake is enough) and T008's `TransportFailed`.
- **US1**: T011 and T012 run in parallel after T009. T013 needs T006, T009, T011 and T012.
- **US10**: T014 and T015 run in parallel after T011 and T012. T016 needs T013, T014 and T015. T033 needs T016. T034 needs T033. T035 needs T034. T036 needs T034. T037 needs T035. T038 needs T037. T032 needs T016, T020, T022 and T025, and is done before T030 is run again.
- **US2**: T017 can start after T009. T018 needs T013 and T017.
- **US3**: T019 needs T003, T006 and T013. T020 needs T019.
- **US4 (T021), US5 (T022) and US6 (T023)** need T016 and T018. Run them in this order, because they share `test_market_data_update.py` and the use case.
- **US7**: T024 needs T013.
- **US8**: T025 needs T018, T020, T021 and T024. T026 needs T025.
- **US9**: T027 needs T011, T012 and T017. T028 needs T027 and the maintainer's keys.
- **Polish**: T029 after the story phases, then T030, then T031.
- Within a task, its tests pass before the next task starts. Do not tick T028 for the maintainer.

### Parallel examples

```text
After T001:  T002 | T003 | T005 | T007 | T008 | T010
After T009:  T011 | T012 | T017
After T013:  T014 | T015 | T024
```

## Implementation Strategy

1. **MVP**: Setup, Foundational and US1 (T001 to T013). Held instruments get prices with override symbols, and the store, budget and retries are proven.
2. **Then**: US10 (symbols), US2 (FX) and US3 (status). The product is useful from here.
3. **Then**: US4 to US6 harden the budget, the cache and failures, US7 widens the targets, and US8 connects `import`.
4. **Last**: US9's script, then the maintainer's live run and brd/05, then Polish.

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1, US1-AS2, US1-AS3, US1-AS6 (REQ-003, REQ-004, REQ-022) | T013, T034 |
| REQ-024a (`health` key lines) | T036 | tests/unit/test_health.py, test_cli.py |
| Review findings: REQ-021 coverage, REQ-016d/e, REQ-019 (FX close side and a late provider), edge cases "A session still open" (no calendar), "Clock behind the provider" and "Provider late after the close", start-up cost (research R3) | T037 | tests/unit/test_market_data_use_case.py, tests/integration/test_market_data_update.py, tests/unit/test_calendars.py, test_calendar_check.py |
| US1-AS7, edge case "US exchanges at EODHD" | T035 | tests/contract/test_eodhd.py, tests/unit/test_market_data_use_case.py | tests/unit/test_market_data_use_case.py |
| US1-AS4 (REQ-003) | T004 | tests/unit/test_settings.py |
| US1-AS5 (REQ-012) | T011, T012, T013 | tests/contract/test_twelvedata.py, test_eodhd.py, tests/unit/test_market_data_use_case.py |
| US2-AS1, US2-AS2 (REQ-005) | T018 | tests/unit/test_market_data_use_case.py |
| US2-AS3 (REQ-009) | T006, T017 | tests/integration/test_market_data_store.py, tests/contract/test_frankfurter.py |
| US3-AS1 to US3-AS4 (REQ-013) | T002, T003, T019 | tests/unit/test_market_data_rules.py, test_calendars.py, test_market_data_use_case.py |
| US3-AS5 (REQ-011, REQ-025) | T019, T023 | tests/unit/test_market_data_use_case.py, tests/integration/test_market_data_update.py |
| US3-AS6 (REQ-015) | T004 | tests/unit/test_settings_loader.py |
| US3-AS7 (REQ-014) | T003, T018, T019 | tests/unit/test_calendars.py, test_market_data_use_case.py |
| US3-AS8 (REQ-014) | T004 | tests/unit/test_settings_loader.py |
| US4-AS1 to US4-AS5 (REQ-017, REQ-018) | T021 | tests/integration/test_market_data_update.py |
| US4-AS4 order (REQ-017) | T002 | tests/unit/test_market_data_rules.py, test_market_data_property.py |
| US4-AS6 (REQ-016) | T009 | tests/unit/test_retries.py |
| US4-AS7 (REQ-016) | T007 | tests/integration/test_market_data_store.py |
| US5-AS1 to US5-AS3 (REQ-019) | T002, T022 | tests/unit/test_market_data_rules.py, tests/integration/test_market_data_update.py |
| US5-AS4, US5-AS6, US5-AS7 (REQ-010) | T022 | tests/integration/test_market_data_update.py |
| US5-AS5 (REQ-010, REQ-011) | T002, T006 | tests/unit/test_market_data_rules.py, tests/integration/test_market_data_store.py |
| US6-AS1, US6-AS2, US6-AS3, US6-AS5 (REQ-020) | T009, T021, T023 | tests/unit/test_retries.py, tests/integration/test_market_data_update.py |
| US6-AS4 (REQ-012) | T011, T012, T013, T023 | contract tests, tests/unit/test_market_data_use_case.py |
| US6-AS6 (REQ-021) | T013, T020 | tests/unit/test_market_data_use_case.py, test_cli.py |
| US6-AS7 (REQ-011) | T018, T023 | tests/unit/test_market_data_use_case.py, tests/integration/test_market_data_update.py |
| US6-AS8 (REQ-024) | T025 | tests/integration/test_market_data_import.py |
| US7-AS1 to US7-AS5 (REQ-022, REQ-023) | T024 | tests/unit/test_market_data_use_case.py |
| US8-AS1, US8-AS2 (REQ-024) | T025 | tests/integration/test_market_data_import.py, tests/unit/test_cli.py |
| US8-AS3 (REQ-026) | T008, T026 | tests/unit/test_http_transport.py, test_market_data_privacy.py |
| US9-AS1, US9-AS2 (REQ-028) | T027 | tests/unit/test_smoke_script.py |
| US9-AS3, US9-AS4 (REQ-029) | T028 | verify: brd/05 holds terms and coverage per provider and no holding or watchlist entry |
| US10-AS1, US10-AS3, US10-AS4 (REQ-016a) | T014, T015, T016 | contract tests, tests/unit/test_market_data_use_case.py |
| US10-AS2, US10-AS5, US10-AS7 (REQ-016b, REQ-016c) | T016 | tests/unit/test_market_data_use_case.py |
| US10-AS6 (REQ-016b) | T004 | tests/unit/test_settings.py |
| US10-AS8, US10-AS9 (REQ-016d, REQ-016e) | T032 | tests/unit/test_market_data_use_case.py, tests/integration/test_market_data_update.py, tests/unit/test_cli.py, test_market_data_status.py |
| Edge cases "A session still open" and "A provider that names a market by its segment" | T033 | tests/contract/test_twelvedata.py, tests/unit/test_market_data_use_case.py |
| REQ-001 (ports, descriptors) | T003, T006, T007, T011, T012, T017 | contract tests; `uv run lint-imports` |
| REQ-002 (official APIs via the transport) | T008, T011, T012, T017 | tests/unit/test_http_transport.py, contract tests |
| REQ-006 (request contents) | T008, T011 | tests/unit/test_http_transport.py, tests/contract/test_twelvedata.py |
| REQ-007, REQ-008 (fields stored) | T005, T006, T018 | tests/integration/test_market_data_store.py |
| REQ-027 (contract tests) | T010, T011, T012, T014, T015, T017 | tests/contract/, tests/unit/test_recordings.py |
| SC-001 (layers) | T001, T030 | verify: `uv run lint-imports` passes |
| SC-002 to SC-012 | see the rows above | as above |
