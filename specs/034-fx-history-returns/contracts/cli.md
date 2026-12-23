# Contract: command output

## `import`

One added line in the market data summary, counts and currency codes only:

```text
  Rate history: USD 2 years fetched; EUR failed (timeout)
```

Nothing is added when no year was due. The exit code does not change.

## `status` (and `status --report`)

A section `Returns` after the valuation. Synthetic example:

```text
Returns
  Securities only, cash excluded. Dividends net of withheld tax and trade fees included.
  In DKK, so currency moves count. Benchmarks are price returns, without dividends.
  1y  2025-12-23 to 2026-12-23
    Portfolio     TWR 12.40%   XIRR 11.02% per year
      vs XNAS benchmark 9.80% (+2.60 points)
    Example A     TWR 21.00%   vs benchmark 9.80% (+11.20 points)
    Example B     unavailable: no price on 2025-12-23
  since_start
    Portfolio     unavailable: no price for Example B on 2025-03-13
```

- Periods appear in the order of `analytics.return_periods`.
- XIRR says `per year` or `for the period`.
- A holding not held all of a period says so.
- With reconciliation differences, one line says how many holdings are flagged.
- Empty database: `Nothing to measure yet.`
- Failure: `Returns could not be computed.`; other sections are unaffected.
