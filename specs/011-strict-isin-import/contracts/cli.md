# Contract: `import` output for ISIN gaps

Only the lines below are new. Everything else of `import` (spec 009, spec 010) is unchanged.

## A held file

```text
holdings.csv: nordnet holdings, held back: 3 rows need an ISIN
  "Synthetic Tech Inc"  USD  missing_isin
    - {match: {name: Synthetic Tech Inc}, isin: <ISIN>, exchange: <MIC>}
  "Synthetic Fund"  EUR  invalid_isin  (2 rows)
    - {match: {name: Synthetic Fund}, isin: <ISIN>}
transactions.csv: nordnet transactions, held back: 1 row needs an ISIN
  SYNSP  missing_isin  (corporate_action)
    - {match: {ticker: SYNSP}, isin: <ISIN>}
holdings-2.csv: examplebroker holdings, held back: 1 row needs an ISIN
  "Synthetic Motors Inc"  USD  ambiguous_isin: 2 ISINs fit; the override decides
    - {match: {name: Synthetic Motors Inc}, isin: <ISIN>}

Add these to config/local/instrument_overrides.yaml and run import again.
The files stay in the import folder; nothing from them was stored.

Where to look up an ISIN or exchange:
  Nasdaq-listed US symbols (no ISINs)  https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt
  Other US-listed symbols (no ISINs)  https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt
  ...
Imported 0, duplicate 0, failed 0, held back 3.
```

- The file line is the held-file form of spec 009: `<file name>: <broker> <kind>, held back: <N> row(s) need(s) an ISIN` (`needs` for one row, `need` otherwise).
- One group per instrument, two spaces between the parts: the broker's name in quotes, else the ticker; the currency when the row has one; the reason; then in parentheses the row count when more than one and, for transactions, each canonical type found (`(3 rows, buy, dividend)`).
- `ambiguous_isin` adds `: <N> ISINs fit; the override decides`. No candidate ISIN is shown.
- `conflicting_overrides` (two or more overrides matching the row give different ISINs) shows no suggestion. In its place, one hint line, worded as `status` says its conflicts: `    overrides that match it give different ISINs: keep one`. Overrides that give the same ISIN are no conflict.
- The suggestion follows spec 010 `status`: only missing fields; `exchange: <MIC>` only for a holding whose market is not in the mapping's `markets` map. A row with no name and no ticker shows `nothing to match an override on: no name and no ticker` instead.
- The closing lines appear once per run, after all held files with gaps and before the instruments and summary lines, with an empty line before each of the two parts. The overrides file is the one `status` names for the active profile (spec 010); when it is a profile file, the line `Entries added to <file> go under instrument_overrides: instruments:` follows.
- `Where to look up an ISIN or exchange:` lists `brokers.lookup_links` in order, label then address. The block is left out when the list is empty.
- The summary line counts these files under `held back`, and the command exits 1.
- Logs and spans: `import_file_held` with outcome `failed` per file, and the count `isin_gaps`. Nothing else.
