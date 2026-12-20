# Contract: command output

No new command. The market data update that `import` runs, and `status`, change as follows.

## Update output

```text
Market data:
  frankfurter  2 fetched
  massive      12 fetched, 3 not fetched (rate limit)
  eodhd        4 fetched, 1 not fetched (rate limit)   (Copenhagen only, by default)
  Waited 4 min 10 s for rate limits (cap 5 min).
Run status for details.
```

- One line per source that had a target, as in spec 012: `fetched`, `already current`, `not fetched (<reason>)`, `failed`. A source that only received a fallback target appears with its count.
- The `Waited` line appears only when a wait happened. It gives the total and the cap.
- Before each wait, one line is printed and flushed, so a pause is never a silent hang: `  massive: rate limit reached, waiting 1 min before the next call (wait budget left: 4 min 10 s)`. The wait is shown as `40 s` under a minute and `1 min` or `1 min 20 s` above; the budget left is what remains of `providers.prices.max_wait_seconds` after this wait.
- When the cap refuses a wait, one line says so once per provider: `  massive: rate limit reached, wait budget used up, the rest is not fetched (rate limit)`.
- A wait that the cap refuses is not announced; its targets are counted `not fetched (rate limit)`.

## `status`

- The market data table's `source` column shows the provider that holds the current price. A new line per market lists its routing, for example `XNYS  massive` and `XCSE  eodhd` by default.
- The last attempt column names the provider of the attempt: `not fetched: rate_limit (massive)`.
- `providers.prices.routing for history` hints name the list, not one provider.

## Log event

`market_data_updated` and `price_history_updated` keep their fields; `provider` may be `massive`; the update adds `waited_ms`. No instrument, symbol, name or key.
