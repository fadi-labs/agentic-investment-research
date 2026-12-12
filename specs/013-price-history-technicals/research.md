# Research: Price history and technical indicators

Decisions behind [plan.md](plan.md). Each gives the decision, why, and what else was weighed. "Not a setting" marks a provider fact or technical constant, written in code with a `# not a setting` comment (principle IV).

## R1. Where the parts live

- **Decision**:
  - `domain/technicals.py` (new): plain values (`Bar`, `SplitEvent`, `IndicatorSpec`, `IndicatorResult`, `HistoryState`, `Unavailable`) and pure functions: `split_adjust`, `history_window`, `needs`, one function per indicator, `compute_indicators`, `series_key`.
  - `domain/market_data.py`: `PricePoint` gains `high`, `low` and `volume_adjusted`; `same_value` compares them.
  - `application/price_history.py` (new): the history pass of the update (history-only and split list requests), the indicator step (specs from `TechnicalsSettings.indicator_specs()`, carried by `MarketDataConfig`), `price_history_status`.
  - `application/market_data.py`: the price request asks for the whole window and stores every bar it returns; the update calls the history pass and the indicator step; the store and calendar ports gain what they need.
  - `infrastructure/market_data/eodhd.py`: the window request, bar parsing, split list request and parsing. `twelvedata.py`: the window request and bar parsing only.
  - `infrastructure/database/price_history.py` (new): the history store; `market_data.py` stores bars with high and low.
- **Why**: the layer rule (`docs/architecture/context.md`). The formulas are pure functions on values, so they are tested without a database and reused by Phase 3 and 5. The history pass needs the budget, retries and attempts of slice 4, so it lives beside it in `application`, in its own module to keep `market_data.py` from growing past 1,400 lines.
- **Alternatives**: a separate `technicals` use case run by its own command was rejected: the spec runs it inside the market data update (REQ-017), and ADR-0018 has no scheduler. Computing indicators in SQL was rejected (ADR-0005: Decimal in the domain, with tests).

## R2. Split-only adjustment from raw bars and split lists

- **Decision** (maintainer, 2026-12-11): store bars as the provider gives them and the provider's split list beside them. The split-adjusted series is worked out in code each time, never stored.
  - **EODHD** (from its docs, read 2026-12-11): `/eod` returns `open`, `high`, `low`, `close` raw ("as traded — not adjusted"), `volume` "adjusted for splits only", and `adjusted_close` adjusted for splits and dividends. One request costs one call whatever its length. `/splits/{symbol}` returns `[{"date": "<ex-date>", "split": "4.000000/1.000000"}]` (new over old; non-standard ratios such as `104.000000/100.000000` occur), accepts `from` and `to`, costs one call, and is included in the free plan (1 year). `adjusted_close` is ignored, as in slice 4.
  - **Twelve Data**: no market is routed to it (spec 012). It gets the window request (`adjust=none`, raw prices and volume) but no split list, so `ProviderDescriptor.has_split_list` is false and its instruments stay `splits_pending` while adjusted prices are on. Decided with the maintainer, 2026-12-11: its splits endpoint's cost and plan are unknown, and it would serve no market.
  - `split_adjust` divides each price of a bar dated before an ex-date by that split's ratio (new ÷ old), for every split after the bar, and multiplies its volume by the same factor unless the adapter declares the volume already split-adjusted (`ProviderDescriptor.volume_split_adjusted`: EODHD yes).
  - Ratios are kept as two exact decimals, new and old, so a 2-for-3 split loses nothing to a repeating decimal.
- **Why**: FR-024 asks for split-adjusted prices, and EODHD has no split-only option on `/eod`. Raw bars never change after a split, so they are stored once and stay true to what the provider said (ADR-0013). A new split changes only the split list, and the series is worked out again.
- **Alternatives**:
  - Scaling OHLC by `adjusted_close ÷ close`: no extra request, but dividend-adjusted (rejected by the maintainer).
  - EODHD's Technical API with `function=splitadjusted`: a second request anyway, its cost and free-plan availability unknown, and it does not return the raw close slice 4 needs.
  - Inferring splits from jumps in raw closes: a heuristic, wrong for non-standard ratios and real crashes.

## R3. One request per due price, asking for the whole window

- **Decision**: the price request (`PriceProvider.latest`) gains a `first: date` argument, the first session of the history window. The adapter asks from that date (EODHD `from=<first>`; Twelve Data `start_date=<first>`, `outputsize` set to the provider's maximum for one request), and `parse_latest` returns every valid bar as `PriceResult.bars`, beside the newest one as before.
  - The first session of the window is the `history_days`-th session of the market's calendar counting back from the latest closed session, read through a new port method `MarketCalendars.session_back(name, last, count)`.
  - Every bar returned is stored with `add_bars` (insert, `on conflict do nothing`). The newest closed bar stays the current price exactly as in slice 4.
  - The slice 4 recordings change only in their `from` parameter, plus `high` and `low`, which most already carry.
  - EODHD's `_LOOKBACK` of 10 days and Twelve Data's `outputsize=2` go away.
- **Why**: one request costs one call whatever its length (EODHD docs, Twelve Data credits per request). Asking for the whole window every time makes backfill, extension, gap filling and resuming one rule with no extra request (REQ-002, REQ-004), and the response is at most about 260 rows.
- **Alternatives**: asking from the newest stored session only (an overlap) saves bytes but needs separate code for backfill, gaps and a moved window, and for split signals that may sit outside the overlap. A separate `history` port method was rejected: the price and the history are one request.

## R4. The history pass: history-only and split list requests

- **Decision**: after the price pass, `application/price_history.py` runs a second pass over the targets routed to a provider:
  1. **History-only** request (the same `latest` request) for a target whose price was not requested in this run and whose window was never filled: no successful answer is stored whose `asked_from` is on or before the current window start (`PriceHistoryState.asked_from`).
  2. **Split list** request, when `technicals.use_adjusted_prices` is true, the provider has a split list, and the list was never fetched or a split was signalled in this run (R5).
  - Order: `fetch_order` groups (holdings, benchmarks, watchlist); within a group the fewest stored sessions first, then instrument id; for each target its history before its split list.
  - Requests go through `send_with_retries` with the same budget, so a full day window leaves the rest `pending` with reason `rate_limit`, and a 429 stops the provider for the run, as in slice 4. The attempt is stored per subject `history:<id>` or `splits:<id>` and source, reusing `fetch_attempts`, so failures wait as slice 4's do and `import --retry-failed` retries them.
  - The pass starts only after every due price has been requested, so it can never take budget from one (REQ-002, US1.5).
- **Why**: the price pass already fills most windows; the second pass handles only the instruments slice 4 skipped as current (right after upgrading) and the split lists.
- **Alternatives**: fetching split lists before prices was rejected (REQ-002). One combined pass interleaving prices and split lists breaks the rule that due prices come first.

## R5. Split signal

- **Decision**: before storing the bars of an answer, compare each with the stored current bar of the same date and provider. A provider that split-adjusts a field (EODHD: volume) signals a split when that field differs for any stored date with a non-zero stored value. The signal marks the target for a split list request in the same run's history pass.
  - A volume correction without a split costs one split list request and changes nothing else.
- **Why**: EODHD rewrites past volumes on a split, and its raw prices never change, so a changed volume is the only free signal in the answer.
- **Alternatives**: a weekly split list refresh for every EODHD instrument costs about one request per instrument per week (3 or 4 a day for 25 instruments), a fifth of the free budget. Comparing `adjusted_close ÷ close` also fires on every dividend.

## R6. Storage

- **Decision**: migration `0005_price_history`:
  - `price_points` gains `high`, `low` (numeric, nullable) and `volume_adjusted` (boolean, not null). Existing rows get `volume_adjusted = (source = 'eodhd')`, which is what EODHD gave. The unique index is rebuilt to include `coalesce(high, -1)`, `coalesce(low, -1)` and `volume_adjusted`. Checks: `high >= low`, `low <= close <= high` when both are present. The append-only trigger stays.
  - `split_lists` (append-only): id, instrument_id, source, retrieved_at, content_key (SHA-256 of the sorted events), unique on (instrument_id, source, content_key). An unchanged list adds no row.
  - `split_events` (append-only): split_list_id, ex_date, ratio_new, ratio_old (numeric, > 0), primary key (split_list_id, ex_date).
  - `price_histories` (state, upserted like `fetch_attempts`): instrument_id, source, state, reason, oldest, newest, sessions, asked_from, split_list_id, splits_checked_at, updated_at.
  - `indicator_values` (append-only): id, instrument_id, as_of, name, component, parameters (jsonb) and parameters_key, status, reason, needed, available, value (numeric), source_series (jsonb), series_key, computed_at. Unique on (instrument_id, as_of, name, component, parameters_key, series_key).
- **Why**: bars are price points (domain model), so one table holds both. Split lists are versioned so an indicator value names exactly the list it used. `series_key` is the SHA-256 of the canonical inputs (dates and values of the adjusted bars used, and the benchmark's for relative strength), so computing again from the same data hits the unique key and adds nothing (REQ-016, AC 6).
- **Alternatives**: a separate `bars` table duplicates slice 4's points and its uniqueness. Storing the adjusted series duplicates data that is cheap to work out and would need rewriting after each split. One row per indicator with a jsonb of values loses exact numerics; MACD and the 52-week range instead store one row per component (`line`, `signal`, `histogram`; `from_high`, `from_low`).

## R7. Reading the window

- **Decision**: for an instrument and its routed provider, the bars are, per session date, the stored bar with the latest retrieval among those with that source (`holdings_export` rows never count). The window is the newest `history_days` of them up to the newest closed session (`history_window`). Missing calendar sessions are counted for `status` with `MarketCalendars.sessions_between`, and are not filled.
- **Why**: the latest retrieval is the provider's latest word for that date; after a split, EODHD's rewritten volumes win, which `split_adjust` then leaves alone.
- **Alternatives**: mixing sources per date was rejected: one series, one provider.

## R8. Formulas, conventions and precision

- **Decision**: the formulas are those of spec REQ-012, in TA-Lib's conventions, so an established implementation can check them:
  - EMA seeded with the SMA of the window's first n closes.
  - MACD: both EMAs start at the window's s-th session, the fast one seeded with the SMA of the f closes ending there; the signal is an EMA seeded with the SMA of its first g line values.
  - RSI and ATR: Wilder smoothing seeded with simple means of the first p changes or true ranges; the true range starts at the second bar.
  - Arithmetic runs in a local `decimal` context with 34 significant digits and `ROUND_HALF_EVEN` (`_PRECISION = 34  # not a setting`). Values are stored unrounded at that precision, and rounded only when shown.
  - Any bar that ATR or the 52-week range reads with a missing high or low makes that indicator `missing_high_low`. For ATR that is every bar of the window, because Wilder smoothing carries every bar.
- **Why**: one documented convention, shared with the reference, removes seed differences that would otherwise show at the boundary cases (spec US4.1, SC-004).
- **Alternatives**: pandas' `ewm(adjust=False)` seeds with the first value; rejected because no reference agrees with it at the boundary and it is not Wilder's method.

## R9. Reference values

- **Decision**:
  - `scripts/make_indicator_references.py`, a standalone script with PEP 723 inline metadata that pins `TA-Lib` and `numpy`, run by hand with `uv run scripts/make_indicator_references.py`. It is not a project dependency, so the test suite never imports TA-Lib (REQ-020).
  - It builds a synthetic series of 300 sessions from a seeded random walk, with a planted 2-for-1 split, a reverse split, a flat stretch of 15 sessions, a zero-volume day and a missing session, and writes `tests/fixtures/synthetic/technicals/reference-series.json`: the raw bars, the split list, and, for the default parameters and the boundary periods, TA-Lib's SMA, EMA, MACD, RSI and ATR on the split-adjusted window, rounded to 10 decimals. The header records the library, its version, the script and the command.
  - The 52-week range, the volume ratio and relative strength are not in TA-Lib. The script works them out with `fractions.Fraction`, separately from the production code, and the fixture says so.
  - `tests/fixtures/synthetic/technicals/hand-worked.json`: about 20 bars per indicator with every intermediate step written out (gains, losses, the averages, true ranges, the EMA steps), checked by hand when written.
  - Tests compare after rounding both sides to 6 decimals (TA-Lib's double precision is good to about 12 significant digits) and compare hand-worked cases exactly.
- **Why**: the published examples are not usable: StockCharts' RSI and ATR examples are images and their spreadsheets are gone (checked 2026-12-11), and Wilder's book is not machine-readable. TA-Lib is an independent C implementation, and the spec now asks for hand-worked cases instead of published ones.
- **Alternatives**: `pandas-ta` and `ta` use different seeds (R8). `tulipy` has no wheels for Python 3.13.

## R10. When indicators are computed

- **Decision**: the indicator step runs at the end of every market data update, for every held, benchmark and watchlist target, routed or not. It reads the window, the newest split list and the benchmark's window, computes every configured indicator, and inserts each result with `on conflict do nothing`. A target with no bars gets `no_history` for all; a target needing a split list it does not have gets `splits_pending`.
- **Why**: about 50 targets × 13 values is a few hundred inserts that mostly hit the unique key; no "changed since" bookkeeping is needed, and a settings change takes effect on the next update with no special case.
- **Alternatives**: computing only for targets whose bars changed needs a watermark per target and misses settings changes.

## R11. Start-up check of `history_days`

- **Decision**: a validator on `TechnicalsSettings` uses `domain.technicals.needs` for each count-based indicator (SMA, EMA, MACD, RSI, ATR, volume ratio, relative strength) and stops start-up when `history_days` is below the largest, naming `technicals.history_days` and the indicator setting but no value, as `SettingsError` requires: `technicals.history_days: too short for technicals.indicators.sma`. The 52-week range is a span of dates, not a count, and is not checked. The settings version is unchanged: no key is added and the defaults pass.
- **Why**: REQ-019, NFR-081. A setting that can never give a value is a mistake to catch early.

## R12. Output and logs

- **Decision**:
  - `import` adds `Price history:` and `Indicators:` lines after `Market data:` ([contracts/cli.md](contracts/cli.md)).
  - `status` adds a `Price history and indicators` section after `Market data`.
  - Logs: events `price_history_updated` (provider, backfilled, extended, pending, failed, split_lists, splits_signalled, requests, duration_ms) and `indicators_computed` (computed, already_stored, unavailable, duration_ms), added to the log-field allow-list. No instrument, symbol, price, volume or value.
- **Why**: REQ-017, REQ-018, REQ-021.

## R13. Smoke script and brd/05

- **Decision**: `scripts/smoke_providers.py` gains, for EODHD, a history request from 260 sessions back and a split list request for a public listing with a known split, and reports rows returned, whether high, low and volume are present, and whether the split list parses. The maintainer runs it and pastes the block into brd/05, which also gets the corrections of spec REQ-023.
- **Why**: confirms on the live APIs what R2 takes from the docs (EODHD splits on the free plan).

## R14. Size

About 22 tasks: settings check, domain values and `split_adjust`, eight indicator functions (in three tasks with their tests), reference script and fixtures, migration and stores, adapters and contract tests, the history pass, the indicator step, status and CLI, privacy and logs, integration tests, docs. Within the 25-task guide.
