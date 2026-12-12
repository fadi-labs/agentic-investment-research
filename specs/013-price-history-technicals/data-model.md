# Data model: Price history and technical indicators

Adds to `specs/012-prices-fx/data-model.md`. Domain values are frozen dataclasses with no I/O; tables are created by migration `0005_price_history`. Reasons in [research.md](research.md).

## Domain values (`domain/technicals.py`, `domain/market_data.py`)

| Value | Fields | Rules |
| --- | --- | --- |
| `PricePoint` (extended) | + `high: Decimal \| None`, `low: Decimal \| None`, `volume_adjusted: bool` | `high >= low > 0` and `low <= close <= high` when both are given; `volume_adjusted` is what the adapter declares. `same_value` compares the new fields too |
| `Bar` | as_of, close, high?, low?, volume? | One session of a worked-out series. Never stored |
| `SplitEvent` | ex_date, new, old (`Decimal`, both > 0) | Factor = new ÷ old. From `split_events` |
| `IndicatorSpec` | name (`sma`, `ema`, `macd`, `rsi`, `atr`, `range_52w`, `volume_ratio`, `relative_strength`), parameters (sorted mapping of int) | Built from `technicals.indicators`; one per configured period |
| `IndicatorResult` | name, component (`""`, `line`, `signal`, `histogram`, `from_high`, `from_low`), parameters, status (`ok`, `unavailable`), reason?, needed?, available?, value? | `ok` has a value and no reason; `unavailable` has a reason and no value (REQ-014) |
| `Unavailable` (enum) | `insufficient_history`, `no_history`, `splits_pending`, `no_benchmark`, `benchmark_history`, `own_benchmark`, `missing_volume`, `no_volume`, `missing_high_low`, `no_price_change` | Stored as text |
| `HistoryState` (enum) | `complete`, `limited`, `pending`, `failed`, `no_source` | Shown by `status` |

### Pure functions

| Function | Does |
| --- | --- |
| `split_adjust(points, splits, *, volume_adjusted) -> tuple[Bar, ...]` | Divides each price of a bar dated before an ex-date by the product of the factors of the splits after it; multiplies its volume by that product unless `volume_adjusted` |
| `history_window(bars, history_days) -> tuple[Bar, ...]` | The newest `history_days` bars, oldest first |
| `needs(spec) -> int \| None` | The bars needed for `ok` (spec REQ-012); `None` for `range_52w`, which needs a span of dates |
| `sma`, `ema`, `macd`, `rsi`, `atr`, `range_52w`, `volume_ratio`, `relative_strength` | One indicator each, on a window; return `IndicatorResult`s |
| `compute_indicators(window, specs, *, benchmark, is_benchmark) -> tuple[IndicatorResult, ...]` | All configured indicators of one target |
| `series_key(window, splits, benchmark_window?) -> str` | SHA-256 of the canonical inputs; equal inputs give equal keys |
| `history_state(...) -> HistoryState` | From the sessions stored, the window asked for, the last attempt and whether the split list is known |

## Ports (`application/market_data.py`, `application/price_history.py`)

| Port | Change |
| --- | --- |
| `ProviderDescriptor` | + `volume_split_adjusted: bool` (a changed volume then signals a split), `has_split_list: bool` (EODHD true, Twelve Data false) |
| `PriceProvider.latest(symbol, instrument, today, first)` | + `first`: the first session to ask for |
| `PriceResult` | + `bars: tuple[ParsedBar, ...]`; `ParsedBar` = as_of, close, high?, low?, volume? |
| `PriceProvider.splits(symbol, first) -> ProviderRequest`, `parse_splits(response) -> SplitsResult` | New; only called when `has_split_list`. The history pass asks for the whole list (`first` = a fixed early date), so splits before the window start are known too. `SplitsResult` = events or a reason |
| `MarketCalendars.session_back(name, last, count) -> date \| None` | New: the `count`-th session counting back from `last` |
| `MarketCalendars.sessions_between(name, first, last) -> tuple[date, ...]` | New: sessions from `first` to `last` |
| `MarketDataStore.add_bars(points) -> int` | New: rows added |
| `MarketDataStore.bars(instrument_id, source, since) -> tuple[PricePoint, ...]` | New: per date the latest retrieval (research R7) |
| `PriceHistoryStore` (new) | `history_states()`, `save_history_state(...)`, `add_split_list(...) -> int` (list id), `split_list(id)`, `add_indicator_values(...) -> int`, `current_indicators()` |

## Tables (migration `0005_price_history`)

### `price_points` (changed)

| Column | Type | Notes |
| --- | --- | --- |
| high | numeric | nullable |
| low | numeric | nullable |
| volume_adjusted | boolean, not null | existing rows: `source = 'eodhd'` |

- Checks: `high >= low`, `low <= close`, `close <= high`, when present.
- Unique index rebuilt on `(instrument_id, as_of, source, close, coalesce(high, -1), coalesce(low, -1), coalesce(volume, -1), currency, adjusted, volume_adjusted)`.

### `split_lists` (append-only)

| Column | Type | Notes |
| --- | --- | --- |
| id | bigint, primary key | |
| instrument_id | bigint, not null, references `instruments` | |
| source | text, not null | |
| retrieved_at | timestamptz, not null | |
| content_key | text, not null | SHA-256 of the sorted events; an empty list has a key too |

Unique `(instrument_id, source, content_key)`; inserts use `on conflict do nothing` and return the existing id.

### `split_events` (append-only)

| Column | Type | Notes |
| --- | --- | --- |
| split_list_id | bigint, references `split_lists` | primary key with `ex_date` |
| ex_date | date, not null | |
| ratio_new | numeric, not null, > 0 | |
| ratio_old | numeric, not null, > 0 | |

### `price_histories` (state, one row per instrument and source)

| Column | Type | Notes |
| --- | --- | --- |
| instrument_id, source | primary key | |
| state | text, not null | `HistoryState` |
| reason | text | slice 4 reason when `failed` or `pending` |
| oldest, newest | date | of the stored bars in the window |
| sessions | integer, not null | bars in the window |
| asked_from | date | `first` of the last successful window answer |
| split_list_id | bigint, references `split_lists` | newest list |
| splits_checked_at | timestamptz | last successful split list answer |
| updated_at | timestamptz, not null | |

### `indicator_values` (append-only)

| Column | Type | Notes |
| --- | --- | --- |
| id | bigint, primary key | |
| instrument_id | bigint, not null, references `instruments` | |
| as_of | date, not null | newest session of the series |
| name, component | text, not null | component `''` for single values |
| parameters | jsonb, not null | e.g. `{"period": 14}` |
| parameters_key | text, not null | canonical JSON of `parameters` |
| status | text, not null | `ok` or `unavailable` |
| reason | text | required when `unavailable`, null when `ok` |
| needed, available | integer | for `insufficient_history` and `benchmark_history`; sessions, or calendar days for `range_52w` |
| value | numeric | required when `ok`, null when `unavailable` |
| source_series | jsonb, not null | provider, adjustment (`split`, `none`, or `pending` when adjusted prices are on but the split list is missing, still needed, or not offered by the provider, so the values are `splits_pending`), first and last session, latest retrieval of the bars used, split_list_id, and the benchmark's same fields for relative strength |
| series_key | text, not null | research R6 |
| computed_at | timestamptz, not null | |

- Unique `(instrument_id, as_of, name, component, parameters_key, series_key)`; inserts use `on conflict do nothing`.
- Check: `(status = 'ok') = (value is not null and reason is null)`.
- Current value per instrument, name, component and parameters: among values whose `source_series.adjustment` matches the current `use_adjusted_prices` (`none` when off; `split` or `pending` when on), newest `as_of`, then newest `computed_at` (spec REQ-016).

## State transitions of a history

```text
(none) ──price or history-only answer──▶ complete | limited
(none) ──budget used up──▶ pending (rate_limit)
(none) ──request failed──▶ failed (<slice 4 reason>)
routed to holdings_export ──▶ no_source
complete | limited ──split list still needed and use_adjusted_prices──▶ pending (splits)
any ──next successful answer──▶ complete | limited
```

`limited` means the last window answer started after the window's first session; it becomes `complete` once `sessions >= history_days`. A provider with no split list (Twelve Data) keeps `complete` or `limited`: waiting cannot help, so `splits_pending` shows on its indicators only. A target with no stored state is shown as `pending` (or `no_source`).
