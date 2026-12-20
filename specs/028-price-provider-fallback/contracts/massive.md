# Contract: the Massive price adapter

`infrastructure/market_data/massive.py`, class `MassivePrices`, a `PriceProvider`. Base address `https://api.massive.com`, key in the query parameter `apiKey`, both in `PRICE_ADAPTERS` (provider facts, `# not a setting:`). The transport adds the key; the adapter never sees it.

## Descriptor

| Field | Value |
| --- | --- |
| `name` | `massive` |
| `markets` | `XNYS`, `XNAS`, `ARCX`, `XASE` |
| `freshness` | `end_of_day` |
| `rate_limit` | `providers.massive.rate_limit` (default 5 a minute) |
| `volume_split_adjusted` | `False`: raw volume (check 2026-12-20) |
| `has_split_list` | `True` |

## Requests

| Method | Request |
| --- | --- |
| `search(isin)` | `GET /v3/reference/tickers?cusip=<CUSIP>&active=true` where CUSIP is the 9 characters after `US` |
| `latest(symbol, ref, today, first)` | `GET /v2/aggs/ticker/{symbol}/range/1/day/{first}/{today}?adjusted=false&sort=asc&limit=50000` |
| `splits(symbol, first)` | `GET /v3/reference/splits?ticker={symbol}&limit=1000` |

`first` and `today` are ISO dates. One request returns the whole window, so the price and the history come together (spec 013).

## Parsing

- **Search**: `results[]` with `ticker`, `primary_exchange`, `currency_name`. Keep entries whose `primary_exchange` equals the instrument's market. 0 → `symbol_not_found`; more than 1 → `ambiguous_symbol`; one → `SymbolResult(symbol=ticker, listing_currency=currency_name.upper())`.
- **Bars**: `results[]` with `t` (ms), `o`, `h`, `l`, `c`, `v`. The date is the UTC date of `t`; a time at or after 12:00 UTC is `invalid_response`. `c`, `h`, `l` use the existing bar checks (positive; close within high and low). `v` is rounded half up to a whole number (`as_rounded_volume`; its volumes carry fractions); a missing volume is left out. A date after `today` is dropped; two bars for one date, an invalid bar, a missing `results` or `status` other than `OK` or `DELAYED` is `invalid_response`. An empty `results` with `resultsCount` 0 is `invalid_response` (the window should hold sessions).
- **Currency**: the listing currency of the search; a mismatch is `currency_mismatch`.
- **Splits**: `results[]` with `execution_date`, `split_from`, `split_to`. `SplitEvent(date, new=split_to, old=split_from)`. `next_url` present → `invalid_response` (not followed). Empty `results` → an empty list, which is an answer.

## Failures

The shared `send_with_retries` maps statuses: 401 and 403 are `unauthorised` (a 403 for a plan or timeframe is not retried and does not fall back, so the maintainer sees it), 404 `not_found`, 429 `rate_limit` (fills the window), 5xx and timeouts retried. No error text holds the address or the key.

## Recordings

See research R9. Each is replayed by the Phase 1 replay client with the network guard on.
