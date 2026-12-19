# Contract: settings added by this slice (REQ-021)

`SETTINGS_VERSION` rises from 16 to 17. All values come from `config/evidence.yaml` (the file slice 3 created) and the existing `providers.yaml`; documented in `config/README.md` and `docs/brd/08-configuration.md`.

| Setting | Default | Meaning |
| --- | --- | --- |
| `evidence.enabled_providers` | `[]` | Names of the announcements and news adapters that may send requests. Values must be adapter names (`nasdaq_nordic_rss`, `finnhub`); an unknown name is refused naming the setting. Empty means every adapter reports `disabled`. The maintainer fills it after the terms check (R8) |
| `evidence.feed_max_response_bytes` | `1048576` | Largest answer read from a feed or news request; more is cut and the answer is `invalid_response`. Positive integer |
| `evidence.feed_title_limit_chars` | `300` | Longest title or headline; a longer one makes the item `malformed`. Positive integer |

Used, not added: `evidence.text_limit_chars` (text cut, 200000), `rules.max_lookback_days` (the period when the caller gives none, 14), `announcements.dk`, `news`, `providers.nasdaq_nordic_rss.*`, `providers.finnhub.*` (rate limit, timeout, retries), `providers.finnhub_api_key` (environment-only, already masked and left out of the settings hash), `providers.cache_ttl`.

Validation: positive integers; names unique and known; `providers.news` and `providers.announcements.dk` keep their literals (`finnhub`, `nasdaq_nordic_rss`). A settings test checks the defaults, a refused zero or unknown name, the masked key, and version 17; `test_health.py` and `test_cli.py` are updated if they pin the version.

The look-back of REQ-021 is the existing `rules.max_lookback_days`, so the spec's "look-back length" setting is not added twice.
