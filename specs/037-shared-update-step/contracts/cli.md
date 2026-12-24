# Contract: `import` output

The command, its options, questions and exit codes are unchanged. A source failure does not change the exit code.

## New block

Printed after the market data, price history, indicators and structure lines, before the `Imported ...` line. Synthetic example:

```text
Prices and rates: up to each market's last close.
Filings (sec_edgar): 2025-11-19 to 2026-12-24. 3 stored, 1 already current; 41 figures stored.
Announcements (nasdaq_nordic_rss): 2026-12-21 to 2026-12-24. 2 stored.
News (finnhub): 2026-12-10 to 2026-12-24. 12 stored, 4 already current; 1 not fetched (rate limit).
Not checked:
  news (finnhub): 2026-12-04 to 2026-12-09, 2 instruments
```

## Rules

- One line per kind and provider. The period runs from the earliest first day of its instruments to today.
- Counts without zeros. A kind with nothing new says `nothing new`.
- Skips and failures are counted by reason: `2 not fetched (no contact)`, `1 failed (timeout)`. A provider that is off reads `News (finnhub): off (evidence.enabled_providers).`
- `Not checked:` appears only when there is a gap. It joins the look-back limit (research R2) and what a provider's answer could not reach, grouped by kind, provider and dates.
- A kind that stopped unexpectedly: `Filings could not be updated.` The others are printed.
- No holding or watchlist instrument: `Filings, announcements and news: nothing to fetch.`
- `Run status for details.` is not added for this block: `status` does not show it.
- No name, ticker, title, address or key appears in the block.

## Progress line

`Updating filings n/m`, `Updating announcements`, `Updating news n/m`, on standard error and only on a terminal. Rate-limit waits are announced as today.
