# Contract: command output for instruments

Adds to `specs/009-import-ledger-storage/contracts/cli.md`. Everything here is printed to the investor's terminal only; logs and spans get counts (research R13).

## `import`

A holdings row whose market text is not in the mapping's `markets` map gets a row warning, listed under its file and counted in its line like every other warning (research R13a):

```text
holdings.csv: nordnet holdings, imported, 14 new, 1 warning
  holdings, row 4: market Synthetic Paris is not in the mapping; the holding has no instrument until it is added
```

A text that is not plain broker vocabulary shows as `unreadable market`. An empty market gives no warning.

After the per-file lines and before the retention line, one line:

```text
Instruments: 14 in use, 2 new, 1 completed, 3 unresolved. Run status for details.
```

- `in use`: instruments with at least one link, watchlist mark or benchmark. `completed`: past instruments that got an exchange in this run.
- `unresolved` counts the rows of current snapshots and the transactions that have no instrument; rows of older snapshots are not counted, as `status` does not list them. `, 3 unresolved. Run status for details.` is left out when nothing is unresolved.
- When nothing changed: `Instruments: 14 in use, no changes.` With unresolved sources and no changes: `Instruments: 14 in use, no changes, 3 unresolved. Run status for details.`
- Resolution runs even when no file was imported. A failure in resolution prints `Instruments could not be resolved.`, is logged by error type only, and makes the exit code 1; stored imports are kept.

## `status`

Below `Imports`:

```text
Instruments
  12 held, 4 on the watchlist, 2 benchmarks, 6 past instruments
  Unresolved (2):
    nordnet holdings  "Synthetic Tech Inc"  USD  missing_isin  (1 holding row, 12 transactions)
      add to config/local/instrument_overrides.yaml:
        - {match: {name: Synthetic Tech Inc}, isin: <ISIN>, exchange: <MIC>}
    nordnet holdings  "Synthetic Fund"  EUR  unknown_market "Synthetic Paris"
      add "Synthetic Paris" to the markets map of config/brokers/nordnet.yaml, or:
        - {match: {name: Synthetic Fund}, exchange: <MIC>}
  Not valid ISIN from the broker (1):
    nordnet holdings  "Synthetic Fund"
  No sleeve (2):
    "Synthetic Bank A/S"  DK0000000019 XCSE  missing_type
        - {match: {isin: DK0000000019}, type: <stock or etf>}
    "Synthetic Theme ETF"  IE0000000111 XETR  no_sleeve_rule: add narrow_etf to portfolio.sleeve_rules
  ETF without etf_kind, treated as narrow (1):
    "Synthetic Theme ETF"  IE0000000111 XETR
  Past instruments that need an exchange (1):
    DK0000000092 DKK  listed on XCSE and XSTO
        - {match: {isin: DK0000000092}, exchange: <MIC>}
  Overrides that conflict (0), overrides that match nothing (1): entry 3
  Markets not in the settings (1): XLON (1 instrument)
  Markets without a benchmark: XNYS, XNAS
```

- Headings with nothing under them are left out, except the first count line.
- Unresolved groups (research R11) show the broker, kind, the broker's name in quotes, the ticker if any, the currency, the reason, and the number of rows when more than one. A transaction-only group shows `transactions` as the kind.
- An override replacing a broker's ISIN is listed under `Overrides that replaced a broker ISIN` with the instrument's name.
- Past instruments resolved without trouble are only counted.
- With an empty database: `Instruments` then `  none yet`.
- When an import holds the lock: the stored result, with `Import running: instruments may be out of date.` under the heading.
- Exit codes unchanged: 0 when the database could be read.
