# Implementation Plan: Price provider fallback chain

**Branch**: `feat/spec-028-price-provider-fallback` | **Date**: 2026-12-20 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/028-price-provider-fallback/spec.md`

## Summary

A Massive adapter joins the two price adapters behind the existing `PriceProvider` port, and `providers.prices.routing` becomes an ordered list per market. One pure domain function, `next_provider`, answers "which provider of this instrument's list do I ask now?" from each provider's remaining budget and the time still allowed for waiting; the update, the history and the status all read their routing through the helpers beside it. The fetch loop moves from "all targets of one source, then the next source" to "targets in the global fetch order (holdings, benchmarks, watchlist), each served by the first provider that can", so holdings win a binding limit whichever provider they end up on. A run-wide `WaitAllowance` (new setting `providers.prices.max_wait_seconds`, default 300) caps the time spent waiting for per-minute and per-second windows; spec 012 already waits for one window, unbounded. No table, column or migration is added: attempts and request counts are already keyed by provider name.

**Findings that shaped the plan** ([research.md](research.md)):
1. Spec 012/013 already adjust volume in code for providers whose volume is raw (`volume_split_adjusted=False`), and already store a split list per provider. Massive needs a descriptor and a test, not new machinery (R2).
2. `Target.source` is read by history, indicators, structure and status. The plan keeps it, but as the provider that *served* the target, set after the fetch step, so none of those modules change (R3).
3. Massive bar times are 00:00–12:00 UTC on the session day; the session date is the UTC date, and any other hour is rejected (R5). This corrects the spec's "midnight New York" wording.

## Technical Context

**Language/Version**: Python 3.13, `uv`

**Primary Dependencies**: none new. `httpx`, `sqlalchemy`, `pydantic` as now

**Storage**: PostgreSQL, **no migration**. `fetch_attempts` and the request-count table are keyed by provider name; `price_points.source` and the bar tables hold free text names (research R7)

**Testing**: pytest. Pure rules test-first. Massive contract tests on made-up recordings with the network guard on. Update tests on the replay transport, a fake budget and a fake clock. No test reaches Massive; `scripts/smoke_providers.py --live` is run by the maintainer

**Target Platform**: the maintainer's Windows 11 host; `ubuntu-24.04` in CI

**Project Type**: CLI application, single project

**Performance Goals**: none. A run is bounded by the persisted limits, `max_retries`, the timeouts and `max_wait_seconds` (plus request times)

**Constraints**: the key appears nowhere; no more requests in a window than the limit; no wait past the cap; nothing invented or carried forward; routing and the next-provider rule each defined once

**Scale/Scope**: 1 domain module, 6 application modules touched, 3 infrastructure modules (1 new), 3 settings, 1 script change, about 7 test files and 9 recordings

**Unresolved facts**: none that block design. Whether the free plan serves `adjusted=false` bars, splits, CUSIP lookup and the 2-year window was checked on 2026-12-19 and 2026-12-20 (brd/05). The maintainer's own smoke run after the adapter exists is the last check.

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. Prices are `Decimal` from the response text; the next-provider rule and split adjustment are pure code; no model is called |
| II. Tested behaviour | Pass. Every scenario has a test below. Test-first: `next_provider`, the wait allowance, the fetch order across providers, fallback reasons, the date rule, CUSIP derivation, the split-and-volume adjustment, and the refusal of the old routing form |
| III. Private by default | Pass. A request carries a public ticker or CUSIP, a date range and the key; never a quantity, account or name. The key is environment-only and masked. Recordings are made up |
| IV. Configuration over constants | Pass. Routing, the Massive limit, timeout, retries and the wait cap are settings. Provider facts (address, key parameter, CUSIP rule, hours rule) carry `# not a setting:` |
| V. Layered modular monolith | Pass. `application` imports no provider name or field; `infrastructure/market_data/massive.py` holds them and the registry is the only importer. The decision lives in `domain` |
| VI. Evidence with provenance | Pass. Each price keeps its own source, even after a fallback; a fallback leaves the earlier provider's attempt with its reason. Nothing is filled in |
| VII. Untrusted input | Pass. Responses are parsed strictly as data; `next_url` is never followed |
| VIII. Bounded and idempotent | Pass. Limits, timeouts and retries as now plus the wait cap; a rerun stores nothing twice (spec 012 unique keys) |
| IX. One slice at a time | Pass. No new command, FX, filings, news or model call |

ADR-0006 (free, replaceable data) is followed: one adapter and one settings entry. ADR-0013 (point-in-time) is followed: raw bars are stored as given. No ADR is contradicted, and none is needed: the routing form changes, the architecture does not.

## Design

### Parts

| File | Change |
| --- | --- |
| `domain/price_routing.py` (new) | `Availability`, `Choice`, `next_provider`, `current_source`, `fallback_reasons` ([data-model.md](data-model.md)). Pure |
| `domain/market_data.py` | `Target` gains `routes`, `as_of_by_source`, `symbol_overrides`, `override_conflicts`; `source` becomes "the provider that served, or would" and `routed_as_of`, `symbol_override`, `override_conflict` are replaced by lookups on those. `fetch_order` is unchanged |
| `application/settings_models.py`, `settings.py`, `config/providers.yaml`, `.env.example`, `config/README.md` | `PriceProviderName` gains `massive`; `routing` becomes `dict[RoutingKey, list[...]]` with a validator for the rules and a refusal message for the old form; `prices.max_wait_seconds`; `providers.massive`, `providers.massive_api_key`; `SETTINGS_VERSION` 19 ([contracts/settings.md](contracts/settings.md)) |
| `application/market_data.py` | `MarketDataConfig.routing` holds tuples; `routes(market)` replaces `route`, whose one-name answer stays as `primary(market)` for readers that only break a tie; `build_targets` fills the new `Target` fields; `RequestBudget` gains `remaining`; `max_wait_seconds` in the config; `MarketDataSummary.waited_seconds` |
| `application/market_requests.py` | `WaitAllowance`; `send_with_retries` and `_wait_for_window` take it as an **optional** argument. `None` keeps today's behaviour (one window waited for, no total), because `filings_update`, `announcements_update` and `news_update` call the same function and are not part of this slice. With an allowance, a wait longer than what is left is not started and ends in `rate_limit`. The `on_wait(provider, seconds)` callback keeps its signature, since five factories in `interfaces/composition.py` and three other use cases pass it |
| `application/market_fetch.py` | `FetchRun` owns the allowance, `served` (instrument id to provider) and `availability(provider)`; `window_request` and `split_request` use their `source` argument, not `target.source`, to look up the stored history |
| `application/market_prices.py` | `fetch_prices` serves the targets in the global order: `_serve(run, target)` loops `next_provider` over the list, calling `_provider_price` per provider and moving on for the reasons of `fallback_reasons`. `holdings_export` is an entry of the list like any other |
| `application/market_update.py` | After `fetch_prices`, targets are rebuilt with `source = run.served.get(id, current_source(...))` before history, indicators and structure, which are unchanged. `waited_seconds` goes into the summary and the log event |
| `application/price_history.py`, `structure.py`, `market_status.py` | Unchanged except where they read `target.routed_as_of`/`symbol_override`. `market_status` shows the provider list and the last attempt per provider ([contracts/cli.md](contracts/cli.md)) |
| `application/valuation.py`, `policy.py`, `research_market.py`, `health.py` | `route()` calls become `primary()`; the key check lists every provider in any list; the research price tool reads the bars of `current_source` |
| `infrastructure/market_data/massive.py` (new) | The adapter ([contracts/massive.md](contracts/massive.md)) |
| `infrastructure/market_data/registry.py` | `PRICE_ADAPTERS["massive"] = PriceAdapter("https://api.massive.com", "apiKey", MassivePrices)` |
| `infrastructure/database/market_data.py` | `PostgresRequestBudget.remaining`; `as_of_by_source` already exists |
| `interfaces/cli/formatting.py`, `interfaces/cli/render/*` | `say_wait` words the pause for every provider; the update summary prints the waited time and, in `status`, the list ([contracts/cli.md](contracts/cli.md)). `interfaces/composition.py` needs no change for the wait: `max_wait_seconds` travels in `MarketDataConfig.from_settings`, and `application/status_report.py` already builds its config that way |
| `application/log_fields.py` | `provider` accepts `massive` (derived); a `waited_ms` field on the update event |
| `scripts/smoke_providers.py` | A Massive check: CUSIP lookup, one window, split list ([contracts/smoke-check.md](contracts/smoke-check.md)) |
| `docs/brd/05`, `08`, `docs/guide/*`, `docs/phases/phase-03-first-agents.md`, `docs/architecture/context.md` | Terms, check, routing, settings, wait; slice status and spec link |
| `tests/fixtures/synthetic/recordings/providers/massive/` | Recordings of research R9 |

### Behaviour

- **Start**: each routing list is checked once: not empty, no name twice, only known names, `holdings_export` only last, and the old single-name form refused. A failure exits non-zero naming `providers.prices.routing` and the market.
- **Order**: targets are served in the global fetch order. For a target, `next_provider` receives, per entry of its list, an `Availability`: the provider's key and market coverage (`Reason.NO_API_KEY`, `NO_SOURCE`), its `remaining` requests, the seconds until the next window for a per-minute or per-second limit, and whether it is `blocked` this run. A day limit never has wait seconds.
- **Choice**: the first entry that has no skip reason and either remaining requests or a wait that fits the allowance left. A provider that is ahead in the list but would need a wait is waited for only if the wait fits; otherwise the next entry is used, so "wait for the first provider" and "use the next when the cap is spent" are one rule. With the default lists there is no next provider for a US market, so a wait that does not fit ends in `not fetched (rate_limit)`.
- **Per provider**: `_provider_price` runs the existing checks in order, with that provider's own attempt and stored as-of date: backoff of a failed attempt, the cache rule (`answered_recently`), an override conflict, the send. A cached answer ends the target as `unchanged`; a failed backoff or a failed send moves to the next provider.
- **Moves on** for `fallback_reasons`: `symbol_not_found`, `not_found`, `timeout`, `http_error`, `invalid_response`, `rate_limit`, `currency_mismatch`, `no_api_key`, `no_source`, `ambiguous_symbol`. Not for `unauthorised`: the key or plan is wrong and the next provider is not told. The attempt of the earlier provider keeps its own reason; the final state of the target is that of the last provider tried.
- **Nothing left**: the target is `not fetched` with `rate_limit` if any entry was skipped for it, else the reason of the last skip. Its price stays as stored, shown stale as now.
- **Served**: `run.served[id]` is the provider whose answer or cached price the target holds; `current_source` gives the same answer for a target that was not touched this run (newest stored as-of, ties by list order, then the first entry).
- **Wait**: `WaitAllowance(max_wait_seconds)` is shared by the run's requests, including history and split requests. Each wait spends its seconds; a wait over what is left is not started. A cap of 0 never waits. The total goes into the summary.
- **History and splits**: they use the provider that served the target (`target.source` after the rebuild) and spend its budget; Massive's split list is one request per instrument, counted like any other.

### Spec amendments (the spec is Draft; amended in this step)

1. **US 1, scenario 7, and REQ-013**: a `currency_mismatch` also moves to the next provider, since another listing may be right. Nothing is stored from the mismatching answer; the target is `failed` with that reason only when no later provider serves it.
2. **US 1, scenario 10, edge case, and brd/05**: the session date is the UTC date of the bar's time, which is the New York date for every time seen (04:00 to 05:00 UTC); a time at or after 12:00 UTC is refused as `invalid_response` (research R5).
3. **Edge case on volume**: Massive volumes carry fractions (observed live 2026-12-20: every bar of KO and SPY lost its volume under the whole-number rule), so the Massive adapter rounds a volume half up to a whole number; a missing volume is left out. EODHD and Twelve Data keep spec 012's rule (a fractional volume is left out).
4. **US 2, scenario 7**: the rule that `holdings_export` must be last is enforced for every list; a list holding only `holdings_export` is valid.

## Tests (every scenario has one; test-first marked TF)

| Spec | Test file | What it proves |
| --- | --- | --- |
| US2, SC-005 (TF) | `tests/unit/test_price_routing.py` | `next_provider` for every combination of 0 or positive budgets, waits that fit or not, blocked and skipped entries, holdings_export last; `current_source` ties; reasons |
| US3, REQ-009 (TF) | `tests/unit/test_wait_allowance.py`, `test_market_requests.py` | Waits spend the allowance; a wait over the rest is refused; cap 0 never waits; day limits never wait; never more than the limit in a window |
| US2, REQ-007 (TF) | `tests/unit/test_market_prices_routing.py` | Global order across providers: holdings before watchlist when a shared budget binds; with the default lists a US target never reaches EODHD and Copenhagen never reaches Massive; with a user list `[massive, eodhd]` the fallback happens only when Massive cannot; history rotation by oldest |
| US1 | `tests/unit/test_market_update.py` (extended) | Default routing gives massive for every US market and eodhd for Copenhagen, and no request for a US name reaches EODHD; each failure reason falls through; `unauthorised` does not; served provider and `not fetched (rate_limit)` summary and waited time |
| US1, REQ-001 to 003, 017, 018 (TF) | `tests/contract/test_massive.py` | Recordings: CUSIP search, one match, none, many; bars (raw), date rule, hour refusal, currency, fractional volume left out, invalid bars; splits (list, empty, `next_url` present refused); 401, 403, 404, 429, malformed; key never in a request recording, log or error |
| US1 (scenario 9) (TF) | `tests/unit/test_technicals_adjustment.py` | Prices and volume of raw bars across a 4-to-1 split adjusted by the ratio when `volume_adjusted` is false |
| US2 | `tests/unit/test_settings.py`, `test_settings_loader.py`, `test_env_example.py` | Defaults; every refusal of REQ-004; old form message; `PRICE_PROVIDERS` match settings, key fields, adapters and the log field; version 19 |
| US4 | `tests/unit/test_docs_routing.py` (extends the settings-catalogue check) | brd/08 and `config/README.md` list every setting and provider once |
| SC-002 | `tests/integration/test_market_data_store.py` | `remaining` on the throwaway PostgreSQL across two commands and two parallel sessions; a rerun adds no price point |
| REQ-008, REQ-010 | `tests/unit/test_status_routing.py`, `test_cli_market.py` | `status` lists the list and attempts per provider; the update output per provider and the waited time |
| US3 | `tests/unit/test_smoke_script.py` | The Massive check refuses without `--live` and without a key |

## Open points

- **EODHD stays for Copenhagen.** The defaults give US markets `[massive]` alone, so EODHD's 20 calls cannot be spent on US names. Nothing stops a user from adding `eodhd` to a US list in `config/local/providers.yaml`; if they do, a fallback can spend calls Copenhagen needs, and the global fetch order (holdings first) is the only protection. The settings do not forbid it: a list is the user's choice, and the guide says what it costs.
- **More than 1000 splits.** A split list with a `next_url` is refused (`invalid_response`), not followed. None is expected; the test fixes the behaviour.
- **Wait cap default.** 300 seconds fits about 25 US instruments at 5 a minute. The maintainer may change it before approval.
