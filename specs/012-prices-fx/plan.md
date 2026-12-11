# Implementation Plan: Prices and FX

**Branch**: `feat/spec-012-prices-fx` | **Date**: 2026-12-11 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/012-prices-fx/spec.md`

## Summary

Add the domain rules for market data to `domain` as plain values and pure functions:

- freshness from session closes;
- whether a newer close is due;
- the fetch order;
- the current value.

In `application`, add the provider ports and one use case, `update_market_data`, which builds targets for held, benchmark and watchlist instruments and processes them one provider at a time. Each request goes through a shared retry helper that takes a slot from a budget stored in PostgreSQL first, so rate limits hold across commands.

Three adapters in `infrastructure/market_data/` turn requests and responses into values: Twelve Data and EODHD (each with an ISIN symbol search) and Frankfurter. They are sent by a new `httpx` transport that adds keys, or replayed from recordings in tests. Calendars come from `exchange-calendars` behind a port, plus a small ECB calendar of our own for FX.

Migration `0004` adds append-only `price_points` and `fx_rates`, plus `fetch_attempts`, `provider_symbols` and `request_windows`. `import` runs the update after instrument resolution. `status` gains a `Market data` section.

Settings version 9 adds `providers.fx_calendar` and the `symbols` field on overrides. A manual script runs the live smoke tests that feed brd/05.

The reasons are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv`

**Primary Dependencies**: Pydantic 2, SQLAlchemy 2 Core, Alembic, psycopg 3 (existing). New: `httpx` (pinned; infrastructure only, already named in the import contracts) and `exchange-calendars` 4.13.x (pinned; pulls in pandas and numpy; lazy import; R3)

**Storage**: PostgreSQL 16, migration `0004_market_data` with five tables ([data-model.md](data-model.md)). Earlier tables are unchanged

**Testing**: pytest.
- Unit tests on the pure rules, test-first.
- Contract tests per adapter on synthetic recordings through `ReplayProviderTransport`, with the network guard on.
- Integration tests of the use case, store and budget against the PostgreSQL container (NFR-055), with `FrozenClock` and a sleeper that never sleeps.
- A Hypothesis property test on `fetch_order` and the budget.

**Target Platform**: Windows 11 locally, `ubuntu-24.04` in CI

**Project Type**: CLI application, single package

**Performance Goals**: none in the spec. An update with everything already current sends 0 requests and makes a few database reads. `status` adds one query per table

**Constraints**:
- No instrument identifier, symbol, price, address or key in logs or spans.
- No float on the way from response to database.
- No value invented, carried forward, inverted or crossed.
- Free-tier limits are never exceeded.

**Scale/Scope**: 5 pure functions, 6 ports, 1 use case and 1 status function, 3 adapters, 1 transport, 1 calendar adapter, 5 tables, 2 settings changes, 2 command outputs, 1 script

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. Prices and rates are stored exactly as received (`Decimal`, R6). No rate is computed; freshness and ordering are pure code. No model is involved |
| II. Tested behaviour | Pass. Every scenario maps to a test below. Freshness, budget, order, cache, store-once, never-invent and log privacy are test-first |
| III. Private by default | Pass. Keys stay in `.env` and are added only by the real transport, so they never reach recordings, logs or error messages (R2). Logs and spans carry counts (R16). Recordings and the smoke script use made-up or public listings |
| IV. Configuration over constants | Pass. Limits, TTLs, retries, timeouts, routing and calendars are settings. Base addresses, endpoint paths, the EODHD exchange-code map, backoff steps, the 10-day look-back and the 2-day pruning are provider facts or technical constants marked `# not a setting` |
| V. Layered modular monolith | Pass. Rules in `domain`, ports and use case in `application`, `httpx` and the calendar library only in `infrastructure`, wiring in `composition.py` (R1) |
| VI. Evidence with provenance | Pass. Source, retrieval time, as-of date and publication time are stored; corrections are kept beside earlier values; missing, stale, failed and not-fetched values are visible (R11) |
| VII. Untrusted input | Pass. Responses are parsed into typed values, extra fields are ignored, and text from them is never logged or acted on |
| VIII. Bounded and idempotent | Pass. Timeouts, bounded retries with backoff, stored rate windows, unique keys with `on conflict do nothing`, and the cache rule (R7, R8, R10) |
| IX. One slice at a time | Pass. No backfill, no indicators, no valuation, no provider reference data, no update-step gap tracking |

ADR-0003, ADR-0005, ADR-0006, ADR-0013 and ADR-0018 are followed as written. No ADR is contradicted. The two dependencies sit behind ports and need no ADR (R2, R3).

## Design

### Parts

| File | Responsibility |
| --- | --- |
| `domain/market_data.py` (new) | Values and pure functions in [data-model.md](data-model.md) |
| `application/market_data.py` (new) | Ports, `send_with_retries`, `build_targets`, `update_market_data(...) -> MarketDataSummary`, `market_data_status(...) -> MarketDataStatus` |
| `application/transport.py` | `TransportFailed` (connection error, no address in its message) |
| `application/settings_models.py` | `ProvidersSettings.fx_calendar`; `InstrumentOverride.symbols` and its checks; conflicting symbols |
| `application/settings.py` | `SETTINGS_VERSION = 9` |
| `application/status.py` | `StatusReport` carries `MarketDataStatus` |
| `application/importing.py` | `ImportSummary` carries `MarketDataSummary` and `market_data_failed` |
| `application/log_fields.py` | Event `market_data_updated`, its counts and durations (R16) |
| `infrastructure/market_data/http.py` (new) | `HttpProviderTransport`: base addresses, keys, timeout, error mapping, quiet `httpx` loggers (R2) |
| `infrastructure/market_data/twelvedata.py`, `eodhd.py`, `frankfurter.py` (new) | Request builders and parsers with descriptors (R6) |
| `infrastructure/market_data/calendars.py` (new) | `ExchangeCalendars` (lazy library import) and the `ECB` calendar (R3, R4) |
| `infrastructure/database/market_data.py` (new) | `PostgresMarketDataStore`, `PostgresRequestBudget` (R8, R11) |
| `infrastructure/database/tables.py` | The five tables |
| `infrastructure/database/migrations/versions/0004_market_data.py` (new) | Tables, unique keys, checks, append-only trigger |
| `interfaces/composition.py` | Calendar name check in `load_settings` (R13); `run_import` runs the update after resolution under the lock; `read_status` adds the section; chooses the real or replay transport |
| `interfaces/cli/main.py` | The `Market data:` lines of `import` and the `Market data` section of `status` ([contracts/cli.md](contracts/cli.md)) |
| `config/providers.yaml`, `config/instrument_overrides.yaml` | `fx_calendar: ECB`; a commented `symbols` example |
| `scripts/smoke_providers.py` (new) | Live smoke tests and the brd/05 block (R14) |
| `tests/fixtures/synthetic/recordings/providers/<adapter>/<scenario>/` (new) | Synthetic recordings (R15) |

### Update flow (`update_market_data`)

1. Prune old request windows. Build targets from the store and settings (R9). Benchmarks set to `null` and currencies outside `portfolio.currencies` are only counted for `status`.
2. **FX**: for each currency in `portfolio.currencies` other than the base currency, if the pair is due under `providers.fx_calendar` (R10), send the request through `send_with_retries`, parse it, and store the rate (or nothing if unchanged). Save the attempt.
3. **Prices**: put the targets in `fetch_order`, then group them by routed source.
   - `holdings_export`: read the price from the latest snapshot holding the instrument; insert it; record `fetched`, `unchanged` or `no_source`.
   - **Providers**: with no key, mark all targets `not_fetched (no_api_key)`. Otherwise, for each target in order:
     - not due: `unchanged`;
     - symbol from the override, from the store, or found by search (one budget slot); a failed search sets `failed` with its reason;
     - price request (one slot per attempt);
     - currency check (`currency_mismatch`);
     - insert the point; save the attempt.

     When the day budget is full or a 429 has arrived, the rest are `not_fetched (rate_limit)`. When a second or minute window is full, wait for the next one.
4. Log `market_data_updated` with counts. Return the summary.

### Test design

| File | Covers |
| --- | --- |
| `tests/unit/test_market_data_rules.py` (new) | `freshness` (US3.1 to US3.4, as-of not a session), `newer_close_due` (US5.1 to US5.3), `fetch_order` (US4.1, US4.4, US7.5), `current_value` (US5.5, routing change edge case), `same_value`. Test-first |
| `tests/unit/test_market_data_property.py` (new) | Hypothesis: the order is total and stable; holdings always come before benchmarks and the watchlist; with any budget, the targets fetched are a prefix of the order within each provider |
| `tests/unit/test_calendars.py` (new) | ECB calendar: Easter 2026 and 2027, 1 May, Christmas, weekends, 16:00 Berlin close in summer and winter time; library calendars: XCSE 24 and 31 December closed (US3.3), XNYS and XCSE close times (US3.4); `known` |
| `tests/unit/test_retries.py` (new) | `send_with_retries` with a fake transport, budget and sleeper: timeouts (US6.1), 500 then 200 (US6.2), 429 (US6.3), 401, 403, 404 and other 4xx not retried (US6.5), each attempt takes a slot (US4.6), the waits grow and are capped. Test-first |
| `tests/unit/test_market_data_use_case.py` (new) | The use case with in-memory store and budget: routing and the `holdings_export` source (US1.1 to US1.3, US1.6), no key (US6.6), FX failure does not stop prices (US6.7), invalid responses (US6.4), currency mismatch (US1.5), benchmarks and the watchlist (US7.1 to US7.5), symbols (US10.1 to US10.7), failed-search back-off (R10), and the status rows and labels. Test-first for never-invent |
| `tests/contract/test_twelvedata.py`, `test_eodhd.py`, `test_frankfurter.py` (new) | Each adapter through `ReplayProviderTransport` on its scenario folders: valid answer, search with one, none, several and other-exchange listings, timeout, 429, 500, 401, 404, malformed body, empty result, future date, other currency. Frankfurter: exact `Decimal` (US2.3), one request per pair, no `DKK→DKK` (US2.1). Requests carry no key and only allowed parameters (REQ-006) |
| `tests/unit/test_http_transport.py` (new) | Key added per provider, timeout mapped, no address or key in error text, `httpx` loggers quiet. Uses a local `httpx.MockTransport`, no network |
| `tests/unit/test_settings.py`, `test_settings_loader.py` | `fx_calendar` default and unknown name (US3.8); unknown calendar in `exchange_calendars` (US3.6); `symbols` valid, unknown provider, empty, invalid, alone (US10.6); version 9 and `config show` |
| `tests/unit/test_recordings.py` | Every leaf folder of fixtures loads with its kind's client (R15) |
| `tests/unit/test_cli.py` | The `import` lines and the `status` section from the contract, including empty data, `none yet`, missing keys, and hints |
| `tests/unit/test_market_data_privacy.py`, `test_log_fields.py` | Seeded ISIN, symbol, price, path and fake key appear in no log record or span after an update and a failed update (US8.3, SC-011). Test-first |
| `tests/integration/test_market_data_store.py` (new) | Migration `0004` on `0003`; round trip with exact decimals (US2.3); unique keys; append-only trigger; correction stored beside the old value (US5.5); attempts upsert; budget `take` is atomic under two connections (US4.7), `exhaust`, `prune` |
| `tests/integration/test_market_data_update.py` (new) | The use case on PostgreSQL with replay and a frozen clock: rate limit across two runs and the next UTC day (US4.1 to US4.3), rotation (US4.4), per-minute wait (US4.5), cache and idempotency (US5.1 to US5.7, SC-005) |
| `tests/integration/test_market_data_import.py` (new) | `import` then `status` on the demo portfolio with replay recordings: FX then prices, summary lines, empty folder still updates (US8.1, US8.2, SC-009), exit code unchanged on failures (US6.8) |

- Planted values are distinctive, as in earlier specs, and the privacy tests search logs, spans and settings error messages for them.
- Recordings are hand-written and synthetic, with made-up instruments with valid check digits and made-up symbols. No key appears in them, which the existing `test_no_fixture_holds_a_fake_secret` checks.

### Documentation

| File | Change |
| --- | --- |
| `docs/brd/05-data-sources.md` | After the maintainer's smoke run: terms read (date, what they allow) for each shortlisted provider; Copenhagen coverage, adjusted prices, volume and history depth for Twelve Data and EODHD; rate limits confirmed; news and announcements still "to verify in Phase 3" (REQ-029) |
| `docs/brd/08-configuration.md` | `providers.fx_calendar`; `symbols` on overrides; calendar names checked; settings version 9; any rate limit corrected by the terms check |
| `docs/architecture/domain-model.md` | `PricePoint`, `FxRate` and the new entities ([data-model.md](data-model.md)) |
| `docs/architecture/test-strategy.md` | Live provider smoke tests are a script outside pytest (R14); the layout of recording scenario folders (R15) |
| `docs/architecture/recordings.md` | Fixtures may sit in scenario sub-folders, each loaded on its own |
| `README.md` | Provider keys in `.env`, what `Market data` in `status` means, the `symbols` override |
| `docs/phases/phase-02-data-foundation.md` | Status column only, per the workflow |

## Project Structure

### Documentation (this feature)

```text
specs/012-prices-fx/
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
├── domain/market_data.py
├── application/
│   ├── market_data.py
│   ├── transport.py            (TransportFailed)
│   ├── settings_models.py      (fx_calendar, symbols)
│   ├── settings.py             (version 9)
│   ├── status.py, importing.py, log_fields.py
├── infrastructure/
│   ├── market_data/{__init__,http,twelvedata,eodhd,frankfurter,calendars}.py
│   └── database/{market_data.py, tables.py, migrations/versions/0004_market_data.py}
└── interfaces/{composition.py, cli/main.py}

scripts/smoke_providers.py

tests/
├── unit/        test_market_data_rules.py, test_market_data_property.py, test_calendars.py,
│                test_retries.py, test_market_data_use_case.py, test_http_transport.py,
│                test_market_data_privacy.py (+ changes to settings, recordings, cli, log tests)
├── contract/    test_twelvedata.py, test_eodhd.py, test_frankfurter.py
├── integration/ test_market_data_store.py, test_market_data_update.py, test_market_data_import.py
└── fixtures/synthetic/recordings/providers/{twelvedata,eodhd,frankfurter}/<scenario>/
```

**Structure Decision**: the existing single-package layered layout. Market data gets its own module in each layer, as instruments did in spec 010.

## Open point for `/speckit-tasks`

The estimate is 26 to 28 tasks with EODHD, and about 22 without it (R17). The phase file moves the EODHD adapter and the Copenhagen coverage check to the start of slice 5 when a slice needs more than 25 tasks. The maintainer chooses when the tasks are generated. Moving them changes the spec (EODHD scenarios, the `XCSE` routing default), which would then go back to Draft.

## Complexity Tracking

No constitution violations.
