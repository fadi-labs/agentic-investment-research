# 05 Data sources (free tier, replaceable)

Researched 2026-12-04. **No provider is production-ready until its terms of use have been read and its coverage tested against the real watchlist (Phase 2 task).** Every source sits behind an adapter interface in `infrastructure/`, so a paid provider replaces a free one by adding an adapter and changing `config/providers.yaml`. Rate limits and routing below are default settings.

## Shortlist

| Need | Primary (free) | Fallback | Known limits | Verified |
| --- | --- | --- | --- | --- |
| US end-of-day prices | [Twelve Data](https://twelvedata.com/stocks) Basic | Copenhagen provider below (also covers US) | 800 requests/day; international symbols only as trial on free plan | Limits from pricing page; terms not yet read |
| Copenhagen end-of-day prices | [EODHD](https://eodhd.com/help/plans) free | Marketstack free (100 requests/month) | 20 calls/day, 1 year of history; exchange coverage of free plan not stated | Limits from help page; Copenhagen coverage to test |
| Instruments listed outside the research markets (for example UCITS ETFs on Xetra) | Last price from the broker holdings export | EODHD | Only as fresh as the user's last export | Format inspected |
| FX (DKK, EUR, USD) | [Frankfurter](https://frankfurter.dev/) (ECB and other central banks) | ECB data portal directly | No key, rate-limited, no SLA; commercial use allowed | Terms from site FAQ |
| US filings and fundamentals | SEC EDGAR submissions and XBRL company facts APIs | None needed | Requires a descriptive User-Agent and polite request rate | Well-known public API; re-check fair-access policy |
| Copenhagen company announcements | [Nasdaq Europe RSS feeds](https://subscribe.news.eu.nasdaq.com/rss) (Nordic news releases) | Company IR pages / GlobeNewswire per-company RSS | Poll no more often than every 30 seconds; company-level filtering not documented | Feed list verified; Copenhagen company coverage to test |
| Company news (US) | [Finnhub](https://finnhub.io/pricing) free company news | Google News RSS per company | Free-plan limits and non-US coverage not confirmed | To verify |
| Danish fundamentals | None free and reliable found | Annual reports (extension E2, RAG) | Gap | Open gap |

## Price history for technical indicators

- Indicators need split-adjusted end-of-day prices **and volume** for at least 260 trading days per instrument (setting `technicals.history_days`). Checking that each free provider returns adjusted prices and volume is part of the Phase 2 terms-and-coverage check.
- EODHD's free plan offers 1 year of history, which just covers the default; Twelve Data history depth on the free plan is to be verified.
- Backfill: one EODHD call returns a ticker's full history, so 40 Copenhagen names take about 2 days at 20 calls/day. Backfill runs in the update step, after current prices, and resumes where it stopped. Indicators show "unavailable" until history is complete.

## History depth and point-in-time data (track record and E8)

- The track record needs end-of-day prices for each market's benchmark index ETF (`markets.benchmark_per_market`); the Copenhagen benchmark adds one EODHD call per trading day.
- Every provider adapter records the history depth it actually returns per market, and the Phase 2 coverage check writes it here. Backtests (E8) report it in their bias report.
- Known now: EODHD free gives about 1 year of Copenhagen history; SEC EDGAR filings are available historically with filing timestamps; news history on free plans is limited and to be verified per provider.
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
- Updates look back at most `rules.max_lookback_days` (default 14), and reports name any period that was not fully checked (FR-085).

## Not recommended

- Unofficial Yahoo Finance or scraped Nasdaq website endpoints: free but unofficial, may break without notice, and their terms generally do not permit automated use.
- Real-time feeds: not needed for end-of-day research and outside the budget.

## Replacement strategy

- Interfaces: `PriceProvider`, `FxProvider`, `FilingsProvider`, `AnnouncementsProvider`, `NewsProvider`, `ReferenceDataProvider`.
- Each adapter declares coverage (exchanges), freshness (EOD/delayed) and rate limits as metadata; the router picks a provider per instrument.
- Contract tests per adapter use recorded responses; one live smoke test per adapter runs manually, not in CI.
