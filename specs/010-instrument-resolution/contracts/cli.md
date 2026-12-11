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
  Unresolved (4):
    nordnet holdings  "Synthetic Tech Inc"  USD  missing_isin  (1 holding row, 12 transactions)
      add to config/local/instrument_overrides.yaml:
        - {match: {name: Synthetic Tech Inc}, isin: <ISIN>, exchange: <MIC>}
    nordnet holdings  "Synthetic Bank B"  DKK  missing_isin
      add to config/local/instrument_overrides.yaml:
        - {match: {name: Synthetic Bank B}, isin: <ISIN>}
    nordnet holdings  "Synthetic Fund"  EUR  unknown_market "Synthetic Paris"
      add "Synthetic Paris" to the markets map of config/brokers/nordnet.yaml, or:
        - {match: {name: Synthetic Fund}, exchange: <MIC>}
    nordnet transactions  SYNSP  missing_currency
      add to config/local/instrument_overrides.yaml:
        - {match: {ticker: SYNSP}, currency: <CCY>}
  Not valid ISIN from the broker (1):
    nordnet holdings  "Synthetic Fund"
  No sleeve (2):
    "Synthetic Bank A/S"  DK0000000019 XCSE  missing_type
        - {match: {isin: DK0000000019}, type: <stock or etf>}
    "Synthetic Theme ETF"  IE0000000111 XETR  no_sleeve_rule: add narrow_etf to portfolio.sleeve_rules
  ETF without etf_kind, treated as narrow (1):
    "Synthetic Theme ETF"  IE0000000111 XETR
        - {match: {isin: IE0000000111}, etf_kind: <broad or narrow>}
  Past instruments that need an exchange (1):
    DK0000000092 DKK  listed on XCSE and XSTO
        - {match: {isin: DK0000000092}, exchange: <MIC>}
  Overrides that conflict (2): entry 1, entry 2
  Overrides that match nothing (1): entry 3
  Fields that two sources set differently (1):
    "Synthetic Bank A/S"  DK0000000019 XCSE  sector: isin override differs from watchlist
  Markets not in the settings (1): XLON (1 instrument)
  Markets without a benchmark: XNYS, XNAS
```

- Headings with nothing under them are left out, except the first count line.
- Unresolved groups (research R11) show the broker, kind, the broker's name in quotes, the ticker if any, the currency, the reason, and the number of rows when more than one. A transaction-only group shows `transactions` as the kind.
- An override replacing a broker's ISIN, whether the broker's was valid or not, is listed under `Overrides that replaced a broker ISIN` with the instrument's name.
- An override suggestion lists only the fields that are missing, as `<ISIN>`, `<MIC>`, `<CCY>`, `<stock or etf>` or `<broad or narrow>`, and none that the broker's row or the mapping already gives: `exchange: <MIC>` is left out of a `missing_isin` suggestion when the row's market is in the mapping's `markets` map (the second group above). The `missing_currency` group gets `currency: <CCY>` (an override's `currency` fills a transaction's missing price currency), so no hint line. A `conflicting_overrides` group shows `overrides that match it disagree: see the entries below`. A group with no name, no ticker and no valid ISIN (such as a transaction with only an invalid ISIN) has nothing an override can match, so it shows the hint `nothing to match an override on: no name, no ticker and no valid ISIN` and no entry.
- `Overrides that conflict (N): entry …` and `Overrides that match nothing (N): entry …` are two lines, each shown only when N is not 0; entries are numbered by their place in the file.
- `Fields that two sources set differently (N):` lists the instruments, one per line, with the name of the field and the kinds of source: the one that decides, then each that says something else, as `<field>: <decides> differs from <other> [and <other>]`. The kinds are `isin override`, `ticker override`, `name override`, `benchmark` and `watchlist`, so it covers an override against the watchlist or a benchmark, a benchmark against the watchlist, and an override by ISIN against one by name. No value is shown. Shown only when N is not 0.
- An ETF without `etf_kind` is listed with the override to copy, `- {match: {isin: …}, etf_kind: <broad or narrow>}`.
- A broker ISIN that fails its check digit is listed under `Not valid ISIN from the broker`, unless an override supplies the ISIN. Then that note is not shown, and `Overrides that replaced a broker ISIN` records the replacement instead.
- The files named in the suggestions are the ones the settings are read from. An override goes to the file that supplies the area: `config/local/instrument_overrides.yaml` under the profiles that read local files (`dev`, `prod`); else the profile file (`config/profiles/demo.yaml` under `demo`, which holds the synthetic demo overrides) when it sets `instrument_overrides`; else `config/instrument_overrides.yaml` (under `test`). When the named file is a profile file and at least one group has an `add to` line, one line `    Entries added to <file> go under instrument_overrides: instruments:` follows the last unresolved group (once per `status`, not per group), as a profile file sets the area two levels deeper than an area file. A market text goes to the mapping file that was loaded for the broker (such as `config/local/brokers/nordnet.yaml` when a local file replaces the shipped one); for a broker that is not enabled, `status` offers only the override suggestion (not an edit of `<brokers.mappings_folder>/<broker>.yaml`) and adds the line `<broker> is not enabled: its mapping applies once it is enabled again`.
- A disabled broker keeps the last `markets` map that was used for it (research R10): rows that resolved through it stay resolved, and no market is turned into `unknown_market` by disabling. A row of it that was never resolved, whose market text is in that map, resolves as soon as an override or a transaction gives it an ISIN.
- A failure in resolution while `status` runs is an unexpected error: `Unexpected error: <type> (run id <id>)` on standard error, exit code 1, logged by type only. The stored imports and instruments are untouched.
- Past instruments resolved without trouble are only counted.
- With an empty database: `Instruments` then `  none yet`.
- When `status` needed to resolve and an import holds the lock: `status` writes nothing and shows a fresh result, made in memory from the current settings and the stored sources (not the stored links), with `Import running: instruments may be out of date.` under the heading.
- Exit codes unchanged: 0 when the database could be read; 1 when it could not, or on an unexpected error.
