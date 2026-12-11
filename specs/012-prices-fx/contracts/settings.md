# Contract: settings for prices and FX (settings version 9)

## `providers.fx_calendar`

```yaml
# config/providers.yaml
fx: frankfurter
# The calendar that decides when a new rate is due: ECB (TARGET working days,
# rates published at 16:00 Frankfurt time) or any market calendar name
fx_calendar: ECB
```

- Text, required, default `ECB`.
- An unknown name stops start-up: `providers.fx_calendar: not a known calendar`. The message carries no value.

## Calendar names in `markets.exchange_calendars`

- Every value must be a calendar that `MarketCalendars.known` accepts. The defaults are `XCSE`, `XNYS`, `XNAS` and `XETR`.
- The message is `markets.exchange_calendars.<MARKET>: not a known calendar`. A market code is not an instrument and may be named, as in the existing "every market has a calendar" message.
- The check runs after the settings load, in `composition.load_settings`, and fails start-up through the usual `SettingsError` path, with exit code and wording as for any invalid setting.

## `symbols` on an override

```yaml
# config/local/instrument_overrides.yaml
instruments:
  - match: {isin: DK0000000001}
    symbols: {eodhd: SYN.CO}
  - match: {name: Synthetic Tech Inc}
    isin: US0000000001
    exchange: XNAS
    symbols: {twelvedata: SYNT}
```

- `symbols` is optional. It is a map whose keys must be price providers (`twelvedata`, `eodhd`) and whose values are 1 to 40 characters of letters, digits, `.`, `-`, `_`, `:` or `/`.
- An unknown key, an empty map or an invalid symbol stops start-up. The error names the file and `instruments.<n>.symbols`, never the entry's name, ISIN or symbol (NFR-081).
- `symbols` counts as something to set, so `{match: …, symbols: …}` alone is valid. The "nothing to set" message lists it.
- It applies to every instrument the entry matches. Two entries that give the same instrument different symbols for one provider are `conflicting_overrides` for that provider only. That instrument's search is not used, and its target fails with `ambiguous_symbol`.
- Changing `symbols` changes the settings hash, and a failed search is tried again (research R10).

## Settings version

- `SETTINGS_VERSION = 9`. `config show` lists `providers.fx_calendar` and shows `symbols` inside `instrument_overrides`.
- `docs/brd/08-configuration.md` gains the `fx_calendar` row, the `symbols` field, and a "Spec 012 … (settings version 9)" sentence.

## Settings used without change

`providers.prices.routing`, `providers.fx`, `providers.<provider>.rate_limit`, `.timeout_seconds` and `.max_retries`, `providers.cache_ttl.prices_hours` and `.reference_data_days`, `providers.twelvedata_api_key` and `providers.eodhd_api_key` (from `.env` only), `portfolio.base_currency`, `portfolio.currencies`, `markets.exchange_calendars`, `markets.benchmark_per_market`, `policy.max_data_age_trading_days`, and `watchlist.instruments`.
