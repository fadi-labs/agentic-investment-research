# Tasks: Price history and technical indicators

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Change (2026-12-12, review)**: the spec review found defects, and the maintainer approved spec changes: a `pending` history in `status` says whether the history or the split list waits, and an instrument with no stored state is shown (REQ-018); `insufficient_history` for the 52-week range counts calendar days (REQ-014); the current value follows the current `use_adjusted_prices` (REQ-016); the whole split list is fetched (REQ-005). Accepted implementation choices are recorded in the design documents (`TechnicalsSettings.indicator_specs()`, the loader's start-up message, 14 default values, Twelve Data's history state). T026 to T028 were added. The second review (PASS) found three minor points, fixed in T029; the list has 29 tasks.

**Input**: Design documents from `specs/013-price-history-technicals/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/cli.md](contracts/cli.md), [quickstart.md](quickstart.md)

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Pure configuration with no behaviour of its own may use a named verification command instead.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: The user story this task belongs to; only in user story phases
- `US1-AS2` means User Story 1, acceptance scenario 2
- **TEST-FIRST**: high-risk behaviour, as listed in the constitution (principle II) and in the spec's Testing line:
  - every indicator formula against independent reference values;
  - the "unavailable" rule (never a number);
  - split adjustment and the split signal;
  - storing each value once;
  - the backfill budget and its order;
  - keeping instruments and values out of logs and traces.

**Conventions**:

- **Short paths**: `domain/`, `application/`, `infrastructure/` and `interfaces/` are under `src/agentic_investment_research/`. `db/` is `infrastructure/database/`. `md/` is `infrastructure/market_data/`. `fixtures/` is `tests/fixtures/synthetic/`. `rec/` is `fixtures/recordings/providers/`. `tech/` is `fixtures/technicals/`.
- **Made-up data**: every instrument, ISIN (valid check digits), symbol, price, volume and split in fixtures and tests is made up.
- **Recordings**: hand-written, or generated from the synthetic reference series by `scripts/make_indicator_references.py`, in the format of `docs/architecture/recordings.md`, one scenario per folder `rec/<adapter>/<scenario>/`.
- **Unit tests** use the in-memory fakes in `tests/market_data_fakes.py` (extended), a `FrozenClock` and a `Sleeper` that never sleeps. **Integration tests** use a new database each, the frozen clock and replay, as in spec 012.
- **Decimals**: no `float` in production code. Tests compare TA-Lib references after rounding both sides to 6 decimals and hand-worked cases exactly (research R9).
- **No network**: the guard stays on. TA-Lib is never imported by the package or the tests.

---

## Phase 1: Setup

- [X] T001 Add `scripts/make_indicator_references.py` (research R9), a standalone script with PEP 723 metadata that pins `TA-Lib` and `numpy`.
  - It builds 300 synthetic sessions from a fixed seed, with a 2-for-1 split, a 1-for-4 reverse split, a 15-session flat stretch, one zero-volume day and one missing calendar session.
  - It writes `tech/reference-series.json`: raw bars, the split list (`new`, `old` as strings), the split-adjusted window of 260 sessions, and reference values on it:
    - TA-Lib SMA (20, 50, 200), EMA (12, 26), MACD (12/26/9), RSI (14) and ATR (14), plus each one's boundary case (exactly its need, and one bar short);
    - the 52-week range, volume ratio (20) and relative strength (63) against a second generated series, worked out with `fractions.Fraction`.
  - The file's header records the library and version, the script and the command.
  - It also writes the window recordings `rec/eodhd/history-full/`, `history-short/` (249 rows) and `history-after-split/` (the same sessions with volumes before the split doubled) from the same series.
  - Verify: `uv run scripts/make_indicator_references.py` twice gives no `git diff`; `uv run python -c "import talib"` fails in the project environment.

---

## Phase 2: Foundational

**Purpose**: domain values, settings check, storage, ports and calendars that every story needs.

- [X] T002 [P] TEST-FIRST: extend `PricePoint` in `domain/market_data.py` with data-model.md `PricePoint.high`, `PricePoint.low` and `PricePoint.volume_adjusted` and their checks, and extend `same_value` to compare them (REQ-008). Tests in `tests/unit/test_market_data_rules.py`:
  - `high < low`, a close outside them, and a non-positive high or low are refused;
  - a bar without high and low is allowed;
  - two bars differing only in high, low or `volume_adjusted` are not the same value.
- [X] T003 [P] TEST-FIRST: add `domain/technicals.py` with the values in data-model.md "Domain values":
  - `Bar`;
  - `SplitEvent`, with `SplitEvent.new` and `SplitEvent.old` > 0;
  - `IndicatorSpec`;
  - `IndicatorResult`, whose `IndicatorResult.status`, `IndicatorResult.reason` and `IndicatorResult.value` follow the ok/unavailable rule;
  - `Unavailable` and `HistoryState`.

  Also the functions `split_adjust`, `history_window`, `needs`, `series_key` and `history_state` (research R2, R6, R7, R8), with the decimal context `_PRECISION = 34  # not a setting`.

  Tests in `tests/unit/test_technicals.py`:
  - `split_adjust` on forward, reverse and `104/100` splits;
  - volume already adjusted is left alone;
  - a split after the window, and none before;
  - `needs` per spec REQ-012;
  - `history_window` with more and fewer bars than asked;
  - `series_key` equal for equal inputs in any arrival order (US6-AS4) and different when one value changes;
  - an `IndicatorResult` with both value and reason is refused (US4-AS9).

  Hypothesis test in `tests/unit/test_technicals_property.py`: adjusting by a split and then by its inverse gives the input back.
- [X] T004 [P] Add a validator to `TechnicalsSettings` in `application/settings_models.py` (REQ-019, research R11) that uses `domain.technicals.needs`.
  - Tests in `tests/unit/test_settings.py`:
    - `history_days` one below the need of each count-based indicator fails, and the message names `technicals.history_days` and that indicator's setting, with no value;
    - exactly the need passes;
    - the defaults pass;
    - `range_52w` is not checked.
  - Settings version unchanged.
- [X] T005 [P] TEST-FIRST: add migration `db/migrations/versions/0005_price_history.py` and the tables in `db/tables.py`, as in data-model.md "Tables":
  - `price_points.high`, `price_points.low` and `price_points.volume_adjusted`, with the backfill of `volume_adjusted` for existing `eodhd` rows, the new checks and the rebuilt unique index;
  - `split_lists`, unique on `split_lists.content_key`;
  - `split_events`, with `split_events.ratio_new` and `split_events.ratio_old` > 0;
  - `price_histories`;
  - `indicator_values`, with the check tying `indicator_values.status` to `indicator_values.value` and `indicator_values.reason`, and its unique key on `indicator_values.parameters_key` and `indicator_values.series_key`;
  - append-only triggers on `split_lists`, `split_events` and `indicator_values`.

  Tests in `tests/integration/test_price_history_store.py`:
  - `0005` applies on `0004` holding slice 4 rows, which get `volume_adjusted` right;
  - each check refuses a bad row;
  - each trigger refuses update and delete;
  - an `ok` row with no value and an `unavailable` row with a value are refused (US4-AS9).
- [X] T006 Extend the ports in `application/market_data.py` per data-model.md "Ports":
  - `ProviderDescriptor.volume_split_adjusted` and `ProviderDescriptor.has_split_list`;
  - `latest(..., first)` and `PriceResult.bars`;
  - `splits` and `parse_splits`;
  - `MarketDataStore.add_bars` and `bars`.

  Add the `PriceHistoryStore` port in `application/price_history.py`. Implement them in `db/market_data.py` and the new `db/price_history.py`, and in `tests/market_data_fakes.py`.

  Tests in `tests/integration/test_price_history_store.py`:
  - bars round trip with exact decimals (REQ-008);
  - the same bar twice adds one row;
  - `bars` returns the latest retrieval per date and never `holdings_export` rows (research R7);
  - an unchanged split list adds no list and returns the existing id;
  - a changed list adds a new one;
  - history states upsert.
- [X] T007 [P] Add `session_back` and `sessions_between` to the `MarketCalendars` port and to `ExchangeCalendars` in `md/calendars.py`. Tests in `tests/unit/test_calendars.py`: the 260th XCSE session back across Christmas and Easter; `sessions_between` over a holiday week; a `count` beyond the calendar's data gives `None`.

**Checkpoint**: all existing and new tests pass. `uv run lint-imports` and `uv run mypy src` pass.

---

## Phase 3: User Story 1 - Backfill the history the indicators need (Priority: P1)

**Goal**: each routed held, benchmark and watchlist instrument gets its window of bars and, with adjusted prices on, its split list, within the budget and after due prices.

**Independent Test**: with a frozen clock, a small test limit and generated recordings, run the update on several days and read back bars, requests and states.

- [X] T008 [P] [US1] Change the EODHD adapter in `md/eodhd.py` (research R2, R3):
  - `latest` asks `from=<first>`, and `_LOOKBACK` goes;
  - `parse_latest` returns every valid bar ≤ the closed day with high, low and volume as `PriceResult.bars`, beside the newest as before;
  - an answer with an invalid bar (`high < low`, a close outside them, a non-positive price) is `invalid_response`;
  - `splits(symbol, first)` → `/splits/{symbol}?fmt=json&from=<first>`, and `parse_splits` reads `"new/old"` into exact decimals and rejects a non-positive ratio;
  - the descriptor sets `volume_split_adjusted=True` and `has_split_list=True`.

  Update the `from` parameter of the existing `rec/eodhd/` and `rec/../demo/eodhd-*` recordings. Add `rec/eodhd/splits-forward/`, `splits-reverse/`, `splits-nonstandard/`, `splits-empty/`, `splits-malformed/`, `splits-401/`, `splits-429/` and `history-invalid-bar/`.

  Tests in `tests/contract/test_eodhd.py`: the request parameters; bars with and without high, low and volume; each split list scenario; each failure kind (REQ-022, US1-AS10).
- [X] T009 [P] [US1] Change the Twelve Data adapter in `md/twelvedata.py`:
  - `latest` asks `start_date=<first>` with the provider's one-request maximum for `outputsize` (`# not a setting`);
  - `parse_latest` returns `bars` and applies the invalid-bar rule;
  - the descriptor sets `has_split_list=False` and `volume_split_adjusted=False`.

  Update the existing `rec/twelvedata/` recordings. Tests in `tests/contract/test_twelvedata.py`: the request parameters and the bars (REQ-022).
- [X] T010 [US1] Change the price pass in `application/market_data.py` (research R3):
  - each due provider target asks from `session_back(calendar, latest closed session, history_days)`;
  - every bar is stored with `add_bars`;
  - the newest closed bar stays the current price;
  - the history state (`asked_from`, sessions, oldest, newest, state) is saved;
  - an instrument routed to `holdings_export` gets state `no_source` and no request (REQ-007).

  Tests in `tests/unit/test_market_data_use_case.py`:
  - US1-AS1 (260 of 300 bars stored, `complete`);
  - US1-AS7 (249 bars, `limited`, no history-only request then or later, REQ-006);
  - US1-AS8;
  - a failed request stores no bar (US1-AS10);
  - all slice 4 tests still pass with the new argument.
- [X] T011 [US1] TEST-FIRST: add the history pass in `application/price_history.py` (research R4), called by `update_market_data` after the price pass. It makes:
  - a history-only request where the window was never filled;
  - then a split list request where `use_adjusted_prices` is on, the provider has a split list and none is stored.

  Rules:
  - order by group, then fewest sessions, then id, each history before its split list;
  - it starts only after every due price was requested;
  - same budget, retries and attempts (subjects `history:<id>` and `splits:<id>`);
  - leftovers are `pending (rate_limit)`;
  - `import --retry-failed` covers its failures.

  Tests in `tests/unit/test_price_history_use_case.py`:
  - US1-AS2 (10 instruments, 20 requests in that order);
  - US1-AS3 (15 instruments: 15 prices, 5 split lists, 10 pending);
  - US1-AS4, US1-AS5 (budget 8, then the Saturday);
  - US1-AS6 (due prices first, no history-only or split list request);
  - US1-AS9 (resume);
  - US1-AS10 (failure kinds, others continue).
- [X] T012 [US1] Integration tests in `tests/integration/test_price_history_update.py`, on PostgreSQL with replay and a frozen clock: US1-AS1 to US1-AS5, US1-AS7 and US1-AS9 end to end, and the request count per provider window never above the limit (SC-001).

**Checkpoint**: histories fill within the budget and resume. All tests pass.

---

## Phase 4: User Story 2 - Keep history current and correct after splits (Priority: P1)

**Goal**: each update adds new sessions at no extra cost and catches splits.

**Independent Test**: recordings with new sessions, a 3-week gap, and a split between two updates.

- [X] T013 [US2] TEST-FIRST: add the split signal (research R5) to the price pass in `application/market_data.py`. Before storing, compare each bar with the stored bar of the same date and provider; when the provider has `volume_split_adjusted` and a non-zero stored volume differs, mark the target for a split list request in the history pass (REQ-005). A provider without a split list never gets one (US2-AS5).

  Tests in `tests/unit/test_price_history_use_case.py`:
  - US2-AS4 (signal, one split list request, the stored bars unchanged);
  - US2-AS5 (Twelve Data with adjusted prices on: `splits_pending`, no split list request; with them off, the indicators are computed);
  - US2-AS6 (no signal, no request);
  - US2-AS7 (switching `use_adjusted_prices` sends no request).

  Integration tests in `tests/integration/test_price_history_update.py`:
  - US2-AS1 and US2-AS3 (new sessions and a 3-week gap from the one price request);
  - US2-AS2 and SC-009 (the request count equals slice 4's with complete histories);
  - SC-008 with `history-after-split`: one split list request, and indicators after it computed from bars adjusted for the new split.

**Checkpoint**: histories stay current at slice 4's request count. All tests pass.

---

## Phase 5: User Story 3 - Every configured indicator, computed in code (Priority: P1)

**Goal**: every indicator in `technicals.indicators` is computed by domain code and stored.

**Independent Test**: synthetic windows with known values; compute and compare.

Each of T014 to T016 adds its hand-worked cases to `tech/hand-worked.json`: about 20 bars, with every intermediate step written out and checked by hand, and a header that says so (REQ-020). Each also adds its references and boundaries to `tests/unit/test_technicals_reference.py` and `tests/unit/test_technicals.py`.

- [X] T014 [P] [US3] TEST-FIRST: add `sma`, `ema` and `macd` to `domain/technicals.py` with the formulas and seeds of spec REQ-012 (research R8), returning `IndicatorResult`s (MACD as components `line`, `signal`, `histogram`). Tests:
  - TA-Lib references on the 260-session window;
  - the hand-worked cases;
  - exactly the need is `ok` and one bar short is `insufficient_history` with `needed` and `available` (US4-AS1).
- [X] T015 [P] [US3] TEST-FIRST: add `rsi` and `atr` (Wilder) to `domain/technicals.py`. Tests:
  - TA-Lib references and the hand-worked cases;
  - an average loss of 0 gives 100;
  - a flat window gives `no_price_change` (US4-AS7);
  - a missing high or low in the ATR window gives `missing_high_low` (US4-AS6);
  - the boundaries (US4-AS1).
- [X] T016 [P] [US3] TEST-FIRST: add `range_52w` (components `from_high`, `from_low`; 364 days `# not a setting`), `volume_ratio` and `relative_strength` to `domain/technicals.py`. Relative strength uses the benchmark's newest bar on or before the instrument's as-of date, and `benchmark_history` when that bar is older than the instrument's previous bar. Tests:
  - the `Fraction` references and the hand-worked cases;
  - a window short of 52 weeks (US4-AS2);
  - `missing_volume` and `no_volume` (US4-AS5);
  - `no_benchmark`, `benchmark_history` and `own_benchmark` (US4-AS3, US4-AS4);
  - the boundaries (US4-AS1);
  - the units in percent (US3-AS4).
- [X] T017 [US3] Add `compute_indicators` to `domain/technicals.py`. Add `TechnicalsConfig.from_settings` (one `IndicatorSpec` per configured period; none for `range_52w: false`) and the indicator step (research R10) to `application/price_history.py`, called at the end of `update_market_data`. For each held, benchmark and watchlist target, the step reads the window and the newest split list, adjusts them, finds its market's benchmark, and inserts every result with its `indicator_values.source_series` and `indicator_values.series_key`.

  Tests in `tests/unit/test_price_history_use_case.py`:
  - US3-AS1 (every default indicator with as-of date, parameters and source series, SC-003);
  - US3-AS2 and US3-AS3 (settings only, no code change, SC-002);
  - US3-AS5 (all three groups, no past instrument);
  - US4-AS8 (`no_history`);
  - `splits_pending` when the split list was never fetched.

**Checkpoint**: every configured indicator is stored for a complete history. All tests pass.

---

## Phase 6: User Story 4 - "Unavailable", never estimated (Priority: P1)

**Goal**: missing data always gives `unavailable` with a reason and no number.

**Independent Test**: windows one bar short of each need, and exactly at it.

- [X] T018 [US4] TEST-FIRST: add a boundary sweep to `tests/unit/test_technicals.py`. For every indicator and parameter in the default `technicals.yaml` and in a second configuration, a window of `needs(spec) - 1` bars gives `unavailable (insufficient_history)` with no value, and `needs(spec)` bars gives `ok` (US4-AS1, SC-004). Also add a test in `tests/integration/test_price_history_store.py` that every stored `unavailable` row has a null `indicator_values.value` after a full update on short histories (US4-AS9). Fix any indicator that fails.

**Checkpoint**: no `unavailable` value carries a number anywhere.

---

## Phase 7: User Story 5 - Values match independent references (Priority: P1)

**Goal**: references are independent, named, and bounds hold on any series.

**Independent Test**: the reference and property tests pass.

- [X] T019 [US5] Finish `tests/unit/test_technicals_reference.py` and `tests/unit/test_technicals_property.py`:
  - US5-AS1: every reference value in `tech/reference-series.json`;
  - US5-AS2: every case in `tech/hand-worked.json`, exactly;
  - US5-AS3: a test that each fixture header names its source, version and method;
  - US5-AS4: Hypothesis bounds on generated windows (SMA within the window's closes, RSI in 0 to 100, ATR ≥ 0, `from_high` ≤ 0, `from_low` ≥ 0).

**Checkpoint**: SC-005 holds.

---

## Phase 8: User Story 6 - Same prices, same values, stored once (Priority: P1)

**Goal**: computing again adds nothing; new inputs add new values and keep the old.

**Independent Test**: compute twice and count rows; change a parameter or a split list, then count again.

- [X] T020 [US6] TEST-FIRST: integration tests in `tests/integration/test_price_history_store.py` and `tests/integration/test_price_history_update.py`:
  - US6-AS1: two updates with nothing new add 0 `indicator_values` rows and give identical values (SC-006);
  - US6-AS2: RSI 14 then 10 adds RSI 10 and keeps RSI 14;
  - US6-AS3: a new split list adds values with a new `indicator_values.series_key`, keeps the old ones, and the current value follows the rule under data-model.md `indicator_values` (REQ-016).

  Implement `PriceHistoryStore.current_indicators` in `db/price_history.py` for that rule.

**Checkpoint**: SC-006 holds.

---

## Phase 9: User Story 7 - See how complete each history is (Priority: P2)

**Goal**: `import` and `status` show history and indicator counts.

**Independent Test**: seed histories in each state and run both commands.

- [X] T021 [US7] Add `price_history_status` to `application/price_history.py` (`StatusReport` carries it) and the history and indicator summaries to `MarketDataSummary` and `ImportSummary`. Print the `import` lines and the `status` section of contracts/cli.md in `interfaces/cli/main.py`, and wire it all in `interfaces/composition.py`.
  - Tests in `tests/unit/test_cli.py`: each line and hint of the contract, including `none yet`, the `limited` and `pending` hints, a session with no bar, and the suffixes (US7-AS1 to US7-AS4).
  - Tests in `tests/integration/test_market_data_import.py`: `import` then `status` on the demo portfolio shows `Price history:`, `Indicators:` and the section; a failure of the history pass or the indicator step leaves the exit code unchanged (US7-AS5, REQ-017, REQ-018).

**Checkpoint**: SC-007 holds.

---

## Phase 10: Polish

- [X] T022 TEST-FIRST: add the events `price_history_updated` and `indicators_computed` to the allow-list in `application/log_fields.py`, and log them from the history pass and the indicator step (research R12). Tests in `tests/unit/test_price_history_privacy.py` and `test_log_fields.py`: after an update and after a failed one, a seeded ISIN, symbol, price, volume, split ratio and indicator value appear in no log record or span (REQ-021, SC-010).
- [X] T023 [P] Extend `scripts/smoke_providers.py` (research R13) with an EODHD history request from 260 sessions back and a split list for a public listing with a known split. It reports rows, whether high, low and volume are present, and whether the list parses. Tests in `tests/unit/test_smoke_script.py` on recordings. The maintainer runs it live and pastes the block into brd/05 (quickstart "Live check").
- [X] T024 [P] Update the docs listed in plan.md "Documentation":
  - `docs/brd/05-data-sources.md` (REQ-023 corrections and the EODHD facts);
  - `docs/brd/08-configuration.md`;
  - `docs/architecture/domain-model.md` (`PricePoint`, `SplitEvent`, `PriceHistory`, `IndicatorValue`);
  - `docs/architecture/test-strategy.md`;
  - `README.md`.

  Verify: each change named there is present, and no holding or watchlist entry appears.
- [X] T025 Add `tests/unit/test_technicals_speed.py` (marked `slow`, skipped unless asked): every default indicator for 100 instruments × 260 sessions in under 5 seconds (SC-011). Then run every check in CLAUDE.md and the automated part of quickstart.md. Verify: all pass.


### Review fixes (2026-12-12)

- [X] T026 Fix the `status` rows in `application/price_history.py` `price_history_status` and `interfaces/cli/main.py` (REQ-018, contracts/cli.md):
  - a target with no `price_histories` row is shown as `pending 0/260`, or `no source` when it has no provider or is routed to `holdings_export`, instead of being left out (US7-AS4);
  - `PriceHistoryRow` says what waits (the window, or the split list), and the hint follows it, not `sessions == 0` (US7-AS2).

  Tests in `tests/unit/test_cli.py` and the status tests: targets with no stored history; `pending` with `sessions=1` and the window never filled shows "the history waits for budget"; a filled window waiting for its split list shows "the split list waits for budget".
- [X] T027 TEST-FIRST: fetch the whole split list (REQ-005) in the history pass in `application/price_history.py`, asking from a fixed early date (`# not a setting`, as `FULL_HISTORY_FROM` in the smoke script), so a bar older than the window start is adjusted too. Also apply the current value rule of REQ-016 in `db/price_history.py` `current_indicators` (only values whose `source_series.adjustment` matches the current `use_adjusted_prices`). Tests:
  - the split list request's `from` (tests/unit/test_price_history_use_case.py and tests/contract/test_eodhd.py);
  - a series reaching back before the window start with a split there is adjusted (tests/unit/test_price_history_use_case.py);
  - adjusted on, off, then on again within one day: the current value is the adjusted one (tests/integration/test_price_history_store.py).
- [X] T028 Close the review's test gaps:
  - REQ-002: two targets in one group with different stored session counts, the lower id with more sessions, and a budget for one request: the one with fewer sessions is asked first (tests/unit/test_price_history_use_case.py). TEST-FIRST check: the test fails with the sessions dropped from the sort key.
  - US2-AS7: after switching `use_adjusted_prices`, new values are stored with `source_series.adjustment == "none"` and the earlier ones are kept (tests/unit/test_price_history_use_case.py).
  - US5-AS1: `split_adjust` on `raw_bars` and `splits` from `tech/reference-series.json` gives the fixture's `window` (tests/unit/test_technicals_reference.py).
  - `tests/conftest.py`: move the slow-test hook above the xdist comment, so `@pytest.hookimpl(tryfirst=True)` is back on `pytest_sessionstart`.
  - Then run every check in CLAUDE.md.
- [X] T029 Second review fixes (N1 to N3): the split list hint only once the current window was filled (`first_session` is now a module function in `application/market_data.py`, shared by the update and `status`); a target with no stored state shows `no_api_key` or `no source` as the update would; `pending (split list)` documented in contracts/cli.md. Tests in tests/unit/test_price_history_status.py, each checked to fail with its rule reverted.

---

## Dependencies & Execution Order

- Setup (T001), then Foundational (T002 to T007), then the user stories in order, then Polish.
- T003 comes before T014 to T019. T001 comes before T012, T013 and T014 to T019, which read its fixtures.
- T006 and T007 come before T008 to T011.
- T010 comes before T011; T011 before T012 and T013. T017 needs T011 and T014 to T016.
- T020 needs T017; T021 needs T011 and T017; T022 needs T011 and T017.
- Within a story, finish each task, with its tests passing, before starting the next.

## Parallel opportunities

- Foundational: T002, T003, T004, T005 and T007 touch different files.
- US1: T008 and T009 (two adapters).
- US3: T014, T015 and T016 (one function group each; each appends its own section to the shared fixture and test files).
- Polish: T023 and T024.

## Implementation strategy

- **MVP**: Phases 1 to 5 (US1 to US3). Histories fill within the budget, splits are caught, and every indicator is stored.
- US4 to US6 harden what the MVP stores. US7 makes it visible.
- 25 tasks, within the guide.

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1, US1-AS7, US1-AS8 (REQ-001, REQ-006, REQ-007) | T010, T012 | tests/unit/test_market_data_use_case.py, tests/integration/test_price_history_update.py |
| US1-AS2 to US1-AS6, US1-AS9 (REQ-002, REQ-003) | T011, T012 | tests/unit/test_price_history_use_case.py, tests/integration/test_price_history_update.py |
| US1-AS10 (REQ-002) | T008, T010, T011 | tests/contract/test_eodhd.py, tests/unit/test_price_history_use_case.py |
| US2-AS1 to US2-AS3 (REQ-004) | T013 | tests/integration/test_price_history_update.py |
| US2-AS4 to US2-AS7 (REQ-005) | T013 | tests/unit/test_price_history_use_case.py, tests/integration/test_price_history_update.py |
| US3-AS1 to US3-AS3, US3-AS5 (REQ-009, REQ-010, REQ-011) | T017 | tests/unit/test_price_history_use_case.py |
| US3-AS4 (REQ-013) | T016 | tests/unit/test_technicals.py |
| US4-AS1 (REQ-012, REQ-014) | T014, T015, T016, T018 | tests/unit/test_technicals.py |
| US4-AS2 to US4-AS7 (REQ-014) | T015, T016 | tests/unit/test_technicals.py |
| US4-AS8 (REQ-014) | T017 | tests/unit/test_price_history_use_case.py |
| US4-AS9 (REQ-014) | T003, T005, T018 | tests/unit/test_technicals.py, tests/integration/test_price_history_store.py |
| US5-AS1 to US5-AS4 (REQ-012, REQ-020) | T001, T014 to T016, T019 | tests/unit/test_technicals_reference.py, test_technicals_property.py |
| US6-AS1 to US6-AS3 (REQ-015, REQ-016) | T020 | tests/integration/test_price_history_store.py, test_price_history_update.py |
| US6-AS4 (REQ-016) | T003 | tests/unit/test_technicals.py |
| US7-AS1 to US7-AS5 (REQ-017, REQ-018) | T021 | tests/unit/test_cli.py, tests/integration/test_market_data_import.py |
| REQ-008 (bars stored as given, invalid bars) | T002, T005, T006, T008 | tests/unit/test_market_data_rules.py, tests/integration/test_price_history_store.py, tests/contract/test_eodhd.py |
| REQ-019 (start-up check) | T004 | tests/unit/test_settings.py |
| REQ-021 (logs) | T022 | tests/unit/test_price_history_privacy.py |
| REQ-022 (contract tests, PostgreSQL) | T005, T006, T008, T009 | tests/contract/, tests/integration/test_price_history_store.py |
| REQ-023 (docs) | T024 | verify: the docs list in plan.md is done |
| Edge cases: invalid bar, bad split ratio, split outside the window, two providers, session missing at the provider | T003, T006, T008, T021 | tests/unit/test_technicals.py, tests/integration/test_price_history_store.py, tests/contract/test_eodhd.py, tests/unit/test_cli.py |
| SC-001 to SC-010 | see the rows above | as above |
| SC-011 | T025 | tests/unit/test_technicals_speed.py |
| Review: US7-AS2, US7-AS4 (REQ-018) | T026 | tests/unit/test_cli.py |
| Review: REQ-005 whole split list, REQ-016 current value | T027 | tests/unit/test_price_history_use_case.py, tests/integration/test_price_history_store.py |
| Review 2: US7-AS2 after raising `history_days`, US7-AS4 stand-in rows, import summary text | T029 | tests/unit/test_price_history_status.py |
| Review: REQ-002 order, US2-AS7, US5-AS1, conftest | T028 | tests/unit/test_price_history_use_case.py, test_technicals_reference.py |
