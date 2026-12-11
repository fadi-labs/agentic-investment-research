# Contract: command output for prices and FX

Adds to `specs/010-instrument-resolution/contracts/cli.md`. Everything here is printed to the investor's terminal only. Logs and spans get counts (research R16).

## `import`

`import --retry-failed` tries again, in this run only, each target whose last attempt failed and is still waiting (spec REQ-016d, REQ-016e). It changes nothing else, and its output is the same as `import`'s.

After the `Instruments:` line and before the retention line:

```text
Market data:
  frankfurter  2 fetched
  twelvedata   5 fetched, 3 already current, 1 failed
  eodhd        3 fetched, 2 not fetched (rate limit)
  holdings export  2 stored, 1 already current
Run status for details.
```

- One line per source that had a target. The counts appear in this order: `fetched`, `already current` (state `unchanged`), `not fetched (<reason>)`, `failed`. A count of 0 is left out.
- `Run status for details.` is shown only when something failed or was not fetched.
- With no targets and no currencies to fetch: `Market data: nothing to fetch.`
- A failure of the whole update prints `Market data could not be updated.` It is logged by error type only, and it does not change the exit code (REQ-024).
- When a per-minute wait happens: `  waiting for the frankfurter rate limit (about 40 s)` while waiting.

## `status`

After `Instruments`:

```text
Market data (fresh = at most 1 trading day old)
  Prices (9):
    "Synthetic Bank A/S"     XCSE  2026-12-10  eodhd            fresh
    "Synthetic Tech Inc"     XNAS  2026-12-09  twelvedata       stale  last attempt failed: timeout
    "Synthetic Theme ETF"    XETR  2026-12-09  holdings export  fresh
    "Synthetic Index ETF"    XCSE  —           —                missing  not fetched: rate_limit  (benchmark XCSE)
    "Synthetic Watch Co"     XCSE  —           —                missing  failed: symbol_not_found
        add to config/local/instrument_overrides.yaml:
          - {match: {isin: DK0000000027}, symbols: {eodhd: <symbol>}}
        or run import --retry-failed to try again now (otherwise on 2026-12-18)
    "Synthetic Xetra Watch"  XETR  —           —                missing  no_source: not held, and XETR has no provider
  Benchmarks not chosen: XNYS, XNAS
  FX rates (2):
    USD→DKK  2026-12-10  frankfurter  fresh
    EUR→DKK  2026-12-10  frankfurter  fresh
  Currencies without a configured rate: SEK (1 instrument)
  Missing API keys: AIR_PROVIDERS__EODHD_API_KEY in .env (3 instruments)
```

- The rows are ordered by group (holdings, benchmarks, watchlist), then by name. A benchmark row ends with `(benchmark <MIC>)`, and a watchlist-only row with `(watchlist)`.
- The columns are the name, market, as-of date of the current value, source, freshness, and then the last attempt's state and reason, when it is `failed` or `not fetched`.
- A `failed: not_found` row adds the same override hint as `symbol_not_found`.
- A `no_source` row routed to a provider that does not serve its market reads `no_source: <provider> does not serve <MIC>, route <MIC> to another provider in providers.prices.routing`, with no override hint: a symbol cannot help (spec REQ-021).
- A failure that is still waiting (spec REQ-016d) adds `or run import --retry-failed to try again now (otherwise on <date>)`, where the date is the day the wait ends, in the settings' time zone. A failure that does not wait has no such line.
- Past instruments and unresolved sources are not listed here. The `Instruments` section already lists them (US1.6).
- Headings with nothing under them are left out. With nothing stored and no targets, the section shows `Market data` then `  none yet`.
- `status` never fetches. Freshness is computed from the clock at the time `status` runs.
