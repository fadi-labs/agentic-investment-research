# Feature Specification: Prices and FX

**Feature Branch**: `feat/spec-012-prices-fx`

**Created**: 2026-12-11

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 2, slice 4 in `docs/phases/phase-02-data-foundation.md` | **BRD**: FR-010, FR-011, FR-012, FR-013, FR-014, FR-081 (market data part of `import` and `status`), NFR-010, NFR-020, NFR-022, NFR-050, NFR-055, threat T11, Phase 0 open item 1 | **ADRs**: ADR-0005, ADR-0006, ADR-0013, ADR-0018

**Input**: User description: "Phase 2, slice 4 "Prices and FX" from docs/phases/phase-02-data-foundation.md. Add price and FX ports with Twelve Data, EODHD and Frankfurter adapters, a router by market with the holdings-export fallback, persisted rate limits, caching, timeouts and retries, and storage of prices and rates with source, retrieval time, as-of date and freshness from exchange calendars. Fetch holdings, benchmarks and watchlist, show freshness in status, and record the provider terms and coverage check in docs/brd/05-data-sources.md. Contract tests use recorded synthetic responses. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-010, FR-011, FR-012, FR-013, FR-014, NFR-020, ADR-0006, ADR-0013."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: freshness from market calendars, the rate-limit budget across commands and the fetch order when it binds, the cache rule, never inventing or carrying forward a value, and storing each value once. Adapters are tested by contract tests on synthetic recordings served by the Phase 1 replay client, with the network guard on (NFR-050). Storage is tested against a real PostgreSQL (NFR-055). Each adapter also has a live smoke test that is run by hand and never in CI.

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation; the live smoke tests and the coverage check are run by the maintainer. Terms from specs 008 to 011 keep their meaning: **instrument**, **held instrument**, **past instrument**, **tracked-only**, **current snapshot**, **benchmark**. New here:

- A **price provider** gives end-of-day prices; an **FX provider** gives daily exchange rates. Both are replaceable (FR-013). Each declares its **coverage** (the markets it serves), its **freshness** (end of day) and its **rate limit**.
- The **router** picks the price provider for an instrument from `providers.prices.routing` by the instrument's market (its MIC). A market not listed uses the `fallback` entry.
- **`holdings_export`** is a price source with no provider call: the last price of the instrument in the latest holdings snapshot that holds it, labelled with that source.
- A **price point** is one stored end-of-day price of one instrument; an **FX rate** is one stored daily rate of one currency pair. Both carry their source, retrieval time, as-of date and the time they became public (FR-012, ADR-0013).
- A **session** is a trading day of a market, from its calendar in `markets.exchange_calendars`. The **latest closed session** of a market is the most recent session whose close has passed, at the current time.
- **Freshness** of a stored value is one of: `fresh`, `stale` (older than `policy.max_data_age_trading_days` sessions), `missing` (nothing stored), `failed` (the last attempt failed and nothing fresh is stored), `not fetched` (skipped because a rate limit bound) and, for a benchmark, `not chosen`.
- The **market data update** is the application use case that fetches FX rates and prices for all instruments that need them. `import` runs it after importing files; Phase 4 turns it into the shared update step (open question 3).

### User Story 1 - Current prices for holdings, from the right provider (Priority: P1)

After `import`, each held instrument has a stored end-of-day price from the provider its market is routed to: EODHD for the US markets and Copenhagen, and the holdings export's last price for any other market, such as Xetra. Twelve Data stays an adapter that a market can be routed to, but no market is by default, because its free plan does not allow displaying its data, even privately (brd/05, terms check of 2026-12-11).

**Why this priority**: Valuation, weights and policy checks (slices 7 and 8) need a current price for every holding (FR-010).

**Independent Test**: With synthetic holdings on `XNYS`, `XCSE` and `XETR` and synthetic recordings for Twelve Data and EODHD, run the market data update and read back the stored price points.

**Acceptance Scenarios**:

1. **Given** default routing and held instruments on `XNYS`, `XCSE` and `XETR`, **When** the market data update runs, **Then** the `XNYS` and `XCSE` prices come from `eodhd`, and the `XETR` price from `holdings_export`, and each stored price point names that source.
2. **Given** an instrument on `XETR` held in the current snapshot with last price `101.25 EUR` and snapshot date 2026-12-09, **When** the update runs, **Then** a price point is stored with close `101.25`, currency `EUR`, source `holdings_export`, as-of date 2026-12-09, and no provider is called for it.
3. **Given** `providers.prices.routing.XNYS` changed to `twelvedata`, **When** the update runs, **Then** the `XNYS` instrument is fetched from Twelve Data with no code change (FR-013).
4. **Given** a routing entry that names a provider unknown to the system, **When** any command starts, **Then** it exits non-zero, and the message names `providers.prices.routing` and the market, never an instrument (NFR-081).
5. **Given** a provider that returns a price in another currency than the instrument's trading currency, **When** the update runs, **Then** nothing is stored for that instrument, its state is `failed` with reason `currency_mismatch`, and no conversion is attempted.
6. **Given** a past instrument (no exchange) or an unresolved holding, **When** the update runs, **Then** no price is fetched for it, and `status` shows it as not priced, with the reason from instrument resolution.
7. **Given** default settings and held instruments on NYSE Arca (`ARCX`) and NYSE American (`XASE`), **When** the update runs, **Then** both prices come from `eodhd`, their freshness is judged on the NYSE calendar, and `status` lists neither market as missing from the settings.

---

### User Story 2 - Daily FX rates (Priority: P1)

Each command that runs the update has the latest daily rate from each configured currency to the base currency, so slice 7 can value foreign holdings in DKK.

**Why this priority**: Without FX, no foreign holding can be valued (FR-011).

**Independent Test**: With default currencies and a synthetic Frankfurter recording, run the update and read back the stored rates.

**Acceptance Scenarios**:

1. **Given** `portfolio.base_currency: DKK` and `portfolio.currencies: [DKK, USD, EUR]`, **When** the update runs, **Then** rates `USD→DKK` and `EUR→DKK` are stored, each with source `frankfurter`, as-of date, retrieval time and the time it became public, and no `DKK→DKK` rate is fetched or stored.
2. **Given** an instrument whose currency is not in `portfolio.currencies`, **When** `status` runs, **Then** it says that currency has no configured rate; no rate is fetched for it.
3. **Given** a recorded rate `6.8123` for `USD→DKK`, **When** it is stored, **Then** it is stored exactly as `6.8123`, as a decimal, with no rounding or float conversion (ADR-0005).

---

### User Story 3 - Know how fresh every value is (Priority: P1)

`status` shows, per instrument and per currency pair, the date of the latest stored value, its source and its freshness, worked out from the market's calendar and `policy.max_data_age_trading_days`. A missing or stale value is shown as such, never invented or silently carried forward.

**Why this priority**: Later recommendations depend on fresh data, and a stale price shown as current would mislead (FR-014, brd/02 rule on data age).

**Independent Test**: With a frozen clock and stored synthetic price points of known dates, run `status` and compare the freshness column; repeat across weekends and market holidays.

**Acceptance Scenarios**:

1. **Given** `max_data_age_trading_days: 1`, an `XCSE` price with as-of date Thursday 2026-12-10, and the clock at Friday 2026-12-11 12:00 Europe/Copenhagen (before the Friday close), **When** `status` runs, **Then** the price is `fresh`: Thursday is the latest closed session.
2. **Given** the same price and the clock at Monday 2026-12-14 20:00 Copenhagen (after Monday's close), **When** `status` runs, **Then** the price is `stale`: Friday and Monday have closed since, so it is 2 sessions old.
3. **Given** an `XCSE` price with as-of date 2026-12-23 and the clock on 2026-12-28 before the close, with 24, 25 and 26 December closed on the `XCSE` calendar, **When** `status` runs, **Then** the price is `fresh`: holidays do not count.
4. **Given** an `XNYS` price and an `XCSE` price with the same as-of date, **When** `status` runs at a time between the two markets' closes, **Then** each is judged against its own market's calendar and close time.
5. **Given** an instrument with no stored price, **When** `status` runs, **Then** it shows `missing`; **Given** the last attempt failed and the stored price is stale, **Then** it shows `stale` with the date of the stored price and that the last attempt `failed`, and the price is never shown as current.
6. **Given** a market listed in `research_markets` or `tracked_only_markets` that has no entry in `markets.exchange_calendars`, or names a calendar that does not exist, **When** any command starts, **Then** it exits non-zero and the message names `markets.exchange_calendars` and the market.
7. **Given** stored FX rates, **When** `status` runs, **Then** each pair shows its as-of date, source and freshness, judged against the calendar named in the new setting `providers.fx_calendar`, whose default matches the ECB's working days. A rate from Thursday before Easter is still `fresh` on the Tuesday after, because Good Friday and Easter Monday are not working days on that calendar.
8. **Given** `providers.fx_calendar` names a calendar that does not exist, **When** any command starts, **Then** it exits non-zero and the message names `providers.fx_calendar`.

---

### User Story 4 - Stay within free rate limits, across commands (Priority: P1)

Each provider's rate limit holds even when the investor runs several commands in a day, because the number of requests in each window is stored. When a limit binds, holdings are fetched first, then benchmarks, then the watchlist, and whatever is left is reported as not fetched.

**Why this priority**: EODHD's free plan allows 20 calls a day, and breaking a provider's limit or terms is threat T11 (FR-014).

**Independent Test**: With a frozen clock, a test rate limit of a few requests a day, and more instruments than the limit, run the update twice and check the requests sent, the order and the reported leftovers.

**Acceptance Scenarios**:

1. **Given** `eodhd.rate_limit: {requests: 3, per: day}`, 2 held, 1 benchmark and 2 watchlist instruments routed to EODHD, none fetched before, **When** the update runs, **Then** exactly 3 requests reach EODHD: the 2 holdings and the benchmark. The 2 watchlist instruments are `not fetched` with reason `rate_limit`, and the command says so.
2. **Given** the run above, **When** the update runs again the same UTC day, **Then** no request reaches EODHD, and the 2 watchlist instruments are again `not fetched`.
3. **Given** the next UTC day, **When** the update runs, **Then** the budget is available again.
4. **Given** several watchlist instruments and too little budget for all, **When** the update runs on following days, **Then** within a priority group the instrument whose stored price is oldest (or missing) is fetched first, so the watchlist rotates.
5. **Given** a rate limit `{requests: 10, per: minute}` and 12 requests needed, **When** the update runs, **Then** it waits for the next window instead of sending the 11th request early, as long as the wait is shorter than the limit's window, and never sends more than 10 in one minute.
6. **Given** a request that timed out or failed, **When** counting requests, **Then** it counts against the limit like any request sent, retries included.
7. **Given** two commands that run the update at the same time, **When** both send requests, **Then** together they never exceed the limit.

---

### User Story 5 - Do not fetch what is already known (Priority: P1)

A price is not fetched again within `providers.cache_ttl.prices_hours` of its last retrieval unless a newer close is due, and a value already stored is never stored twice.

**Why this priority**: Saves the scarce budget and keeps runs idempotent (FR-014, NFR-022).

**Independent Test**: With a frozen clock, run the update, advance the clock across and within the TTL and across a market close, and count requests and stored rows.

**Acceptance Scenarios**:

1. **Given** an `XCSE` price retrieved 2 hours ago, after today's close, and `prices_hours: 12`, **When** the update runs, **Then** no request is sent for it.
2. **Given** an `XCSE` price retrieved 2 hours ago, before today's close, and the close has passed since, **When** the update runs, **Then** it is fetched again: a newer close is due.
3. **Given** a price retrieved 13 hours ago, **When** the update runs, **Then** it is fetched again.
4. **Given** the provider returns the same as-of date and close as the stored point, **When** the update runs, **Then** no new price point is stored; the record of the last attempt shows the new retrieval time.
5. **Given** the provider returns the same as-of date with a different close (a correction), **When** the update runs, **Then** the new value is stored beside the old one with its own retrieval time, the newer one is the current value, and the old one is kept, so what was known at each time stays visible (ADR-0013).
6. **Given** the update runs twice with nothing new from any provider, **When** the stored price points and FX rates are compared, **Then** nothing was added (NFR-022).
7. **Given** a holdings snapshot already used as a `holdings_export` price, **When** the update runs again, **Then** no second price point is stored for it.

---

### User Story 6 - Fail visibly, never invent (Priority: P1)

Every provider call has a timeout and bounded retries with backoff. A failure leaves an explicit failed state for that instrument or pair and does not stop the rest of the update.

**Why this priority**: Free providers have no SLA (brd/05), and an invented or silently reused value would corrupt valuation and recommendations (NFR-020, FR-014).

**Independent Test**: Contract tests whose recordings answer with a timeout, HTTP 429, HTTP 500, a malformed body, or an empty result.

**Acceptance Scenarios**:

1. **Given** a recording that times out on every attempt and `max_retries: 3`, **When** the update runs, **Then** 4 attempts are made (1 plus 3 retries), each with a longer wait than the one before, then the instrument is `failed` with reason `timeout`, and the other instruments are still fetched.
2. **Given** a recording that answers HTTP 500 once and then a valid price, **When** the update runs, **Then** the price is stored, and only 2 requests were sent.
3. **Given** a recording that answers HTTP 429, **When** the update runs, **Then** no further request is sent to that provider in this update, the instrument and every other instrument still waiting for that provider are `not fetched` with reason `rate_limit`, and the stored request count for the window is set to the limit.
4. **Given** a response that is HTTP 200 but malformed, has no close, a close that is not a positive number, or an as-of date in the future, **When** the update runs, **Then** nothing is stored, the instrument is `failed` with reason `invalid_response`, and no retry is made.
5. **Given** a response with HTTP 401 or 403 (bad or missing key) or 404 (unknown symbol), **When** the update runs, **Then** it is not retried, and the reason is `unauthorised` or `not_found`.
6. **Given** no API key for a provider in `.env`, **When** the update runs, **Then** no request is sent to it, its instruments are `not fetched` with reason `no_api_key`, and `status` says which setting to add.
7. **Given** Frankfurter fails, **When** the update runs, **Then** prices are still fetched, the FX pairs are `failed`, and no rate is computed from other rates or reused under a newer date.
8. **Given** any failure, **When** the update ends, **Then** `import` still reports its imported files and exits as it would have without market data; the market data failures are listed after the files.

---

### User Story 7 - Benchmarks and the watchlist are fetched like holdings (Priority: P2)

Each market's benchmark, once set, gets a price like a holding. Watchlist instruments get prices too, after holdings and benchmarks.

**Why this priority**: Relative strength (slice 5) and the track record (ADR-0013) need benchmark prices every day; the watchlist feeds later research (FR-010, FR-012).

**Independent Test**: Run the update with synthetic benchmarks set and unset, and a synthetic watchlist.

**Acceptance Scenarios**:

1. **Given** `benchmark_per_market.XCSE` set to a synthetic index ETF on `XCSE`, **When** the update runs, **Then** its price is fetched from the provider routed for `XCSE` and stored like a holding's.
2. **Given** `benchmark_per_market.XNYS: null`, **When** `status` runs, **Then** the `XNYS` benchmark shows `not chosen`, and nothing is fetched for it.
3. **Given** a watchlist instrument on `XNAS`, **When** the update runs, **Then** its price is fetched from the provider routed for `XNAS`.
4. **Given** a watchlist instrument on `XETR` that is not held, **When** the update runs, **Then** it is `missing` with reason `no_source`: the holdings export has no price for it and no provider is routed.
5. **Given** an instrument that is both held and on the watchlist, **When** the update runs, **Then** it is fetched once, in the holdings group.

---

### User Story 8 - The update runs from `import` (Priority: P2)

`import` runs the market data update after importing files, through one application use case that later commands reuse.

**Why this priority**: ADR-0018 fetches data only when the user runs a command; `import` is the only data command in Phase 2 (open question 3).

**Independent Test**: Run `import` end to end on the synthetic demo portfolio with replay recordings and a frozen clock.

**Acceptance Scenarios**:

1. **Given** the synthetic demo portfolio and recordings, **When** `import` runs, **Then** files are imported and instruments resolved first, then FX rates and prices are fetched, and the output ends with a market data summary: values fetched, already current, not fetched and failed, as counts per provider.
2. **Given** an empty import folder, **When** `import` runs, **Then** the market data update still runs for the instruments already known.
3. **Given** the update runs, **When** logs and traces are written, **Then** they hold provider names, counts, states and durations, but no instrument name, ISIN, ticker, provider symbol, price, quantity, request address or API key (NFR-010).

---

### User Story 9 - Record the provider terms and coverage check (Priority: P2)

The maintainer runs each price provider's live smoke test with their own keys, and records in `docs/brd/05-data-sources.md` that each shortlisted provider's terms were read, plus Copenhagen coverage, adjusted prices, volume and history depth.

**Why this priority**: No provider is production-ready until this is done (brd/05, Phase 0 open item 1, threat T11). It blocks finishing the slice (phase open question 4).

**Independent Test**: Run the live smoke tests by hand with keys present; check that CI does not run them and that brd/05 has the results.

**Acceptance Scenarios**:

1. **Given** keys in `.env` and a deliberate live switch, **When** the maintainer runs an adapter's live smoke test, **Then** it calls the real provider for a small fixed set of public instruments that are not taken from the user's holdings or watchlist, and reports whether the answer still matches the recorded shape, plus the coverage facts for brd/05.
2. **Given** CI, or a test run without the live switch, **When** tests run, **Then** no live smoke test runs and the network guard stays on.
3. **Given** the check is done, **When** brd/05 is read, **Then** for each provider in its shortlist it states the date its terms were read and what they allow, and for Twelve Data and EODHD the Copenhagen coverage, whether prices are adjusted, whether volume is given, and the history depth found. The rate limits in `providers.yaml` that brd/08 calls cautious guesses are confirmed or corrected. No watchlist or holding appears in it.
4. **Given** the feeds for news and announcements, **When** brd/05 is updated, **Then** they keep "to verify in Phase 3".

---

### User Story 10 - Each provider finds its own symbol (Priority: P1)

Providers know instruments by their own symbols. The system finds an instrument's symbol by searching the provider by ISIN, once, keeps it, and lets an override fix a wrong or missing one.

**Why this priority**: Holdings exports and watchlist entries carry no ticker, so without this no price can be fetched (FR-010, FR-013).

**Independent Test**: Contract tests with synthetic search recordings that return one matching listing, none, two, or only listings on other exchanges; then the same with a `symbols` override.

**Acceptance Scenarios**:

1. **Given** an `XCSE` instrument in `DKK` with no stored EODHD symbol, and a search answer with one listing on Copenhagen in `DKK`, **When** the update runs, **Then** that symbol is stored with source `search`, the price is fetched with it, and the search counts as one request against EODHD's limit.
2. **Given** a stored symbol, **When** the update runs again, **Then** no search is sent.
3. **Given** a search answer with only listings on other exchanges or in other currencies, **When** the update runs, **Then** no symbol is stored, the instrument is `failed` with reason `symbol_not_found`, and `status` shows the override to add, such as `{match: {isin: DK0000000001}, symbols: {eodhd: <symbol>}}`.
4. **Given** a search answer with two matching listings, **When** the update runs, **Then** the reason is `ambiguous_symbol` and nothing is guessed.
5. **Given** an override `{match: {isin: DK0000000001}, symbols: {eodhd: SYN.CO}}`, **When** the update runs, **Then** `SYN.CO` is used with source `override`, no search is sent, and a symbol found earlier by search is no longer used.
6. **Given** a `symbols` key naming an unknown provider, or an empty symbol, **When** any command starts, **Then** it exits non-zero, naming the file and the key, never the entry's name or ISIN.
7. **Given** a budget too small for both the search and the price of every instrument, **When** the update runs, **Then** searches and prices follow the same priority order (holdings, benchmarks, watchlist), and an instrument whose search ran but whose price did not fit is `not fetched` with reason `rate_limit`.
8. **Given** a search that failed with `symbol_not_found` 2 hours ago, `reference_data_days: 7` and no change to the `symbols` overrides since, **When** `import` runs, **Then** no search is sent for it, and `status` still shows the failure. When only an override's `exchange` or `type` changed, the search still waits.
9. **Given** the failed search above, a price that failed with `not_found` 2 hours ago, and a price retrieved 1 hour ago, **When** `import --retry-failed` runs, **Then** the search and the failed price are sent again, in the usual priority order and within the budget, the retrieved price is not, and the new attempts replace the old ones. The next `import` without the option waits again from the new attempts.

### Edge Cases

- **Provider symbol found for another listing**: a symbol search by ISIN that returns only listings on other exchanges or in another currency gives `symbol_not_found`, never the nearest listing (User Story 10).
- **Market closed all day** (weekend or holiday) when the update runs: no newer close is due, so nothing is fetched within the TTL.
- **Provider returns an older as-of date** than the latest closed session (it has not published yet): the point is stored with its true as-of date and judged by freshness; it is never relabelled with today's date.
- **Provider returns an as-of date that is not a session** of the market's calendar: stored with reason note `not_a_session`, and freshness is counted from it as given.
- **Instrument moves market** (a new instrument after re-resolution): prices belong to the instrument id, so the old instrument keeps its history and the new one starts empty.
- **Routing changes** between runs: the next fetch uses the new provider; stored points keep their original source; the current value is the one with the latest as-of date, then the latest retrieval.
- **Two sources for the same date** (for example `holdings_export` and `eodhd` after a routing change): both are kept; the current value prefers the routed provider for the instrument's market.
- **A holding sold** (not in the current snapshot) and not on the watchlist or a benchmark: no longer fetched; its stored prices stay.
- **A fix to the code or an override that does not touch `symbols`** does not end the wait of a failed search: `import --retry-failed` does (REQ-016e).
- **Rate-limit settings lowered** below the count already used in the window: no request is sent until the next window.
- **Clock behind the provider** (an as-of date after the newest closed session): that row is left out and never stored under another date. An older valid row in the same answer is taken; an answer with no such row is `invalid_response`.
- **A session still open**: a provider may give today's bar before the market closes. Its close is not the day's close, so it is never stored. The newest bar whose session has closed is taken instead, and today's close is fetched after the close, as the cache rule allows (REQ-019). For a market with no calendar the newest date taken is yesterday in the settings' time zone, because the close cannot be known.
- **Benchmarks of NYSE Arca and NYSE American**: as research markets, `ARCX` and `XASE` each need an entry in `markets.benchmark_per_market` (spec 010), so `status` lists them as not chosen until one is set. Sharing the `XNYS` benchmark cannot be expressed yet; that is a later spec change.
- **Provider late after the close**: a provider may publish the close some hours after the market closes. An answer that still gives the previous session does not make the price current: it stays due (REQ-019), so the next update asks again, at one request per update.
- **US exchanges at EODHD**: EODHD files every US listing under one exchange code, `US`, whichever US exchange it trades on. That code stands for `XNYS`, `XNAS`, `ARCX` and `XASE`, so a broker's `XASE` and a provider's Arca listing are the same instrument there. A US instrument still needs one listing in the instrument's currency, or the search gives `symbol_not_found` or `ambiguous_symbol`.
- **A provider that names a market by its segment**: Twelve Data names a Nasdaq listing by its segment (`XNGS`, `XNMS`, `XNCM`). These count as `XNAS`, in the search and in the price answer. A listing on another market, such as NYSE Arca (`ARCX`) for an `XNYS` instrument, is still `symbol_not_found`.
- **Unexpected extra fields** in a provider response are ignored; a missing required field is `invalid_response`.
- **Text in a provider response** is data, never an instruction, and is not logged.

## Requirements *(mandatory)*

### Functional Requirements

**Ports, adapters and routing**

- **REQ-001** (FR-013, ADR-0006): The application layer MUST define a price provider port and an FX provider port. Every adapter MUST declare its coverage (markets), its freshness (end of day) and its rate limit, read from `providers.yaml`.
- **REQ-002** (FR-010, FR-013): The infrastructure layer MUST provide price adapters for Twelve Data and EODHD and an FX adapter for Frankfurter, all calling the providers' official APIs only (threat T11). Adapters send requests through the Phase 1 provider transport, so tests can replay them.
- **REQ-003** (FR-010, FR-013): A router MUST choose the price source for each instrument by its market from `providers.prices.routing`, and use the `fallback` entry for any market not listed. A routing value MUST be a known price provider or `holdings_export`; anything else stops start-up with a message naming the setting and the market.
- **REQ-004** (FR-010): The `holdings_export` source MUST take the last price and currency of the instrument from the latest holdings snapshot that holds it, with that snapshot's date as the as-of date, and label it `holdings_export`. An instrument with no such row has no price from this source (`no_source`).
- **REQ-005** (FR-011): The FX adapter MUST fetch, from `providers.fx`, the latest daily rate from each currency in `portfolio.currencies` other than `portfolio.base_currency` to the base currency, in as few requests as the provider allows.
- **REQ-006** (supporting): Provider requests MUST carry only what the provider needs to answer (ISIN for a symbol search, symbol, currencies, dates, API key), never a quantity, value or account reference.

**Storage and point-in-time data**

- **REQ-007** (FR-012, ADR-0013): Each stored price point MUST record the instrument, as-of date, close, currency, whether the price is adjusted (as the provider says, or `false` for `holdings_export`), volume when given, source, retrieval time, and the market close time of its as-of date from the market's calendar (the time it became public).
- **REQ-008** (FR-012, ADR-0013): Each stored FX rate MUST record base and quote currency, as-of date, rate, source, retrieval time and the time it became public, as the adapter declares for that provider.
- **REQ-009** (ADR-0005): Prices and rates MUST be stored as exact decimals as received, never through floating point and never rounded.
- **REQ-010** (FR-014, NFR-022): A value MUST be stored at most once per instrument (or pair), as-of date, source and value. A changed value for the same instrument, date and source MUST be stored as a new point with its own retrieval time; the old point is kept, never changed or deleted.
- **REQ-011** (FR-014): The current value of an instrument MUST be the stored point with the latest as-of date; with two on that date, the routed source wins, then the latest retrieval. No value is ever carried forward to a later date or computed from other values.
- **REQ-012** (NFR-020, FR-014): The outcome of the latest attempt per instrument (or pair) and source MUST be stored: time, state (`fetched`, `unchanged`, `failed`, `not fetched`) and reason (`timeout`, `http_error`, `rate_limit`, `unauthorised`, `not_found`, `invalid_response`, `currency_mismatch`, `no_api_key`, `no_source`, `symbol_not_found`, `ambiguous_symbol`), without the response body.

**Freshness**

- **REQ-013** (FR-012, FR-014): Freshness of a price MUST be computed, not stored: the number of sessions of the instrument's market (`markets.exchange_calendars`) that closed after the price's as-of date, up to the current time from the clock. A price older than `policy.max_data_age_trading_days` sessions is `stale`; otherwise it is `fresh`.
- **REQ-014** (FR-011, FR-014): Freshness of an FX rate MUST be computed the same way, against the calendar named in `providers.fx_calendar`, whose default matches the ECB's working days (weekends, 1 January, Good Friday, Easter Monday, 1 May, 25 and 26 December). An unknown calendar name stops start-up with a message naming the setting.
- **REQ-015** (NFR-081): Start-up MUST fail, naming `markets.exchange_calendars` and the market, when a market in `research_markets` or `tracked_only_markets` has no calendar or names an unknown calendar.

**Rate limits, cache, timeouts and retries**

- **REQ-016a** (FR-013): Each price adapter MUST find its symbol for an instrument by searching the provider by ISIN, once per instrument and provider, and keep only a listing whose exchange and currency equal the instrument's. The symbol found MUST be stored and reused; no search is repeated for a stored symbol. No match, or more than one, MUST give `symbol_not_found` or `ambiguous_symbol`, never a guess.
- **REQ-016b** (FR-013): An override in `instrument_overrides.yaml` MAY set `symbols`, a map of provider name to symbol. It MUST beat a stored or searched symbol, and no search is made for that provider. An unknown provider name or an empty symbol stops start-up, naming the file and key but no entry's name, ticker or ISIN. The settings version goes up to 9 and brd/08 documents the field.
- **REQ-016c** (FR-014): A symbol search MUST count against the provider's rate limit and is made only when the instrument's price is due and fits the budget, in the same priority order as REQ-017.
- **REQ-016d** (FR-014): A failed symbol search (`symbol_not_found`, `ambiguous_symbol`) MUST NOT be repeated within `providers.cache_ttl.reference_data_days` of the attempt, unless the `symbols` entries of `instrument_overrides.yaml` changed since. A price that failed with `not_found` MUST NOT be requested again within the same period, unless the `symbols` entries changed since or the instrument gained a `symbols` override for that provider. Other failures wait for nothing but the cache rule (REQ-019) and the budget.
- **REQ-016e** (FR-014, FR-081): `import --retry-failed` MUST ignore the waits of REQ-016d for that run only, so each instrument whose last attempt failed is tried again. It MUST NOT change the cache rule (REQ-019), the rate limits, the priority order (REQ-017), or a stored or overridden symbol, and it stores nothing that is not fetched. Without failed attempts it does what `import` does. `status` MUST name the option next to a failure that is waiting.
- **REQ-016 (FR-014, threat T11): Request counts MUST be stored per provider and window, so that a provider's `rate_limit` holds across commands and concurrent runs. Windows MUST start at whole UTC seconds, minutes or days. Every request sent counts, retries included.
- **REQ-017** (FR-014): When a provider's budget cannot cover every instrument routed to it, the update MUST fetch held instruments first, then benchmarks, then watchlist instruments; within a group the one with the oldest current value (missing first) goes first, then by instrument id. The rest MUST be `not fetched` with reason `rate_limit`.
- **REQ-018** (FR-014): For a per-second or per-minute limit, the update MUST wait for the next window rather than exceed it. For a per-day limit it MUST stop and report.
- **REQ-019** (FR-014): A price MUST NOT be requested when it was last retrieved within `providers.cache_ttl.prices_hours`, unless a session of its market has closed since that retrieval, or the newest as-of date stored from the routed provider is older than the latest session of its market that has closed. The FX rates follow the same rule against their calendar.
- **REQ-020** (NFR-020): Each request MUST time out after `<provider>.timeout_seconds`. Timeouts, HTTP 5xx and network errors MUST be retried up to `<provider>.max_retries` times with growing waits between attempts. HTTP 429 MUST stop requests to that provider for the rest of the update and mark its window as used up. Other HTTP 4xx and invalid responses MUST NOT be retried.
- **REQ-021** (NFR-020): A failure for one instrument or pair MUST NOT stop the update for others. A missing API key MUST make that provider's instruments `not fetched` with reason `no_api_key` and send no request. An instrument whose market the routed provider does not serve MUST be `not fetched` with reason `no_source`, send no request, and `status` MUST suggest routing the market to another provider, not a symbol override.

**What is fetched**

- **REQ-022** (FR-010, FR-012): The update MUST fetch prices for held instruments, benchmarks set in `markets.benchmark_per_market`, and watchlist instruments, each instrument once. Past instruments and unresolved sources MUST NOT be fetched.
- **REQ-023** (FR-012): A benchmark set to `null` MUST be reported as `not chosen`.

**Commands**

- **REQ-024a** (FR-081): `health` MUST show a price provider's key as `not needed (no market is routed to <provider>)` when the key is empty and no market is routed to that provider; otherwise `set` or `missing, set <variable>` as before. This amends the `<provider> key` line of `specs/006-health-compose-stack/contracts/health.md`. The exit code is unchanged.
- **REQ-024** (FR-081, open question 3): `import` MUST run the market data update after importing files and resolving instruments, also when no file was imported, through one application use case that takes the instruments to update as input. Market data failures MUST NOT change `import`'s exit code; they are listed after the file results with counts per provider and state.
- **REQ-025** (FR-081, FR-014): `status` MUST show, for each held, benchmark and watchlist instrument, the as-of date, source and freshness of its current price, plus the state and reason of the last attempt when it was not `fetched` or `unchanged`; and, for each configured currency pair, the same for its current rate. Benchmarks not chosen and currencies without a configured rate MUST be listed. `status` MUST work with no stored market data.
- **REQ-026** (NFR-010): Logs and traces of the update MUST NOT contain instrument names, ISINs, tickers, provider symbols, prices, quantities, request addresses or API keys; they MAY contain provider names, counts, states, reasons and durations.

**Tests and the coverage check**

- **REQ-027** (NFR-050, ADR-0006): Each adapter MUST have contract tests on hand-written synthetic recordings in `tests/fixtures/synthetic/recordings/providers/`, served by the replay client with the network guard on, covering a valid answer, each failure kind in User Story 6 and an empty result.
- **REQ-028** (ADR-0006, brd/05): Each adapter MUST have a live smoke test that runs only when the maintainer switches it on deliberately with keys present, never in CI, using a small fixed set of public instruments that are not read from the user's settings.
- **REQ-029** (Phase 0 open item 1, threat T11): `docs/brd/05-data-sources.md` MUST record, for each provider in its shortlist, the date its terms of use were read and what they allow, and for Twelve Data and EODHD the Copenhagen coverage, adjusted prices, volume and history depth found by the live smoke tests. The slice is not done until the maintainer has run them (phase open question 4).

### Key Entities *(include if feature involves data)*

- **PricePoint**: one end-of-day price of an instrument (domain model): instrument, as-of date, close, volume?, currency, adjusted, source, retrieved_at, and the market close time of the as-of date. Freshness is derived, never stored. The domain model gains the close time.
- **FxRate**: one daily rate of a pair (domain model): base, quote, as-of date, rate, source, retrieved_at, and the time it became public.
- **FetchAttempt** (new): the latest attempt per instrument or pair and source: time, state and reason. No response body.
- **ProviderSymbol** (new): an instrument's symbol at one provider, with where it came from (`search` or `override`) and when it was found.
- **RateLimitWindow** (new): requests sent per provider and window start.
- **ProviderDescriptor** (new, not stored): an adapter's name, coverage, freshness and rate limit.

## Non-goals *(mandatory)*

- History backfill and volume history for indicators (slice 5). The update fetches the latest close only.
- Filings, announcements and news, and their coverage checks (Phase 3).
- Reference data from a provider (`ReferenceDataProvider`); sector, country and ETF type stay in settings.
- The update step's period and gap tracking, backups and the shared update for `run`, `allocate` and `sell-check` (Phase 4, FR-085).
- Valuation, weights and using the holdings-export price when a provider price is missing (slice 7). This slice stores the `holdings_export` price only for instruments routed to it.
- Intraday or real-time prices; currencies outside `portfolio.currencies`; paid providers.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: which instruments are held is sensitive. Requests reveal symbols to providers, which is needed to get prices, but no quantity, value or account. Logs and traces hold no instrument identifiers, prices or request addresses (REQ-026). API keys come from `.env` only and never appear in logs, errors or recordings. Recordings and live smoke tests use made-up or public instruments, never the user's holdings or watchlist. brd/05 receives only coverage facts.
- **Sent to models**: None. No model is used in this slice.
- **Provenance**: every price and rate keeps its source, retrieval time, as-of date and the time it became public (REQ-007, REQ-008). Corrections are kept beside earlier values.
- **Settings**: uses `providers.prices.routing`, `providers.fx`, `providers.<provider>.rate_limit`, `timeout_seconds`, `max_retries`, `providers.cache_ttl.prices_hours`, `providers.twelvedata_api_key`, `providers.eodhd_api_key`, `portfolio.base_currency`, `portfolio.currencies`, `markets.exchange_calendars`, `markets.benchmark_per_market`, `policy.max_data_age_trading_days`, and the watchlist. New: `providers.fx_calendar` (default: a calendar matching the ECB's working days) and the `symbols` field of `instrument_overrides.yaml`. Both raise the settings version to 9; brd/08 documents them.
- **Running cost**: free tiers only: EODHD 20 requests a day, Frankfurter free; Twelve Data 8 a minute when a market is routed to it. The stored rate-limit windows are the cap. No model cost.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001** (AC 1): The price and FX ports, three adapters and their declared coverage, freshness and rate limits exist, and an architecture test shows adapters only in the infrastructure layer.
- **SC-002** (AC 2): With default routing, 100% of held instruments on a routed market get their price from the routed provider, and every instrument on another market gets the holdings-export price labelled `holdings_export`.
- **SC-003** (AC 3): Every stored price and rate has all fields of REQ-007 and REQ-008, and freshness matches hand-worked cases across weekends, holidays and different market close times.
- **SC-004** (AC 4): Across any sequence of commands in a test day, the requests sent to each provider never exceed its limit in any window, and leftovers are reported in the order holdings, benchmarks, watchlist.
- **SC-005** (AC 5): A second update within the TTL with no new close sends 0 requests and stores 0 rows.
- **SC-006** (AC 6): For every failure kind, the update finishes, records an explicit failed state, and stores no value; no test finds a value dated later than the provider gave it.
- **SC-007** (AC 7): Each adapter's contract tests pass on synthetic recordings with the network guard on; live smoke tests exist and are skipped in CI.
- **SC-008** (AC 8): A set benchmark is fetched like a holding; an unset one is shown as `not chosen`.
- **SC-009** (AC 9): `import` on the demo portfolio fetches FX and prices in one run, and `status` shows date, source and freshness for every instrument and pair.
- **SC-010** (AC 10): brd/05 records terms and coverage for each shortlisted provider, with no holding or watchlist entry in it.
- **SC-011**: No log line or trace of an update contains an instrument identifier, price, request address or key (checked by a test that seeds them).
- **SC-012**: Each instrument costs at most one symbol search per provider until a symbol is found, except when a failed search is repeated as REQ-016d and REQ-016e allow, and no price is ever fetched with a symbol whose listing does not match the instrument's exchange and currency.

## Assumptions

- Phase 1 slice 7 (replay clients, frozen clock, network guard) is merged; adapters use its provider transport.
- The latest close is enough for this slice; one request per instrument per day fits the free budgets for holdings plus benchmarks. By default EODHD serves the US markets and Copenhagen, so they share its 20 requests a day; a long watchlist needs a paid plan or a route to another provider. Twelve Data's free plan covers the US markets only, and allows no display of its data.
- Rate-limit windows follow UTC boundaries, which matches the providers' daily reset as documented; the coverage check confirms it.
- The wait between retries grows exponentially from about one second and never exceeds the provider's per-request timeout; it is a technical constant, not a business setting.
- A per-day limit is never waited out within a command; the leftovers are reported and fetched in a later command.
- A provider's "adjusted" flag is taken as the provider documents it; the end-of-day close for today is normally unadjusted. Adjusted history is slice 5.
- If the plan needs more than 25 tasks, the EODHD adapter and the Copenhagen coverage check move to the start of slice 5, as the phase file allows, and this spec is updated.
- Prices of instruments are not themselves sensitive, but the list of instruments fetched reveals holdings, so it is kept out of logs.
