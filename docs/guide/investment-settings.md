# Investment settings

Every setting that shapes how your portfolio is read, valued and checked, with an example of each. Back to the [README](../../README.md).

The defaults are in `config/*.yaml`. Put only what you want to change in a file of the same name in `config/local/`, which git ignores. All names, ISINs and numbers below are made up.

After a change, run:

```shell
uv run agentic-investment-research config show   # checks the settings and prints them
uv run agentic-investment-research status        # shows the effect
```

[Configuration](configuration.md) explains profiles, precedence and how to write values. The [configuration reference](../../config/README.md) lists every setting, including the technical ones left out here.

## What takes effect today

| What you set | File in `config/local/` | Today |
| --- | --- | --- |
| [Accounts and currencies](#accounts-and-currencies) | `portfolio.yaml` | Used |
| [Sleeves](#sleeves) | `portfolio.yaml` | Used |
| [Instrument overrides](#instrument-overrides) | `instrument_overrides.yaml` | Used |
| [Cost allocations](#cost-allocations) | `cost_allocations.yaml` | Used |
| [Broker mapping](#broker-mapping) | `brokers/<broker>.yaml` | Used |
| [Benchmarks and markets](#benchmarks-and-markets) | `markets.yaml` | Used |
| [Watchlist](#watchlist) | `watchlist.yaml` | Used |
| [Cost basis, reconciliation, concentration](#cost-basis-reconciliation-and-concentration) | `analytics.yaml` | Used |
| [Price history and indicators](#price-history-and-indicators) | `technicals.yaml` | Used; triggers and paper-trade levels planned |
| [Investment rules](#investment-rules) | `policy.yaml` | Used for current policy checks and purchase simulation; also controls freshness |
| [Review events and track record](#review-events-and-track-record) | `rules.yaml`, `track_record.yaml` | `max_lookback_days` used; the rest planned |

## Accounts and currencies

`config/local/portfolio.yaml`:

```yaml
base_currency: DKK              # everything is valued in this; default DKK
currencies: [DKK, USD, EUR]     # accepted currencies; must include the base currency
accounts:                       # default: none
  - {id: depot, broker: nordnet, type: regular, label: Nordnet depot}
```

`id` is a short name you choose, never the broker's account number. One account only, for the one broker you use.

## Sleeves

A sleeve says what role a holding plays: `core`, `core_stock` or `opportunity`. By default a broad ETF is `core` and a stock is `core_stock`. A narrow ETF has no default, so `status` lists it until you add a rule. An ETF without an `etf_kind` counts as narrow.

`config/local/portfolio.yaml`:

```yaml
sleeve_rules:
  narrow_etf: opportunity       # a type: stock, broad_etf or narrow_etf
  healthcare: core_stock        # a tag
  DK0000000019: opportunity     # one instrument, by ISIN
```

A rule for an ISIN wins over a tag, and a tag wins over a type. Two tag rules that give different sleeves leave the holding without one.

## Instrument overrides

Fills in what your broker's export leaves out. Each entry matches by exactly one of `name`, `ticker` or `isin`, and sets at least one of `isin`, `exchange`, `currency`, `type`, `etf_kind`, `sector`, `country`, `tags` or `symbols`.

`config/local/instrument_overrides.yaml`:

```yaml
instruments:
  # A missing ISIN and exchange
  - match: {name: Synthetic Tech Inc}
    isin: US0000000010
    exchange: XNAS
  # What an instrument is, used for sleeves and exposure
  - match: {isin: IE0000000012}
    type: etf
    etf_kind: broad
    sector: diversified
    country: IE
  # The symbol a price provider knows it by
  - match: {isin: DK0000000001}
    symbols: {eodhd: SYN.CO}
```

You rarely need to write these from scratch: `status` prints the entry to copy ([Fixing unresolved instruments](importing.md#fixing-unresolved-instruments)).

## Cost allocations

A split with redemption or a spin-off moves part of a holding's cost to new shares. The export does not say how much, so you enter the fraction, for example from the issuer's notice.

`config/local/cost_allocations.yaml`:

```yaml
entries:
  - isin: DK0000000035            # the new shares
    original_isin: DK0000000019   # the holding whose cost is split
    date: 2026-04-20              # the trade date the new shares came in
    cost_fraction: 0.10           # above 0 and below 1
```

`status` asks for each entry it needs ([Positions and reconciliation](importing.md#positions-and-reconciliation)).

## Broker mapping

Each broker's mapping file tells the import how to read that broker's exports. Its `markets` table turns the text of a broker's Market column into an exchange code (MIC), matched regardless of case and spaces. Add a line when an import warns about a new market. `reconciliation` sets how holdings costs are compared.

The example below is an excerpt of the shipped `config/brokers/nordnet.yaml`, showing only these two parts. To change it, copy the file to `config/local/brokers/nordnet.yaml` and edit the copy; a file there with the same name replaces the shipped one whole. [Importing](importing.md#broker-mappings) explains the full mapping.

`config/local/brokers/nordnet.yaml`:

```yaml
markets:
  Nasdaq: XNAS                    # Nasdaq in the US; the Nordic ones are named in full
  Nasdaq Copenhagen A/S: XCSE
  Xetra: XETR
  American Stock Exchange: XASE   # NYSE American

reconciliation:
  # Nordnet GAK can include acquisition fees for some holdings and exclude them
  # for others. Accept either cost basis while keeping the rebuilt cost fee-inclusive.
  accept_fee_excluded_cost: true
```

## Benchmarks and markets

A benchmark is what the instruments on one exchange are compared with. No benchmark is chosen by default; the shipped null entries let you set one in a local override.

The shipped `config/markets.yaml` defaults are:

```yaml
research_markets: [XCSE, XNAS]
tracked_only_markets: [XETR]
benchmark_per_market:
  XCSE: null
  XNAS: null
```

You can add supported markets or choose benchmarks in `config/local/markets.yaml`; local overrides remain in effect. NYSE (`XNYS`), NYSE Arca (`ARCX`) and NYSE American (`XASE`) are not researched by default. [Watchlist and benchmarks](watchlist-and-benchmarks.md) explains how a benchmark is matched.

## Watchlist

Instruments you follow but do not hold. Empty by default, at most `max_size` (40).

`config/local/watchlist.yaml`:

```yaml
instruments:
  - {name: Synthetic Shipping, isin: DK0000000019, exchange: XCSE, currency: DKK, tags: [shipping], type: stock}
```

An entry may also have a `ticker`. A US name that you only watch needs it to get filings and news ([how](watchlist-and-benchmarks.md#setting-the-watchlist)).

## Cost basis, reconciliation and concentration

`config/local/analytics.yaml`:

```yaml
cost_basis_method: fifo     # default: average. Not a tax calculation
reconcile_tolerance:
  quantity: 0               # shares; default 0
  value_pct: 0.5            # percent difference in average cost; default 0.5
concentration:
  top_n: 10                 # default 5
```

The risk window, minimum history and return periods in the same file are for later phases.

## Price history and indicators

This file controls how much price history is kept and which indicators are calculated from it. Prices are fetched and stored as the provider gives them; the indicators are worked out from them in code. [Market data](market-data.md#price-history-and-indicators) explains the fetching.

`config/local/technicals.yaml`:

```yaml
history_days: 260           # trading days of history per instrument; default 260
use_adjusted_prices: true   # adjust prices for splits in code; default true
indicators:
  sma: [20, 50, 200]        # simple moving averages over these many sessions
  ema: [12, 26]             # exponential moving averages over these many sessions
  macd: {fast: 12, slow: 26, signal: 9}  # trend: fast and slow EMA, and the signal line
  rsi: {period: 14}         # momentum, from 0 to 100
  atr: {period: 14}         # average true range: typical daily price movement, in price units
  range_52w: true           # distance from the 52-week high and low
  volume_ratio: {period: 20} # today's volume against its average over period sessions
  relative_strength: {lookback_days: 63} # return against the market's benchmark over that many sessions
```

What each setting does:

- **`history_days`** is the number of trading days fetched for each instrument. An indicator needs at least its own period of sessions, so this must not be shorter than the longest period in use (200 for the 200-day SMA). Start-up fails if it is. Free price plans may return less, and such histories show as `limited` in `status`.
- **`use_adjusted_prices`** puts the prices on a split-adjusted basis, so a share split does not look like a fall in price. The adjustment is calculated when needed and never stored. Turn it off only if you accept split-distorted indicators. The split lists of holdings, benchmarks and instruments sold inside a return period are fetched either way, so that the [returns](how-it-works.md) do not read a split as a fall.
- **`indicators`** lists which indicators are calculated for each held, benchmark and watchlist instrument. Remove a line to stop that indicator; the periods are the only numbers you can change. A value is never estimated: if an indicator cannot be calculated, for example for lack of history or a missing benchmark, it is stored as `unavailable` with its reason.
- **`relative_strength`** compares the instrument with the benchmark chosen for its market under [Benchmarks and markets](#benchmarks-and-markets). With no benchmark chosen it cannot be calculated.

Changes take effect on the next `import`, which recalculates the indicators from the stored prices.

`structure` in the same file sets how swing points, the market state and the support and resistance zones are found ([Market data](market-data.md#market-structure)). Percentages are in percent. These are the defaults:

```yaml
structure:
  min_sessions: 60          # fewest sessions for any result
  swing:
    left_bars: 5            # sessions before a swing point that it must exceed
    right_bars: 5           # sessions after it that confirm it
    equal_tolerance_pct: 1.0
  state: {swing_comparisons: 1}
  range: {min_touches: 2, min_width_pct: 3.0}
  zones:
    width_pct: 1.5          # widest a zone may be, from its lowest price
    min_touches: 2
    strong:
      min_touches: 3          # separate touches a strong zone needs
      max_age_sessions: 120   # the newest touch since the last break is at most this old
      min_gap_sessions: 10    # fewest sessions between two separate touches
      break_margin_pct: 1.0   # a close this far beyond the zone breaks it
      rejection_sessions: 10  # sessions after a touch in which the move away is measured
      rejection_min_atr: 2.0  # smallest typical move away, in ATR (above 0)
      atr_sessions: 14        # sessions before a touch over which the ATR is averaged
```

A zone is `strong` when it has `min_touches` separate touches since the price last closed through it, the newest is at most `max_age_sessions` old, and the typical move away after them reaches `rejection_min_atr`. Touches closer than `min_gap_sessions` count once. Otherwise `status` says what the zone lacks. Fewer zones are strong than with a plain count of touches, and a year of prices may give none: that is the intended result. The rule describes past prices and predicts nothing.

A change takes effect on the next `import`: new results are stored, the old ones are kept, and no extra request is sent. Start-up fails if the values do not fit together, for example if `min_sessions` is above `history_days`.

Free price plans limit the history you get ([Market data](market-data.md)). `triggers` and `paper_trade` in this file are not used yet.

## Investment rules

`config/local/policy.yaml`. Weights and thresholds are fractions: `0.07` is 7%.
The unchanged defaults are a 7% single-stock cap, no broad ETF cap, 15% narrow-ETF
and opportunity-sleeve caps, a 10% review-drop threshold, and `new_positions` scope.

```yaml
max_data_age_trading_days: 2     # default 1. Used today: older data shows as stale

# Current policy checks (Phase 2, slice 9)
max_single_stock_weight: 0.05    # default 0.07
max_broad_etf_weight: null       # default: no cap
max_narrow_etf_weight: 0.10      # default 0.15
opportunity_sleeve_cap: 0.10     # default 0.15
review_drop_threshold: 0.15      # default 0.10
review_drop_basis:               # purchase_price or recent_high
  core: purchase_price
  core_stock: purchase_price
  opportunity: recent_high
limit_scope: new_positions       # or all_positions
```

`status` evaluates the current holdings and shows two tables, each with one row per holding.
`Position size` compares each weight, and the opportunity sleeve as a whole, with its cap.
`Price drop` compares each price with the average cost or the highest close. A cap applies only above its exact limit; a review drop flags
at or above its threshold. Under `new_positions`, an existing holding above a cap reads
`above limit (info)`. It is not a reduction recommendation. A new
simulated position above its cap is `warn`; a top-up above a cap is allowed with
informational status. `all_positions` makes every above-cap result a breach. Changing
`limit_scope` never changes review-drop results.

The review basis is selected separately for `core`, `core_stock`, and `opportunity`.
`purchase_price` uses the rebuilt average cost per current share; `recent_high` uses the
highest split-adjusted stored close since the current open lots began, including the
current price. A missing price, incomplete history or missing split list is shown as
unavailable, not replaced with a cost estimate. Stale results keep their calculated
value and status. One holding with an old price or rate affects every weight, because each
is a share of the whole portfolio: the row of that holding says that its own price or rate
is old, and one line below the weights lists the holdings to update. `status` also shows
incomplete coverage and a `To fix` list. In each table, results that are not `ok` come
first. An empty portfolio says `nothing to check`.

Single-stock and ETF position caps use the combined weight of all listings with the same
non-null ISIN. If those listings disagree on stock/ETF type or ETF kind, `status` shows
the contributing classifications, each applicable cap outcome, and the strictest
configured cap that governs the group. An unavailable listing makes that ISIN cap
unavailable; it is never counted as zero. Review drops continue to use each listing's
own sleeve and review basis.

Purchase simulation is an application capability for a later consumer, not an order or
an additional command. It accepts a positive amount in the base currency, classifies a
candidate listing as a top-up when any listing of its non-null ISIN is held, and returns
before/after policy results using group caps. It applies the amount to the candidate
listing only. It performs no writes, provider requests, affordability checks, or fee/tax
estimates.

Sale simulation is the same kind of capability. It takes a held listing and a share above 0
and at most 1, takes the shares from the oldest lots first, and returns the policy results
before and after. Both simulations also give portfolio volatility, top-N weight, effective
number of holdings and the listing's correlation to the portfolio, before and after.

## Review events and track record

`max_lookback_days` sets how far back `import` looks for announcements, news and later filings ([how](importing.md#filings-announcements-and-news)). The other settings here are read and checked, but nothing uses them yet (planned).

```yaml
# config/local/rules.yaml
price_move_day_threshold: 0.05   # a daily move of 5% makes a holding worth a look
max_lookback_days: 14
```

```yaml
# config/local/track_record.yaml
horizons: [5, 20, 60]            # trading days after a recommendation
min_cases: 20
```
