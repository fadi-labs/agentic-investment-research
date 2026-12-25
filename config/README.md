# Configuration reference

This page lists the checked-in defaults in `config/*.yaml`. Use `config/local/` for
personal overrides; profile files in `config/profiles/` override defaults for a
specific environment. Secrets and the Foundry endpoint belong in environment
variables or `.env`, not YAML. See
[configuration and settings](../docs/brd/08-configuration.md) for profiles,
precedence, validation, and environment-variable syntax.

## Portfolio and investment

### `portfolio.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `base_currency` | Currency used to present portfolio values. | `DKK` |
| `currencies` | Currencies accepted for portfolio instruments. | `[DKK, USD, EUR]` |
| `accounts` | One user-defined account, for the enabled broker; its ID is a short name, not the broker account number. | `[]` |
| `sleeve_rules` | Default sleeve by instrument type. | `{broad_etf: core, stock: core_stock}` |

The shipped `accounts: []` is a template, not a runnable configuration. Before the first command that loads settings, put exactly one account in `config/local/portfolio.yaml`, with its `broker` equal to the one entry in `brokers.enabled`. Empty or multiple accounts fail with `must have exactly one account`; a broker mismatch fails with `must use the enabled broker`. Empty, multiple or duplicate enabled brokers fail with `must have exactly one broker`.

### `policy.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `max_single_stock_weight` | Maximum weight for a single stock (fraction of portfolio). | `0.07` |
| `max_broad_etf_weight` | Maximum weight for a broad ETF; `null` means uncapped. | `null` |
| `max_narrow_etf_weight` | Maximum weight for a narrow ETF. | `0.15` |
| `opportunity_sleeve_cap` | Maximum weight of the opportunity sleeve. | `0.15` |
| `opportunity_sleeve_mode` | Whether the opportunity sleeve is paper-only or live. | `paper` |
| `review_drop_threshold` | Holding price drop that triggers a review. | `0.10` |
| `review_drop_basis` | Price basis used for review-drop checks by sleeve. | `{core: purchase_price, core_stock: purchase_price, opportunity: recent_high}` |
| `max_data_age_trading_days` | Maximum age of market data used for analysis. | `1` |
| `min_sources_per_material_claim` | Minimum sources required for a material claim. | `1` |
| `max_critic_rounds` | Maximum critique/revision rounds in research. | `1` |
| `limit_scope` | Whether policy caps apply to new positions or all positions. | `new_positions` |

### `markets.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `research_markets` | Markets included in research. | `[XCSE, XNAS, ARCX]` |
| `tracked_only_markets` | Markets tracked without full research coverage. | `[XETR]` |
| `instrument_types` | Instrument types accepted for research. | `[stock, etf]` |
| `exchange_calendars` | Trading calendar assigned to each configured market. | `XCSE`, `XNYS`, `XNAS` and `XETR` calendars, and `ARCX` and `XASE` on the `XNYS` calendar |
| `timezone` | Time zone for display. | `Europe/Copenhagen` |
| `benchmark_per_market` | Benchmark for each research market: `null` (not selected) or an entry with `name`, `isin`, `exchange` and `currency`, plus the optional `type`, `etf_kind`, `sector` and `country`. Text is an error. | `{XCSE: null, XNYS: null, XNAS: null, ARCX: null, XASE: null}` |

### `watchlist.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `max_size` | Maximum number of instruments on the watchlist. | `40` |
| `instruments` | User-defined instruments to monitor. Each has `name`, `isin`, `exchange`, `currency` and `tags`, and may have `type` (`stock` or `etf`), `etf_kind` (`broad` or `narrow`, for an ETF), `sector`, `country` and `ticker`. The `ticker` is the one filings and news are asked by when no broker file names the instrument; a ticker from a broker file wins. | `[]` |

### `instrument_overrides.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `instruments` | Manual entries that set an instrument's ISIN, exchange, currency or reference fields. Each matches by exactly one of `match.name`, `match.ticker` or `match.isin`, and sets at least one of `isin`, `exchange` (MIC), `currency` (the price currency of a transaction that has none), `type`, `etf_kind`, `sector`, `country` or `tags`. | `[]` |

Put your own entries in `config/local/instrument_overrides.yaml`. A profile file sets the
area under `instrument_overrides:` (for example `instruments:` below it in
`config/profiles/demo.yaml`). Profile and local lists replace the shipped one.

### `cost_allocations.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `entries` | The fraction of the original line's cost that goes to the shares of one split with redemption. Each entry has `isin` (the redemption shares), `original_isin`, `date` (the trade date the redemption shares came in) and `cost_fraction` (above 0 and below 1). `status` lists each event that needs one, with the entry to copy. | `[]` |

Put your own entries in `config/local/cost_allocations.yaml`. A profile file sets the area
under `cost_allocations:`. Profile and local lists replace the shipped one.

## Research and data

### `providers.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `prices.routing` | The price providers of each market (and `fallback` for other markets), as a list asked in turn: the next one only when the one before cannot serve the instrument. Names: `twelvedata`, `eodhd`, `massive` and `holdings_export` (the stored price from your export, only as the last entry). A list has at least one entry and no name twice; `fallback` is required. A single name such as `XNYS: eodhd` is refused. | `{XCSE: [eodhd], XNYS: [massive], XNAS: [massive], XETR: [eodhd], XSTO: [eodhd], ARCX: [massive], XASE: [massive], fallback: [holdings_export]}` |
| `prices.max_wait_seconds` | The most a run waits in total, in seconds, for per-second and per-minute limits. What is not fetched in that time is reported as not fetched (rate limit). Per-day limits are never waited for. `0` never waits. | `300` |
| `prices.split_list_max_age_days` | How old, in days, a split list of a source that cannot signal a split (Massive) may be, counted from the newest price of the instrument. It is fetched again at this age, and a return needs a list retrieved less than this many days before the date of the newest price it uses. At the default this costs up to one more request a day per instrument. At least 1. | `1` |
| `fx` | FX-rate provider. | `frankfurter` |
| `fx_calendar` | Calendar that decides when a new FX rate is due: `ECB` or a market calendar name. | `ECB` |
| `filings.us` | US filings provider. | `sec_edgar` |
| `announcements.dk` | Danish announcement provider (exchange notices only, not the companies' own reports). | `nasdaq_nordic_rss` |
| `news` | News provider. | `finnhub` |
| `<provider>.rate_limit` | Request limit for each provider. | Provider-specific; see `providers.yaml` |
| `<provider>.timeout_seconds` | Request timeout for each provider. | `15` |
| `<provider>.max_retries` | Maximum retries for each provider. | `3` |
| `cache_ttl.prices_hours` | Price-cache lifetime. | `12` |
| `cache_ttl.reference_data_days` | Reference-data cache lifetime. | `7` |
| `massive_api_key` | Environment-only: `AIR_PROVIDERS__MASSIVE_API_KEY`, masked, and never in a log or record. Needed only when a routing list holds `massive`. | `null` |
| `sec_edgar_contact` | Contact (an e-mail address) that the SEC requires in the User-Agent of every request. Environment-only (`AIR_PROVIDERS__SEC_EDGAR_CONTACT`), masked, and never in a log or record. With none set, no SEC request is sent. | `null` |

### `brokers.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `enabled` | The enabled broker mapping. Exactly one broker. | `[nordnet]` |
| `mappings_folder` | Folder containing broker mapping files. | `config/brokers` |
| `import_folder` | Folder watched or scanned for incoming exports. | `data/imports` |
| `processed_folder` | Destination for successfully imported files. | `data/imports/processed` |
| `failed_folder` | Destination for files that could not be imported. | `data/imports/failed` |
| `max_file_mb` | Maximum import-file size. | `20` |
| `stale_after_days` | Age after which the portfolio is reported as stale. | `7` |
| `lookup_links` | Public pages for looking up an ISIN or an exchange, as a list of `label` (1 to 80 characters) and `url` (an `https://` address), at most 20. `import` shows them when it holds a file back for ISIN gaps. A list is replaced as a whole; `[]` shows none. | The Nasdaq-listed and other US-listed symbol lists, ESMA's register of instruments, Nasdaq Nordic shares and the Xetra instrument lists |
| `account_hash_key` | Environment-only: `AIR_BROKERS__ACCOUNT_HASH_KEY`, at least 32 characters. The key of the hash that replaces account numbers on import. Create it once and never change it. | not set |

### `brokers/` and `local/brokers/`

One mapping file per broker, `<broker>.yaml`, describes its export formats
([broker import](../docs/brd/07-broker-import.md); keys in
[configuration](../docs/brd/08-configuration.md#broker-mapping-files-configbrokersbrokeryaml)).
`brokers/nordnet.yaml` ships with the app. A mapping of your own goes in
`local/brokers/`, and a file there with the same name replaces the shipped one whole,
except in the `demo` and `test` profiles, which never read that folder. Only the broker
in `enabled` is read, and its mapping is validated at start-up; `config show` lists it.
The optional `reconciliation.accept_fee_excluded_cost: true` accepts a holdings cost
that matches the rebuilt cost with purchase fees removed. The ledger cost and valuation
remain fee-inclusive; `status` reports which basis matched.

### `technicals.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `history_days` | Historical trading days loaded for technical analysis. | `260` |
| `use_adjusted_prices` | Use adjusted prices in calculations. Split lists of holdings, benchmarks and instruments sold inside a return period are fetched either way, for the returns. | `true` |
| `indicators.sma` | Simple moving-average periods, in trading days. | `[20, 50, 200]` |
| `indicators.ema` | Exponential moving-average periods, in trading days. | `[12, 26]` |
| `indicators.macd` | MACD fast, slow, and signal periods. | `{fast: 12, slow: 26, signal: 9}` |
| `indicators.rsi.period` | RSI period. | `14` |
| `indicators.atr.period` | ATR period. | `14` |
| `indicators.range_52w` | Calculate distance from the 52-week high and low. | `true` |
| `indicators.volume_ratio.period` | Volume-ratio period. | `20` |
| `indicators.relative_strength.lookback_days` | Relative-strength lookback against the market benchmark. | `63` |
| `triggers.close_below_sma` | Enable the below-SMA trigger, its period, and applicable instruments. | `{enabled: true, period: 200, applies_to: holdings}` |
| `triggers.rsi_extreme` | Enable the RSI trigger, thresholds, and applicable instruments. | `{enabled: true, oversold: 30, overbought: 70, applies_to: watchlist}` |
| `paper_trade.stop_atr_multiple` | Paper-trade stop distance as an ATR multiple. | `2.0` |
| `paper_trade.target_atr_multiple` | Paper-trade target distance as an ATR multiple. | `3.0` |

### `rules.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `price_move_day_threshold` | Daily price move that triggers an event (fraction). | `0.05` |
| `price_move_from_basis_threshold` | Move from the policy review basis; `null` uses `policy.review_drop_threshold`. | `null` |
| `filing_types_us` | US filing types included in event detection. | `[8-K, 10-Q, 10-K]` |
| `max_lookback_days` | The furthest back an update looks, in calendar days: after a long gap, and on the first fetch of announcements and news. The first filings fetch uses `evidence.lookback_days`. | `14` |

## Models, evaluations, and safety

### `models.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `deployment_type` | Azure model deployment type and data-processing geography. | `global_standard` |
| `resource_region` | Azure resource region. | `swedencentral` |
| `prices_per_million_tokens` | Model token prices used for cost tracking. | `{gpt-5-nano: {input: 0.05, output: 0.40}, gpt-5-mini: {input: 0.25, output: 2.00}, gpt-4.1-mini: {input: 0.40, output: 1.60}}` |
| `price_currency` | Currency for token prices. | `USD` |
| `deployment_capacity` | Capacity of every model deployment the Foundry setup creates, in thousands of tokens per minute. An upper bound that costs nothing while idle. Whole number, 1 or more. | `50` |
| `agents.triage.model` | Model used by the triage agent. | `gpt-5-nano` |
| `agents.research.model` | Model used by the research agent. | `gpt-5-mini` |
| `agents.critic.model` | Model used by the critic agent. | `gpt-5-mini` |
| `agents.portfolio_assessor.model` | Model used by the portfolio assessor. | `gpt-5-mini` |
| `agents.triage.max_output_tokens` | Maximum output tokens per triage call. | `6000` |
| `agents.research.max_output_tokens` | Maximum output tokens per research call. | `8000` |
| `agents.critic.max_output_tokens` | Maximum output tokens per critic call. | `4000` |
| `agents.portfolio_assessor.max_output_tokens` | Maximum output tokens per portfolio-assessor call. | `4000` |
| `agents.triage.reasoning_effort` | Triage reasoning effort. | `low` |
| `agents.research.reasoning_effort` | Research reasoning effort. | `medium` |
| `agents.critic.reasoning_effort` | Critic reasoning effort. | `medium` |
| `agents.portfolio_assessor.reasoning_effort` | Portfolio-assessor reasoning effort. | `medium` |
| `agents.<name>.timeout_seconds` | Maximum duration of an agent call. | `60` |
| `agents.<name>.max_tool_calls` | Maximum tool calls per agent run. | `8` |
| `run.max_research_items` | Maximum research items in a run. | `8` |
| `api` | Model API used for agent calls. | `responses` |
| `store_responses` | Whether responses are stored by the model service. | `false` (not configurable) |
| `structured_output.strict` | Require strict structured outputs. | `true` |
| `auth.disable_local_auth` | Disable API-key authentication. | `true` |
| `auth.mode` | Authentication mode. | `entra` |
| `max_retries` | Retries of a timeout, a lost connection, 429 or a 5xx answer. A call sends at most this plus one requests. Whole number, 0 to 10. | `2` |
| `retry_backoff_seconds` | The first wait before a retry, in seconds. It doubles each retry, is cut to the time the call has left, and a longer `Retry-After` wins. A number above 0. | `2` |
| `token_check_timeout_seconds` | How long `health` waits for a sign-in token, in seconds. A number above 0. | `10` |
| `auth.credential_chain` | Credentials tried, in order. | `[environment, azure_cli]` |
| `auth.token_scope` | Entra token scope. | `https://ai.azure.com/.default` (not configurable) |
| `auth.role` | Required Foundry resource role. | `Cognitive Services User` (not configurable) |
| `endpoint`, `client_id`, `tenant_id`, `certificate_path` | Foundry endpoint and service-principal settings. | Supplied through environment variables; no YAML default |
| `subscription_id`, `resource_group`, `resource_name`, `project_name` | The Azure subscription the setup may change, and the names of the resource group, the Foundry resource (letters, digits and hyphens) and the project. Only `infra/foundry/setup.py` needs them. | Supplied through `AIR_MODELS__SUBSCRIPTION_ID`, `AIR_MODELS__RESOURCE_GROUP`, `AIR_MODELS__RESOURCE_NAME` and `AIR_MODELS__PROJECT_NAME`; no YAML default |

### `evaluation.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `judge.model` | Model used as the evaluation judge. | `gpt-4.1-mini` |
| `evaluators` | Built-in and rubric evaluators to run. | `[groundedness, relevance, coherence, rubric]` |
| `agent_evaluators` | Evaluators enabled for each agent. | `research: [intent_resolution, task_adherence, tool_call_accuracy]`; others: `[]` |
| `thresholds` | Minimum passing scores on the 1–5 scale; task adherence is pass/fail. | `3` for groundedness, relevance, coherence, intent resolution, and tool-call accuracy |
| `rubric_path` | Location of evaluator rubric data. | `evaluation_datasets/rubric` |
| `log_to_foundry` | Log golden-set evaluation results to Foundry. | `true` |
| `golden_set_path` | Location of the golden evaluation set. | `evaluation_datasets/golden` |
| `smoke_subset_size` | Number of cases in a smoke evaluation. | `8` |
| `regression_tolerance_pp` | Allowed regression tolerance, in percentage points. | `10` |
| `judge_min_agreement` | Minimum judge agreement (fraction). | `0.8` |
| `github_repository` | `owner/name` of the repository that runs the `live-evals` workflow. Only the Foundry setup needs it. | Supplied through `AIR_EVALUATION__GITHUB_REPOSITORY`; no YAML default |

### `guardrails.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `guardrail_name` | Azure Foundry guardrail configuration name. | `research-guardrail` |
| `content_filters.severity` | Content-filter severity. | `medium` |
| `prompt_shields.user_prompt_attack` | Handling of user prompt-attack detection. | `block` (not configurable) |
| `prompt_shields.document_attack` | Handling of document prompt-attack detection. | `block` (not configurable) |
| `prompt_shields.spotlighting` | Enable preview spotlighting for untrusted text. | `false` |
| `evidence_as_documents` | Pass retrieved evidence as marked documents. | `true` (not configurable) |
| `on_input_blocked` | Handling when input is blocked. | `skip_item` (not configurable) |
| `on_output_filtered` | Handling when output is filtered. | `insufficient_evidence` (not configurable) |
| `retry_on_block` | Retry a request after a safety block. | `false` (not configurable) |

### `privacy.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `share_with_models.purchase_price_per_share` | Allow purchase price per share to be sent to models. | `true` |
| `share_with_models.unrealised_gain_pct` | Allow unrealised gain percentage to be sent to models. | `true` |
| `share_with_models.days_held` | Allow holding duration to be sent to models. | `true` |
| `share_with_models.weights` | Allow portfolio weights to be sent to models. | `true` |

## Analytics, budget, and operations

### `analytics.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `cost_basis_method` | Cost-basis method for share calculations. | `average` |
| `reconcile_tolerance.quantity` | Allowed quantity difference during reconciliation. | `0` |
| `reconcile_tolerance.value_pct` | Allowed value difference during reconciliation (percentage). | `0.5` |
| `risk_window_days` | Newest daily returns that the risk measures use; fewer are used when there are fewer. The exchange-rate history fetched reaches back far enough for them. | `252` |
| `min_history_days` | Daily returns needed for a risk measure; below it the measure is unavailable. | `60` |
| `return_periods` | Return periods included in analytics. | `[1m, 3m, ytd, 1y, since_start]` |
| `concentration.top_n` | Number of largest positions shown in concentration analysis. | `5` |

### `track_record.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `horizons` | Forecast evaluation horizons, in trading days. | `[5, 20, 60]` |
| `large_move_pct` | Absolute excess return counted as a large move (percentage). | `5` |
| `min_cases` | Minimum cases before a statistic is reported. | `20` |
| `confidence_interval.method` | Confidence-interval method. | `bootstrap` |
| `confidence_interval.level` | Confidence-interval level. | `0.9` |
| `confidence_interval.resamples` | Number of bootstrap resamples. | `1000` |
| `scorecard.frequency` | Scorecard reporting frequency. | `monthly` |
| `report_summary` | Include a track-record summary line in the report. | `true` |

### `budget.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `currency` | Currency used for budget limits. | `DKK` |
| `model_monthly_cap` | Monthly model-cost cap. | `50` |
| `model_monthly_warn_at` | Monthly model-cost warning threshold. | `40` |
| `data_monthly_cap` | Monthly data-cost cap. | `50` |
| `live_eval_monthly_runs` | Maximum live evaluation runs per month. | `3` |
| `on_cap_reached` | Behavior when a budget cap is reached. | `rules_only_report` |

### `evidence.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `text_limit_chars` | Characters of plain text kept for each item; the rest is cut and the item is marked truncated. | `200000` |
| `lookback_days` | Calendar days that the first filings and fundamentals fetch of an instrument covers. Later fetches start at the last successful one, at most `rules.max_lookback_days` back. | `400` |
| `enabled_providers` | Announcement and news adapters that may send requests (`nasdaq_nordic_rss`, `finnhub`). An adapter not listed reports `disabled` and sends nothing. | `[]` |
| `feed_max_response_bytes` | Largest answer read from a feed or news request; a larger one is cut and rejected. | `1048576` |
| `feed_title_limit_chars` | Longest title or headline kept; a longer one makes the item malformed. | `300` |

### `research_tools.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `max_price_bars` | Most bars one `get_price_history` call returns; more are cut and the result says how many. | `120` |
| `max_documents` | Most documents one filings, announcements or news tool returns. | `10` |
| `max_fundamental_periods` | Most periods per concept and period type (annual, quarterly) that `get_fundamentals_summary` returns, newest first; older ones are cut and the result says how many. | `8` |
| `max_document_chars` | Most characters of text per document, counted before escaping. | `4000` |
| `max_holdings` | Most holding rows, and most listings in the correlation matrix, of one assessor tool result, largest weight first; the result says how many were left out. | `50` |
| `default_period_days` | Period in days when a tool's `days` argument is null; not above `max_period_days`. | `30` |
| `max_period_days` | Largest `days` a tool accepts; a larger one is a tool error. | `90` |

### `reports.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `folder` | Output folder for reports. | `data/reports` |
| `format` | Report formats to generate. | `[markdown, html]` |
| `disclaimer` | Research-only disclaimer included in reports. | Standard text; see `config/reports.yaml` |

### `logging.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `level` | Minimum log severity. | `INFO` |
| `allowed_fields` | The only fields in logs and traces. The instrument fields are counts from resolution (`skipped` is 0 or 1); `isin_gaps` is the count of rows an import held back for an ISIN gap. | The list in `config/logging.yaml` |
| `tracing.exporter` | Where traces go: `none`, `console` or `otlp`. | `none` |
| `tracing.otlp_endpoint` | Address of the OTLP receiver. No user name, password, query or fragment. | `http://localhost:4318/v1/traces` |
| `tracing.otlp_timeout_seconds` | Seconds that sending a trace may take. | `5` |

`allowed_fields` can only be narrowed. Any other name stops every command, and so does
leaving out `timestamp`, `event`, `run_id`, `correlation_id`, `settings_hash` or
`settings_version`.

### `retention.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `reports_days` | Days to retain generated reports. | `365` |
| `imports_days` | Days to retain imported files. | `365` |
| `backups_days` | Days to retain database backups. | `14` |

### `database.yaml`

| Setting | Description | Default |
| --- | --- | --- |
| `host` | Host name or IP address of the PostgreSQL server. | `127.0.0.1` |
| `port` | Its port, 1 to 65535. Set it in `.env` as `AIR_DATABASE__PORT`, because Docker Compose uses the same variable. | `5432` |
| `name` | The database, 1 to 63 lowercase letters, digits and underscores, starting with a letter. It must end in `_demo` in the `demo` profile, and only there. | `research` in `prod`, `research_dev` in `dev`, `research_demo` in `demo`, `research_test` in `test` |
| `connect_timeout_seconds` | Seconds that connecting may take. | `5` |
| `migration_timeout_seconds` | Seconds for everything after connecting, including waiting for another start-up. | `60` |
| `user`, `password` | Environment-only: `AIR_DATABASE__USER` and `AIR_DATABASE__PASSWORD`. | not set |

The app creates the database if it is missing and applies pending migrations, all
together or none. A name set in `.env` or `config/local/` applies to both `dev` and
`prod`, so leave it as it is.
