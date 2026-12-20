# Contract: settings

New file `config/research_tools.yaml`, section `research_tools`, validated at start-up. `SETTINGS_VERSION` 17 to 18.

| Setting | Default | Meaning |
| --- | --- | --- |
| `research_tools.max_price_bars` | 120 | Most bars one `get_price_history` returns |
| `research_tools.max_documents` | 10 | Most documents one evidence tool returns |
| `research_tools.max_fundamental_periods` | 8 | Most periods per concept and period type that `get_fundamentals_summary` returns, the newest first |
| `research_tools.max_document_chars` | 4000 | Most characters of text per document, before escaping |
| `research_tools.default_period_days` | 30 | Period when `days` is null |
| `research_tools.max_period_days` | 90 | Largest `days` accepted |

All are positive integers; `default_period_days` must not exceed `max_period_days`. Documented in `config/README.md` and `docs/brd/08-configuration.md`. `privacy.share_with_models` is unchanged.
