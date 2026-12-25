# 03 Functional requirements

IDs are stable; specs and tests reference them. Each section names the phase that delivers it. FR-1xx are extension requirements at outline level; they are refined only when an extension is started.

Withdrawn by ADR-0018, numbers not reused: FR-034, FR-060, FR-061, FR-062, FR-064, FR-065, FR-080 and FR-084.

## Foundation (Phase 1)

| ID | Requirement |
| --- | --- |
| FR-090 | One command sets up and starts the local stack (app + PostgreSQL) via Docker Compose. |
| FR-091 | Typed configuration from `config/*.yaml` plus environment variables for secrets; `dev`, `test`, `demo` and `prod` profiles. |
| FR-092 | Database migrations run automatically on start-up and in tests. |
| FR-093 | Health command reports database, configuration, provider-key status and whether a Foundry Entra token can be acquired, without printing secrets or tokens. |
| FR-094 | Every log line carries a run id and correlation id; sensitive fields are blocked by an allow-list. |
| FR-095 | CI workflow runs on every pull request (see ADR-0009). |
| FR-096 | All settings in brd/08-configuration.md are loaded through one typed settings layer with defaults, profiles, local overrides and environment variables, in that precedence. |
| FR-097 | `config show` prints the effective settings with secrets masked; each run stores the settings hash and version. |
| FR-098 | The app signs in to Foundry with Entra ID through a configured credential chain; no Foundry API key is used, and the setup script turns key access off on the resource (ADR-0015). |
| FR-099 | `infra/foundry/` sets up the Foundry side as code: a Bicep template creates or updates the Foundry resource and project (EU region), one model deployment per model named in `config/models.yaml` and `evaluation.judge.model`, of the type in `models.deployment_type` (ADR-0017), the custom guardrail from `config/guardrails.yaml` assigned to every deployment, the role assignments (ADR-0015), `disableLocalAuth: true` and the Azure budget alert (NFR-005); an az CLI wrapper script creates the Entra identity for the GitHub live-evaluation workflow (OpenID Connect federated credential, no secret or certificate; ADR-0019), renders the Bicep parameters from the settings and runs the deployment. Nothing is hard-coded. The maintainer runs it manually from their own machine after `az login`; it is idempotent and never runs from CI (ADR-0009). |

## Portfolio import (Phase 2)

| ID | Requirement |
| --- | --- |
| FR-001 | Import a holdings export from the configured broker, through its mapping file (see 07-broker-import), into a timestamped portfolio snapshot in the canonical model. |
| FR-002 | Import a transactions export from the configured broker, through its mapping file, into an append-only transaction ledger, deduplicated by the broker's transaction id or, where the broker has none, by a row fingerprint set in the mapping. |
| FR-003 | Parse each file with its mapping's format settings: encoding (detected or fixed), separator, decimal and thousands style, date format, header row, and columns by name or by position where names repeat. |
| FR-004 | Validate rows and report errors and warnings; never silently overwrite a previous snapshot. |
| FR-005 | Importing the same file twice changes nothing; importing exports with overlapping periods adds only rows not already stored. |
| FR-006 | Resolve each holding to a canonical instrument (ISIN + exchange + currency); fill missing ISINs from transactions or reference data, else flag. |
| FR-007 | Each broker is described by a declarative mapping file to the canonical model (`config/brokers/<broker>.yaml`); a code adapter is written only for formats a mapping cannot describe. Nordnet is the first mapping. The enabled broker and its account are settings; exactly one of each. |
| FR-008 | Mapping files are validated at start-up (schema, required canonical fields mapped, transaction types mapped to canonical types); each mapping ships with a synthetic sample export and a test that it imports to the expected canonical rows. |
| FR-009 | The import folder is checked in every update step (FR-085) and by the `import` command; the broker and export kind are detected from the configured broker's mapping header signature; imported files move to `processed/`, and files that match no mapping or fail validation move to `failed/` with an error report. |

## Market data (Phase 2)

| ID | Requirement |
| --- | --- |
| FR-010 | Fetch end-of-day prices for holdings and watchlist from configured providers. |
| FR-011 | Fetch daily FX rates for the configured currencies (default DKK, EUR, USD). |
| FR-012 | Store source, retrieval time, as-of date, currency and freshness for every price and rate, and for every filing, announcement and news item the time it became public (point-in-time data, ADR-0013). Benchmark prices per market are fetched like holdings. |
| FR-013 | Providers sit behind interfaces; switching to a paid provider is a configuration change plus an adapter. |
| FR-014 | Cache data and respect each provider's rate limits; a missing or stale value is shown, never invented. |

## Portfolio calculations and policy (Phases 2 and 4)

| ID | Requirement |
| --- | --- |
| FR-020 | Compute market value, weights, unrealised and realised return, dividends and fees in the configured base currency (default DKK). |
| FR-021 | Compute exposure by instrument, currency, sector and geography where reference data exists. Instrument exposure and single-stock/ETF position caps count a non-null ISIN once across its listings; listing identities and trading-currency exposure remain separate. |
| FR-022 | Evaluate the investment policy from settings: single-stock cap, ETF caps, opportunity-sleeve cap, review-drop flag; caps act according to `policy.limit_scope` (brd/02), and an existing holding above a cap is reported as `over_limit_existing` (info) by default. |
| FR-023 | Simulate the effect of a candidate purchase of a given amount on all policy checks, telling a new position from a top-up of an existing holding; from Phase 4, also the effect of selling part or all of a holding. |

## Technical indicators (Phases 2 and 3)

| ID | Requirement |
| --- | --- |
| FR-024 | Compute the configured technical indicators in code from stored, split-adjusted end-of-day prices (Phase 2). |
| FR-025 | Store each indicator value with its as-of date, parameters and source price series; with too little history the value is "unavailable", never estimated (Phase 2). |
| FR-026 | Backfill the price history the indicators need (default 260 trading days) within provider rate limits (Phase 2). |
| FR-027 | Expose indicators through a read-only `get_technicals(instrument)` agent tool (Phase 3). |
| FR-028 | Agent tools return percentages, public data and policy results only; `get_exposure`, `check_policy` and `simulate_purchase` return weights, never values or quantities (Phases 3 and 4). |
| FR-036 | Compute swing highs and lows, market structure (uptrend, downtrend or range, including higher highs and higher lows), trading ranges and support/resistance zones in code from stored, split-adjusted end-of-day prices. Every rule, threshold and tolerance comes from settings, and the calculation adds no provider request (Phase 2). |
| FR-037 | Store each market-structure result and support/resistance zone as typed data with its as-of date, parameters, source price series and confirmation or touch metadata. With too little history the result is "unavailable", never estimated (Phase 2). |
| FR-038 | Return the stored market-structure results and support/resistance zones through `get_technicals`. Agents may quote these typed values but must not derive their own structure labels or price zones from raw prices (Phase 3). |

## Event detection (Phase 5)

| ID | Requirement |
| --- | --- |
| FR-030 | Detect price moves above configured thresholds (default 5% in a day, 10% from basis), checking every trading day since the last `run`. |
| FR-031 | Detect new SEC filings of the configured types (default 8-K, 10-Q, 10-K) for US holdings and watchlist. An instrument marked as an ETF has no company filings. |
| FR-032 | Detect new company announcements for Copenhagen holdings and watchlist. |
| FR-033 | Collect recent company news headlines for flagged instruments. |
| FR-035 | Optional technical triggers from configured rules (defaults: a holding closes below its 200-day SMA; RSI above 70 or below 30 on watchlist names, feeding opportunity triage). |

## Agent pipeline (Phases 3 and 4)

| ID | Requirement |
| --- | --- |
| FR-040 | Triage agent drops noise and selects items to research, within the configured per-run cap. |
| FR-041 | Research agent produces a schema-valid research result with sources and as-of times. |
| FR-042 | Critic agent reviews research and may send it back once; result is accepted, revised or rejected. |
| FR-043 | Portfolio assessor produces a recommendation category using deterministic tools only for numbers. |
| FR-044 | Every agent output is validated against its versioned schema before use. |
| FR-045 | The pipeline can always end with "No action" or "Insufficient evidence". |
| FR-046 | Every Foundry deployment used by the agents and the judge has the configured guardrail (ADR-0012): content filters at medium on input and output, user prompt attack and document attack detection set to block. |
| FR-047 | News, filings and announcements are passed to the model as marked, escaped documents, so the guardrail's document attack detection checks them. |
| FR-048 | A guardrail block is handled without retry and never hidden: a blocked input skips the item for the run and lists it in the report as "Blocked by safety filter" with its deterministic facts and source links; a filtered output ends the item as "Insufficient evidence" (reason: safety filter); either is logged without content. |
| FR-049 | Agents call models through the Responses API, stateless and with responses not stored, using strict structured outputs for every agent schema and strict tool definitions (ADR-0014). |

## Journey B: cash allocation (Phase 4)

| ID | Requirement |
| --- | --- |
| FR-050 | Given an amount in the base currency, rank top-ups and watchlist candidates against policy and diversification gaps. |
| FR-051 | Include "do nothing yet" as an option with reasoning. |

## Journey C: selling (Phase 4)

| ID | Requirement |
| --- | --- |
| FR-058 | `sell-check` takes one holding and, optionally, the share of it to sell. It reports recent events with sources, the case for and against keeping it, the policy results, and weight, concentration and risk before and after the sale. The result is a category from brd/02 other than "Consider buying". It places no trade and calculates no tax. |

## On-demand updates (Phase 4)

| ID | Requirement |
| --- | --- |
| FR-059 | `allocate` and `sell-check` reuse stored research on an instrument, up to `rules.max_lookback_days` old, as long as no new event on it has been found since. |
| FR-085 | `run`, `allocate` and `sell-check` start with the same update step: import new broker files, then fetch prices up to each market's last close, FX rates, filings, announcements and news since each source was last fetched successfully, at most `rules.max_lookback_days` back. The first fetch of an instrument's filings and fundamentals covers `evidence.lookback_days`. No company filings or fundamentals are asked for an instrument marked as an ETF. Nothing is stored twice, and a cached price is not reused once a newer close is available. Holdings come first when a rate limit binds, then buy candidates. Reports name the period checked and any gap. |

## Portfolio analytics from transactions (Phases 2 and 4)

All analytics are deterministic code over the transaction ledger and stored prices (ADR-0005); agents see only the results in % or ratios (FR-057, brd/09).

| ID | Requirement |
| --- | --- |
| FR-052 | Rebuild daily positions, cash and cost basis from the transaction ledger (buys, sells, dividends, fees, splits, FX); reconcile with the latest holdings export and flag any difference above `analytics.reconcile_tolerance` (Phase 2). |
| FR-053 | Keep one lot per purchase (trade date, quantity, price, fees, FX rate) and the cost basis per instrument by the configured method (default average cost, which is the Danish method for shares; FIFO available); realised results use the same method. Labelled "not a tax calculation" wherever shown (Phase 2). |
| FR-054 | Concentration and currency: top-5 weight and effective number of holdings (inverse Herfindahl index) count each non-null ISIN once across listings; exposure by trading currency and each listing's return split into local price effect and currency effect remain per listing (Phase 2; extends FR-021). |
| FR-055 | Returns: time-weighted return for the portfolio and each holding, and money-weighted return (XIRR) for the portfolio, over configured periods and against the market benchmark (Phase 4). |
| FR-056 | Risk from daily returns over `analytics.risk_window_days` (default 252): volatility, maximum drawdown, beta against the benchmark, a correlation matrix of holdings, and each holding's correlation to the rest of the portfolio; too little history gives "unavailable" (Phase 4). |
| FR-057 | Assessor tools expose analytics in % and ratios only: `get_risk` returns the measures above; `simulate_purchase` and `simulate_sale` also return before and after volatility and concentration, and the instrument's correlation to the portfolio (Phase 4). |

## Reports (Phase 5)

| ID | Requirement |
| --- | --- |
| FR-063 | Print a short summary in the terminal, also when nothing needs attention, and write a full report (Markdown/HTML) per run with sources, data freshness and run metadata. |
| FR-066 | Reports, terminal summaries and `status` show a stale-portfolio warning when the newest import is older than `brokers.stale_after_days` (default 7). |

## Opportunity sleeve paper log (Phase 5)

| ID | Requirement |
| --- | --- |
| FR-070 | Log each opportunity idea with entry price (the first market close after the idea was made), target, stop, horizon and rationale. |
| FR-071 | At each `run`, check every trading day since the last one and close ideas at target, stop or horizon end, on the day it happened. |
| FR-072 | Report hit rate and average return versus a benchmark ETF. |
| FR-073 | Compute paper-trade stop and target in code from configured ATR multiples; the model may explain them but does not set them. |

## Track record (Phase 5)

Scoring is deterministic code (ADR-0005, ADR-0013); agents never see or change scores.

| ID | Requirement |
| --- | --- |
| FR-074 | Every recommendation is stored with its instrument, category, command, trigger rule, agent versions and models, and the instrument's price and the market benchmark's level at the as-of time. Recommendations are never edited or deleted. Repeating a command with nothing new adds no second recommendation. |
| FR-075 | Each recommendation is scored at the configured horizons (default 5, 20 and 60 trading days): price return, benchmark return and excess return, all measured from the first market close after the recommendation was made, and a hit or miss by the category's scoring rule (brd/02). "Insufficient evidence" is not scored. |
| FR-076 | Scores are aggregated by category, trigger rule, agent version and model, and market, and compared with two baselines: a rules-only baseline (the category the deterministic rules alone would give) and holding the benchmark. Each figure shows its number of cases and a confidence interval; below `track_record.min_cases` (default 20) it is shown as "too few cases". |
| FR-077 | A scorecard section in the first report of each month, one summary line in every report, and a `scorecard` CLI command. The opportunity-sleeve paper log (FR-070 to FR-072) is reported in the same scorecard. |

## Operations and demo (Phases 1 and 5)

| ID | Requirement |
| --- | --- |
| FR-081 | CLI commands: import, run, report, allocate, sell-check, status, scorecard. |
| FR-082 | Demo mode with a synthetic portfolio and recorded provider and model responses. |
| FR-083 | Queryable run status: last runs, durations, costs, failures. |
| FR-086 | `run` can be used at any time and any number of times a day. It handles each event once, including events that another command fetched; an interrupted run continues where it stopped. With nothing new, it says so and makes no model calls. |
| FR-087 | `status`, also in its report, shows for each held and watchlist instrument and each of filings, announcements and news: the source, the state, the date of the last successful fetch, the oldest and newest stored publication date with the number of items, and a reason when the state is not `fetched`. It is built from stored data and today's settings and sends no request. |

## Extension E1: parallel specialist agents (outline)

| ID | Requirement |
| --- | --- |
| FR-100 | Fundamentals, technicals, news and ETF-analysis specialists run concurrently on one selected item. |
| FR-101 | A synthesis step reconciles specialist outputs and keeps disagreement visible. |
| FR-102 | A specialist timeout or failure follows a documented partial-result policy. |
| FR-103 | Concurrency and cost caps keep E1 within the model budget (run only for high-priority items). |
| FR-104 | Prompt caching (stable prompt prefixes) and response caching (same instrument, same trading day, same inputs) avoid paying twice for the same research. |

## Extension E2: document knowledge base and RAG (outline)

| ID | Requirement |
| --- | --- |
| FR-110 | Ingest annual and interim reports, company announcements and ETF factsheets/KIDs for holdings and watchlist, with source, date and version. |
| FR-111 | Hybrid retrieval (pgvector + keyword) filtered by instrument, document type and date. |
| FR-112 | Every retrieved passage cited with document and page/section in agent output. |
| FR-113 | Retrieval and prompt-injection evaluations pass before RAG feeds recommendations. |
| FR-114 | Long-term research memory per instrument stores previous findings so new research can state what changed; semantic search over it. |

## Extension E3: conversational interface (outline)

| ID | Requirement |
| --- | --- |
| FR-120 | Read-only chat entry point for questions such as "analyse this holding", "what changed for X", "compare these ETFs". |
| FR-121 | Requests hand off to the right agent or specialist and return an answer with sources and links to reports. |
| FR-122 | Ambiguous requests get a clarifying question, never an invented answer. |
| FR-123 | No transaction recording or trade actions through chat. |
| FR-124 | Short-term session memory and long-term user memory (preferences, past questions), following brd/09 data rules. |
| FR-125 | Context compaction keeps long conversations within limits while preserving entities and decisions. |
| FR-126 | Semantic caching answers repeated or near-identical questions without a new model call when inputs have not changed. |
| FR-127 | The user can override or annotate a recommendation; overrides and feedback are stored and used in evaluations. |

## Extension E4: interoperability (outline)

| ID | Requirement |
| --- | --- |
| FR-130 | An MCP server exposes the read-only research tools (instrument data, technicals, policy check in %). |
| FR-131 | An MCP client can use approved external knowledge sources, treated as untrusted evidence. |
| FR-132 | An A2A endpoint lets external agents request research for an instrument and receive the structured result. |
| FR-133 | Every MCP and A2A endpoint is authenticated, read-only and follows brd/09. |

## Extension E7: safety and quality hardening (outline)

| ID | Requirement |
| --- | --- |
| FR-160 | The AI Red Teaming Agent runs before each release; findings block release above a set severity. |
| FR-161 | Guardrails check tool calls and tool responses, in addition to the core input and output guardrail (FR-046): by calling the Azure AI Content Safety Prompt Shields API on tool results. |
| FR-162 | Custom domain guardrails: no guaranteed-return language, no recommendation without a source, no amounts in currency in prompts. |
| FR-164 | Synthetic data generation for guardrail and evaluation test cases. |
| FR-165 | Foundry safety evaluators (for example indirect attack) added to live evaluations once their price is confirmed and fits the budget. |

## Extension E8: backtesting (outline)

Replays the rules, and later the agents, on stored history to test them before trusting them. Built on the point-in-time data captured from the core release (FR-012, ADR-0013) and scored with the track-record code (FR-075).

| ID | Requirement |
| --- | --- |
| FR-170 | A backtest at simulated date D sees only data that was public before the decision time on D (`published_at`, market close), enforced in the data access layer; reading anything later fails the run. |
| FR-171 | Rules backtest: replay event rules and technical triggers over stored history for a universe fixed as of the start date (no hindsight selection), and score the resulting categories with the track-record scoring so live and backtest figures compare. |
| FR-172 | Execution assumptions are settings: a decision on D acts at the next trading day's close by default, with fees and a spread; no fills at the same close that produced the signal. |
| FR-173 | Agent replay runs only on events after the agent model's training cutoff (setting per model), because the model may already know what happened next; it stays within a per-backtest model budget. |
| FR-174 | Every backtest produces a bias report: universe and survivorship note, history length per market, data gaps, number of events, model cutoff, execution assumptions. |
| FR-175 | A settings change suggested by a backtest is checked on a later, unused period (walk-forward) before it is adopted; backtests never change settings automatically. |

