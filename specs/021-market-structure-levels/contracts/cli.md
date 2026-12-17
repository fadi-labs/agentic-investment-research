# Contract: command output for market structure

Adds to `specs/013-price-history-technicals/contracts/cli.md`. Printed to the investor's terminal only. Values below are synthetic.

## `import`

After the `Indicators:` line:

```text
Structure:
  eodhd        9 computed, 3 unavailable
  twelvedata   3 computed, 3 already stored
```

- One line per source with a target, counts of 0 left out: `computed`, `unavailable`, `already stored`, `failed`.
- A failure of the whole step prints `Structure could not be computed.`. No failure changes the exit code.

## `status` and `status --report`

A section after `Price history and indicators`, in the same order and with the same `(benchmark <MIC>)` and `(watchlist)` suffixes:

```text
Market structure
  "Synthetic Bank A/S"   XCSE  uptrend  as of 2026-12-16  confirmed 2026-12-04
        support     100.00 – 101.00  2 touches
        resistance  130.00 – 131.00  3 touches  strong
  "Synthetic Shipping"   XCSE  range 95.00 – 110.00  as of 2026-12-16  confirmed 2026-12-09
        no zones
  "Synthetic Tech Inc"   XNAS  unavailable (insufficient_history: needs 60, has 59)  as of 2026-12-16  stale
        zones unavailable (insufficient_history: needs 60, has 59)
  "Synthetic Watch Co"   XCSE  none computed  (watchlist)
```

- Prices are rounded here only, as other prices in `status`.
- `undetermined` and `unavailable` show no confirmation date.
- `stale` follows `policy.max_data_age_trading_days`.
- When all three results share one reason, the zones line is as above; `insufficient_swings` affects the state only.
- Swing points are stored but not listed.
- With no targets: the heading, then `  none yet`.
- The report has the same content as a `## Market structure` section in Markdown.
- `status` never fetches, computes or writes.
