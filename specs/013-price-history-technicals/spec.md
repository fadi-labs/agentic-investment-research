# Feature Specification: Price history and technical indicators

**Feature Branch**: `feat/spec-013-price-history-technicals`

**Created**: 2026-12-11

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 2, slice 5 in `docs/phases/phase-02-data-foundation.md` | **BRD**: FR-024, FR-025, FR-026, FR-081 (history part of `import` and `status`), NFR-010, NFR-020, NFR-022, NFR-033, NFR-050, NFR-055, NFR-081 | **ADRs**: ADR-0005, ADR-0006, ADR-0013, ADR-0018

**Input**: User description: "Phase 2, slice 5 "Price history and technical indicators" from docs/phases/phase-02-data-foundation.md. Backfill split-adjusted end-of-day prices and volume up to technicals.history_days within provider rate limits, then compute every indicator in technicals.yaml in code, store each value with its as-of date, parameters and source series, and return "unavailable" when history is too short. Test every indicator against independent reference values. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-024, FR-025, FR-026, NFR-033, ADR-0005."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: every indicator formula against independent reference values, the "unavailable" rule (never estimated), the split check, storing each value once, the backfill budget and its order, and keeping instruments and values out of logs. Adapters are tested by contract tests on synthetic recordings served by the Phase 1 replay client, with the network guard on (NFR-050). Storage is tested against a real PostgreSQL (NFR-055).

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation. Terms from specs 008 to 012 keep their meaning: **instrument**, **held instrument**, **benchmark**, **watchlist instrument**, **price point**, **router**, **`holdings_export`**, **session**, **latest closed session**, **market data update**, **rate limit**, **priority order** (holdings, then benchmarks, then the watchlist). New here:

- A **history** is the stored daily bars of one instrument from one provider: for each session, close, high, low and volume, as the provider gave them, plus the instrument's **split events** from that provider (ex-date and ratio).
- The **split-adjusted series** is worked out in code from the history: prices before a split are divided by its ratio and volumes multiplied by it, unless the provider already adjusted that field. Dividends are not adjusted. With `technicals.use_adjusted_prices: false` the bars are used unadjusted.
- The **history window** of an instrument is its newest `technicals.history_days` sessions, ending at its newest stored session.
- **Backfill** fills the history window the first time. **Extending** adds the sessions that closed since the newest stored one. One request returns any length of history, so both ride on the price request whenever the price is due.
- A **split list** request fetches an instrument's split events from its provider.
- **Completeness** of a history: sessions stored in the window against `technicals.history_days`, and its state: `complete`, `limited` (the provider returned all it has, but fewer sessions than asked), `pending` (not fetched yet, waiting for budget), `failed` (with the slice 4 reason), or `no source` (routed to `holdings_export`, which has no history).
- An **indicator value** is one configured indicator for one instrument on one as-of date: its name, parameters, value (or values, for MACD), the history it came from (the **source series**), and status `ok` or `unavailable` with a reason.
- The **source series** names the instrument, provider, adjustment, the first and last sessions used and the split events applied, so the value can be computed again from stored data.

### User Story 1 - Backfill the history the indicators need (Priority: P1)

Each held, benchmark and watchlist instrument routed to a price provider gets up to `technicals.history_days` sessions of split-adjusted daily bars with volume. When its current price is due, the one request for that price also brings its whole history window. One more request per instrument fetches its split list, the first time only. Requests that are not for a due price (a split list, or a history whose price was already current) use only the budget left after current prices, and continue on the next run where they stopped.

**Why this priority**: No indicator can be computed without history (FR-026), and EODHD's free plan allows 20 requests a day for all markets (brd/05).

**Independent Test**: With a frozen clock, a small test rate limit, synthetic instruments and synthetic history recordings, run the market data update on several days and read back the stored bars, the requests sent and the completeness states.

**Acceptance Scenarios**:

1. **Given** `history_days: 260`, an `XCSE` holding routed to EODHD with no stored history, and a recording with 300 daily bars, **When** the update runs, **Then** the newest 260 sessions up to the latest closed session are stored as given (close, high, low and volume, with which of them EODHD already split-adjusted), with source `eodhd` and retrieval time; its split list is fetched with one more request and stored; and the history is `complete`.
2. **Given** `eodhd.rate_limit: {requests: 20, per: day}`, 10 instruments routed to EODHD with no history and their current prices due, **When** the update runs, **Then** exactly 20 requests reach EODHD: first 10 price requests, each storing the current price as slice 4 does and the whole history window, then 10 split lists; all 10 histories are `complete` or `limited` the same day.
3. **Given** the same limit and 15 such instruments, **When** the update runs, **Then** the 15 price requests go first, then 5 split lists in the priority order; the other 10 histories are `pending` with reason `rate_limit` and get their split lists on the next update.
4. **Given** `eodhd.rate_limit: {requests: 8, per: day}`, 3 held instruments, 1 benchmark and 2 watchlist instruments, all routed to EODHD, all current prices already fetched today (as right after upgrading from slice 4), and no history stored, **When** the update runs, **Then** 8 requests are sent, a history and a split list each for the 3 holdings and then the benchmark; the 2 watchlist histories are `pending` with reason `rate_limit`, and the command says so.
5. **Given** the run above, and the next day is a Saturday so no current price is due, **When** the update runs, **Then** the 2 watchlist histories and their split lists are fetched (4 requests), and nothing is requested again for the 4 histories already stored.
6. **Given** a budget of 3 left, current prices due for 3 instruments that already have complete histories, and 2 other instruments whose prices are current but whose histories are missing, **When** the update runs, **Then** the 3 current prices are fetched and no history-only or split list request is sent: history never takes budget from a current price that is due (phase AC 1).
7. **Given** a recording that returns only 249 bars for a 260-session request, **When** the update runs, **Then** the 249 bars are stored, the history is `limited` with its oldest date, and no history-only request is ever made for the older sessions; later price requests still ask for the whole window, at no extra cost.
8. **Given** a held instrument on `XETR`, routed to `holdings_export`, **When** the update runs, **Then** no history request is sent for it, its history is `no source`, and `status` suggests routing the market to a price provider.
9. **Given** an update that stopped after storing 2 of 5 histories (a failure, the budget, or the process ended), **When** the update runs again, **Then** the 2 stored histories are not requested again and the other 3 are, in the priority order.
10. **Given** a history request that fails with a timeout, HTTP 5xx, HTTP 429, 401, 404 or an invalid body, **When** the update runs, **Then** the slice 4 rules for that failure apply (retries, `rate_limit`, `unauthorised`, `not_found`, `invalid_response`), no bar from that answer is stored, the history is `failed` with that reason, and the other instruments continue.

---

### User Story 2 - Keep history current and correct after splits (Priority: P1)

Once a history is stored, each update adds the sessions that closed since, and spots a split from the provider's answer, so the series the indicators use stays consistent.

**Why this priority**: A split that is not caught makes every average, high and low wrong at once (FR-024).

**Independent Test**: Synthetic recordings that return new sessions, a gap of several sessions, and a split between two updates.

**Acceptance Scenarios**:

1. **Given** a complete history ending Wednesday, and Thursday and Friday have closed, **When** the update runs, **Then** Thursday and Friday are added, the window still holds the newest 260 sessions, and older stored bars are kept.
2. **Given** a complete history routed to a provider with a per-day limit, **When** the update runs on a day a session has closed, **Then** keeping the history current sends no request beyond the one slice 4 already sends for the instrument's current price, unless that answer signals a split (scenario 4).
3. **Given** the update has not run for 3 weeks, **When** it runs, **Then** every session since the newest stored one is added by the one price request.
4. **Given** a 2-for-1 split, so that the provider's split-adjusted figures for already stored sessions change (for EODHD, their volume doubles), **When** the update extends the history, **Then** the change is detected, the split list is fetched again with one request, the new split is applied to every bar before its ex-date, the stored bars are kept unchanged (ADR-0013), and the indicators are computed from the new split-adjusted series only.
5. **Given** an instrument routed to a provider that offers no split list (Twelve Data in this slice) and `use_adjusted_prices: true`, **When** the update runs, **Then** its bars are stored, no split list request is sent, and every indicator is `unavailable` with reason `splits_pending`; with `use_adjusted_prices: false` its indicators are computed.
6. **Given** stored sessions whose provider values are unchanged, **When** the update extends the history, **Then** no split list is requested and no bar is stored twice.
7. **Given** `use_adjusted_prices` changes from `true` to `false`, **When** the update runs, **Then** no request is sent for it, indicators are computed again from the same stored bars without split adjustment, stored as new values whose source series says so, and no indicator mixes adjusted and unadjusted bars.

---

### User Story 3 - Every configured indicator, computed in code (Priority: P1)

After the history is updated, every indicator in `technicals.indicators` is computed for each instrument with history, from stored bars, with parameters from settings only, and stored with its as-of date, parameters, source series and status.

**Why this priority**: Phase 3 agents and Phase 5 triggers read these values; a model never computes them (FR-024, FR-025, NFR-033, ADR-0005).

**Independent Test**: Synthetic histories of known bars; compute, read back the stored values, and compare with the formulas in REQ-012.

**Acceptance Scenarios**:

1. **Given** default `technicals.yaml` and a complete synthetic history ending 2026-12-10, **When** indicators are computed, **Then** these values are stored, each with as-of date 2026-12-10, its parameters and the source series: SMA 20, 50 and 200; EMA 12 and 26; MACD 12/26/9 (line, signal and histogram); RSI 14; ATR 14; distance from the 52-week high and from the 52-week low; volume ratio 20; and relative strength over 63 sessions against the market's benchmark.
2. **Given** `indicators.sma: [10, 30]` set in `config/local/technicals.yaml`, **When** indicators are computed, **Then** SMA 10 and SMA 30 are stored and SMA 20, 50 and 200 are not; no code change was needed.
3. **Given** `indicators.range_52w: false`, **When** indicators are computed, **Then** no 52-week distance is stored.
4. **Given** each value, **When** it is read back, **Then** it is an exact decimal, and its unit follows REQ-013: prices in the instrument's currency, RSI from 0 to 100, distances and relative strength in percent, volume ratio as a plain ratio.
5. **Given** a held instrument, a benchmark and a watchlist instrument with history, **When** the update runs, **Then** indicators are computed for all three; no indicator is computed for a past instrument.

---

### User Story 4 - "Unavailable", never estimated (Priority: P1)

When an indicator lacks the data it needs, its value is stored and shown as `unavailable` with the reason, and no number is given.

**Why this priority**: An indicator worked out from too little data looks as trustworthy as a real one (FR-025, constitution VI).

**Independent Test**: Synthetic histories that are one session short of each indicator's need, and exactly at it.

**Acceptance Scenarios**:

1. **Given** a history of 199 sessions, **When** indicators are computed, **Then** SMA 200 is `unavailable` with reason `insufficient_history`, needing 200 and having 199; **Given** 200 sessions, **Then** SMA 200 is `ok`. The same boundary holds for every indicator, with the needs in REQ-012.
2. **Given** a history that does not reach back 52 weeks from its newest session, **When** indicators are computed, **Then** both 52-week distances are `unavailable` with reason `insufficient_history`.
3. **Given** `benchmark_per_market.XCSE: null`, **When** indicators are computed for an `XCSE` instrument, **Then** relative strength is `unavailable` with reason `no_benchmark`; **Given** a benchmark whose history is shorter than the lookback, **Then** the reason is `benchmark_history`.
4. **Given** the benchmark itself, **When** indicators are computed for it, **Then** its relative strength is `unavailable` with reason `own_benchmark`.
5. **Given** a session in the volume ratio window with no volume, **When** indicators are computed, **Then** the volume ratio is `unavailable` with reason `missing_volume`; **Given** the average volume of the window is 0, **Then** the reason is `no_volume`.
6. **Given** a bar with no high or low in the ATR or 52-week window, **When** indicators are computed, **Then** that indicator is `unavailable` with reason `missing_high_low`.
7. **Given** closes that do not change at all over the RSI window, **When** RSI is computed, **Then** it is `unavailable` with reason `no_price_change`.
8. **Given** an instrument with history `no source` or `failed` and no stored bars, **When** indicators are computed, **Then** every configured indicator is `unavailable` with reason `no_history`.
9. **Given** any `unavailable` value, **When** it is stored or shown, **Then** it has no number, not even 0 or the last known value.

---

### User Story 5 - Values match independent references (Priority: P1)

Each indicator is tested against reference values that did not come from the code under test, on fixtures that include a split, a gap in trading and a flat stretch.

**Why this priority**: NFR-033 and phase AC 5; a formula slip would be repeated in every report.

**Independent Test**: Run the indicator tests on the reference fixtures; every value matches.

**Acceptance Scenarios**:

1. **Given** a synthetic history of at least 300 sessions and reference values for every indicator and default parameter, produced by an independent source (REQ-020), **When** the indicators are computed, **Then** each matches its reference at the precision the reference gives, and never at fewer than 4 decimals for a library-made reference.
2. **Given** a short hand-worked case for each indicator (about 20 bars, with every intermediate step written out in the fixture, such as Wilder's average gain and loss for RSI and the true ranges for ATR), **When** the indicators are computed on its input, **Then** they match the worked values exactly.
3. **Given** the reference fixtures, **When** a reviewer reads them, **Then** each states where its values came from: the source, its version, and how it was run or where it was published.
4. **Given** generated histories, **When** property tests run, **Then** every SMA lies between the window's lowest and highest close, RSI lies from 0 to 100, ATR is not negative, the distance from the 52-week high is not above 0, and the distance from the 52-week low is not below 0.

---

### User Story 6 - Same prices, same values, stored once (Priority: P1)

Computing again from the same bars and settings gives the same values and stores nothing new; a change in bars or settings gives new values, and the old ones stay.

**Why this priority**: Phase AC 6 and NFR-022; later the track record needs to know which value was known when (ADR-0013).

**Independent Test**: Compute twice, count rows; change a bar version or a parameter, compute again, count rows.

**Acceptance Scenarios**:

1. **Given** indicators computed for an as-of date, **When** they are computed again with the same bars and settings, **Then** every value is identical and no row is added.
2. **Given** `indicators.rsi.period` changed from 14 to 10, **When** indicators are computed, **Then** RSI 10 is stored as a new value and RSI 14's earlier values are kept.
3. **Given** a new series after a split (User Story 2), **When** indicators are computed for the same as-of date, **Then** new values are stored with the new source series, the earlier values are kept, and the current value is the one from the newest series.
4. **Given** two instruments and the same bars in a different order of arrival, **When** indicators are computed, **Then** the values are the same.

---

### User Story 7 - See how complete each history is (Priority: P2)

`status` shows, per instrument, how complete its history is, and how many indicators are available.

**Why this priority**: Phase AC 7; the investor needs to know why an indicator is unavailable and whether waiting will help.

**Independent Test**: Seed histories in each state and run `status`.

**Acceptance Scenarios**:

1. **Given** histories in each state, **When** `status` runs, **Then** each held, benchmark and watchlist instrument shows its history state, sessions stored of `history_days`, oldest and newest session, and the number of indicators `ok` and `unavailable`, with the most common reason.
2. **Given** a `pending` history, **When** `status` runs, **Then** it says whether the history or the split list waits, and why: the provider's rate limit, in which case it continues on the next update, or not asked for yet, in which case the next update asks for it.
3. **Given** a `limited` history, **When** `status` runs, **Then** it shows that the provider returned no older sessions, and the date of the oldest one.
4. **Given** no stored history, **When** `status` runs, **Then** it still works and shows every instrument as `pending` or `no source`.
5. **Given** `import` ran the update, **When** its output ends, **Then** the market data summary also counts histories backfilled, extended, pending and failed, and indicators computed and unavailable, per provider.

### Edge Cases

- **History settings too short for an indicator**: `history_days: 100` with `sma: [200]` stops start-up with a message naming both settings, because SMA 200 could never be available (REQ-019).
- **Newly listed instrument**: the provider returns fewer sessions than asked; the history is `limited` and grows day by day; each indicator becomes `ok` when its own need is met, before the window is full.
- **Session missing at the provider** (a trading halt): the bars are the provider's, as given. A missing session is not filled or interpolated; windows count stored bars. `status` shows the count of sessions of the market's calendar with no bar.
- **Bar for a session still open**: never stored, as in slice 4.
- **Bar with high below low, a close outside high and low, or a price that is not positive**: the answer is `invalid_response` and no bar from it is stored.
- **Benchmark on another exchange or in another currency than the instrument**: relative strength compares each in its own currency, on the instrument's as-of date with the benchmark's newest bar on or before it. If that bar is more than one session of the instrument's market older, the reason is `benchmark_history`.
- **Benchmark set or changed**: the new benchmark is backfilled like any instrument, in the benchmark group; relative strength uses the benchmark set at compute time and names it in the source series.
- **Instrument re-resolved to another market**: history belongs to the instrument id, as in slice 4; the new instrument starts empty.
- **Two providers for one instrument** after a routing change: each keeps its own history; indicators use the routed provider's.
- **Split on the newest session**: caught on the next update whose answer shows it; until then indicators use the series as known.
- **A split list that names a split outside the window**: kept, and has no effect on the window's bars.
- **A split ratio that is not a positive number**: the split list answer is `invalid_response`, and the earlier list is kept.
- **Provider answers with extra fields**: ignored; a missing required field is `invalid_response`.

## Requirements *(mandatory)*

### Functional Requirements

**History**

- **REQ-001** (FR-026, FR-024): The market data update MUST, after current prices, backfill each held, benchmark and watchlist instrument routed to a price provider with up to `technicals.history_days` sessions of daily bars, ending at the latest closed session. Each bar MUST hold close, high, low, volume when given, and which of its fields the provider already split-adjusted.
- **REQ-002** (FR-026, FR-014): When an instrument's current price is due, the one request for that price MUST ask for the whole history window, so the price and the history come from one request. A history-only request is made only for an instrument whose price is not due and whose window is missing sessions at its newest end. History-only and split list requests MUST NOT be sent while a current price that is due has not yet been requested. All of them MUST use the slice 4 budget, priority order, timeouts, retries and failure rules. Within a group, they go to the instrument with the fewest stored sessions first, then by instrument id, and an instrument's history comes before its split list.
- **REQ-003** (FR-026): Backfill MUST resume: a history already stored is not requested again, except for the sessions missing at its newest end, and a split list already stored is not requested again except as REQ-005 says.
- **REQ-004** (FR-026): Once a history is stored, each update MUST extend it with the sessions that closed since its newest stored session. Extending MUST NOT add a request beyond the one slice 4 sends for the current price, except a split list request under REQ-005.
- **REQ-005** (FR-024, ADR-0013): When `use_adjusted_prices` is true, each instrument's whole split list (not only the window's) MUST be fetched with one request when its history is first stored, and again only when the provider's answer signals a split (a field the provider split-adjusts changed for a stored session). A provider that offers no split list gets no split list request, and its instruments have no split-adjusted series. When `use_adjusted_prices` is true, the indicators MUST use the bars adjusted with every split event in the newest list, and an instrument whose split list was never fetched has no split-adjusted series yet. A changed bar is stored as a new bar beside the old one; stored bars and split lists MUST never be changed or deleted.
- **REQ-006** (FR-026): When the provider returns fewer sessions than asked, what it gave MUST be stored and the history marked `limited`; a `limited` history MUST NOT cause a history-only request for older sessions.
- **REQ-007** (FR-026, FR-010): An instrument routed to `holdings_export` MUST get no history request; its history is `no source`. Past instruments MUST get no history.
- **REQ-008** (FR-012, ADR-0005, ADR-0013): Each bar MUST be stored as exact decimals as received, with instrument, session date, source, retrieval time, the market close time of the session, and which fields the provider split-adjusted; each split event MUST be stored with its ex-date, ratio (new shares over old, as an exact decimal), source and retrieval time. A bar equal to a stored one MUST NOT be stored again. An answer with high below low, a close outside high and low, a price that is not positive, or a session still open MUST NOT be stored, as `invalid_response` for the first three.

**Indicators**

- **REQ-009** (FR-024, NFR-033, ADR-0005): After the history step of the update, every indicator configured in `technicals.indicators` MUST be computed in deterministic code, with exact decimals, for each held, benchmark and watchlist instrument, from its stored bars, split-adjusted as REQ-005 says. No model takes part.
- **REQ-010** (FR-024, constitution IV): Every period, lookback and on/off switch MUST come from `technicals.indicators`; no indicator parameter is a constant in code.
- **REQ-011** (FR-025): Each indicator is computed for the newest session of the instrument's series, its as-of date. Values for earlier as-of dates stay stored.
- **REQ-012** (FR-024, NFR-033): The indicators MUST follow these formulas on the history window, with `c`, `h`, `l` and `v` the close, high, low and volume of each bar, oldest first. "Needs" is the fewest bars for an `ok` value:

  | Indicator | Formula | Needs |
  | --- | --- | --- |
  | SMA n | mean of the last n closes | n |
  | EMA n | seeded with the SMA of the window's first n closes, then `EMA = EMA_prev + α(c − EMA_prev)`, `α = 2/(n+1)` | n |
  | MACD f/s/g | EMA f and EMA s both start at the window's s-th session, each seeded with the SMA of its own last f or s closes there; line = EMA f − EMA s; signal = EMA g of the line, seeded with the SMA of its first g values; histogram = line − signal | s + g − 1 |
  | RSI p (Wilder) | gains and losses of close-to-close changes; first averages = simple mean of the first p; then `avg = (avg_prev × (p − 1) + x) / p`; `RSI = 100 − 100 / (1 + avg_gain / avg_loss)`, and 100 when the average loss is 0 and the average gain is not | p + 1 |
  | ATR p (Wilder) | true range = max(h − l, \|h − c_prev\|, \|l − c_prev\|) from the second bar; first ATR = mean of the first p; then Wilder smoothing as RSI | p + 1 |
  | 52-week distance | high = highest h, low = lowest l over the bars dated within the 52 weeks (364 days) up to the as-of date; distances = (c / high − 1) × 100 and (c / low − 1) × 100 | bars back to the start of those 52 weeks |
  | Volume ratio p | v of the as-of session ÷ mean v of the p sessions before it | p + 1 |
  | Relative strength L | ((1 + r_i) / (1 + r_b) − 1) × 100, where r = c_t / c_{t−L} − 1 for the instrument and for its market's benchmark | L + 1 for both |

- **REQ-013** (FR-025): Moving averages, MACD and ATR MUST be in the instrument's price currency; RSI from 0 to 100; distances and relative strength in percent; the volume ratio a plain ratio. Values are stored unrounded at the working precision; rounding happens only when shown.
- **REQ-014** (FR-025): When an indicator lacks its need, the value MUST be stored as `unavailable` with no number and one reason: `insufficient_history` (with the sessions needed and available; in calendar days for the 52-week range, which needs a span of dates), `no_history`, `splits_pending`, `no_benchmark`, `benchmark_history`, `own_benchmark`, `missing_volume`, `no_volume`, `missing_high_low` or `no_price_change`. Nothing is estimated, carried forward or filled in.
- **REQ-015** (FR-025, ADR-0013): Each indicator value MUST be stored with instrument, as-of date, name, parameters, value or values, status, reason, the source series (provider, adjustment, first and last session used, the bars and split events used, and for relative strength the benchmark's series too) and the time it was computed.
- **REQ-016** (FR-025, NFR-022): A value MUST be stored at most once per instrument, as-of date, name, parameters and source series. Computing again from the same bars and settings MUST add nothing. The current value for an instrument, name and parameters is, among the values whose adjustment matches the current `use_adjusted_prices`, the one with the newest as-of date, then the latest computed.

**Commands and settings**

- **REQ-017** (FR-081): `import` MUST run the history step and then the indicator step inside the slice 4 market data update, also when no file was imported, and add to its summary the histories backfilled, extended, pending and failed, and the indicators computed and unavailable, per provider. Failures here MUST NOT change `import`'s exit code.
- **REQ-018** (FR-081): `status` MUST show, for each held, benchmark and watchlist instrument, its history state, sessions stored of `history_days`, oldest and newest session, the count of calendar sessions with no bar, and the counts of indicators `ok` and `unavailable` with the most common reason. A `pending` history MUST say what waits: the history window for the current `history_days`, or the split list. An instrument with no stored history state is shown as the update would store it, as far as what is stored tells (`no source` when routed to `holdings_export` or when its price request found no source for its market; `pending` with reason `no_api_key` without an API key; otherwise `pending`), never left out. `status` MUST work with no stored history.
- **REQ-019** (NFR-081): Start-up MUST fail, naming `technicals.history_days` and the indicator setting, when `history_days` is below the need of any configured count-based indicator in REQ-012.
- **REQ-020** (NFR-033): Reference values MUST come from a source independent of the code under test: an established implementation run outside the test suite, or a hand-worked case whose steps are written out so a reviewer can check them. Each fixture MUST record its source, version and how the values were made. Such a library MUST NOT become a runtime dependency.
- **REQ-021** (NFR-010): Logs and traces of the history and indicator steps MUST NOT contain instrument names, ISINs, tickers, provider symbols, prices, volumes, indicator values or request addresses; they MAY contain provider names, counts, states, reasons and durations.
- **REQ-022** (NFR-050, NFR-055): History answers MUST be covered by contract tests on hand-written synthetic recordings through the replay client: a full history, a short history, a split signal, a split list (with a forward, a reverse and a non-standard ratio), a gap, an invalid bar and each failure kind. Storage MUST be tested against a real PostgreSQL.
- **REQ-023** (supporting): `docs/brd/05-data-sources.md` MUST be corrected: EODHD's free year (about 249 sessions) is below the default 260, so such histories stay `limited` until they grow; and indicators become available one by one as their needs are met, not only when the history is complete. The domain model MUST gain the bar's high, low and which fields are split-adjusted, the split event, and the indicator value's reason.

### Key Entities *(include if feature involves data)*

- **PricePoint** (domain model, extended): a bar now also holds high and low, and which of its fields (prices, volume) the provider split-adjusted. Bars are stored as given; the split-adjusted series is never stored, only worked out.
- **SplitEvent** (new): one split of an instrument at one provider: ex-date, ratio, source, retrieval time.
- **PriceHistory** (new): one instrument's history at one provider: state (`complete`, `limited`, `pending`, `failed`, `no source`), reason, oldest and newest session, and when the split list was last fetched.
- **IndicatorValue** (domain model): instrument, as-of date, name, parameters, value or values, status (`ok`, `unavailable`), reason, source series and computed time.

## Non-goals *(mandatory)*

- The `get_technicals` agent tool and the %-only serializers (FR-027, FR-028, Phase 3).
- Technical triggers (`technicals.triggers`) and paper-trade stops and targets (`technicals.paper_trade`), Phase 5. Their settings stay as validated today.
- Returns and risk measures: volatility, drawdown, beta, correlation (FR-055, FR-056, Phase 4).
- Indicator values for past as-of dates beyond the one computed each update, and backtests (E8).
- Dividend-adjusted series, intraday bars, and history from `holdings_export`.
- Converting prices between currencies for relative strength (slice 7 owns FX conversion).
- The update step's period and gap tracking (Phase 4, FR-085).

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: which instruments have history reveals holdings. Requests carry only symbols and dates. Logs and traces hold no instrument identifiers, prices, volumes or indicator values (REQ-021). Fixtures and recordings are synthetic; reference values are worked out from synthetic series.
- **Sent to models**: None. No model is used in this slice (NFR-033).
- **Provenance**: every bar keeps source, retrieval time, session date, close time and adjustment; every indicator value keeps its source series, parameters and computed time. Bars are kept as given and split lists are kept beside earlier ones, so each value can be worked out again as it was known (ADR-0013).
- **Settings**: uses `technicals.history_days`, `technicals.use_adjusted_prices`, `technicals.indicators.*`, `markets.benchmark_per_market`, `markets.exchange_calendars`, `providers.prices.routing`, `providers.<provider>.rate_limit`, `timeout_seconds`, `max_retries`, and `providers.cache_ttl.reference_data_days`. No new setting; the settings version is unchanged. One new start-up check (REQ-019).
- **Running cost**: free tiers only. A first backfill rides on the instrument's due price request and costs one more request, for its split list (REQ-002, REQ-005). Keeping a history current costs no extra request, except one split list request when a split is signalled (REQ-004). The stored rate-limit windows are the cap. No model cost.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001** (AC 1): On synthetic recordings, 100% of routed held, benchmark and watchlist instruments reach `complete` or `limited` within the runs their budget allows; no window exceeds a provider's limit; a run resumes without asking again for a stored history; history never displaces a due current price.
- **SC-002** (AC 2): Every indicator and parameter in default `technicals.yaml` is stored for a complete synthetic history, and changing any parameter in `config/local/` changes what is stored with no code change.
- **SC-003** (AC 3): 100% of stored indicator values carry as-of date, parameters, source series and status.
- **SC-004** (AC 4): For every indicator, one session below its need gives `unavailable` with the right reason and no number, and exactly its need gives `ok`.
- **SC-005** (AC 5): Every indicator matches independent reference values on the fixtures, including a hand-worked case per indicator, and every fixture names its source.
- **SC-006** (AC 6): Computing twice from the same bars and settings adds 0 rows and gives identical values.
- **SC-007** (AC 7): `status` shows history state and completeness for every held, benchmark and watchlist instrument.
- **SC-008**: A planted 2-for-1 split is detected on the next update whose answer shows it, at the cost of one split list request, and no indicator after it uses a bar before the ex-date unadjusted.
- **SC-009**: With complete histories and no split signalled, a daily update sends the same number of requests as slice 4 alone; a first backfill adds exactly one request per instrument, its split list.
- **SC-010**: No log line or trace of the history or indicator steps contains a seeded instrument identifier, price, volume or indicator value.
- **SC-011**: Computing every default indicator for 100 instruments with 260 sessions each takes under 5 seconds on the maintainer's machine.

## Assumptions

- Slice 4 (spec 012) is merged first: its providers, symbols, router, budget, failure states, freshness and market data update are reused, except that the price request asks for the whole history window (REQ-002, REQ-004).
- One EODHD request returns a whole year of daily bars together with the newest close, and costs one call whatever its length (brd/05, EODHD docs), so the combined request costs the same as slice 4's.
- No market is routed to Twelve Data (spec 012, brd/05). In this slice it gets the window request but no split list, so with adjusted prices on, a market routed to it shows `splits_pending`. Its split list is a follow-up if a paid plan is ever used.
- The 20-request daily limit still caps the number of instruments on EODHD: beyond about 20, not every price is refreshed every day, as in slice 4; histories follow the same rotation.
- "Split-adjusted" follows FR-024 literally: splits are adjusted, dividends are not, matching common charting practice. Decided 2026-12-11: EODHD gives raw prices, split-adjusted volume, and a close adjusted for splits and dividends together, so the split-only series is worked out from raw prices and EODHD's split list, at one extra request per instrument, rather than using the dividend-adjusted close.
- Volume is split-adjusted the same way as prices, except where the provider already did it (EODHD does).
- Each indicator is computed for the newest session only, which is all Phase 3 and Phase 5 need; earlier values stay stored as the update runs day by day.
- EMA-based indicators are seeded at the start of the history window, so their values depend on `history_days`; the references use the same window and seeding.
- 52 weeks means the 364 calendar days up to the as-of date, so a provider's one year of history covers it.
- Relative strength compares returns in each instrument's own currency; the benchmark is the one in `markets.benchmark_per_market` for the instrument's market.
- An RSI over a window with no price change is `unavailable`, because reference sources disagree on its value.
- The precision for exact decimal arithmetic is a technical constant chosen in the plan, at least 28 significant digits.
