---
description: "Tasks for the price provider fallback chain"
---

# Tasks: Price provider fallback chain

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/028-price-provider-fallback/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/massive.md`, `contracts/settings.md`, `contracts/cli.md`, `contracts/smoke-check.md`, `quickstart.md`

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Synthetic data only. No test reaches Massive, EODHD or any network: the adapter runs on made-up recordings with the network guard on (NFR-050).

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: The user story the task belongs to; only in user story phases
- Behaviour tasks name their scenario (US1-AS1) or requirement (REQ-001)
- **TEST-FIRST**: High-risk behaviour, as listed in the constitution, principle II

**Rules for every task**: never read `.env`, `data/` or the real database, never run `health` or `scripts/smoke_providers.py --live`, never run `scripts/massive_check.ps1`, and never call a provider (`.claude/rules/data-access.md`). Only the maintainer runs the live checks (the Massive check of T017 and step 6 of T020).

**Recordings**: `tests/fixtures/synthetic/recordings/providers/massive/<scenario>/`, one folder per scenario because a replay client refuses two recordings of one request (`docs/architecture/recordings.md`). The nine scenarios are listed in `research.md` R9. All values are invented; use the ticker `SYN` and invented figures that keep only the shape of the live answers.

**Shared test helpers**: `tests/market_data_fakes.py` already holds `FakeBudget`, fake providers and the builders for the update; later tasks extend it instead of adding a second set.

## Path Conventions

- Code: `src/agentic_investment_research/<layer>/`, following `docs/architecture/context.md`
- Tests: `tests/{unit,contract,integration}/`

## Phase 1: Setup

- [X] T001 Add the settings of `contracts/settings.md` in `src/agentic_investment_research/application/settings_models.py`, `application/settings.py`, `application/log_fields.py`, `config/providers.yaml`, `config/README.md` and `.env.example`: `massive` in `PriceProviderName` (so `PRICE_PROVIDERS`, the `symbols` keys and the log field values follow), `providers.massive` (`ProviderSettings`, default 5 a minute, timeout 15, retries 3), `providers.massive_api_key` (`EnvironmentOnly`), `providers.prices.max_wait_seconds` (whole number, 0 or more, default 300) and `providers.prices.routing` as `dict[RoutingKey, list[...]]` with defaults `XCSE: [eodhd]`, `XNYS`, `XNAS`, `ARCX`, `XASE`: `[massive]`, `fallback: [holdings_export]` (REQ-004, REQ-005, REQ-014, REQ-008). The validator refuses an empty list, a repeated name, an unknown name, `holdings_export` before the end, a missing `fallback`, and a plain text value with a message that names `providers.prices.routing`, the market and the list form, never an instrument (US2-AS6, US2-AS7, US4-AS4). Bump `SETTINGS_VERSION` to 19. Test in `tests/unit/test_settings.py`, `tests/unit/test_settings_loader.py` and `tests/unit/test_env_example.py`: defaults, every refusal, the old form `XNYS: eodhd`, and one test that every name in `PRICE_PROVIDERS` has a settings entry, a key field, an adapter in `PRICE_ADAPTERS` and a log field value. Verify with `uv run pytest tests/unit/test_settings.py tests/unit/test_settings_loader.py tests/unit/test_env_example.py -q`

---

## Phase 2: Foundational

**Purpose**: The pure rule, the wait allowance, the budget query, the adapter and the config that every story builds on.

- [X] T002 [P] TEST-FIRST: create `src/agentic_investment_research/domain/price_routing.py` with `Availability`, `Choice`, `next_provider`, `current_source` and `FALLBACK_REASONS` as in `data-model.md` (`Availability.skip`, `Availability.remaining`, `Availability.wait_seconds`, `Choice.provider`, `Choice.wait_seconds`, `Choice.reason`, `Choice.skipped`), `plan.md` "Behaviour" (Choice, Moves on) and REQ-006, REQ-013. Pure, no imports from other layers. Test in `tests/unit/test_price_routing.py`: every combination of 0 or positive remaining for a two-provider list, a wait that fits and one that does not, a day limit (no wait), a skipped key or market, `holdings_export` last and always available, `tried` entries left out, the reason when none is left (`rate_limit` if any entry was skipped for it), `current_source` ties by list order and the first entry when nothing is stored, and that `unauthorised` is not in `FALLBACK_REASONS` (US2-AS1 to AS3, SC-005)
- [X] T003 [P] TEST-FIRST: add `WaitAllowance` (`left`, `spent`, `try_spend`, per `data-model.md`) to `src/agentic_investment_research/application/market_requests.py` and make `send_with_retries` and `_wait_for_window` take it as an optional argument, `None` keeping today's behaviour for the filings, announcements and news use cases that call the same function and are not changed here (a regression test shows each still waits for one window with no total): a wait over what is left is not started and ends in `Reason.RATE_LIMIT`; a day limit is never waited for; a cap of 0 never waits; each wait spends its seconds (REQ-009, REQ-010, US3-AS1 to AS4). Test in `tests/unit/test_market_data_rules.py` or a new `tests/unit/test_market_requests.py` with the fake clock and sleeper: 12 requests at 5 a minute with a cap of 600 send 5, wait, 5, wait, 2 and never more than 5 in one minute; a cap of 60 sends 5 and refuses the rest; cap 0; day limit; a 429 still fills the window
- [X] T004 [P] Add `remaining(provider, limit, now) -> int` to the `RequestBudget` protocol in `src/agentic_investment_research/application/market_data.py`, implement it in `PostgresRequestBudget` in `infrastructure/database/market_data.py` and in `FakeBudget` in `tests/market_data_fakes.py` (REQ-006, SC-002). Test in `tests/integration/test_market_data_store.py` on the throwaway PostgreSQL: `remaining` falls with each `take`, is 0 after `exhaust`, resets in the next window, and two sessions that take at the same time never take more than the limit (US3-AS7)
- [X] T005 TEST-FIRST: create `src/agentic_investment_research/infrastructure/market_data/massive.py` with `MassivePrices` as in `contracts/massive.md` and register it in `infrastructure/market_data/registry.py` (`https://api.massive.com`, key parameter `apiKey`); add the nine recordings of `research.md` R9. Test in `tests/contract/test_massive.py`: the descriptor (`volume_split_adjusted=False`, `has_split_list=True`, the four US markets); the CUSIP lookup built from the 9 characters after `US` and never the ISIN (US1-AS8, REQ-017); one, none and two listings; raw bars with the UTC-date rule and the refusal of a time at or after 12:00 UTC (US1-AS10, US1-AS11, REQ-002); invalid bars, two bars for one date, a date after today; a fractional volume rounded half up, a missing one left out (REQ-018); `currency_mismatch` (US1-AS7); the split list, an empty list and `next_url` refused; 401, 403, 404, 429, malformed JSON; and that the key appears in no request recording, log record, error text or `repr` (REQ-003, REQ-016). Extend `tests/unit/test_http_transport.py` for the key parameter
- [X] T006 [P] Prove the split adjustment of raw volume for a provider whose volume is not adjusted (REQ-018, US1-AS9): add a test in `tests/unit/test_technicals.py` with a synthetic series across a 4-to-1 split and `volume_adjusted=False`, asserting that prices and volume are both adjusted by the ratio, and that bars with `volume_adjusted=True` keep their volume. If it fails, fix `domain/technicals.py` and say so in the task note
- [X] T007 Make the targets and the config carry the lists: in `src/agentic_investment_research/domain/market_data.py` add `Target.routes`, `Target.as_of_by_source`, `Target.symbol_overrides` and `Target.override_conflicts` and drop `routed_as_of`, `symbol_override` and `override_conflict` (`data-model.md`, `Target`); in `application/market_data.py` make `MarketDataConfig.routing` hold tuples, add `routes(market)`, `primary(market)` (the first entry, replacing `route`) and `max_wait_seconds`, and make `build_targets` fill the new fields and set `source` with `current_source` (plan R3, REQ-004, REQ-005). `application/status_report.py` builds its config with `MarketDataConfig.from_settings` and needs no change. Update the existing readers of the dropped fields in `application/market_prices.py` only enough to compile; T010 rewrites that module. Test in `tests/unit/test_market_data_rules.py`: default routes per market, a market not listed uses `fallback`, the symbol override per provider and a conflict only for the provider it concerns, and `source` is the provider with the newest stored as-of
- [X] T008 [P] Move the other readers of the routing to the list form: `application/valuation.py` (`ValuationConfig.routing` holds tuples, `route` becomes `primary`), `application/policy.py` (both calls use `primary`), `application/research_market.py` (the price tool reads the bars of `current_source` of the stored as-of dates) and `application/health.py` (`_key_check` flattens every list so a provider in any list needs its key) (plan R1). Test in `tests/unit/test_valuation_*.py`, `tests/unit/test_health.py` and the research market test that already exists (find them with `Grep` for `route(`): the price used is unchanged under the default lists, a newer price from a later provider in a user list wins on date, and `massive_api_key` is reported `missing` when a list holds `massive` and `not needed` when none does

**Checkpoint**: All tests pass. Nothing is fetched through the new routing yet.

---

## Phase 3: User Story 2 - One next-provider decision, holdings first (Priority: P1)

**Goal**: A target is served by the first provider of its list that can serve it, in the global fetch order, with one function making the choice.

**Independent Test**: `uv run pytest tests/unit/test_price_routing.py tests/unit/test_market_data_use_case.py -k routing`.

- [X] T009 [US2] TEST-FIRST: in `src/agentic_investment_research/application/market_fetch.py` give `FetchRun` the `WaitAllowance` (built from `config.max_wait_seconds`), `served: dict[int, str]` and `availability(provider, target) -> Availability` (key, market coverage, `remaining` from the budget, wait seconds for a per-second or per-minute limit, `blocked`); make `window_request` and `split_request` look up the stored history by their `source` argument, not `target.source` (plan "Parts", R3, REQ-006). Test in `tests/unit/test_market_data_use_case.py`: availability for a missing key, an uncovered market, a spent day limit, a spent minute limit that fits the allowance and one that does not, and a blocked provider
- [X] T010 [US2] TEST-FIRST: rewrite `fetch_prices` in `src/agentic_investment_research/application/market_prices.py` to serve the targets once, in the global fetch order, through `_serve(run, target)`: ask `next_provider` with `tried`, run `_provider_price` for that provider with its own attempt, backoff, cache rule (`answered_recently` with `target.as_of_by_source`), symbol override and conflict, record the reason of a failure and move on for `FALLBACK_REASONS` (`currency_mismatch` stores nothing and moves on), stop at the first answer or cached price and set `run.served`; `holdings_export` is an entry like any other; when none is left record `not fetched` with `rate_limit` if any entry was skipped for it, else the last skip's reason (REQ-006, REQ-007, REQ-013, US2-AS4, US2-AS5, US1-AS2 to AS6, US1-AS8 scenario on currency). Test in `tests/unit/test_market_data_use_case.py` or a new `tests/unit/test_market_prices_routing.py`: holdings before the watchlist when a shared budget of 3 binds across 2 held, 1 benchmark and 3 watchlist names; the oldest watchlist price first on the next day; default lists send no US request to EODHD and no Copenhagen request to Massive; a user list `[massive, eodhd]` falls to EODHD for `symbol_not_found`, `not_found`, `timeout`, `rate_limit` and `currency_mismatch` but not for `unauthorised`; a cached Massive answer ends the target as `unchanged` with no call to EODHD; the earlier provider's attempt keeps its reason; a missing key skips that provider

**Checkpoint**: User Story 2 works on its own and all tests pass.

---

## Phase 4: User Story 1 - US prices come from Massive, Copenhagen keeps EODHD (Priority: P1)

**Goal**: With default settings, US instruments are priced, with their history and indicators, from Massive, and Copenhagen from EODHD.

**Independent Test**: `uv run pytest tests/unit/test_market_data_use_case.py tests/contract/test_massive.py`.

- [X] T011 [US1] In `src/agentic_investment_research/application/market_update.py` rebuild the targets after `fetch_prices` with `source = run.served.get(instrument_id, target.source)` before `finish_histories`, indicators and structure, which stay unchanged (plan R3, US1-AS1). Test in `tests/unit/test_market_data_use_case.py` on the replay transport: held instruments on `XNYS`, `ARCX` and `XCSE` give price points with sources `massive`, `massive`, `eodhd` and no request to the other provider; history and the split list are requested from the same provider and stored under its name; a second run the same day sends nothing; an instrument priced by EODHD one day and Massive the next reads its indicators from the newer source
- [X] T012 [US1] Build the Massive adapter into the real run in `src/agentic_investment_research/interfaces/composition.py` (the price providers come from `PRICE_ADAPTERS`; `max_wait_seconds` and the new routing reach `MarketDataConfig` through `from_settings`, so only a check that the five factories still build is needed) and make `interfaces/cli/formatting.py` hints name the list ("add a provider to `providers.prices.routing`") instead of one provider (REQ-004). Test in `tests/unit/test_composition.py`: the default settings build `massive` and `eodhd` adapters, an adapter name with no adapter is a start-up error, and no key value reaches a log or error

**Checkpoint**: User Story 1 works on its own and all tests pass.

---

## Phase 5: User Story 3 - Wait out a per-minute limit, report the rest (Priority: P1)

**Goal**: A run waits for a per-minute window up to the cap, reports what is left as `not fetched (rate limit)`, and says how long it waited.

**Independent Test**: `uv run pytest tests/unit/test_market_data_use_case.py -k wait`.

- [X] T013 [US3] Add `MarketDataSummary.waited_seconds` (`data-model.md`) and fill it from the run's allowance in `application/market_update.py`; add `waited_ms` to the update event in `application/log_fields.py` and `config/logging.yaml`; keep the `on_wait(provider, seconds)` signature (the filings, announcements and news use cases and five factories in `interfaces/composition.py` pass it) and reword `say_wait` in `interfaces/cli/render/import_summary.py` to print, before each wait and flushed, `massive: rate limit reached, waiting 1 min before the next call`; print `Waited 4 min 10 s for rate limits (cap 5 min).` at the end only when a wait happened, or `Waited 5 min for rate limits (cap 5 min used up, the rest is not fetched)` when the cap refused one, in the renderer of the update summary under `interfaces/cli/render/` (`contracts/cli.md`, REQ-011, US3-AS5). Test in `tests/unit/test_market_data_use_case.py` and the CLI render test that exists for the update summary: 12 US instruments at 5 a minute with a cap of 600 are all fetched with 2 waits; a cap of 60 leaves 2 `not fetched (rate limit)`, counted under `massive`, and `eodhd` receives nothing under the default lists; a day limit is never waited for; cap 0 never waits; the console line before each wait names the provider and the wait, in seconds under a minute and minutes above, and is printed before the sleep, and the existing `say_wait` test is updated to the new words (a sleeper that records the order proves it); the output has one line per source and the `Waited` line only after a wait; the log event holds no instrument, symbol or key
- [X] T014 [US3] Show that an interrupt during a wait stops the run cleanly (US3-AS6): test in `tests/unit/test_market_data_use_case.py` with a sleeper that raises `KeyboardInterrupt`: no partial or duplicate price point is stored, requests already sent stay counted in the budget, and a rerun adds nothing twice. Fix `application/market_update.py` or `market_fetch.py` only if the test fails
- [X] T015 [US3] Show that two commands that run the update at once never exceed a provider's limit (US3-AS7, SC-002): integration test in `tests/integration/test_market_data_store.py` with two sessions, a limit of 5 a minute and 12 requests needed between them, asserting that the total taken in one window is at most 5 and that each run reports the rest as `not fetched (rate limit)` or waits within its own cap

**Checkpoint**: User Story 3 works on its own and all tests pass.

---

## Phase 6: User Story 4 - Terms, coverage and routing are recorded and documented (Priority: P2)

**Goal**: `status`, the smoke check and the documents agree with the code.

**Independent Test**: `uv run pytest tests/unit/test_market_data_status.py tests/unit/test_smoke_script.py`.

- [X] T016 [US4] Show the routing in `status`: in `src/agentic_investment_research/application/market_status.py` and `interfaces/cli/render/` list each market's routing (`XNYS  massive`, `XCSE  eodhd`), show the provider that holds the current price in the `source` column and name the provider of the last attempt (`not fetched: rate_limit (massive)`) per `contracts/cli.md` (REQ-011). Test in `tests/unit/test_market_data_status.py`: default lists, a user list with a fallback, an attempt of each provider, and that no instrument name, symbol or key appears in the log
- [x] T017 [P] [US4] Add the Massive check to `scripts/smoke_providers.py` per `contracts/smoke-check.md`: `--provider massive`, refuses without `--live` and without `AIR_PROVIDERS__MASSIVE_API_KEY`, public tickers only, at most 5 calls a minute, prints no key and no holding. Test in `tests/unit/test_smoke_script.py`: the refusals, the pause between calls, the printed fields from a recording, and a non-zero exit when a parse fails. Do not run it with `--live`
- [X] T018 [US4] Update the documents for the routing, the settings and the check (REQ-015, SC-007): `docs/brd/05-data-sources.md` (the Massive row of the table with the default routing, the terms page and the date read, 2026-12-19, and its version text only if the maintainer gives one, never invented; the live check 2026-12-19 and 2026-12-20 already recorded; Budget fit now says Copenhagen alone uses EODHD's 20 calls and US names have Massive's 5 a minute with the wait cap), `docs/brd/08-configuration.md` (`prices.routing` as an ordered list with its defaults, `prices.max_wait_seconds`, `massive.rate_limit`, `.timeout_seconds`, `.max_retries`, `AIR_PROVIDERS__MASSIVE_API_KEY`, `massive` in the `symbols` keys and the `provider` log field), `docs/guide/market-data.md` and any other `docs/guide/` page that names the price providers or the limits (found with `Grep` for `EODHD`, `routing`, `rate limit`; cover the order, the wait and its cap, `not fetched (rate limit)` per provider, the 2-year history from Massive, the `symbols` override for a non-US ISIN, what adding `eodhd` to a US list costs, and the Massive terms in the words used for the other providers), `docs/phases/phase-03-first-agents.md` (slice 11 status and spec link, as `docs/development-workflow.md` says) and `docs/architecture/context.md` (the new files). Test with the existing settings-catalogue check in `tests/unit/` (find it with `Grep` for `brd/08`), extended so that every setting of `contracts/settings.md` and every provider name is listed once in `config/README.md` and brd/08

**Checkpoint**: All tests pass and the documents agree with the code.

---

## Phase 7: Polish

- [X] T019 Run every check listed in `CLAUDE.md`: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`, `uv run lint-imports` (no provider word in `application`), `uv run python scripts/check_broker_signatures.py`, `uv run pytest -n auto`; fix what fails
- [x] T020 Run the `quickstart.md` steps 1 to 5. Step 6 is the maintainer's: the smoke check with their own Massive key and one `import` run with a few US names, after which they record the date and result in `docs/brd/05-data-sources.md`. Do not run it
- [x] T021 Delete `scripts/massive_check.ps1` and `scripts/massive_check_result.txt` (their questions are answered in brd/05) and confirm `git status` shows no real data, key or report file staged

---

## Phase 8: Review findings (2026-12-20)

- [X] T022 Fix the Docker tests: `tests/integration/test_image.py` and `tests/integration/test_stack.py` expect 7 health lines (the `massive key` line) and `# settings version: 19`. Run those three integration files, not only the quick set
- [X] T023 TEST-FIRST: when an earlier provider of a list is skipped and a later one serves, record the skip with its reason (`rate_limit`, `no_api_key` and so on) in `fetch_attempts` and count it in the summary under the skipped provider (US1-AS5, REQ-013). Test in `tests/unit/test_market_prices_routing.py` for `[massive, eodhd]` with the Massive window spent past the cap, and with no Massive key
- [X] T024 `application/market_prices.py`: set `allowance.refused` only when the target stays unfetched, not when a later provider serves it. Test with `[massive, eodhd]`
- [X] T025 `scripts/smoke_providers.py`: accept `--provider=massive` as well as `--provider massive` in `main`, and use the one `HOLDINGS_EXPORT` of `domain/price_routing.py` in `settings_models.py` instead of a second constant. Test in `tests/unit/test_smoke_script.py`
- [x] T026 Record the Massive terms version and date in `docs/brd/05-data-sources.md` once the maintainer gives them, and replace the sentence "The terms version is recorded when the adapter is specified"

## Dependencies

- T001 first. T002, T003, T004, T006 are independent of each other and of T001. T005 needs T001. T007 needs T001 and T002. T008 needs T007.
- Phase 3: T009 needs T002, T003, T004, T007. T010 needs T009 and T005.
- Phase 4: T011 needs T010. T012 needs T001 and T005.
- Phase 5: T013 needs T011 and T003. T014 and T015 need T013 and T004.
- Phase 6: T016 needs T011. T017 needs T005. T018 needs T016 and T013 so the documents match the output.
- Polish last.

## Parallel examples

- After T001: T002, T003, T004, T005 and T006 together (different files).
- After T010: T012 and T017 together.

## Implementation strategy

1. **MVP**: T001 to T012. Default routing sends US names to Massive and Copenhagen to EODHD, with fallback lists working, and nothing waits longer than before.
2. Then the wait cap and its report (Phase 5), then `status`, the smoke check and the documents (Phase 6).
3. The maintainer reviews after T012 and runs the live check after T018.
