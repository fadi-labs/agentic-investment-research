# Market data

Where prices, price history and FX rates come from, how the indicators are computed, what the providers allow and how many instruments the free plans cover. Back to the [README](../../README.md).

## Prices and FX rates

`import` also fetches the end-of-day close of each held, benchmark and watchlist instrument and one daily FX rate per currency in `portfolio.currencies`, after resolving instruments. By default the US markets (`XNYS`, `XNAS`, `ARCX`, `XASE`) are priced by Massive (`AIR_PROVIDERS__MASSIVE_API_KEY` in `.env`) Copenhagen, Xetra and Stockholm by EODHD (`AIR_PROVIDERS__EODHD_API_KEY`). `providers.prices.routing` holds an ordered list of providers per market: when the first has no budget left, does not know the symbol or fails, the next one in the list is asked, but never after a rejected key. Massive allows 5 calls a minute, so a run waits for the next minute window, in total at most `providers.prices.max_wait_seconds` (300 by default; 0 never waits). While it waits, one line says so; targets it could not fetch are counted `not fetched (rate limit)` and the next import continues. Held instruments come first, then benchmarks, then the watchlist. A Twelve Data key (`AIR_PROVIDERS__TWELVEDATA_API_KEY`) is only needed for a market you route to `twelvedata`. Frankfurter needs no key. A provider without a key is skipped, and `status` names a missing key only when an instrument is routed to that provider. Requests respect each provider's free limit across commands, and nothing is fetched again while the stored value is current. A failure shows in the summary and never changes the exit code.

```text
Market data:
  frankfurter  2 fetched
  eodhd        3 fetched, 2 not fetched (rate limit)
Run status for details.
```

For the [returns and risk figures](how-it-works.md), `import` also keeps a history of the daily rates. It asks Frankfurter once per currency and calendar year, back to the earliest start of any period in `analytics.return_periods` (not before your first transaction) and far enough for the `analytics.risk_window_days` returns of the risk figures, which can be before it, then only for the days since the last publication it received. A request holds the currency codes and a date range from 1 January or from that publication date, so it reveals no transaction date. The summary adds a line while a year is due, and a failure never changes the exit code:

```text
  Rate history: USD 2 years fetched; EUR failed (timeout)
```

`status` has a `Market data` section: the date, source and freshness of each current price and rate (fresh means at most `policy.max_data_age_trading_days` sessions old on the market's own calendar), the last failure beside a stale or missing value, the benchmarks not chosen, currencies without a configured rate and missing keys. It never fetches.

Each provider finds its symbol from the ISIN and stores it. Where a search finds none or several, `status` shows the entry to add to your overrides file:

```yaml
instruments:
  - match: {isin: DK0000000019}
    symbols: {eodhd: SYN.CO}
```

A failed search, and a price that was not found, are not tried again for `providers.cache_ttl.reference_data_days` (7 by default), or until the `symbols` of the overrides change. A fix to the code, or to an override's `exchange` or `type`, does not end the wait: `import --retry-failed` does, for that run only. It tries each such failure again, within the rate limits and the usual order, and never fetches a price that is still current. `status` names the option beside a failure that is waiting, with the day the wait ends.

The synthetic demo has its symbols in `config/profiles/demo.yaml`. `uv run --env-file .env python scripts/smoke_providers.py --live` is a manual check of the real providers for the maintainer, never run by tests.

## Price history and indicators

The one price request of an instrument asks for the whole history window (`technicals.history_days`, 260 sessions by default), so the price and the history come together. A split list costs one more request per instrument, and the budget is spent on due prices first. With `technicals.use_adjusted_prices` off, only holdings, benchmarks and instruments sold inside a period get one, for the [returns](how-it-works.md), which are `unavailable` until a list is stored. Bars are stored as the provider gave them; split adjustment is worked out in code and never stored. After each update every configured indicator is computed in code for each held, benchmark and watchlist instrument and stored once per set of inputs, with a reason when it is `unavailable`:

```text
Price history:
  eodhd  12 backfilled, 3 extended, 2 pending (rate limit)
         split lists: 12 fetched
Indicators: 180 computed, 26 unavailable, 12 already stored
```

`status` has a `Price history and indicators` section: the state of each history (`complete`, `limited`, `pending`, `failed`, `no source`), its sessions and dates, and the counts of current indicator values. The rows that need attention come first: by state (`failed`, `no source`, `pending`, `limited`, `complete`), then those with the fewest `ok` indicators. EODHD's free year is below 260 sessions, so such histories stay `limited` until they grow. Start-up fails if `technicals.history_days` is shorter than a configured indicator needs.

The indicators are those in `technicals.indicators`: SMA, EMA, MACD, RSI, ATR, distance from the 52-week high and low, volume ratio, and relative strength against the market's benchmark. Each is tested against independent reference values. A value is never estimated. It is `unavailable` instead, with a reason. The most common ones:

| Reason | Why | What to do |
| --- | --- | --- |
| `no_history` | No history is stored yet, often because the daily budget ran out, or the market has no price provider (such as Euronext) | Wait for the next imports, or route the market in `providers.prices.routing` |
| `insufficient_history` | Fewer sessions than the indicator needs, such as 200 for SMA 200 | Wait: the history grows by one session a day |
| `splits_pending` | The split list is not fetched yet, or the provider has none (Twelve Data) while `technicals.use_adjusted_prices` is on | Wait for the next import, or route the market to EODHD |
| `no_benchmark` | Relative strength needs a benchmark, and none is chosen for the instrument's exchange | Set it under that exchange's code in `markets.benchmark_per_market` ([how](watchlist-and-benchmarks.md)) |
| `benchmark_history` | The benchmark has too little history, or none because its exchange has no price provider | Wait for the backfill, or choose a benchmark on a routed market |

Only splits are adjusted for, not dividends. Once a history is stored, keeping it current costs no request beyond the daily price, with two exceptions for split lists. A provider's answer that shows a new split (EODHD) has the list fetched again. Massive cannot show one, so the list of a holding or benchmark it prices is fetched again when a newer price is `providers.prices.split_list_max_age_days` or more days after it (default 1: up to one more request a day each); if that fails, the indicators go on with the stored list. `status` does not show the indicator values themselves: the research tools read them.

## Market structure

After the indicators, each update works out, from the stored bars and split events and with no provider request, the swing highs and lows of each held, benchmark and watchlist instrument, its market state (`uptrend`, `downtrend`, `range` or `undetermined`) and its support and resistance zones. A swing point counts only once the sessions that confirm it have passed, so a later bar never changes an earlier result. Every definition and number is a setting ([Investment settings](investment-settings.md#price-history-and-indicators)).

`import` counts the results per provider:

```text
Structure:
  eodhd        9 computed, 3 unavailable
```

`status` has a `Market structure` section: each instrument's state with its as-of and confirmation dates, the band of a range, and each zone's band, number of touches, role (`support`, `resistance` or `at price`) and `strong` when the rule is met, or why it is not (`not strong: too few separate touches, weak reaction`), and the date the price last closed through the zone (`broken 2026-10-14`). Instruments with a market state come first and those with nothing available last. Zones are grouped by role, the nearest to the price first; `status --report` gives each role its own column and leaves out the market. A result older than `policy.max_data_age_trading_days` is marked `stale`. Swing points are stored but not listed.

A result is never estimated. It is `unavailable` instead, with a reason:

| Reason | Why | What to do |
| --- | --- | --- |
| `no_history`, `splits_pending` | As for the indicators above | As above |
| `adjustment_off` | Structure needs split-adjusted prices and `technicals.use_adjusted_prices` is off | Turn it on |
| `insufficient_history` | Fewer sessions than `technicals.structure.min_sessions` | Wait |
| `missing_high_low` | A session in the window has no high or low | Wait until it leaves the window |
| `insufficient_swings` | Too few swing highs or lows to name a market state; zones are still shown and swings are still stored | Wait |

These are descriptions of past prices, not predictions or advice.

## Data usage

The market data is for personal use only: the person who runs the app, with their own API keys, views it on their own console or screen. Do not share, publish or show to others the prices, rates or anything derived from them, such as charts, reports or screenshots. Do not share your keys, and do not run the app for an employer or a business. Each provider's terms, as read on 2026-12-11, are summarised in [docs/brd/05-data-sources.md](../brd/05-data-sources.md#terms-and-coverage-check-2026-12-11):

- **Massive** (free plan): terms read 2026-12-19 for private storage and display on your own screen. This is why the US markets go to Massive by default.
- **Twelve Data** (free Basic plan): internal non-display use only. Twelve Data says that displaying its data, even privately on your own screen, needs at least its paid Grow plan. No redistribution and no commercial use. For that reason no market is routed to it by default.
- **EODHD** (personal plan): store and analyse the data, and view it on your own devices; no redistribution, no publishing and no business use.
- **Frankfurter**: ECB reference rates; free to use. Cite the ECB as the source if you ever reproduce them.

## How many instruments fit the free plans

**US exchanges.** Massive's free plan allows 5 requests a minute. A run waits out the minute window, up to `providers.prices.max_wait_seconds`, so a long watchlist makes `import` take a few minutes; what is not fetched in that time is fetched by the next import. Each instrument costs one price request (with about 2 years of history) and one split list.

**Copenhagen.** EODHD's free plan allows 20 requests a day. They are spent only on instruments whose market is routed to EODHD (by default Copenhagen only; route the US there too and they share the 20):

- one price a day for each such holding, benchmark and watchlist name, which also brings its price history;
- one symbol search per instrument, the first time it is seen;
- one split list per instrument, the first time its history is stored (also for an instrument sold inside a return period, which gets no new prices), and again after a split. A Massive list of a holding or benchmark is also fetched again when a newer price is `providers.prices.split_list_max_age_days` or more days after it (default 1, so up to one more request a day each). A day without an `import` hides no return.

Holdings on markets with no price provider, such as Euronext, use the price in your broker's export and cost nothing. Xetra and Stockholm share EODHD's 20 calls a day with Copenhagen. FX rates come from Frankfurter and cost nothing.

The first days cost more: each new instrument also needs its symbol search and its split list, and those wait until every due price is fetched. 40 Copenhagen names take about 4 days to get a complete history. After that, with 5 such holdings and 3 benchmarks, about 12 watchlist names get a fresh close every day. The watchlist is for names you follow but do not hold; a holding on it too costs nothing extra. Above that, holdings go first, then benchmarks, then the watchlist names with the oldest price, so the rest rotate over the following days and show as `stale` in between. For more room, take a paid EODHD plan: it covers the US too, so you can route every market to it and Massive becomes optional. A paid Massive plan raises the US limit, and a paid Twelve Data plan can be routed too (see [Data usage](#data-usage)). In each case, raise the provider's `rate_limit` in `config/local/providers.yaml`.
