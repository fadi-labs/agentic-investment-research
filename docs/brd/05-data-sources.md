# 05 Data sources (free tier, replaceable)

Researched 2026-12-04. **No provider is production-ready until its terms of use have been read and its coverage tested.** The price and FX providers were checked on 2026-12-11 ([below](#terms-and-coverage-check-2026-12-11)); the filings, announcements and news feeds are still to verify in Phase 3. Every source sits behind an adapter interface in `infrastructure/`, so a paid provider replaces a free one by adding an adapter and changing `config/providers.yaml`. Rate limits and routing below are default settings. Routing is an ordered list of providers per market (spec 028).

## Shortlist

| Need | Primary (free) | Fallback | Known limits | Verified |
| --- | --- | --- | --- | --- |
| US end-of-day prices (NYSE, Nasdaq, NYSE Arca, NYSE American) | [Massive](https://massive.com/pricing) free (spec 028) | [EODHD](https://eodhd.com/help/plans) free, which a user can add after Massive in `providers.prices.routing`; [Twelve Data](https://twelvedata.com/stocks) on a paid plan (Grow or above) | Massive: 5 calls/minute, about 2 years of history, raw bars and a split list; the app waits for the minute window up to `providers.prices.max_wait_seconds`. EODHD: 20 calls/day for all its markets. Twelve Data free: 8 requests/minute and 800/day, but "internal non-display usage": display needs the Grow plan | Massive terms read 2026-12-19 (last updated 2026-11-03); EODHD and Twelve Data terms read 2026-12-11; live check 2026-12-11; Massive smoke check 2026-12-20 (see below) |
| Copenhagen end-of-day prices | [EODHD](https://eodhd.com/help/plans) free, Copenhagen, Xetra and Stockholm by default | Marketstack free (100 requests/month) | 20 calls/day, 1 year of history; Copenhagen covered | Terms read 2026-12-11; live check 2026-12-11 (see below) |
| Xetra and Stockholm, tracked only (`XETR`, `XSTO`) | [EODHD](https://eodhd.com/help/plans) free, the same budget as Copenhagen | — | Shares EODHD's 20 calls a day with Copenhagen; no split of its own | Routed by default (2026-12-23); live coverage of these two exchanges not yet checked |
| Instruments listed outside the research markets (for example UCITS ETFs on Euronext) | Last price from the broker holdings export | EODHD | Only as fresh as the user's last export | Format inspected |
| FX (DKK, EUR, USD) | [Frankfurter](https://frankfurter.dev/) (ECB and other central banks) | ECB data portal directly | No key, no published quota (abuse protection), no SLA; commercial use allowed | Terms read 2026-12-11 |
| US filings and fundamentals | SEC EDGAR submissions and XBRL company facts APIs | None needed | Requires a descriptive User-Agent and polite request rate. Published limit 10 requests per second; the app uses 5 | Terms read 2026-12-19 (policy last updated 2026-11-20); live check 2026-12-19 (see below) |
| Copenhagen company announcements | [Nasdaq Europe RSS feeds](https://subscribe.news.eu.nasdaq.com/rss) (Nordic news releases) | Company IR pages / GlobeNewswire per-company RSS | Exchange notices for Copenhagen, Stockholm, Helsinki and Iceland (`mainMarketNotices`, `firstNorthNotices`), not the issuers' own disclosures: suspensions, lifts, name changes, listings. No ISIN, ticker or issuer field, so the adapter matches the exact company name in the title (spec 025, research R1); expect a low yield. Poll no more often than every 30 seconds; about 20 items per feed (live check 2026-12-19: main market about a day, First North one batch within seconds). Terms conditional (assessment 2026-12-21), adapter off | Live check 2026-12-19 (see below) |
| Company news (US) | [Finnhub](https://finnhub.io/pricing) free company news | Google News RSS per company | The free plan serves US companies only (a Copenhagen listing answered 403, reported as `plan_not_covered`); the adapter takes the key as a query parameter (never stored or logged). One answer holds at most about 250 items, so its history depth is not known. Terms conditional (assessment 2026-12-21), adapter off | Live check 2026-12-19 (see below) |
| Danish fundamentals | Danish Business Authority public annual-report distribution (candidate; private-use terms pending) | None approved | Official system-to-system distribution is probed; private storage, use and rate-limit terms are not confirmed | Terms gate open; Danish fundamentals remain unavailable until approved |

## Terms and coverage check (2026-12-11)

The maintainer read each price and FX provider's terms on 2026-12-11 for this use: a private, single-user research app that stores prices and rates in its own database, computes indicators and portfolio figures, and shows them only to the person running it. The live smoke test (`scripts/smoke_providers.py --live`) ran the same day on a fixed set of public listings, not taken from any holding or watchlist. Results name markets and kinds of listing only.

### Terms

| | Twelve Data (free Basic) | EODHD (free personal plan) | Frankfurter |
| --- | --- | --- | --- |
| Terms version | Terms of Use updated 2026-11-28; attribution rules | Terms and Conditions; personal-use and storage FAQs | License & Terms; API FAQ; ECB disclaimer and copyright |
| Personal use | Yes, within the plan's rights | Yes, for your own investing | Yes |
| Storing data | Yes, for internal use, within the retention periods its documentation sets; deleted when the agreement ends | Yes, raw and transformed, also after cancelling | Yes, without limit |
| Calculations | Yes, if the source data cannot be recovered from the result | Yes, including indicators, valuations and backtests | Yes |
| Display | Not on the free plan: "internal non-display usage". Display, even private, needs at least the Grow plan (Twelve Data, 2026-12-11; open point below) | Yes, on your own devices | Yes |
| Redistribution | Only with redistribution rights | No: no publishing or sharing of charts, reports, screenshots or data | Blended rates yes; a central bank's own rates under that bank's terms |
| Attribution | Not for internal use; "Data provided by Twelve Data" with a link when shown externally | None stated for private use | Not required; the ECB must be cited when its rates are reproduced |
| Commercial use | Not on the free plan | Needs a commercial plan; no use for work or a business | Yes |
| Other | No competing products; third-party exchange data may add licensing terms | No sharing of the key or account | — |

The app uses Frankfurter's v1 API, which serves the ECB's reference rates, so the ECB's terms apply to the stored rates: free use, with the ECB cited as the source if they are ever reproduced.

**Rate history (specs 034 and 035).** The returns and the risk measures need past rates, served by the same v1 API as a date range (`/{first}..{last}`) on the same terms. One request covers a currency and a calendar year; each rate keeps its source, retrieval time, as-of date and publication time. No key and no published quota.

**Twelve Data "non-display".** The free plan card lists "internal non-display usage", while `status` shows its prices on the user's own screen. Asked on 2026-12-11, Twelve Data first replied that private on-screen viewing is internal display and allowed on the free Basic plan, then that displaying data, even privately, needs at least the Grow plan. The second reply is taken as binding. Decision (2026-12-11): the US markets are routed to EODHD by default; Twelve Data stays as an adapter for a paid plan, with no market routed to it.

### Coverage

| | Twelve Data | EODHD |
| --- | --- | --- |
| Markets tested | `XNYS` and `XNAS` large-cap stocks: parsed. A broad index ETF tested as `XNYS`: `symbol_not_found`, because it trades on NYSE Arca (`ARCX`), which the adapter does not cover | Copenhagen large-cap stock, `XNYS` large-cap stock and broad index ETF: all parsed |
| Copenhagen | Not on the free plan | Yes |
| Latest close | The last closed session (2026-12-10). While a US market is open, the newest bar is today's unfinished one; the app never takes it | 2026-12-10 |
| Adjusted prices | The app asks for unadjusted closes (`adjust=none`); accepted | Unadjusted `close` given; accepted |
| Volume | Given | Given |
| History depth | 5000 rows (the maximum of one request), back to 2007-01-30 | 249 rows, back to 2025-12-11 (1 year) |
| Rate limit | 8 requests a minute and 800 a day (plan card); the setting holds 8 a minute | 20 calls a day (help page); not contradicted by the check |

Findings for later slices:

- Most US ETFs trade on NYSE Arca (`ARCX`), and some are listed by the broker under NYSE American (`XASE`). Both are routed to EODHD, which files every US listing under one code (`US`), with the NYSE calendar (decided 2026-12-11). The Twelve Data adapter does not cover them.
- Indicator history: EODHD's free year (about 249 sessions) is below the default `technicals.history_days` of 260, so such histories stay `limited` until they grow by one session a day; Twelve Data has far more for US listings.

## SEC EDGAR terms and live check (2026-12-19)

The maintainer read the SEC's fair-access guidance on 2026-12-19 for this use: a private, single-user research app that stores filing metadata, size-limited filing text and reported figures in its own database and shows them only to the person running it.

- **Policy date.** The SEC fair-access page shows "Last Reviewed or Updated: Nov. 20, 2026" (confirmed by the maintainer on the page itself). Another SEC page read showed March 10, 2025; the fair-access page date is the one recorded.
- **Rate.** The SEC's published limit is 10 requests per second. The app keeps 5 per second (`config/providers.yaml`, `sec_edgar.rate_limit`) on purpose. The spec allows a change only if this check differs, so nothing changed.
- **User-Agent.** `agentic-investment-research <contact>`, with the contact set only in the environment. The SEC accepted it in the live run. The contact is in no log, record or output.
- **Use.** Filings are stored append-only with a content hash and size-limited text; fundamentals are stored as reported figures. Both are displayed only to the maintainer.
- **History depth.** Company facts reached back to 2007-12-31 for the company checked. Filings come from the submissions list with an acceptance time.

Live check (`scripts/smoke_providers.py --live`, one fixed public company, not from any holding or watchlist):

#### sec_edgar (2026-12-19)

- User-Agent: `agentic-investment-research <contact>`
- Company matched by ticker: yes
- Filings of the last 30 days: 2, oldest 2026-11-23
- Main document: parsed, 5920 characters, plain text 5920
- Company facts: parsed, 545 figures, oldest 2007-12-31
- History depth: the filings list reaches back to 1994-01-27 (the newest 1000-or-so filings start 2018-11-07; older ones sit in the submissions' extra files), and company facts reach back to 2007-12-31, both for the fixed test company (maintainer check 2026-12-19). The app asks only for the last `evidence.lookback_days` (400).
- Request rate used: 5 per second

The live run also covered the two items `research.md` marked **[confirm]** on `www.sec.gov` (the company list and the main document address): the match and the document read worked, so the recordings' shapes held.

## Nasdaq Nordic and Finnhub: terms assessment (2026-12-21)

Both providers are **`CONDITIONAL`**. This is an engineering record of the public documents the maintainer reviewed on 2026-12-21, not a legal opinion and not a permission from either provider. Both adapters are off in the checked-in default (`evidence.enabled_providers` is empty). The maintainer has enabled them locally for personal use, as the decision below records, while the open points are put to the providers. The requests to send are in [provider-licensing-requests.md](provider-licensing-requests.md).

Intended use: a private, single-user research app that stores the data locally, shows it only to the person running it, computes derived figures, and may send selected text to an external model (Microsoft Foundry) for inference only, with no training and no redistribution.

| Activity | Finnhub ([terms](https://finnhub.io/terms-of-service)) | Nasdaq Nordic ([European Data Policies, v2.0, September 2026](https://www.nasdaq.com/docs/data/Nasdaq_European_Data_Policies_September_2026)) |
| --- | --- | --- |
| Personal, single-user use | Generally consistent, subject to eligibility and plan | Potentially applicable if the individual meets the policy's criteria |
| Private display | Not conclusively established | Depends on the product and its display rights |
| Local storage and caching | Not conclusively established | Unknown |
| Historical retention | Data must be deleted when the subscription to it ends | Needs product- and agreement-specific clarification |
| Derived figures and signals | Redistribution and third-party sharing limits need careful reading | Classification depends on the purpose of the processing; do not assume every output is exempt |
| Sending text to an external model | Not clarified; written confirmation needed | Not clarified; written confirmation needed |

Further points:

- **Nasdaq scope.** The adapter reads the public RSS feed of exchange news releases. The policy above describes Nasdaq's market-data products. Whether it covers the news-release feed at all is one of the questions asked.
- **Portfolio updates.** The policy describes an exclusion from non-display use for updating a portfolio solely to enable display. That helps with display only, not with model inference.
- **What follows.** Do not send either provider's raw or derived data to a model until that use is confirmed. Do not assume storage or retention is allowed because the API returns the data. Tests use synthetic fixtures. A per-activity licensing gate is a separate slice, not yet specified.
- **Maintainer's decision (2026-12-21).** The maintainer accepts the open points as a personal risk for private, single-user use and has listed both adapters in their own git-ignored `config/local/evidence.yaml`. The checked-in default stays empty, so a fresh clone sends nothing. Conditions: the data is never shared, published or committed (fixtures and the golden set use made-up text), stored items are deleted if a Finnhub subscription ends or either provider objects, the model only receives the size-limited document text of `research_tools.max_document_chars`, and the questions in [provider-licensing-requests.md](provider-licensing-requests.md) are still sent. A "no" from either provider ends the use.
- **Review trigger.** A change of provider, plan, user count, commercial use, retention, model provider or data transmission means a new assessment. Save each written answer here with its date, the agreement version and the plan.

Approval checklist, for each provider and activity (none is done):

- [ ] User category and personal-use eligibility confirmed
- [ ] Exact data product and plan identified
- [ ] Private display rights confirmed
- [ ] Local storage and caching rights confirmed
- [ ] Historical retention and deletion rules documented
- [ ] Derived outputs classified
- [ ] Sending text to an external model confirmed
- [ ] Any fees, attribution or extra agreements recorded
- [ ] Evidence and review date saved in this repository

## Announcements and news live check (2026-12-19)

`scripts/smoke_providers.py --live` ran once on fixed public listings, not taken from any holding or watchlist. The terms are assessed in the section above, and both providers are conditional.

#### nasdaq_nordic_rss (2026-12-19)

- mainMarketNotices: 20 items, 0 unusable
  - Window: 2026-12-17T15:41:34+00:00 to 2026-12-18T17:35:55+00:00, 1554 minutes
  - Copenhagen entity: 1 items
  - Response size: 16307 characters
  - DOCTYPE present: no
- firstNorthNotices: 20 items, 0 unusable
  - Window: 2026-12-18T19:44:20+00:00 to 2026-12-18T19:44:44+00:00, 0 minutes
  - Copenhagen entity: 0 items
  - Response size: 17404 characters
  - DOCTYPE present: no

#### finnhub (2026-12-19)

- US listing, 30 days: status 200, 249 items
  - Times: 2026-12-02T16:16:25+00:00 to 2026-12-19T16:35:01+00:00
  - `id` parsed on all but 0; `datetime` missing on 0
- Copenhagen listing, 30 days: status 403, plan_not_covered, 0 items
- US listing, 400 days: status 200, 249 items
  - Times: 2026-12-02T16:16:25+00:00 to 2026-12-19T16:35:01+00:00
  - `id` parsed on all but 0; `datetime` missing on 0

Findings:

- **Nasdaq yield is low.** Each feed shows about 20 items. The main market feed covered about 26 hours with 1 Copenhagen item; First North's 20 items were published within 24 seconds, none from Copenhagen. A run less often than daily will leave gaps, and they are reported.
- **Finnhub plan.** The free plan does not cover Copenhagen (403 mapped to `plan_not_covered`).
- **Finnhub depth is not confirmed.** The 30-day and 400-day requests returned the same 249 items from 2026-12-02, so an answer looks capped at about 250 of the newest items. The depth of history cannot be read from it, and a busy ticker's window may be shorter than asked. The adapter therefore treats an answer of 249 items or more as cut (`MAX_ITEMS`, still to confirm) and reports the days before its oldest item as a gap.

## Massive free plan live check (2026-12-19)

Candidate second US price provider (Phase 3 slice 11). The maintainer read its terms on 2026-12-19 and accepted them for private storage and display. Terms version: Massive terms of service, last updated 2026-11-03 (read 2026-12-19). Checked by hand with the maintainer's own key on public tickers only; no holding or watchlist name was used.

- **Limit:** 5 calls a minute (pricing page and knowledge base). Rate probe: six quick calls gave five 200s and then a 429 on the sixth, as the limit says.
- **US coverage:** AAPL and SPY (NYSE Arca) both return daily bars. SPY's last bar was 2026-12-18, the last close before the check, so there was no lag.
- **History depth:** 501 daily bars for AAPL from 2024-12-01, so about two years, above the 260 sessions the indicators need.
- **Copenhagen:** not covered. A search for Novo Nordisk found only a US-listed ETF (NVOH, NYSE Arca), no Copenhagen listing. Copenhagen stays on EODHD only.
- **Observed in the bars:** volumes carry fractions, and the bar timestamps move from 05:00 UTC to 02:00 UTC inside one window. The adapter must map a bar to its session date by a documented rule and not read the raw timestamp as a date.
- **Matching by identifier (check 2026-12-20):** a free-text search by ISIN returned nothing, for AAPL and for SPY. The `isin` filter is ignored (it returned an unrelated alphabetical list). The `cusip` filter works: `cusip=037833100` returned AAPL. For a US ISIN the CUSIP is the 9 characters after `US`. A non-US ISIN has no route.
- **Splits (check 2026-12-20):** the free plan has the split list (`/v3/reference/splits`), with execution date and ratio, back to 1987 for AAPL.
- **Raw bars (check 2026-12-20):** the free plan serves unadjusted bars (`adjusted=false`) inside its two-year window; a range from 2020 is refused with 403 "plan doesn't include this data timeframe". Across a 60-to-1 reverse split (ATCH, 2025-01-02) raw closes were 0.1631 and 0.16 before and 10.05 after, and adjusted closes were 9.786 and 9.6 before.
- **Volume:** raw volume is not split-adjusted (1,289,958 raw against 21,499.3 adjusted for the same day), unlike EODHD's. Split adjustment in code must adjust Massive volume as well.
- **Bar timestamps:** `t` is midnight New York time (05:00 UTC in winter, one window earlier at 02:00 UTC); the session date is the UTC date of `t`, which is also the New York date for every time seen (04:00 to 05:00 UTC); a time at or after 12:00 UTC is refused, never read as another day.

## Massive smoke check (2026-12-20)

`scripts/smoke_providers.py --live --provider massive`, run by the maintainer with their own key on public tickers (spec 028):

- KO CUSIP lookup: status 200, one listing
- KO window: status 200, 10 rows, 2026-12-07 to 2026-12-18, high and low present, volume present
- SPY CUSIP lookup: status 200, one listing
- SPY window: status 200, 10 rows, 2026-12-07 to 2026-12-18, high and low present, volume present
- AAPL split list: status 200, parsed, 5 events

The first run the same day reported volume missing on both windows: Massive volumes carry fractions and the adapter then left out any that was not whole. The adapter now rounds a volume half up to a whole number (error under one share), and the second run shows volume present.

The maintainer then ran `import` with 7 US names on the watchlist (2026-12-20). The first run fetched them from Massive and worked; the per-provider lines and waited time of that run were not kept. A second run the same day printed `massive 7 already current`, as expected: the price is current until the next session closes, so no request was sent. The stored bars of the first run have no volume, and the window is fetched again, with rounded volumes, at the next due price request (2026-12-21 after the close).

## Price history for technical indicators

- Indicators need end-of-day prices, highs, lows and volume for up to 260 trading days per instrument (setting `technicals.history_days`), adjusted for splits in code. EODHD gives raw open, high, low and close with a volume that it already adjusts for splits (its `adjusted_close` is ignored), and a split list on the free plan (`/splits`). The product stores the bars as the provider gave them and works out the split-adjusted series each time (ADR-0013). Twelve Data has no split list in this slice, so with `use_adjusted_prices: true` its indicators are `unavailable (splits_pending)`.
- EODHD's free plan offers 1 year of history (249 rows found on 2026-12-11), which is below the default 260: the history is stored as `limited` and is not asked for again; the later price requests still ask for the whole window at no extra cost. Twelve Data's free plan gave 5000 rows, its maximum per request, back to 2007.
- Backfill: the one request for an instrument's current price asks for the whole window, whatever its length, so price and history come together, and the split list costs one more request per instrument. Massive cannot signal a split, so the list of a holding or benchmark it prices is requested again once a newer price is `providers.prices.split_list_max_age_days` or more after it (default 1, up to one more request a day each, spec 034); instruments sold inside a return period get a list once. 40 Copenhagen names take about 4 days at 20 calls/day. History-only and split list requests run after every due price and resume where they stopped. Indicators become available one by one as their needs are met, not only when the history is complete; each `unavailable` value has a reason. The live smoke check (`scripts/smoke_providers.py --live`) reports the window rows, whether high, low and volume are present, and whether a split list parses.

### Live check of the history window (2026-12-12)

The maintainer ran `scripts/smoke_providers.py --live` with an EODHD key. Only EODHD is shown: no market is routed to Twelve Data, whose results match the coverage check above.

| Listing | Market | Kind | Parsed | Latest as-of | Volume |
|---|---|---|---|---|---|
| NOVO-B.CO | XCSE | large-cap stock | yes | 2026-12-11 | yes |
| KO.US | XNYS | large-cap stock | yes | 2026-12-11 | yes |
| SPY.US | XNYS | broad index ETF | yes | 2026-12-11 | yes |

- `adjust=none` accepted: yes
- History depth: 249 rows from 2025-12-12
- Window of 260 sessions: 250 rows, high and low present, volume present
- Split list (AAPL.US, since 1990-01-01): parsed, 4 events, oldest 2000-06-21. The free plan gives the whole split list, not only the last year, and real splits parse.

## History depth and point-in-time data (track record and E8)

- The track record needs end-of-day prices for each market's benchmark index ETF (`markets.benchmark_per_market`); the Copenhagen benchmark adds one EODHD call per trading day.
- Every provider adapter records the history depth it actually returns per market, and the Phase 2 coverage check writes it here. Backtests (E8) report it in their bias report.
- Known now: EODHD free gives about 1 year of Copenhagen history; SEC EDGAR filings are available historically with filing timestamps, and the filings list reaches back to 1994-01-27 and company facts to 2007-12-31 for the fixed test company (check 2026-12-19); Finnhub's free answer is capped at about 250 of the newest items, so its depth is unknown (check 2026-12-19).
- Point-in-time: filings, announcements and news are stored with the time they became public (`published_at`), and prices with their market close date (FR-012, ADR-0013). History stored by the product itself becomes the main backtest source over time.

## Budget fit

With a watchlist of 20 to 40 names plus holdings, EODHD's 20 calls/day is the tightest constraint. Mitigations, in order:

1. Fetch only instruments not covered by another source (Copenhagen names only).
2. Batch or rotate: fetch each Copenhagen name every day only if it is a holding; watchlist-only names rotate if needed. `allocate` and `sell-check` fetch the instruments they need first. A name without a fresh price cannot get "Consider buying" and is shown as stale.
3. Upgrade to a paid EOD plan when the limit binds (expected around 20 EUR/month or less; check current price at that time).

## Gaps between runs

Data is fetched only when the user runs a command (ADR-0018). After a gap:

- **Prices and SEC filings** can be fetched afterwards. One EODHD call returns a ticker's full history, so a gap costs no extra calls.
- **RSS announcements and free news** may no longer go back far enough. The Phase 2 and 3 coverage checks record how far back each source goes.
- Updates look back at most `rules.max_lookback_days` (default 14), except the first filings fetch of an instrument (`evidence.lookback_days`). `import` names any period that was not fully checked: beyond the look-back, or beyond what a feed or news answer reached (FR-085).

## Not recommended

- Unofficial Yahoo Finance or scraped Nasdaq website endpoints: free but unofficial, may break without notice, and their terms generally do not permit automated use.
- Real-time feeds: not needed for end-of-day research and outside the budget.

## Replacement strategy

- Interfaces: `PriceProvider`, `FxProvider`, `FilingsProvider`, `AnnouncementsProvider`, `NewsProvider`, `ReferenceDataProvider`.
- Each adapter declares coverage (exchanges), freshness (EOD/delayed) and rate limits as metadata; the router picks a provider per instrument.
- Contract tests per adapter use recorded responses; one live smoke test per adapter runs manually, not in CI.
