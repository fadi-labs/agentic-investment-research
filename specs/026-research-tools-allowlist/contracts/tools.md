# Contract: research tools

All tools: strict definition, `additionalProperties: false`, every property required, optional ones typed `["T", "null"]`. All results are wrapped as `{tool, instrument, generated_at, data, notes, shortened}` or `{error: {code, message, argument}}`.

| Tool | Arguments | `data` |
| --- | --- | --- |
| `get_price_history` | `isin: string`, `days: integer or null` | `bars[] {as_of, open?, high, low, close, volume, source_ref}`, `provider`, `adjustment`, `freshness` |
| `get_technicals` | `isin: string` | `indicators[] {name, component, parameters, value or unavailable, as_of, source_ref}`, `market_state`, `zones[] {bottom, top, role, strength, touches, confirmed}`, parameters, source series |
| `get_fundamentals_summary` | `isin: string` | `figures[] {concept, period_type, period_end, value, unit, source_ref, published_at}` or `unavailable {concept, reason}`; the newest `max_fundamental_periods` per concept and period type, the rest left out and stated in `shortened` (unit `periods`) |
| `get_recent_filings` | `isin: string`, `days: integer or null` | `documents[] {kind, title, source_ref, published_at, filing_type, text}` (text inside the marker) |
| `get_announcements` | `isin: string`, `days: integer or null` | `documents[]` with `language` |
| `get_news` | `isin: string`, `days: integer or null` | `documents[]` with `language` |

`days` null means the default period of the settings. Prices and figures are decimal strings. Document `text` and `title` are escaped, `text` is wrapped by `wrap_document`.

Error codes: `invalid_arguments`, `unknown_tool`, `unknown_instrument`, `limit_exceeded`, `read_failed`, `blocked_by_allowlist`.
