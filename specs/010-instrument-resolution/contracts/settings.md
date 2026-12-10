# Contract: settings for instruments (settings version 7)

Every message names the source and the key, never an entry's name, ticker, ISIN or market text (NFR-081).

## `config/instrument_overrides.yaml` (new area `instrument_overrides`)

```yaml
# Defaults. Put your own entries in config/local/instrument_overrides.yaml.
# Each entry matches by exactly one of name, ticker or isin, and sets at least one field.
instruments: []
```

Example, in `config/local/instrument_overrides.yaml`:

```yaml
instruments:
  - match: {name: Synthetic Tech Inc}
    isin: US0000000010
    exchange: XNAS
  - match: {isin: IE0000000012}
    type: etf
    etf_kind: broad
    sector: Diversified
    country: IE
```

| Key | Accepted |
| --- | --- |
| `match` | A map with exactly one of `name`, `ticker` (text) or `isin` (valid ISIN) |
| `isin` | Valid ISIN: form and check digit |
| `exchange` | MIC: four capital letters or digits |
| `type` | One of `markets.instrument_types` |
| `etf_kind` | `broad` or `narrow`; refused with `type: stock`; without `type` it means `etf` |
| `sector`, `country` | Text |
| `tags` | List of text without repeats; not `stock`, `broad_etf` or `narrow_etf` |

At least one key besides `match`. No two entries with the same `match` key and value, compared as matching text. Unknown keys are errors. Like other areas: profile and local files replace the list; `demo` and `test` ignore `config/local/`.

## `watchlist.instruments`

Each entry keeps `name`, `isin`, `exchange`, `currency` and `tags`, and accepts optional `type`, `etf_kind`, `sector` and `country`, checked as above. The ISIN check now includes the check digit.

## `markets.benchmark_per_market`

```yaml
benchmark_per_market:
  XCSE: {name: Synthetic Denmark Index ETF, isin: DK0000000035, exchange: XCSE, currency: DKK}
  XNYS: null
  XNAS: null
```

Each value is `null` or a map with `name`, `isin`, `exchange` and `currency`, plus the optional reference fields. Text is an error. The shipped defaults stay `null`. The existing rule stays: every research market has an entry.

## `portfolio.sleeve_rules`

Keys are tried in this order for a held instrument: its ISIN, its tags, its type key (`stock`, `broad_etf`, `narrow_etf`). A key in the form of an ISIN must pass the check digit. Defaults unchanged: `{broad_etf: core, stock: core_stock}`.

## Broker mapping: `markets`

```yaml
broker: nordnet
version: 2
# The text of the Market column → exchange code (MIC), matched regardless of case
# and spaces. Add a line when an import warns about a new market.
markets:
  Nasdaq: XNAS                    # Nasdaq in the US; Nordic ones are named in full
  Nasdaq Copenhagen A/S: XCSE
  Xetra: XETR
  American Stock Exchange: XASE   # NYSE American
```

Required, at least one entry, values are MICs, no two keys equal as matching text. A market text that means several exchanges is left out.

## Hidden areas

Unknown names inside `portfolio`, `watchlist`, `markets` and `instrument_overrides` are never shown.
