# Feature Specification: Price provider fallback chain

**Feature Branch**: `feat/spec-028-price-provider-fallback`

**Created**: 2026-12-20

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 3, slice 11 in `docs/phases/phase-03-first-agents.md` | **BRD**: FR-014, FR-026, FR-085, NFR-020, threat T11 | **ADRs**: ADR-0006

**Input**: User description: "Phase 3, slice 11 "Price provider fallback chain" from docs/phases/phase-03-first-agents.md. Add a Massive price adapter behind the existing PriceProvider port, and change providers.prices.routing to an ordered provider list per market, with one function that picks the next provider from each provider's remaining budget (holdings, then benchmarks, then watchlist). Wait out a per-minute limit inside a run up to a configured time, and report the rest as not fetched (rate limit). Default routing: Copenhagen on EODHD only, US markets on Massive then EODHD. Record the terms and the live coverage check in docs/brd/05-data-sources.md and update brd/08 and the guide pages. Contract tests use recorded synthetic responses. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-014, FR-026, FR-085, NFR-020, ADR-0006."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: the function that picks the next provider, the order when a budget binds, the wait inside a run and its cap, and never storing a value twice or inventing one. The Massive adapter is tested by contract tests on synthetic recordings served by the replay client, with the network guard on (NFR-050). It also has a live smoke check that is run by hand and never in CI.

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation; the live check is run by the maintainer. Terms from specs 012 and 013 keep their meaning: **price provider**, **coverage**, **freshness**, **router**, **price point**, **market data update**, **`not fetched`**, **benchmark**. New here:

- A **routing list** is the ordered list of price providers a market is configured with. The first is tried first; a later one is used when an earlier one cannot serve the instrument now.
- A provider's **remaining budget** is how many more requests its rate limit allows in the current window, counting requests of earlier commands (spec 012).
- A **priority group** is one of: holdings, benchmarks, watchlist, in that order (FR-085).
- The **next-provider decision** is the single function that, for one instrument and the remaining budgets, says which provider of its routing list to ask next, or that none can be asked.
- The **wait cap** is the longest time one run may spend waiting for a per-minute limit to reopen (`providers.prices.max_wait_seconds`).

### User Story 1 - US prices come from Massive, so Copenhagen keeps EODHD's 20 calls (Priority: P1)

After `import`, held, benchmark and watchlist instruments on the US markets are priced by Massive, and only by Massive. EODHD's 20 daily calls are used for Copenhagen alone, where EODHD is the only provider. The routing lists still allow a fallback, but the defaults use none: a US instrument that Massive cannot serve is reported, and no EODHD call is spent on it.

**Why this priority**: Without it, EODHD's 20 calls a day cap all fresh prices; this is the slice's reason to exist (FR-014, FR-085).

**Independent Test**: With synthetic holdings on `XNYS`, `ARCX` and `XCSE`, synthetic recordings for Massive and EODHD and the default routing, run the market data update and read back the stored price points and the requests sent.

**Acceptance Scenarios**:

1. **Given** default settings and held instruments on `XNYS`, `ARCX` and `XCSE`, **When** the market data update runs, **Then** the `XNYS` and `ARCX` prices come from `massive`, the `XCSE` price from `eodhd`, and each stored price point names that source.
2. **Given** default settings and Massive answers "not found" for a US instrument, **When** the update runs, **Then** no request reaches `eodhd` for it, and the instrument is `failed` with that reason.
3. **Given** default settings and Massive's per-minute budget is spent and the wait cap would be exceeded, **When** the update runs, **Then** the remaining US instruments are reported `not fetched (rate limit)`, and `eodhd` receives no request for them.
4. **Given** `XNYS` set by the user to `[massive, eodhd]` and Massive answers "not found" for an instrument, **When** the update runs, **Then** `eodhd` is asked for it next and the price point, if found, names `eodhd`.
5. **Given** that list and Massive fails with a timeout after its retries, or its budget is spent past the wait cap, **When** the update runs, **Then** `eodhd` is asked next while it has budget, the failure of Massive is recorded with its reason, and only then is the instrument reported `not fetched (rate limit)` or `failed`.
6. **Given** the default routing, **When** Massive has budget and EODHD has none, **Then** no Copenhagen instrument is ever sent to Massive, and no US instrument to EODHD.
7. **Given** a Massive bar whose raw timestamp is 02:00 UTC in one window and 05:00 UTC in another, **When** the bar is stored, **Then** its as-of date is the session date by the documented rule, and the same session never gets two dates.
8. **Given** a Massive price in another currency than the instrument's trading currency, **When** the update runs, **Then** nothing is stored from it and the next provider is tried; the instrument's state is `failed` with reason `currency_mismatch` only when no later provider serves it, and the earlier attempt keeps the reason.
9. **Given** a US instrument with ISIN `US0378331005`, **When** Massive is asked to match it, **Then** it is looked up by the CUSIP `037833100` (the 9 characters after `US`) and the match is kept as the instrument's Massive symbol; free-text ISIN search and an `isin` filter are never used, because they do not match (check 2026-12-20).
10. **Given** an instrument with a 4-to-1 split in its stored split list and Massive raw bars across it, **When** the indicators are worked out, **Then** prices and volume are both adjusted by the ratio, and the stored bars stay as Massive gave them.
11. **Given** a Massive bar with timestamp `1735794000000` (05:00 UTC on 2025-01-02), **When** it is stored, **Then** its as-of date is 2025-01-02; a bar time at or after 12:00 UTC is refused as an invalid response, never read as another day.

---

### User Story 2 - One next-provider decision, holdings first (Priority: P1)

When budgets bind, holdings are priced first, then benchmarks, then the watchlist, and each instrument is given to the first provider in its routing list that still has budget. One function makes this decision, and the update, the history backfill and `status` all call it.

**Why this priority**: The order in which a limit binds decides which prices are fresh (FR-085); two copies of the rule would drift.

**Independent Test**: Call the decision with synthetic routing lists and budgets, with no network and no database, and compare the answers.

**Acceptance Scenarios**:

1. **Given** the routing list `[massive, eodhd]` and budgets of 5 and 20, **When** the decision is asked, **Then** it answers `massive`.
2. **Given** the same list and budgets of 0 and 20, **When** the decision is asked, **Then** it answers `eodhd`.
3. **Given** budgets of 0 and 0, **When** the decision is asked, **Then** it answers that none can be asked, with the reason `rate_limit`.
4. **Given** 2 held, 1 benchmark and 3 watchlist US instruments and a total budget of 3 across both providers, **When** the update runs, **Then** the 2 holdings and the benchmark are fetched and the 3 watchlist instruments are `not fetched` with reason `rate_limit`.
5. **Given** several watchlist instruments and too little budget for all, **When** the update runs on following days, **Then** within a group the instrument whose stored price is oldest (or missing) is served first, as in spec 012.
6. **Given** a routing list that names a provider twice, **When** any command starts, **Then** it exits non-zero and the message names `providers.prices.routing` and the market.
7. **Given** a market whose list is empty, or a list with `holdings_export` anywhere but last, **When** any command starts, **Then** it exits non-zero and the message names `providers.prices.routing` and the market, never an instrument (NFR-081).

---

### User Story 3 - Wait out a per-minute limit, report the rest (Priority: P1)

A run may take several minutes: when a provider's per-minute limit is reached, the run waits until the window reopens, up to the wait cap. What is still not fetched after that is reported as `not fetched (rate limit)`, and its price shows as stale as it does now.

**Why this priority**: Massive allows 5 calls a minute, so a run of 20 US names takes 3 to 4 minutes; waiting is better than a day's delay, but an unbounded wait is a hung command (FR-014, NFR-020).

**Independent Test**: With a frozen clock, a test limit of 2 requests a minute, 5 instruments and a wait cap of 150 seconds, run the update and check the requests, the time waited and the leftovers.

**Acceptance Scenarios**:

1. **Given** `massive.rate_limit: {requests: 5, per: minute}`, 12 US instruments, no other provider with budget and a cap of 600 seconds, **When** the update runs, **Then** it sends 5 requests, waits for the window, sends 5 more, waits again, sends the last 2, and never sends more than 5 in one minute.
2. **Given** the same case with a cap of 60 seconds, **When** the update runs, **Then** it waits at most the cap in total, sends the requests it can, and reports the others as `not fetched (rate limit)`; the command says how many and for which provider.
3. **Given** a per-day limit that is spent, **When** the update runs, **Then** it does not wait for it; the instruments go to the next provider or are reported `not fetched (rate limit)` at once.
4. **Given** the wait cap set to 0, **When** the update runs, **Then** it never waits, as the update behaved before this slice.
5. **Given** a run that waits, **When** a wait starts, **Then** the console says which provider's limit was reached and how long the wait is; and **When** the run ends, **Then** its report shows the total time waited, and says when the cap was used up, so a long command is never a silent hang.
6. **Given** a wait that is running, **When** the user interrupts the command, **Then** it stops without a partial or duplicate price point, and requests already sent stay counted against the limit.
7. **Given** two commands that run the update at the same time, **When** both send requests, **Then** together they never exceed a provider's limit (spec 012).

---

### User Story 4 - Terms, coverage and routing are recorded and documented (Priority: P2)

The Massive terms version, the live coverage check and the new routing are recorded in the data sources page, the configuration page and the guide, so the maintainer can see what was accepted and why Copenhagen stays on EODHD.

**Why this priority**: No provider is production-ready until its terms are read and its coverage tested (brd/05); the adapter is not shipped without the record (ADR-0006).

**Independent Test**: Read the pages; a docs check lists each changed setting and each provider name once.

**Acceptance Scenarios**:

1. **Given** the slice is done, **When** `docs/brd/05-data-sources.md` is read, **Then** it records the Massive terms version and date, accepted for private storage and display (2026-12-19), and the live check: 5 calls a minute, US coverage, about two years of history (501 daily bars for AAPL from 2024-12-01), Copenhagen not covered, matching by CUSIP and not by ISIN, a split list, and unadjusted bars with unadjusted volume (2026-12-20).
2. **Given** the slice is done, **When** `docs/brd/08-configuration.md` is read, **Then** `prices.routing` is described as an ordered list per market with its default, `massive.rate_limit` and `prices.max_wait_seconds` are listed, and the `provider` log field lists `massive`.
3. **Given** the slice is done, **When** `docs/guide/market-data.md` and any other guide page that names the price providers are read, **Then** they describe the order, the wait, the `not fetched (rate limit)` output per provider, the 2-year history where Massive supplies it, and the Massive terms in the same words as the other providers.
4. **Given** the user's own `config/local/providers.yaml` with the old form `XNYS: eodhd`, **When** any command starts, **Then** it exits non-zero and the message names `providers.prices.routing`, the market and the new list form; nothing is guessed or converted silently.

---

### Edge Cases

- A market not listed in `routing` uses the `fallback` entry, which may now also be a list ending in `holdings_export`.
- An instrument with no symbol for a provider (a search finds none): that provider is skipped for it, the next is tried, and the reason is recorded; the search itself counts against the budget as spec 012 decides.
- `MASSIVE` API key missing: Massive is skipped with reason `no_api_key` and the next provider is tried; the command names the missing key setting, never its value.
- A provider answers a stored price's as-of date with a different close (a correction): handled as in spec 012, whichever provider gave it.
- The same instrument priced by Massive yesterday and EODHD today: both price points are kept with their sources; the newest as-of date wins, and no value is averaged or converted between them.
- Massive raw volume is not split-adjusted, unlike EODHD's (checked 2026-12-20: 1,289,958 raw against 21,499.3 adjusted across a 60-to-1 reverse split). Split adjustment in code MUST adjust Massive volume as well as prices, and a Massive volume that is not a whole number is rounded half up to a whole number (checked live 2026-12-20: Massive volumes carry fractions, and leaving them out removed the volume of every bar). A missing volume is left out. EODHD and Twelve Data keep spec 012's rule.
- Split list: the free plan has one (back to 1987 for AAPL). Fetching it costs one more request per instrument from the 5-a-minute budget, so a Massive-priced instrument's indicators are `unavailable (splits_pending)` until its split list is stored, as for EODHD.
- A non-US ISIN has no CUSIP route: such an instrument is matched by the `symbols` override (the adapter sends the whole ISIN as the `cusip` filter and nothing matches; there is no ticker search), and is `not matched` for Massive otherwise, so the next provider is tried.
- History depth: Massive gives about two years, above the 260 sessions the indicators need; the history is not marked `limited` for it.
- A run in which every provider of every market is exhausted ends normally and reports the gaps; it is never an error exit.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (FR-014): The system MUST provide a Massive price adapter behind the existing price provider port, which declares its coverage (US markets), freshness (end of day) and rate limit, and returns prices and history as the port defines, with the source `massive`.
- **REQ-002** (FR-014): The Massive adapter MUST map each bar to its session date by one documented rule that does not depend on the raw bar timestamp being 02:00 or 05:00 UTC, and MUST reject a price in another currency than the instrument's trading currency.
- **REQ-003** (FR-014, NFR-020): The Massive adapter MUST use the timeout, bounded retries with backoff, rate limit and failure states of the other adapters, with reasons from the fixed list in code, and MUST never include the API key or an instrument in a log or error message.
- **REQ-004** (FR-014): `providers.prices.routing` MUST be an ordered list of providers per market, with the same `fallback` entry and key rules as now; `holdings_export` MAY only be last in a list. The old single-name form MUST be refused at start-up with a message naming the setting and market.
- **REQ-005** (FR-014): The default routing MUST be `XCSE: [eodhd]`, `XNYS`, `XNAS`, `ARCX` and `XASE`: `[massive]`, and `fallback: [holdings_export]`, so that EODHD serves Copenhagen only and every US market is served by Massive only. A user may add a later provider to a list in `config/local/providers.yaml`.
- **REQ-006** (FR-085): One function MUST decide, for an instrument, its routing list and the providers' remaining budgets, which provider to ask next, or that none can be; the market data update MUST call it, the history backfill MUST ask the provider that served the price, and `status` MUST read the routing through the same helpers; no other code MAY repeat the rule.
- **REQ-007** (FR-085): When budgets bind, instruments MUST be served holdings first, then benchmarks, then the watchlist, and within a group the oldest or missing price first, across all providers' budgets.
- **REQ-008** (FR-014, FR-085): The names of the price providers MUST be listed once in code, and the routing validator, the registry, the rate limit settings, the `symbols` override keys and the log field values MUST be derived from that list.
- **REQ-009** (FR-014, NFR-020): When a provider's per-minute limit is reached, the run MUST wait until the window reopens, for at most `providers.prices.max_wait_seconds` in total, and MUST never send more requests in a window than the limit allows.
- **REQ-010** (FR-014): The run MUST NOT wait for a per-day limit or for any wait that would pass the cap; the instruments not served MUST be reported `not fetched` with reason `rate_limit`, and their prices MUST show as stale as now, never invented or carried forward.
- **REQ-011** (FR-014): The update's output MUST show, per provider, how many were fetched and how many were `not fetched (rate limit)`, and the total time waited.
- **REQ-012** (FR-026): Price history for the indicators MUST be requested from the provider the decision names, so that Massive's two years serve US instruments; a provider with a shorter window keeps the `limited` state of spec 013.
- **REQ-013** (FR-014): A fallback to the next provider MUST be recorded with the reason of the earlier one (`not_found`, `no_symbol`, `no_api_key`, `timeout`, `rate_limit`, `currency_mismatch`), and a value from a later provider MUST carry its own source.
- **REQ-014** (FR-014): The Massive rate limit, timeout and retry settings MUST be in `config/providers.yaml` with their documented defaults (5 requests a minute), and the wait cap MUST be a setting with a default.
- **REQ-015** (ADR-0006): `docs/brd/05-data-sources.md` MUST record the Massive terms and the live coverage check; `docs/brd/08-configuration.md` and the guide pages MUST be updated for the routing, the wait and the new settings.
- **REQ-016** (NFR-020): Contract tests for the adapter MUST use recorded synthetic responses only, and no test MAY call the network.
- **REQ-017** (FR-014): For a US ISIN the Massive adapter MUST match the instrument by the CUSIP in the ISIN, never by free-text ISIN search or an `isin` filter; an instrument it cannot match is skipped for Massive with a reason, and the next provider is tried.
- **REQ-018** (FR-026): The Massive adapter MUST request unadjusted bars and the split list, and the split adjustment in code MUST adjust Massive volume as well as prices, because Massive's raw volume is not split-adjusted.

### Key Entities *(include if feature involves data)*

- **Price point**: one stored end-of-day price of one instrument, with source, retrieval time, as-of date and the time it became public; unchanged by this slice except for the new source value `massive`.
- **Routing list**: the ordered providers of one market in the settings.
- **Request count**: the stored number of requests per provider and window (spec 012), now also kept for `massive`.
- **Attempt record**: the stored result of the last attempt per instrument and provider, now with the provider order step and the reason for moving on.

## Non-goals *(mandatory)*

- A price provider for Copenhagen beyond EODHD. Marketstack stays a recorded fallback and is not built here.
- Real-time or delayed intraday prices.
- The shared update step run by `run`, `allocate` and `sell-check` (Phase 4); this slice changes the market data update that `import` and the existing commands already call.
- Any paid plan, and any change to Twelve Data (it stays an adapter that no market is routed to by default).
- Fetching FX rates, filings, announcements or news from Massive.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: Holdings decide which tickers are requested, so a request reveals a held name to Massive as it does to EODHD. No quantity, amount or account is sent. Recordings in tests are synthetic; the live check used public tickers only. The API key is read from the environment, never from a file in git, and never logged.
- **Sent to models**: None. The slice sends nothing to a model.
- **Provenance**: Each price point keeps its source (`massive` or `eodhd`), retrieval time, as-of date and the time it became public; a fallback keeps the reason of the provider it replaced.
- **Settings**: `providers.prices.routing` (changed), `providers.prices.max_wait_seconds` (new), `providers.massive.rate_limit`, `.timeout_seconds`, `.max_retries` (new) and the API key setting for Massive (new, in `.env.example`), all listed in `docs/brd/08-configuration.md`.
- **Running cost**: None: the free plan only (5 calls a minute). A run may last several minutes while a limit is waited out, never longer than the wait cap plus the request times.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: With default settings and 20 US names plus 10 Copenhagen names, a run leaves all 10 Copenhagen names and at least 20 US names priced or reported, with every one of EODHD's 20 daily calls going to Copenhagen.
- **SC-002**: No more requests are sent to a provider in any window than its limit allows, over repeated runs and two parallel commands.
- **SC-003**: A run never waits longer in total than `providers.prices.max_wait_seconds`, and a cap of 0 gives the behaviour of before this slice.
- **SC-004**: Every instrument that is not priced after a run is listed with its provider and reason, and none is shown as fresh without a stored price of the day.
- **SC-005**: The next-provider decision has one definition in code, called from every place that chooses a provider, and its tests cover every combination of 0 or positive budgets for a two-provider list.
- **SC-006**: All Massive adapter tests pass on synthetic recordings with the network guard on, and the old single-name routing is refused with a message that names the setting and market.
- **SC-007**: `docs/brd/05-data-sources.md`, `docs/brd/08-configuration.md` and the guide pages agree with the code on the routing, settings, defaults and terms.

## Assumptions

- The maintainer's live checks of 2026-12-19 and 2026-12-20 stand (brd/05): 5 calls a minute, US coverage, about 2 years of history, no Copenhagen listing, matching by CUSIP but not by ISIN, a split list and unadjusted bars on the free plan, and unadjusted volume.
- The default wait cap is 300 seconds, enough for about 25 US instruments at 5 calls a minute; the value is a setting.
- The per-minute wait applies to any provider whose limit is per minute, not to Massive only; per-day and per-second limits are not waited out here.
- The split list is on the free plan, so Massive-priced instruments get adjusted indicators once their list is stored; its request counts against the 5 a minute like any other.
- `holdings_export` stays a price source without a provider call, and is only ever the last entry of a list.
- The old single-name routing form is a breaking change to a setting of one user; refusing it with a clear message is enough, and no ADR is needed because the architecture does not change.
