# Watchlist and benchmarks

How to choose the instruments the app follows besides your holdings. Back to the [README](../../README.md).

| | Watchlist | Benchmark |
| --- | --- | --- |
| What it is | Instruments you follow but do not hold | One instrument per market that the others are compared with, such as a broad index ETF |
| Setting | `watchlist.instruments` | `markets.benchmark_per_market` |
| Used for today | Price, price history and indicators | Its own price, history and indicators, and the **relative strength** of every instrument on its market |
| Used for later | Research (from Phase 3) | Scoring recommendations against the market (Phase 5) |
| Default | Empty, at most 40 (`watchlist.max_size`) | None chosen |

Both cost requests from the same daily budget as your holdings. Holdings go first, then benchmarks, then the watchlist ([How many instruments fit the free plans](market-data.md#how-many-instruments-fit-the-free-plans)).

## How a benchmark is matched

An instrument is compared with the benchmark of **its own exchange**, by its exact exchange code (MIC). There is no "US" benchmark: each US exchange has its own entry.

| The instrument trades on | Uses the benchmark under |
| --- | --- |
| Copenhagen | `XCSE` |
| NYSE | `XNYS` |
| Nasdaq | `XNAS` |
| NYSE Arca (most US ETFs) | `ARCX` |
| NYSE American | `XASE` |

So if you hold a Nasdaq stock and watch an ETF on NYSE Arca, set both `XNAS` and `ARCX`. An entry left at `null` means "not chosen": the instruments on that market get relative strength `unavailable (no_benchmark)`, and `status` lists the benchmarks not chosen.

- **The same instrument can serve several markets.** For example, one broad US index ETF under all four US codes. It is one instrument, so it costs requests only once.
- **The benchmark may trade on another exchange, or in another currency,** than the instruments it serves. Each return is computed in its own currency.
- **The benchmark needs a price provider.** Its own `exchange` must be routed in `providers.prices.routing` (by default the US exchanges, on Massive, and Copenhagen, on EODHD). Otherwise it gets no history, and relative strength is `unavailable (benchmark_history)`.
- **It needs enough history:** at least the lookback (`technicals.indicators.relative_strength.lookback_days`, 63 sessions) plus one. A newly chosen benchmark is backfilled like any instrument, so relative strength may take a day or two to appear.
- **A benchmark is not compared with itself:** its own relative strength is `unavailable (own_benchmark)`.
- **Markets outside the research list,** such as Xetra (`markets.tracked_only_markets`), need no benchmark.

## Setting benchmarks

In `config/local/markets.yaml`, give every research market an entry, `null` or an instrument with its `name`, `isin`, `exchange` (MIC) and `currency`. `type`, `etf_kind`, `sector` and `country` are optional:

```yaml
benchmark_per_market:
  XCSE: {name: <Danish index ETF>, isin: <ISIN>, exchange: XCSE, currency: DKK, type: etf, etf_kind: broad}
  XNYS: {name: <US index ETF>, isin: <ISIN>, exchange: ARCX, currency: USD, type: etf, etf_kind: broad}
  XNAS: {name: <US index ETF>, isin: <ISIN>, exchange: ARCX, currency: USD, type: etf, etf_kind: broad}
  ARCX: {name: <US index ETF>, isin: <ISIN>, exchange: ARCX, currency: USD, type: etf, etf_kind: broad}
  XASE: null
```

List every research market, with `null` for those you leave unset. The ISIN is checked, and `type` must be one of `markets.instrument_types`.

## Setting the watchlist

In `config/local/watchlist.yaml`, each entry needs `name`, `isin`, `exchange` (MIC), `currency` and `tags` (free-form, such as a sector or theme, but not `stock`, `broad_etf` or `narrow_etf`). `type`, `etf_kind`, `sector`, `country` and `ticker` are optional and never guessed:

```yaml
instruments:
  - {name: <Company name>, isin: <ISIN>, exchange: XCSE, currency: DKK, tags: [shipping], type: stock}
  - {name: <Sector ETF>, isin: <ISIN>, exchange: ARCX, currency: USD, tags: [healthcare], type: etf, etf_kind: narrow, ticker: <TICKER>}
```

- **Choose names on a routed market.** A watchlist name on a market with no price provider, such as Euronext, gets no price at all: the broker export prices only what you hold.
- **Its market needs a benchmark** for relative strength, as above.
- **Give a US name a `ticker`.** Filings and news are asked for by ticker. Without one, a name that no broker export lists gets neither. A ticker from your broker export wins over this one.
- **A holding on the watchlist costs nothing extra.** The watchlist is meant for names you do not hold.
- Each combination of ISIN, exchange and currency may appear only once, and the list may not be longer than `watchlist.max_size`.

Run `uv run agentic-investment-research config show` to check the settings, then `import` and `status`. The `Market data` and `Price history and indicators` sections of `status` list each benchmark with `(benchmark <MIC>)` and each watchlist name with `(watchlist)`.
