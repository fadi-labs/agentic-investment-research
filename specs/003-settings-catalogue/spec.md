# Feature Specification: Settings catalogue

**Feature Branch**: `feat/spec-003-settings-catalogue`

**Created**: 2026-12-08

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 1, slice 3 in `docs/phases/phase-01-foundation.md` | **BRD**: FR-091, FR-096, NFR-080, NFR-081 | **ADRs**: ADR-0012, ADR-0014, ADR-0015, ADR-0017

**Input**: User description: "Phase 1, slice 3 "Settings catalogue" from docs/phases/phase-01-foundation.md. Add every remaining settings file in docs/brd/08-configuration.md to the typed settings layer from slice 2, with documented defaults, .env.example, the start-up rules from ADR-0015 and brd/09, and a test that finds hard-coded business values in domain/ and application/. Leave out broker mapping files. Propose values where brd/08 gives none. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-091, FR-096, NFR-080, NFR-081."

**Testing**: TDD is explicitly requested. Every acceptance scenario gets an automated test, written first. Pure configuration may use a named verification command instead.

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation, unless a story says otherwise. The rules of `specs/002-typed-settings/spec.md` apply to every new area, except where this spec changes them (REQ-003, REQ-008, REQ-009).

### User Story 1 - See and change every setting (Priority: P1)

`config show` prints every setting in brd/08, and the investor can override each one without changing code.

**Why this priority**: Every later phase reads its limits, providers, models and schedules from here.

**Independent Test**: Run `config show` in a clean clone and compare it with the [catalogue](#catalogue).

**Acceptance Scenarios**:

1. **Given** a clean clone without `config/local/` or `.env`, **When** `config show` runs, **Then** it exits 0 and prints the three areas from slice 2 and the 17 in the catalogue, each setting with its default. The settings version is 2.
2. **Given** any one setting with a default, at any depth, removed from its file in `config/`, **When** a command runs, **Then** it exits non-zero and names the file and the key. If it was the only key in its map, the message names the map instead. Entries of maps with free keys are not settings of their own. The comparison of defaults (SC-001) covers them.
3. **Given** a value outside the "Accepted" column, **When** a command runs, **Then** it exits non-zero, and the message names the source and setting and says what is expected.
4. **Given** `AIR_MODELS__RUN={max_research_items: 5}`, **When** settings load, **Then** `models.run.max_research_items` is 5. **Given** `agents: {research: {model: gpt-4.1-mini}}` in `config/local/models.yaml`, **Then** only that agent's model changes.
5. **Given** a change that breaks one of the [rules between settings](#rules-between-settings), **When** a command runs, **Then** it exits non-zero and the message names both settings.

---

### User Story 2 - Keep secrets in the environment (Priority: P1)

The investor copies `.env.example` to `.env` and fills in what they have. Secrets cannot end up in YAML.

**Why this priority**: The repository is public, so a key in a YAML file could be published.

**Independent Test**: Set each variable below in `.env`, then in YAML, and run `config show`.

These nine settings are **environment-only**. They come from a process variable or `.env`, are read as plain text, and are null when not set:

| Setting | Variable | Accepted |
| --- | --- | --- |
| `providers.twelvedata_api_key` | `AIR_PROVIDERS__TWELVEDATA_API_KEY` | Text |
| `providers.eodhd_api_key` | `AIR_PROVIDERS__EODHD_API_KEY` | Text |
| `providers.finnhub_api_key` | `AIR_PROVIDERS__FINNHUB_API_KEY` | Text |
| `notifications.smtp_username` | `AIR_NOTIFICATIONS__SMTP_USERNAME` | Text |
| `notifications.smtp_password` | `AIR_NOTIFICATIONS__SMTP_PASSWORD` | Text |
| `models.endpoint` | `AIR_MODELS__ENDPOINT` | `https://<resource>.openai.azure.com/openai/v1/` |
| `models.client_id` | `AIR_MODELS__CLIENT_ID` | Text |
| `models.tenant_id` | `AIR_MODELS__TENANT_ID` | Text |
| `models.certificate_path` | `AIR_MODELS__CERTIFICATE_PATH` | Text |

**Acceptance Scenarios**:

1. **Given** all nine variables set to valid fake values, **When** `config show` runs, **Then** each shows as `********` and no fake value appears. The hash is the same as without them.
2. **Given** any of the nine settings in a default, profile or local YAML file, also with the value `null`, **When** a command runs, **Then** it exits non-zero, and the message names the file, the setting and the variable to use, but not the value.
3. **Given** `.env.example`, **When** its variable names are compared with the table, **Then** it lists exactly these nine and `AIR_PROFILE`, all without a value. Copied unchanged to `.env`, it changes nothing.

---

### User Story 3 - Refuse unsafe settings (Priority: P1)

A setting cannot turn Foundry key access back on by accident, or widen what leaves the machine.

**Why this priority**: brd/09 is a contract, so no settings file may weaken it.

**Independent Test**: Plant one unsafe value at a time and run any command.

**Acceptance Scenarios**:

1. **Given** `models.auth.mode: api_key` and the default `disable_local_auth: true`, **When** a command runs, **Then** it exits non-zero and names both settings. **Given** `disable_local_auth: false` as well, **Then** settings load.
2. **Given** `quantity: true` under `share_with_models`, or any other key in `privacy.yaml` besides the four documented ones, **When** a command runs, **Then** it exits non-zero and names the file and the key. Each of the four can be set to `false`.
3. **Given** `AIR_MODELS__ENDPOINT` set to `https://api.openai.com/v1/`, `http://x.openai.azure.com/openai/v1/` or `https://x.openai.azure.com.example.com/openai/v1/`, **When** a command runs, **Then** it exits non-zero, and the message names the variable and the expected form, but not the value.
4. **Given** `store_responses: true`, `deployment_type: us_data_zone`, `document_attack: annotate`, `evidence_as_documents: false` or `retry_on_block: true`, **When** a command runs, **Then** it exits non-zero and names the setting.

---

### User Story 4 - Get errors that reveal nothing (Priority: P1)

The investor can paste an error message into a public issue without leaking a secret or a holding. A file that cannot be read is never silently skipped.

**Why this priority**: From this slice on, `.env` holds real secrets.

**Independent Test**: Plant each mistake with a fake secret and search the output for any part of it.

**Acceptance Scenarios**:

1. **Given** the `.env` line `AIR_NOTIFICATIONS__SMTP_PASSWORDZmFrZQ==` (missing `=`), **When** a command runs, **Then** it exits non-zero, and the message gives `.env` and the line number, and neither `ZmFrZQ` nor the length of the secret. The same holds when the name is also mistyped, as in `AIR_NOTIFICATION__SMTP_PASWORDZmFrZQ==`, and when the secret ends in a single `=`, as in `AIR_NOTIFICATIONS__SMTP_PASSWORDZmFrZTE=`.
2. **Given** that name as a process variable, **When** a command runs, **Then** it exits non-zero, and the message says that the environment has an unknown `AIR_` variable, without its name.
3. **Given** `AIR_NOTIFICATIONS__SMTP_PASWORD=#fake123` in `.env` or as a process variable, **When** a command runs, **Then** it exits non-zero, and `fake123` appears nowhere.
4. **Given** `config/local/portfolio.yaml` where the `sleeve_rules` entry `NOVO_B: opportunity` lost its indentation, **When** a command runs, **Then** it exits non-zero, and the message names the file but not `NOVO_B`.
5. **Given** the unknown name `max_single_stock_wieght` in the `policy` area, **When** a command runs, **Then** the message still names it, because `policy` holds no secrets or instruments.
6. **Given** one of these problems, **When** a command that reads the path runs, **Then** it exits non-zero and names the path, without a stack trace:
   - a settings file or `.env` without read permission, or that is a folder
   - `config/`, `config/profiles/` or `config/local/` that cannot be listed or entered, or is not a folder
   - a broken link in place of any of these

---

### User Story 5 - Catch hard-coded business values (Priority: P2)

For the maintainer: CI fails when code in `domain/` or `application/` contains a value that belongs in `config/`.

**Why this priority**: There is little code to protect yet, but Phase 2 adds the policy rules.

**Independent Test**: Run the check on the code, then on planted examples.

The check reports:

- **Numbers** other than 0, 1 and -1, also when written as text, such as `Decimal("0.07")`, and clock times such as `"22:30"`.
- **Names** in text, as a whole word in any case: every currency, market, timezone, provider, model and Azure region in the defaults in `config/`.

It skips comments, docstrings, the module that defines the settings models, and lines that end with `# not a setting: <reason>`.

**Acceptance Scenarios**:

1. **Given** the delivered code, **When** the tests run, **Then** the check passes.
2. **Given** a planted `Decimal("0.07")`, `0.08`, `50`, `"22:30"`, `"DKK"`, `"XCSE"`, `"eodhd"` or `"gpt-5-mini"` in a module in `domain/` or `application/`, including a subfolder, **When** the check runs, **Then** it fails and names the file and line.
3. **Given** `months = 12  # not a setting: months in a year`, **When** the check runs, **Then** it passes. Without a reason after the colon, it fails.

### Edge Cases

- **Maps at any depth**: they merge key by key, and an empty map is an error, as in slice 2. `quiet_hours` is the only map that may be null, and a later `null` turns it off again.
- **Maps with free keys** (`sleeve_rules`, `benchmark_per_market`, `exchange_calendars`, `prices.routing`, `prices_per_million_tokens`): messages never name an entry. A default entry cannot be removed, so entries for markets or models no longer in use are allowed.
- **Times**: need quotes in YAML, because `22:30` looks like a number. In `.env`, write `AIR_SCHEDULE__DAILY_RUN_TIME='"22:30"'`.
- **Secrets with special characters**: in `.env`, unquoted text after a space and `#` is a comment, and double quotes change backslashes. `.env.example` tells the investor to use single quotes.
- **Unknown `AIR_` variable**: always an error, even if it is blank or holds only a comment, or is repeated in `.env`. A blank one can be a secret joined to its name. Known variables keep the slice 2 rule: empty or only a comment means not set, except that a secret may start with `#`.
- **`demo` and `test`**: never look at `config/local/`, so an unreadable one does not stop them.
- **A map where a list belongs**, such as a watchlist keyed by name: an error that never names the keys, whatever they hold.
- **Paths and folders in settings**: not checked for existence, because no feature uses them yet.

## Catalogue

**†** marks a default or structure proposed here because brd/08 gives none or describes it only in words. Other defaults come from brd/08. The "Accepted" column is proposed throughout.

How to read "Accepted":

- **≥ 1** means a whole number, 1 or more. Other numbers are exact decimals.
- A default of `true` or `false` accepts both, unless the column says otherwise.
- Lists need at least one entry and have no repeats, unless the column says otherwise.
- **Text** is never empty. A market is four capital letters or digits.

### `markets`

| Setting | Default | Accepted |
| --- | --- | --- |
| `research_markets` | [XCSE, XNYS, XNAS] | Markets |
| `tracked_only_markets` | [XETR] | Markets, may be empty |
| `instrument_types` | [stock, etf] | `stock`, `etf` |
| `exchange_calendars` | {XCSE: XCSE, XNYS: XNYS, XNAS: XNAS, XETR: XETR} † | Map of market to calendar name |
| `timezone` | Europe/Copenhagen | IANA timezone name |
| `benchmark_per_market` | {XCSE: null, XNYS: null, XNAS: null} † | Map of market to text or null (not chosen yet) |

### `watchlist`

| Setting | Default | Accepted |
| --- | --- | --- |
| `instruments` | [] † | List of {`name`, `isin`, `exchange`, `currency`, `tags`}, may be empty. `name` is text, `isin` is 12 capital letters or digits, `exchange` is a market, `currency` is three capital letters, and `tags` is a list of text that may be empty. No repeated combination of `isin`, `exchange` and `currency` |
| `max_size` | 40 | ≥ 1 |

### `brokers`

| Setting | Default | Accepted |
| --- | --- | --- |
| `enabled` | [nordnet] | List of text |
| `mappings_folder` | config/brokers | Text |
| `import_folder` | data/imports | Text |
| `processed_folder` | data/imports/processed | Text |
| `failed_folder` | data/imports/failed | Text |
| `check_on_run` | true | |
| `watch_folder` | false | |
| `watch_settle_seconds` | 5 | ≥ 1 |
| `max_file_mb` | 20 | ≥ 1 |
| `stale_after_days` | 7 | ≥ 1 |

### `providers`

Also has three environment-only settings.

| Setting | Default | Accepted |
| --- | --- | --- |
| `prices.routing` | {XNYS: twelvedata, XNAS: twelvedata, XCSE: eodhd, fallback: holdings_export} | Map of market to `twelvedata`, `eodhd` or `holdings_export`. `fallback` is required |
| `fx` | frankfurter | `frankfurter` |
| `filings.us` | sec_edgar | `sec_edgar` |
| `announcements.dk` | nasdaq_nordic_rss | `nasdaq_nordic_rss` |
| `news` | finnhub | `finnhub` |
| `twelvedata.rate_limit` | {requests: 800, per: day} | `requests` ≥ 1; `per` is `second`, `minute` or `day`. Same for all providers |
| `eodhd.rate_limit` | {requests: 20, per: day} | |
| `frankfurter.rate_limit` | {requests: 10, per: minute} † | |
| `sec_edgar.rate_limit` | {requests: 5, per: second} † | |
| `nasdaq_nordic_rss.rate_limit` | {requests: 1, per: minute} † | |
| `finnhub.rate_limit` | {requests: 30, per: minute} † | |
| `<provider>.timeout_seconds` | 15 for all six | ≥ 1 |
| `<provider>.max_retries` | 3 for all six | 0 to 10, whole number |
| `cache_ttl` | {prices_hours: 12, reference_data_days: 7} † (key names) | Each ≥ 1 |

### `models`

Also has four environment-only settings.

| Setting | Default | Accepted |
| --- | --- | --- |
| `deployment_type` | global_standard | `global_standard`, `eu_data_zone` (ADR-0017) |
| `resource_region` | swedencentral | `swedencentral`, `francecentral` (brd/06) |
| `agents.triage` | {model: gpt-5-nano, max_output_tokens: 6000 †, reasoning_effort: low, timeout_seconds: 60, max_tool_calls: 8} | `model` is text. `max_output_tokens` and `timeout_seconds` ≥ 1. `max_tool_calls` ≥ 0. `reasoning_effort` is `minimal`, `low`, `medium`, `high`, or null for a model without reasoning. Same for all agents |
| `agents.research` | {model: gpt-5-mini, max_output_tokens: 8000 †, reasoning_effort: medium, timeout_seconds: 60, max_tool_calls: 8} | |
| `agents.critic` | {model: gpt-5-mini, max_output_tokens: 4000 †, reasoning_effort: medium, timeout_seconds: 60, max_tool_calls: 8} | |
| `agents.portfolio_assessor` | {model: gpt-5-mini, max_output_tokens: 4000 †, reasoning_effort: medium, timeout_seconds: 60, max_tool_calls: 8} | |
| `run.max_research_items` | 8 | ≥ 1 |
| `prices_per_million_tokens` | {gpt-5-nano: {input: 0.05, output: 0.40}, gpt-5-mini: {input: 0.25, output: 2.00}, gpt-4.1-mini: {input: 0.40, output: 1.60}} † (from brd/06) | Map of model to {`input`, `output`}, each 0 or more |
| `price_currency` | USD † (new setting) | Three capital letters |
| `api` | responses | `responses`, `chat_completions` |
| `store_responses` | false | Only `false` (NFR-018) |
| `structured_output.strict` | true | |
| `auth.mode` | entra | `entra`, `api_key` |
| `auth.credential_chain` | [environment, azure_cli] | `environment`, `azure_cli` |
| `auth.token_scope` | `https://ai.azure.com/.default` | Only this scope (ADR-0015) |
| `auth.role` | Cognitive Services User | Only this role (ADR-0015) |
| `auth.disable_local_auth` | true | |

### `schedule`

| Setting | Default | Accepted |
| --- | --- | --- |
| `daily_run_time` | "22:30" | "00:00" to "23:59" |
| `run_on` | any_research_market_open † | Only `any_research_market_open`: trading days of any research market |
| `catch_up_missed_runs` | true | |
| `max_catch_up_days` | 5 | ≥ 1 |
| `backup_time` | "03:00" | "00:00" to "23:59" |
| `backup_retention_days` | 14 | ≥ 1 |

### `notifications`

Also has two environment-only settings.

| Setting | Default | Accepted |
| --- | --- | --- |
| `channel` | email | `email` |
| `email.smtp_host` | null † | Text or null |
| `email.smtp_port` | null † | Whole number from 1 to 65535, or null |
| `email.from`, `email.to` | null † | One email address, or null |
| `digest.enabled` | true | |
| `digest.send_when_nothing_found` | true | |
| `alerts.enabled` | true | |
| `alerts.max_per_week` | 5 | ≥ 0 |
| `alerts.big_event_rules` | {holding_price_move: 0.05, holding_filing_types_us: [8-K], holding_announcement: true, policy_breach: true} † (structure) | `holding_price_move` above 0, up to 1. The filing list may be empty |
| `quiet_hours` | null | {`from`, `to`} as times, or null |

### `technicals`

| Setting | Default | Accepted |
| --- | --- | --- |
| `history_days` | 260 | ≥ 1 |
| `use_adjusted_prices` | true | |
| `indicators.sma` | [20, 50, 200] | Each ≥ 1 |
| `indicators.ema` | [12, 26] | Each ≥ 1 |
| `indicators.macd` | {fast: 12, slow: 26, signal: 9} | Each ≥ 1 |
| `indicators.rsi`, `indicators.atr` | {period: 14} | ≥ 1 |
| `indicators.range_52w` | true † | |
| `indicators.volume_ratio` | {period: 20} | ≥ 1 |
| `indicators.relative_strength` | {lookback_days: 63} | ≥ 1 |
| `triggers.close_below_sma` | {enabled: true, period: 200, applies_to: holdings} | `period` ≥ 1; `applies_to` is `holdings`, `watchlist` or `all` |
| `triggers.rsi_extreme` | {enabled: true, overbought: 70, oversold: 30, applies_to: watchlist} | Levels 0 to 100; `applies_to` as above |
| `paper_trade.stop_atr_multiple` | 2.0 | Above 0 |
| `paper_trade.target_atr_multiple` | 3.0 | Above 0 |

### `analytics`

| Setting | Default | Accepted |
| --- | --- | --- |
| `cost_basis_method` | average | `average`, `fifo` |
| `reconcile_tolerance` | {quantity: 0, value_pct: 0.5} | `quantity` 0 or more; `value_pct` 0 to 100 |
| `risk_window_days` | 252 | ≥ 2 |
| `min_history_days` | 60 | ≥ 2 |
| `return_periods` | [1m, 3m, ytd, 1y, since_start] | These five |
| `concentration.top_n` | 5 | ≥ 1 |

### `track_record`

| Setting | Default | Accepted |
| --- | --- | --- |
| `horizons` | [5, 20, 60] | Each ≥ 1 |
| `large_move_pct` | 5 | Above 0, up to 100 |
| `min_cases` | 20 | ≥ 1 |
| `confidence_interval` | {method: bootstrap, level: 0.9, resamples: 1000} | `bootstrap`; `level` above 0 and below 1; `resamples` ≥ 1 |
| `scorecard.frequency` | monthly | `monthly` |
| `digest_summary` | true | |

### `rules`

| Setting | Default | Accepted |
| --- | --- | --- |
| `price_move_day_threshold` | 0.05 | Above 0, up to 1 |
| `price_move_from_basis_threshold` | null † (use `policy.review_drop_threshold`) | Above 0, up to 1, or null |
| `filing_types_us` | [8-K, 10-Q, 10-K] | List of text |
| `news_lookback_hours` | 36 | ≥ 1 |

### `evaluation`

| Setting | Default | Accepted |
| --- | --- | --- |
| `judge.model` | gpt-4.1-mini | Text |
| `evaluators` | [groundedness, relevance, coherence, rubric] | These four |
| `agent_evaluators` | {research: [intent_resolution, task_adherence, tool_call_accuracy], portfolio_assessor: [], triage: [], critic: []} | These four agents and three evaluators. Lists may be empty |
| `thresholds` | {groundedness: 3, relevance: 3, coherence: 3, intent_resolution: 3, tool_call_accuracy: 3} | Exactly these five, each 1 to 5 |
| `rubric_path` | evaluation_datasets/rubric | Text |
| `log_to_foundry` | true | |
| `golden_set_path` | evaluation_datasets/golden | Text |
| `smoke_subset_size` | 8 | ≥ 1 |
| `regression_tolerance_pp` | 10 | 0 to 100 |
| `judge_min_agreement` | 0.8 | 0 to 1 |

### `guardrails`

| Setting | Default | Accepted |
| --- | --- | --- |
| `guardrail_name` | research-guardrail | Text |
| `content_filters.severity` | medium | `medium`, or the stricter `low` (FR-046) |
| `prompt_shields.user_prompt_attack` | block | Only `block` (FR-046) |
| `prompt_shields.document_attack` | block | Only `block` (FR-046) |
| `prompt_shields.spotlighting` | false | |
| `evidence_as_documents` | true | Only `true` (FR-047) |
| `on_input_blocked` | skip_item | Only `skip_item` (FR-048) |
| `on_output_filtered` | insufficient_evidence | Only `insufficient_evidence` (FR-048) |
| `retry_on_block` | false | Only `false` (FR-048) |

### `privacy`, `reports`, `logging` and `retention`

| Setting | Default | Accepted |
| --- | --- | --- |
| `privacy.share_with_models` | {purchase_price_per_share: true, unrealised_gain_pct: true, days_held: true, weights: true} | Exactly these four |
| `reports.folder` | data/reports | Text |
| `reports.format` | [markdown, html] | `markdown`, `html` |
| `reports.disclaimer` | "Research and decision support only. This is not financial or tax advice, and results are not guaranteed. You make your own investment decisions." † | Text |
| `logging.level` | INFO | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `logging.allowed_fields` | [timestamp, level, logger, event, run_id, correlation_id, command, profile, settings_hash, settings_version, duration_ms, outcome, error_type] † | Names of small letters, digits and underscores |
| `retention.reports_days` | 365 | ≥ 1 |
| `retention.imports_days` | 365 | ≥ 1 |

### Rules between settings

| Settings | Rule |
| --- | --- |
| `models.auth.mode`, `models.auth.disable_local_auth` | `api_key` is refused while `disable_local_auth` is true |
| `models.agents.<name>.model`, `models.prices_per_million_tokens` | Every agent's model has a price, or its cost would not count towards the cap |
| `markets.research_markets`, `markets.tracked_only_markets` | No market is in both |
| `markets.exchange_calendars`, both market lists | Every listed market has a calendar |
| `markets.benchmark_per_market`, `markets.research_markets` | Every research market has an entry, which may be null |
| `watchlist.instruments`, `watchlist.max_size` | The list is not longer than `max_size` |
| `technicals.triggers.close_below_sma.period`, `technicals.indicators.sma` | The period is in the list, or the trigger would never fire |
| `technicals.indicators.macd` | `fast` is below `slow` |
| `technicals.triggers.rsi_extreme` | `oversold` is below `overbought` |
| `analytics.min_history_days`, `analytics.risk_window_days` | The minimum is not above the window |

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (FR-096): The settings layer from slice 2 MUST also cover the 17 areas in the catalogue, one file per area in `config/`, with those defaults and accepted values. `AIR_<AREA>__<KEY>` keeps setting one top-level key. Nested keys are set with a map.
- **REQ-002** (NFR-081): The rules between settings MUST be checked at start-up.
- **REQ-003** (FR-091, NFR-080): The nine environment-only settings MUST be accepted only from process variables or `.env`. They are masked, left out of the hash and null when not set. This is the one exception to the slice 2 rule that a setting without a value is an error.
- **REQ-004** (FR-091): `.env.example` MUST list every environment-only variable and `AIR_PROFILE`, without values, and explain how to quote secrets.
- **REQ-005** (FR-091): A clean clone MUST start with every user-supplied value empty.
- **REQ-006** (NFR-081, ADR-0015): `models.auth.mode: api_key` MUST be refused while `disable_local_auth` is true.
- **REQ-007** (NFR-081, brd/09): Settings MUST NOT be able to widen what models see, send prompts to an endpoint outside Azure, store responses on the service, or weaken the guardrail below FR-046 to FR-048.
- **REQ-008** (NFR-081): Error messages MUST NOT contain any part of a secret, or its length. An unknown name MUST be shown only inside an area that holds neither environment-only settings nor instruments. It is therefore hidden in `portfolio`, `watchlist`, `providers`, `models` and `notifications`, and where an area name belongs. The message then gives the source and the closest part that can be named, or for `.env` the line number. The names of misnamed settings files are still shown, because the investor needs them to find the file. This extends REQ-007 of slice 2, whose other limits still apply.
- **REQ-009** (NFR-081): An unknown `AIR_` variable MUST be an error, also when it is blank.
- **REQ-010** (NFR-081): A settings file or folder, or `.env`, that exists but cannot be read MUST be an error that names it, without a stack trace. A broken link counts as existing.
- **REQ-011** (NFR-080): A test that runs in CI MUST find hard-coded business values in `domain/` and `application/`, as described in User Story 5.
- **REQ-012** (supporting): brd/08 MUST record the proposed values and structures, the environment-only settings and the changed rules. The README MUST explain how to use `.env.example`, set a nested key and write a time.

### Key Entities

- **Settings**: as in slice 2, now with 20 areas. The settings version goes from 1 to 2.
- **Environment-only setting**: a secret, or a value that identifies the investor's Azure resource or identity.

## Non-goals *(mandatory)*

- Broker mapping files and their validation (Phase 2).
- Using any of these settings in a feature. This includes log filtering (slice 4) and provider-key status in `health` (slice 6).
- The database and trace exporter settings (slices 5 and 4).
- The real demo watchlist (Phase 0 open item 5). The profile files still contain no overrides.
- A variable for a Foundry API key. If the `api_key` fallback is ever needed, Phase 3 decides how the key is supplied.
- Checks between areas, such as an account's broker against `brokers.enabled`, or a price for `evaluation.judge.model`. They come with the feature that uses both.
- The contact details SEC EDGAR expects in its User-Agent, which brd/08 does not list (Phase 3).

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: `.env` holds real secrets, and `config/local/` can hold the watchlist and email addresses. Both are git-ignored. `config show` masks environment-only settings but prints the rest, so its output should not be shared. Tests use fake values only.
- **Sent to models**: None, no model is called. The privacy settings can only narrow brd/09.
- **Provenance**: None, no market or portfolio data is handled.
- **Settings**: Every file in brd/08 except broker mappings.
- **Running cost**: 0 DKK.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In a clean clone, `config show` exits 0 and shows all 20 areas. A test compares every loaded default with the catalogue.
- **SC-002**: Removing any setting with a default from `config/` causes an error, which shows that no default is hidden in code.
- **SC-003**: Each of the nine environment-only settings is accepted from `.env`, rejected in every kind of YAML file, and shown 0 times in any output.
- **SC-004**: `.env.example` lists all 10 variables with no values.
- **SC-005**: Every unsafe value in User Story 3 and every broken rule between settings stops the app with a non-zero exit code.
- **SC-006**: `privacy.yaml` accepts exactly four keys.
- **SC-007**: For every planted mistake in User Story 4, the output contains no part of the fake secret, not its length and no instrument name.
- **SC-008**: Every unreadable path in User Story 4 gives an error that names it, with no stack trace.
- **SC-009**: The search for hard-coded values passes on the delivered code and fails on each planted example.

## Assumptions

- **Locked settings.** Settings marked "Only" accept a single value, because an FR, NFR or ADR requires it. Changing one later needs a decision and a code change.
- **All four Foundry values are treated like secrets**, although ids and an endpoint are not secret as such. One rule for all environment-only settings is simpler, and they identify the investor's Azure setup. As a result, a changed endpoint does not change the settings hash.
- **`AIR_MODELS__CLIENT_ID` and similar names, not `AZURE_CLIENT_ID`.** All settings then go through one layer, and Azure variables meant for other tools have no effect. Phase 3 passes the values to the `environment` step of the credential chain.
- **`retention.yaml` is its own file.** brd/08 lists `retention.*` under "`reports.yaml` and `logging.yaml`", but NFR-013 uses the name `retention.imports_days`, and the first part of a name is always the file.
- **`watchlist.tags` becomes a field of each instrument**, because tags mean nothing on their own.
- **Hidden names cost some convenience.** A typo in `models.yaml` is reported by file and parent setting, not by name. In exchange, a secret or holding that ends up in a name is never shown.
- **Providers are a fixed list.** A new provider needs an adapter (NFR-083), and its settings are added with it.
- **Output token limits** apply to each model call. One call each for research, critic and assessor allows 16,000 tokens per event, against brd/06's average of about 10,000. The margin matters because an answer that is cut off ends as "Insufficient evidence".
- **Token prices are Global Standard prices.** They match the default `deployment_type`. After switching to `eu_data_zone`, the investor must update them, or tracked cost is too low (ADR-0017).
- **Rate limits**: Nasdaq follows the 30-second polling rule in brd/05. The Frankfurter, SEC EDGAR and Finnhub values are cautious guesses to confirm in the terms check for each provider.
- **`logging.allowed_fields`** covers what slice 4 needs. Later phases add their own fields.
- **The search for hard-coded values cannot judge 0 and 1**, or names that are not in the defaults. Review covers those.
