# Contract: settings

Catalogue entries for `docs/brd/08-configuration.md`, `config/providers.yaml`, `config/README.md` and `.env.example`. `SETTINGS_VERSION` 18 becomes 19.

| Setting | Type | Default | Rule |
| --- | --- | --- | --- |
| `providers.prices.routing` | map: market (four capitals or digits) or `fallback` to a list | `XCSE: [eodhd]`; `XNYS`, `XNAS`, `ARCX`, `XASE`: `[massive]`; `fallback: [holdings_export]` | Each list has 1 or more entries, each a price provider name or `holdings_export`; no name twice; `holdings_export` only last; `fallback` required |
| `providers.prices.max_wait_seconds` | whole number, 0 or more | 300 | The most a run waits in total for per-second and per-minute limits; 0 never waits |
| `providers.massive.rate_limit` | `{requests, per}` | `{requests: 5, per: minute}` | As the other providers |
| `providers.massive.timeout_seconds` | whole number above 0 | 15 | |
| `providers.massive.max_retries` | 0 to 10 | 3 | |
| `AIR_PROVIDERS__MASSIVE_API_KEY` | secret, environment only | none | Needed only when a list holds `massive` |
| `providers.<provider>.symbols` of an override entry | text | none | `massive` is accepted as a key beside `twelvedata` and `eodhd` |

## Refusals (exit non-zero, message names the setting and market, never an instrument)

- A value that is a text, not a list: `providers.prices.routing.XNYS must be a list such as [eodhd]`.
- An empty list, a repeated name, an unknown name, `holdings_export` before the end.
- A missing `fallback`.

## Derivations

`PRICE_PROVIDERS` is the one list of names. The routing validator, `PriceProviderName` in `symbols`, the log field values, the key check of `health`, `PRICE_ADAPTERS` and the settings fields are checked against it by one test; a provider without a settings entry, a key field or an adapter fails it.
