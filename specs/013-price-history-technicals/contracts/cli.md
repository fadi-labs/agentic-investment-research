# Contract: command output for price history and indicators

Adds to `specs/012-prices-fx/contracts/cli.md`. Everything here is printed to the investor's terminal only. Logs and spans get counts (research R12).

## `import`

After the `Market data:` lines, before `Run status for details.`:

```text
Price history:
  eodhd   12 backfilled, 3 extended, 2 pending (rate limit), 1 failed
          split lists: 12 fetched, 1 after a split signal
Indicators: 180 computed, 26 unavailable, 12 already stored
```

- One line per provider that has a routed target. Counts in this order, a count of 0 left out: `backfilled` (window filled in this run), `extended` (newest sessions added), `pending (<reason>)`, `failed`. A history that waits only for its split list, with no reason, is counted as `pending (split list)`.
- The `split lists:` line is shown only when a split list was requested.
- `Indicators:` counts the values added in this run by status, and those already stored (same inputs, spec REQ-016).
- With no routed target: `Price history: nothing to fetch.` The `Indicators:` line is always shown when there is a target.
- `Run status for details.` is also shown when a history is `pending` or `failed`.
- A failure of the history pass or the indicator step prints `Price history could not be updated.` or `Indicators could not be computed.`, is logged by error type only, and does not change the exit code (REQ-017).

## `status`

After `Market data`:

```text
Price history and indicators (window = 260 sessions)
  "Synthetic Theme ETF"    XETR  no source  0/260    —                        14 unavailable (no_history)
        XETR has no price provider: route it in providers.prices.routing for history
  "Synthetic Index ETF"    XCSE  pending   0/260    —                        14 unavailable (no_history)  (benchmark XCSE)
        the history waits for the eodhd rate limit: continues on the next import
  "Synthetic Old Watch"    XCSE  pending   1/260    2026-12-10 → 2026-12-10  14 unavailable (insufficient_history)  (watchlist)
        the history is due: the next import asks for it
  "Synthetic Watch Co"     XCSE  pending   260/260  2025-11-24 → 2026-12-10  14 unavailable (splits_pending)  (watchlist)
        the split list waits for the eodhd rate limit: continues on the next import
  "Synthetic Shipping"     XCSE  limited   249/260  2025-12-11 → 2026-12-10  12 ok, 2 unavailable (insufficient_history)
        the provider has no older sessions; the window fills as days pass
  "Synthetic Tech Inc"     XNAS  complete  260/260  2025-12-01 → 2026-12-09  1 session with no bar  13 ok, 1 unavailable (no_benchmark)
  "Synthetic Bank A/S"     XCSE  complete  260/260  2025-11-24 → 2026-12-10  14 ok
```

- Rows are ordered by state, what needs attention first (`failed`, `no source`, `pending`, `limited`, `complete`), then by the number of `ok` indicators, fewest first. Equal rows follow the `Market data` order: group, then name. The same `(benchmark <MIC>)` and `(watchlist)` suffixes.
- Columns: name, market, history state, sessions in the window of `history_days`, oldest → newest session, sessions of the market's calendar with no bar (left out when 0), then the counts of current indicator values `ok` and `unavailable`, with the most common reason.
- A `failed` row shows `last attempt failed: <reason>` and, while it waits, the same `import --retry-failed` hint as slice 4.
- A `pending` row says what waits and why. What: `the history` while the current window (for today's `history_days`) was never filled, whatever bars slice 4 left or an earlier, shorter window gave, and `the split list` once it was. Why: `waits for the <provider> rate limit: continues on the next import` when the budget ran out, and `is due: the next import asks for it` when it was never asked for (for example, an instrument added since the last import). A missing API key shows its own hint. An instrument with no stored history state yet (right after upgrading) is shown as the update would store it, as far as what is stored tells: `no source` when routed to `holdings_export` or when its price request found no source for the market, `pending (no_api_key)` without an API key, otherwise `pending 0/260`.
- `status` never fetches and never computes. With no targets, the section shows the heading then `  none yet`.
- Indicator values themselves are not printed: they are read by the `get_technicals` tool in Phase 3.

## Start-up

When `technicals.history_days` is below what a configured indicator needs, every command stops before doing anything, on standard error with exit code 1, as other settings errors do (NFR-081). The message follows the loader's format and names the settings and no values:

```text
Invalid settings:
- AIR_TECHNICALS__HISTORY_DAYS: too short for indicators.sma (config/technicals.yaml)
```
