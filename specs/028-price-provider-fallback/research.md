# Research: Price provider fallback chain

Every item says what was read, then what is decided. The code facts come from the repository as of `main` (066e273); the Massive facts from `docs/brd/05-data-sources.md` and the maintainer's live checks of 2026-12-19 and 2026-12-20.

## R1 Where the routing is read

`MarketDataConfig.route` (application/market_data.py), `ValuationConfig.route` (valuation.py), `policy.py` (twice), `research_market.py`, `health._key_check`. All take one name.

**Decision.** `routes(market)` returns the tuple. `primary(market)` returns its first entry for the readers that only break a tie (`choose_price` ranks the newest as-of first, the routed source third), so valuation and policy keep their meaning: a price from a fallback provider with a newer date wins on date, as it should. `health` flattens every list.
**Rejected.** Changing `choose_price` to take a tuple: its order already puts the date first.

## R2 Volume and splits for a raw-volume provider

`ProviderDescriptor.volume_split_adjusted` and `has_split_list` exist; `domain/technicals.py` adjusts volume by the split factor unless the bar says the provider did (`volume_adjusted`); `market_fetch._bar_points` stores that flag from the descriptor. Twelve Data already uses `volume_split_adjusted=False`.

**Decision.** Massive declares `volume_split_adjusted=False`, `has_split_list=True`. No domain change. A test proves the adjustment of price and volume across a 4-to-1 split on raw bars (REQ-018).

## R3 `Target.source` is read everywhere downstream

History, indicators, structure and status use `target.source` to read bars and attempts (about 30 sites in `price_history.py`, `structure.py`, `market_status.py`).

**Decision.** Keep the field, change its meaning to "the provider that holds this target's current data": `run.served` after a fetch, `current_source` for a target not touched. The target list is rebuilt once after `fetch_prices`. No downstream module changes.
**Rejected.** Per-provider targets (one `Target` per instrument and provider): triples the sites to change and splits one instrument's indicators across series.
**Consequence.** With the default lists an instrument has one provider, so this matters only for a user list with a fallback: an instrument priced by Massive one day and EODHD the next has bars in two series; indicators read the current one. Its history is filled again from the new provider's window at no extra price call (the price request asks for the whole window). Noted in the guide.

## R4 The fetch order

`fetch_prices` groups targets by source and walks the providers in registry order. With fallbacks, a group order by source lets a Massive watchlist name fall to EODHD before a Copenhagen holding is served.

**Decision.** Walk the targets once, in `fetch_order` (holdings, benchmarks, watchlist; within a group the missing, then the oldest). FR-085 is met across providers. `fetch_order` is unchanged.

## R5 Massive bar dates

Bars carry `t` in milliseconds since the epoch. In the check of 2026-12-20, `t` was 05:00 UTC on the session day (midnight New York in winter); in 2026-12-19 a window moved to 02:00 UTC. Both have the session day as their UTC date.

**Decision.** The session date is the UTC date of `t`. A `t` at or after 12:00 UTC is refused as `invalid_response`, so a time that falls on the evening before can never be read as the previous day. The spec's "midnight New York" sentence is amended. A date that is not a session of the market gets `Note.NOT_A_SESSION` as for the other providers.
**Rejected.** The New York date of `t`: 02:00 UTC is 21:00 the day before there.

## R6 Matching an instrument

Free-text search by ISIN returns nothing, the `isin` filter is ignored, `cusip` works (check 2026-12-20). `PriceProvider.search(isin)` returns a request from an ISIN.

**Decision.** `MassivePrices.search(isin)` builds `/v3/reference/tickers?cusip=<the 9 characters after US>&active=true` from a US ISIN and never sends the ISIN itself. `parse_search` keeps the results whose `primary_exchange` is the instrument's market: none is `symbol_not_found`, more than one `ambiguous_symbol`, and a currency other than the instrument's is `currency_mismatch`.
**Non-US ISIN on a US market** (a Canadian or Irish ISIN on a US exchange). The port has no way to say "no request", so `search` sends the lookup with the whole ISIN as `cusip`, which matches nothing and costs one call; `parse_search` then gives `symbol_not_found`, and the next provider is tried. The `symbols` override is the way out, and the guide says so.

## R7 No migration

`fetch_attempts` (subject, source), the request-count table (provider, window) and `price_points.source` are text. The 0005 migration set `volume_adjusted` for existing rows by source name; a new provider needs nothing.

## R8 Waiting

`market_requests._wait_for_window` waits for one window, with no total; a day limit is never waited for.

**Decision.** `WaitAllowance(seconds)` with `left`, `try_spend(seconds) -> bool`, `spent`. `_wait_for_window` asks it first. It is held by `FetchRun` (one per update) so history and split requests share it. `next_provider` reads `left` and the wait for a provider, so the same number decides both the choice and the wait. Cap 0 gives the old no-wait behaviour for per-minute limits too, a deliberate change from 012 in which the first window was always waited for.
**Consequence.** Default 300 changes nothing for Twelve Data (no market is routed to it) and for EODHD (day limit).

## R9 Recordings

Nine made-up recordings under `tests/fixtures/synthetic/recordings/providers/massive/`: `search_one`, `search_none`, `search_two`, `bars_raw_split` (the ATCH shape: 4 bars across a 60-to-1 reverse split, invented ticker `SYN`), `bars_bad_hour`, `bars_bad_bar`, `splits_list`, `splits_next_url`, `error_403`. All values invented; none copied from the live answers except the shape.

## R10 Not done, and why

- A reserve of EODHD calls for Copenhagen, and a rule that forbids `eodhd` in a US list: the defaults keep EODHD to Copenhagen; a user's own list is theirs to choose.
- Marketstack: a recorded fallback in brd/05, not built (non-goal).
- Following `next_url`: no instrument is expected to need it.
