# Contract: settings

Settings version 14 to 15 (`SETTINGS_VERSION` in `application/settings.py`).

## Added to `models.yaml`

| Setting | Default | Accepted | Meaning |
| --- | --- | --- | --- |
| `max_retries` | 2 | whole number 0 to 10 | Retries of a transient failure. A call sends at most this plus one requests |
| `retry_backoff_seconds` | 2 | positive number | First wait; it doubles each retry. A longer `Retry-After` wins. A wait that would end past the time limit of the call is not made: the call ends `failed` with the reason `timeout` |
| `token_check_timeout_seconds` | 10 | positive number | The limit of the token step of `health` |

`max_retries` has the same range rule as `providers.<name>.max_retries`. Settings from slice 1 and earlier are unchanged.

## Used, unchanged

`models.endpoint` (already limited to the Foundry address form), `models.api` (`chat_completions` is refused when the client is built), `models.store_responses` (only false), `models.auth.credential_chain`, `models.auth.token_scope`, `models.client_id`, `models.tenant_id`, `models.certificate_path`, `models.agents.<agent>.{model, max_output_tokens, reasoning_effort, timeout_seconds}`, `models.prices_per_million_tokens`, `models.price_currency`, `budget.currency`, `budget.model_monthly_cap`, `budget.model_monthly_warn_at`, `markets.timezone`, `guardrails.retry_on_block`.

`models.agents.<agent>.max_tool_calls` is stored with the agent's settings and enforced by the agent loop (slice 6).

## Documentation to update

`config/models.yaml` (with comments), `config/README.md`, `docs/brd/08-configuration.md` (the table, and the version sentence: "version 15: spec 023 added ..."), `docs/guide/configuration.md` and `reference.md` where they list settings.

## Tests

`test_settings.py`: defaults load; `max_retries` of -1, 11 and 1.5 are refused naming the setting; zero or negative seconds are refused. `test_settings_loader.py`: the environment form `AIR_MODELS__MAX_RETRIES`. The version appears as 15 in `test_health.py` and `test_cli.py`.
