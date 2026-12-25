# How it works

This page describes what you run today: broker imports, instrument resolution, market data and history, filings, announcements and news, positions, cost basis, valuation, and deterministic policy checks with purchase simulation (Phase 2, slices 1 to 9), and returns, risk measures and sale simulation (Phase 4, slices 1 and 2). The research agents are built but no command runs them yet; their design is in [Agents](../architecture/agents.md) and the [roadmap](../roadmap.md).

Nothing runs in the background. Data is fetched only when you run `import`, and `status` only reads what is stored.

## Where the data comes from

| Data | Source | How it gets in |
| --- | --- | --- |
| Holdings and transactions | Your broker's export files | You download them and save them in `data/imports/`; `import` reads them |
| Instrument details (ISIN, exchange, currency, type) | The exports, plus your entries in `instrument_overrides` | `import` and `status` link each row to an instrument |
| End-of-day prices and price history, US exchanges | Massive | `import` fetches the latest close; the same request brings about 2 years of history |
| End-of-day prices and price history, Copenhagen | EODHD | `import` fetches the latest close; the same request brings up to 260 sessions of history |
| Splits | The provider's split list | Fetched once per instrument, including one sold inside a return period, and again after a split. Massive cannot signal one, so the list of a holding or benchmark it prices is fetched again when a newer price is `providers.prices.split_list_max_age_days` (default 1) or more days after it, up to one more request a day each |
| Prices on other markets, such as Euronext | The price in your last holdings export | Read with the export; no request, and no history |
| FX rates | Frankfurter (ECB reference rates) | `import` fetches one daily rate per currency in `portfolio.currencies` |
| Provider symbols | Massive lookup by CUSIP (from a US ISIN), EODHD symbol search from the ISIN | Searched once per instrument and stored |
| Filings and reported figures, US companies | SEC EDGAR | `import` fetches them for your holdings and watchlist, once you have set a contact address |
| Exchange notices, Copenhagen (suspensions, listings and the like, not the companies' own reports) | Nasdaq Nordic | `import` reads the exchange's feeds, once `nasdaq_nordic_rss` is in `evidence.enabled_providers` |
| Company news, US companies | Finnhub | `import` fetches it, once you have set a key and `finnhub` is in `evidence.enabled_providers` |

Which providers price which market, and in which order, is the setting `providers.prices.routing`: a list per market, where a later provider is the fallback of an earlier one. The research behind the choices is in [data sources](../brd/05-data-sources.md).

## What is calculated, and where

Everything below is deterministic code. No model is involved, and the same input always gives the same result.

- **Reading exports.** Each broker's mapping file says how to read numbers, dates, columns and transaction types. Amounts and quantities are exact decimals, never floating point.
- **Hashing account numbers.** A keyed hash replaces each account number as soon as it is read.
- **Duplicates.** Rows already stored are skipped, so overlapping exports are fine.
- **Instrument resolution.** Rows are linked to an instrument by ISIN, exchange and currency, using your overrides where the export is incomplete. Each held instrument gets a sleeve from `portfolio.sleeve_rules`.
- **Freshness.** A price counts as fresh when it is at most `policy.max_data_age_trading_days` sessions old on its market's own trading calendar. FX rates follow the ECB calendar.
- **Request budget.** Requests to each provider are counted against its limit across commands, and spent in a fixed order (see below).
- **Split adjustment.** Bars are stored as the provider gave them. The split-adjusted series is worked out from the split list each time it is needed. Dividends are not adjusted for.
- **Technical indicators.** SMA, EMA, MACD, RSI, ATR, distance from the 52-week high and low, volume ratio, and relative strength against the market's benchmark, with the periods in `technicals.indicators`. Each value is stored once per set of inputs, with its date, parameters and source series, and each formula is tested against independent reference values.

- **Portfolio valuation.** `status` values the rebuilt positions in the base currency, and stores nothing. For each holding the price is the newest as-of date, a provider before the holdings export, then the source routed for its market; the rate is the newest base-currency pair, inverted if only that is stored. A price or rate counts as stale by the same freshness rule as above, and `status` marks it and counts it. Cash is shown but kept out of the portfolio value and the weights. Weights, exposure by currency, sector, geography and instrument, and concentration (top-N weight and effective number of holdings) come from the holdings that have a value; weights are shown with the largest-remainder rule so they add up to 100.00%. A figure that cannot be known reads `unavailable (<reason>)`, never 0, and `To fix` lists one item per holding and reason with what to do. Returns split into a price effect and a currency effect, and are not a tax calculation. Income (realised return, dividends, tax withheld, net dividends and trading fees) is shown per instrument, each amount converted at the rate of its trade date; a line converted with a stale rate says which rate, and counts in the stale count. When every position is sold, the section says `nothing to value` and still shows the income.

- **Returns.** `status` shows, for each period in `analytics.return_periods` ending today, the time-weighted return (TWR) of the portfolio and of each holding, the money-weighted return (XIRR) of the portfolio, and each market's benchmark over the same dates; nothing is stored. A period starts at the end of the day 1, 3 or 12 months back (`ytd`: 31 December; `since_start`: before the first shares). Only securities count. Purchases are money in; sales, dividends net of withheld tax and cash from redemptions are money out; transfers without a matching event count at market value; a fee not tied to a trade lowers the return. XIRR is per year for periods of 365 days or more, else for the period. A dividend or fee paid when there is nothing to earn it on (nothing held at the end of the day before and nothing bought that day) counts on the last day before it that had, for the holding and for the portfolio separately; a period that starts on or after that day and contains the payment reads `unavailable`. A figure that needs a price, rate or split list that is missing or stale reads `unavailable` with the reason, and so does every period that contains, or starts after, a row which may have changed your shares and was not applied. Benchmarks are price returns, without dividends; the split lists of holdings and benchmarks are fetched even with `technicals.use_adjusted_prices` off. Instruments sold inside a period get a list too, and no further prices. A split or other share change in your export that the list does not show also reads `unavailable` until a price of its booked date or later is stored; a split booked before it takes effect, which no list contains, is not caught. Until a list is stored, or when a Massive list is older than `providers.prices.split_list_max_age_days` allows, the figure reads `unavailable`, so a missing or old list is never read as a price move; an answer with no splits counts as a list. The [current limitations](reference.md#current-limitations) name the split cases that are not caught. So a holding stays `unavailable`, and with it the portfolio, when its source has no split list (Twelve Data) or its prices come only from your broker export (such as Xetra).

- **Risk.** `status` shows, for the portfolio and each holding, volatility (annualised over 252 trading days), maximum drawdown, beta against the benchmark of the exchange, each holding's correlation to the rest of the portfolio, and the correlation matrix; nothing is stored. The figures come from daily price returns in the base currency, on split-adjusted closes, over the newest `analytics.risk_window_days` returns (default 252), or all there are when at least `analytics.min_history_days` (default 60). The portfolio figures are today's holdings at today's weights. Holdings are compared only on dates they all have a close. A holding without a usable series is left out, and the weight left out is shown.

Policy checks are computed the same way, from stored data and settings only. `status`
shows cap results under the configured `limit_scope`, review drops from the configured
sleeve basis, freshness, incomplete coverage and unavailable inputs. The read-only
purchase and sale simulations use the same deterministic rules for before/after results,
and add volatility, top-N weight, effective number of holdings and the traded listing's
correlation to the portfolio, before and after. They have no command yet and place no
order.

## Limits of the data

| Limit | What it means for you |
| --- | --- |
| **Massive free plan: 5 requests a minute** | Prices the US exchanges. A run waits for the next minute window, up to `providers.prices.max_wait_seconds` (300); what is left is fetched by the next import |
| **EODHD free plan: 20 requests a day** | Prices Copenhagen: one request per instrument per day, plus one symbol search the first time an instrument is seen. With 5 holdings and 3 benchmarks, about 12 watchlist names get a fresh close each day |
| **One year of history on EODHD** | The free plan gives about 249 sessions, below the default 260. Such histories show as `limited` and grow by one session a day. Until then, an indicator that needs more sessions than are stored is `unavailable (insufficient_history)` |
| **No history outside the routed markets** | Instruments priced from the broker export, such as on Euronext, have no history, so no indicators |
| **End-of-day only** | Prices are the close of the last finished session. An unfinished day is never used |
| **Other markets** | Instruments on markets not routed to a provider, such as Euronext, are only as fresh as your last holdings export |
| **Twelve Data free plan** | Its terms forbid displaying the data, even on your own screen, so no market is routed to it by default. A paid plan can be routed in `providers.prices.routing`. It has no split list yet, so its indicators stay `unavailable (splits_pending)` while `technicals.use_adjusted_prices` is on, and so do the returns of what it prices, whatever that setting says |
| **Personal use only** | The provider terms allow you to view the data yourself, not to share or publish it ([Market data](market-data.md#data-usage)) |
| **Cache** | A stored price is not fetched again for `providers.cache_ttl.prices_hours` (12) while it is current |

When the daily budget runs out, holdings go first, then benchmarks, then the watchlist names with the oldest price. The rest rotate over the following days and show as `stale` in between. [How many instruments fit the free plans](market-data.md#how-many-instruments-fit-the-free-plans) has the details.

## When data is missing

Nothing is estimated or guessed. Missing data is reported, with what to do about it.

| Situation | What happens |
| --- | --- |
| A row has no ISIN (holdings, buys, sells, dividends, splits, corporate actions) | The whole file is held back, nothing is stored, and `import` exits 1. The message gives an override entry to copy |
| An instrument cannot be resolved | `status` lists it, with the reason and an entry to copy |
| A held instrument has no sleeve | `status` lists it |
| A file belongs to an account you have not configured | It stays in `data/imports/` and `import` exits 1 |
| A file cannot be read | It moves to `data/imports/failed/`, with an error file that names each bad row and column, never a value |
| A provider has no API key | It is skipped. `status` names the key only when an instrument needs it |
| SEC EDGAR has no contact address, or Finnhub no key | Nothing is sent to it, and `import` says `not fetched (no contact)` or `not fetched (no api key)` |
| Announcements or news are not enabled | Nothing is sent, and `import` says `off (evidence.enabled_providers)` |
| The daily request limit is reached | The summary says `not fetched (rate limit)`, and `status` shows the price as stale |
| A symbol search finds none or several matches | `status` shows the override entry to add. It is not tried again for 7 days (`providers.cache_ttl.reference_data_days`), unless you run `import --retry-failed` or change the override |
| No benchmark is chosen for a market | `status` lists the benchmarks not chosen. By default none is, so relative strength is `unavailable (no_benchmark)` |
| The budget runs out before a history or split list is fetched | The history shows as `pending` and continues on the next import. Due prices always go first |
| A history is too short for an indicator | The indicator is `unavailable`, with its reason, and is never estimated ([reasons](market-data.md#price-history-and-indicators)) |
| A currency has no configured rate | `status` lists it |

A market data, filings, announcements or news failure never changes the exit code of `import`. [Filings, announcements and news](importing.md#filings-announcements-and-news) says which period is asked and what `Not checked` means.

## What you do by hand

- **Export from your broker** after your holdings change: a buy, a sell, or anything else that changes a quantity, such as a split or a transfer. Save the files in `data/imports/`. Between exports, prices are fetched by the app, so there is nothing to export ([When to export again](importing.md#when-to-export-again)).
- **Give a date** for a Nordnet holdings export, which has none: answer the question, or pass `--as-of 2026-12-08` or `--yes`.
- **Once:** add your account to `config/local/portfolio.yaml`, create the account hash key, and get a Massive API key (US) and an EODHD API key (Copenhagen).
- **Once, for filings, announcements and news:** set `AIR_PROVIDERS__SEC_EDGAR_CONTACT` (an e-mail address) and `AIR_PROVIDERS__FINNHUB_API_KEY` in `.env`, and list the feeds you want in `config/local/evidence.yaml`, for example `enabled_providers: [nasdaq_nordic_rss, finnhub]`. Read their [terms assessment](../brd/05-data-sources.md#nasdaq-nordic-and-finnhub-terms-assessment-2026-12-21) first.
- **Fix what `status` reports:** copy its suggested entries into `config/local/instrument_overrides.yaml` and fill in the ISIN, exchange or symbol.
- **Choose** your benchmarks (`markets.benchmark_per_market`), one for each exchange you hold or watch something on, and your watchlist (`watchlist.instruments`): [Watchlist and benchmarks](watchlist-and-benchmarks.md).
- **For another broker,** write a mapping file once ([Broker mappings](importing.md#broker-mappings)) and use it instead of Nordnet.

Next: [getting started](getting-started.md) and [importing your portfolio](importing.md).
