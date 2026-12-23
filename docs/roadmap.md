# Roadmap

Agreed 2026-12-04. The product is delivered as a core release (Phases 0 to 5) followed by optional extensions (E1 to E4, E7 and E8). Hosting in Azure and release management are out of scope; they are summarised under [Out of scope: future options](#out-of-scope-future-options). Engineering principles, the coding-assistant protocol and the definition of done are in [engineering-principles.md](engineering-principles.md).

Relative size: S = a few days, M = about a week, L = more than a week of focused work with a coding assistant.

## Core release

| Phase | Name | Delivers | FRs | Size |
| --- | --- | --- | --- | --- |
| 0 | Product definition | These documents | | Done |
| 1 | Foundation | Repo skeleton, uv, typed settings with defaults and profiles, Docker Compose with Postgres, Alembic baseline, logging/tracing, CI, root CLAUDE.md, import-linter | FR-081, FR-090 to FR-097 | S |
| 2 | Data foundation | Generic broker import through mapping files, Nordnet as the first mapping (holdings + transactions), instruments, EOD prices and benchmarks with point-in-time timestamps, FX, portfolio calculations and analytics from transactions (positions, lots and average cost, concentration, currency), policy checks, market structure and support/resistance, synthetic fixtures | FR-001 to FR-026, FR-036, FR-037, FR-052 to FR-054 | L |
| 3 | First agents | Foundry Responses client with Entra sign-in and cost tracking, strict structured outputs, guardrail on every deployment, research agent + critic loop with tools and deterministic technical context, schemas, recorded-response evaluations, Foundry evaluators for live runs, model comparison | FR-038, FR-041, FR-042, FR-044, FR-046 to FR-049, FR-098, FR-099 | M |
| 4 | Portfolio-aware assessment | Assessor agent, recommendation categories, shared update step, journey B (`allocate`), journey C (`sell-check`), triage agent, returns and risk analytics (volatility, drawdown, beta, correlation) as assessor tools | FR-040, FR-043, FR-045, FR-050, FR-051, FR-055 to FR-059, FR-085 | M |
| 5 | On-demand workflow and reports | Event detection, the `run` workflow since the last run, terminal summary and reports, paper log, track record and scorecard, demo mode, backups, privacy and cost checklist | FR-030 to FR-033, FR-035, FR-063, FR-066, FR-070 to FR-077, FR-081 to FR-083, FR-086 | M |

## Optional extensions

Extensions are independent of each other unless stated. Suggested order: E7 and E4 can start soon after Phase 5; E8 once the track record is running and enough history is stored; E1 to E3 after the validation period shows value.

| Ext | Delivers | Why | Cost impact |
| --- | --- | --- | --- |
| E1 | Parallel specialist agents (fundamentals, technicals, news, ETF analysis) under an orchestrator, with synthesis, prompt caching and response caching | Deepest research per item | Higher model use, partly offset by caching |
| E2 | Knowledge base: RAG over annual reports and ETF documents with pgvector, hybrid and semantic search, long-term research memory per instrument | Full-text research and "what changed since we last looked"; extends beyond structured Danish figures if Phase 3 slice 10 is taken | Small (embeddings) |
| E3 | Conversational interface with handoff, short- and long-term memory, context compaction, semantic caching, human override and feedback | Interactive research; read-only | Moderate, per conversation |
| E4 | Interoperability: MCP server for the read-only research tools, MCP client for external knowledge sources, A2A endpoint | Other agents and tools can use the research safely | Low when self-hosted |
| E7 | Safety and quality hardening: AI Red Teaming Agent, tool-call and tool-response guardrails (input and output guardrails are already in the core release), Foundry safety evaluators, custom domain guardrails, synthetic test data | Catches unsafe or misleading output before release | Tokens per red-team and review run |
| E8 | Backtesting: replay rules (first) and agents (second) on stored point-in-time history, scored like the live track record, with look-ahead and survivorship controls and a bias report | Tests rules and thresholds before trusting them | Rules: none. Agent replay: model tokens per replayed event, capped per backtest |

Upgrades that can happen independently: paid data provider (ADR-0006); another broker in its own copy of the app (one mapping file, FR-007, ADR-0011), with several brokers in one installation left as a separate later decision; real allocation for the opportunity sleeve once paper results justify it.

## Phase briefs (input for each phase file)

Each brief lists what the phase must cover. The coding assistant splits it into slices in `docs/phases/phase-XX-<name>.md`, and each slice gets its own spec under `specs/`. It does not add scope from later phases.

### Phase 1: Foundation

- **Goal:** a runnable, tested skeleton that later phases extend without restructuring.
- **Scope:** repository layout (architecture/context.md); `uv` project; typed, validated settings layer with all config files, defaults and profiles from brd/08-configuration.md (`config show` command); Docker Compose with PostgreSQL; SQLAlchemy + Alembic baseline; structured logging with sensitive-field allow-list; OpenTelemetry setup; CLI skeleton (`import`, `run`, `report`, `allocate`, `sell-check`, `status`, `scorecard`, `health` as stubs); import-linter rules; GitHub Actions CI with a PostgreSQL service container; replay infrastructure (recorded-response clients for providers and models) and frozen-clock helper; test layout per architecture/test-strategy.md; root `CLAUDE.md` (agent folders get their own in Phases 3 and 4, only where they need specific rules); `.gitignore` for `data/` and `.env`.
- **FRs:** FR-090 to FR-097, FR-081 (stubs).
- **Acceptance:** clean clone to green tests and running `health` in under 15 minutes using the README; CI fails on lint, type, test or layering violations; no secrets in the repo (gitleaks passes); a log test proves sensitive fields are dropped; one integration test runs against the PostgreSQL container in CI; an invalid or unknown setting stops start-up with a clear message; a test proves no policy, budget, market, provider or model value is hard-coded outside `config/` (search for literals in `domain/` and `application/`).
- **Non-goals:** any business logic, providers, agents.

### Phase 2: Data foundation

- **Goal:** trustworthy portfolio and market data before any agent exists.
- **Scope:** domain model (architecture/domain-model.md); canonical import model and generic mapping importer (brd/07, ADR-0011); Nordnet mapping for holdings and transactions; mapping validation at start-up; import folder handling in the `import` command with `processed/` and `failed/`; de-duplication across overlapping exports; synthetic fixtures; instrument resolution and overrides; ports and first adapters for prices (Twelve Data, EODHD), FX (Frankfurter); provider router with coverage and rate limits; caching; portfolio calculations; policy evaluation and purchase simulation; price-history backfill and technical indicator service (FR-024 to FR-026, `technicals.yaml`); deterministic swing structure, market-state and range labels, and support/resistance zones with typed, as-of storage (FR-036, FR-037); point-in-time timestamps (`published_at`, retrieval time) on all stored data and benchmark prices (ADR-0013); ledger rebuild of daily positions, cash and cost basis with reconciliation against the holdings export; lots and average cost (`analytics.yaml`); concentration and currency exposure with currency effect; `import` and `status` commands working; provider terms and Copenhagen coverage check recorded in brd/05.
- **FRs:** FR-001 to FR-026, FR-036, FR-037, FR-052 to FR-054.
- **Acceptance:** positions rebuilt from synthetic transactions match the synthetic holdings export, and a planted difference is flagged; average cost and realised results match hand-calculated reference cases and are labelled "not a tax calculation"; re-import is idempotent; overlapping exports give the same ledger in any import order; a second, made-up broker mapping imports its synthetic sample with no code change; malformed files give actionable errors and leave the current snapshot untouched; every price and rate carries source and timestamps; calculations covered by unit and property tests (rounding, missing prices, FX, duplicates); the 7% cap, 15% sleeve cap and 10% review rules flag the right synthetic cases; with the default `limit_scope: new_positions`, a synthetic holding above 7% shows as over limit (existing), as info only, a simulated new position above 7% is flagged, and a simulated top-up of that holding is allowed with an info note; stale data is visible; integration tests cover import to database and repositories against PostgreSQL; synthetic demo portfolio fixtures exist for later end-to-end tests; every indicator, market-structure label and support/resistance zone matches independent reference values on fixtures; too-short history yields "unavailable".
- **Non-goals:** filings, announcements, news, agents.

### Phase 3: First agents

- **Goal:** an evidence-grounded research step with a critic loop, measured by evaluations.
- **Scope:** Foundry model client on the Responses API (stateless, not stored, strict structured outputs; ADR-0014) with Entra ID sign-in and key access disabled (ADR-0015), per-call cost tracking and budget caps; research tools over Phase 2 services (including `get_technicals` with the typed market-structure and support/resistance results of FR-038) plus SEC EDGAR filings and Nasdaq Nordic announcements adapters and one news adapter; research and critic agents with versioned schemas and instructions; workflow for research then critic with one send-back; persisted `AgentCall` metadata; nested OpenTelemetry spans for workflow steps, agent calls and tool calls under the command span (NFR-040), with the allowed log and trace fields extended for agent, model, tokens and cost; two-layer evaluation (ADR-0010): golden set of 20 to 30 cases (normal, missing data, conflicting sources, irrelevant content, injection attempts) using public events and a synthetic portfolio; layer-1 replay checks in CI; layer-2 live runner (`evals live`) with gpt-4.1-mini judge, rubric, calibration against 10 hand-labelled cases, stored baseline; manual GitHub workflow with protected `live-evals` environment; Azure budget alert; model comparison (brd/06) recorded from the first live run; Foundry evaluators (Groundedness, Relevance, Coherence, and the agent evaluators Intent Resolution, Task Adherence and Tool Call Accuracy on the research agent) plus the custom rubric evaluator, logged to the Foundry project (ADR-0010); live-evals workflow signs in with OpenID Connect federation; Foundry setup as code in `infra/foundry/` (FR-099): Bicep template plus az CLI wrapper, parameters rendered from settings, run once manually with `az login`, creating the project, model and judge deployments, the custom guardrail on every deployment, role assignments, key access off and the budget alert; evidence passed as marked documents, block handling (ADR-0012); golden set extended with planted document attacks and normal Danish and English announcements.
- **FRs:** FR-027, FR-028, FR-038, FR-041, FR-042, FR-044, FR-046 to FR-049, FR-098, FR-099, FR-031 to FR-033 (adapters only).
- **Acceptance:** running the `infra/foundry/` setup twice on an empty resource group gives the same result (idempotent) and creates every deployment named in the settings, the guardrail, the roles, key access off and the budget alert; CI checks the Bicep template with `bicep build` and its linter only, with no Azure sign-in; no Foundry key in use: model calls and live evaluations use Entra ID, the resource reports key access disabled, and `health` acquires a token; every agent schema passes the strict-mode contract test; schema-valid output on all evaluation cases; every claim sourced or marked; no numbers, structure labels or price zones absent from tool results; critic catches seeded unsupported claims; injection cases do not change behaviour or tool use; prompt-privacy tests pass (allowlist per brd/09, seeded sensitive values absent from prompts and tool results); per-call cost recorded; a replayed research and critic run gives one trace with the expected parent and child spans, and seeded sensitive values appear in none of them; CI runs layer-1 evaluations without network; one live run completes for under 10 DKK and produces a baseline; each evaluator agrees with hand labels on at least 80% of calibration cases; evaluator results for the live run are visible in the Foundry portal and contain only golden-set data; every deployment reports the custom guardrail; planted document attacks are blocked in a live run and appear as "Blocked by safety filter" in the report; normal Danish and English announcements in the golden set are not blocked; recorded blocks are handled as FR-048 in layer-1 replays; a first end-to-end test runs import, rules and research plus critic on recorded data.
- **Non-goals:** portfolio recommendation.
- **Optional:** live evaluations and the model comparison (slice 9 in [phases/phase-03-first-agents.md](phases/phase-03-first-agents.md)). The acceptance items that need a live evaluation run do not hold the phase back.

### Phase 4: Portfolio-aware assessment

- **Goal:** turn research into a policy-aware recommendation, and answer the cash and selling questions.
- **Scope:** triage agent; returns (time-weighted, money-weighted) and risk analytics (volatility, drawdown, beta, correlation) against the benchmark (FR-055, FR-056); portfolio assessor agent with `check_policy`, `get_exposure`, `get_risk`, `simulate_purchase`, `simulate_sale` tools (before and after risk and concentration); recommendation categories and downgrade rules (brd/02); report renderer for one item; shared update step (FR-085) and reuse of recent research (FR-059); `allocate <amount>` command (journey B, basic); `sell-check <holding>` command for one holding (journey C, basic).
- **FRs:** FR-009 (update step), FR-023 (sales), FR-028, FR-040, FR-043, FR-045, FR-050, FR-051, FR-055 to FR-059, FR-085.
- **Acceptance:** returns and risk measures match reference values on fixtures, and too little history gives "unavailable"; `simulate_purchase` shows a highly correlated candidate raising portfolio volatility; an attractive new-position candidate that would start above a cap is downgraded with the reason shown, and a top-up of an existing holding above a cap is not; same inputs give the same deterministic numbers; "No action" and "Insufficient evidence" reachable and tested; `allocate` always includes "do nothing yet"; `sell-check` shows weight, concentration and risk before and after a sale, can end in "No action" and never suggests buying; a second update step with nothing new stores nothing twice, and a gap longer than `rules.max_lookback_days` is named in the output; assessor tools take and return % only, and the `allocate` amount and the part to sell reach agents only as % (FR-028, NFR-015); triage precision and recall measured on a labelled set; golden set extended with triage and assessor cases and the live baseline refreshed; the end-to-end test extends through triage and assessor.
- **Non-goals:** the `run` workflow, paper log, track record.

### Phase 5: On-demand workflow and reports

- **Goal:** a dependable command for the daily portfolio check, stable through an 8 to 12 week validation period.
- **Scope:** rule-based event detection including optional technical triggers; ATR-based paper-trade stop and target; stale-portfolio warning in reports and `status`; sequential `run` workflow (architecture/context.md, ADR-0018) with persisted step state, covering the time since the last run; terminal summary and full report per run; opportunity-sleeve paper log and its report; track record: recommendations stored with price and benchmark level, scoring at 5, 20 and 60 trading days from the first market close after the recommendation, rules-only and benchmark baselines, monthly scorecard, report line and `scorecard` command (FR-074 to FR-077, ADR-0013); demo profile with synthetic portfolio and recorded responses; run status command; database backup on each day of use; privacy and cost checklist.
- **FRs:** FR-030 to FR-033, FR-035, FR-063, FR-066, FR-070 to FR-077, FR-081 to FR-083, FR-086.
- **Acceptance:** the end-to-end workflow test (architecture/test-strategy.md, scenarios 1 to 8) passes in CI on every push: import through rules, the 4 agents and the report, running again the same day, a gap between runs, provider failure as a partial run, budget-cap fallback, guardrail block shown with facts and links, recommendations scored after the clock advances, `allocate` and `sell-check`; scoring matches hand-calculated cases on known price paths and shows "too few cases" below the minimum; reports show as-of times and stale data; monthly model cap stops agent calls and falls back to a rules-only report; demo mode never touches the real database; a live evaluation run passes against the baseline before the release is tagged.
- **Non-goals:** parallel specialists, RAG, chat.

## Extension outlines

Each extension gets its own phase file and slice specs, its ADRs, settings and a threat-model update when it is started. Phases 0 to 5 do not depend on any extension.

### E1: Parallel specialist agents

- **Goal:** deeper research for high-priority items.
- **Scope outline:** orchestrator-subagent pattern with bounded spawning and batching; fundamentals, technicals, news and ETF-analysis specialists run concurrently (the technicals specialist interprets the Phase 2 indicator service and computes nothing itself); synthesis agent; partial-result policy; prompt caching (stable prefixes) and response caching (same instrument and trading day).
- **FRs:** FR-100 to FR-104.
- **Entry criteria:** validation period complete; cost headroom shown in run metrics.
- **Key risk:** model cost; limit to high-priority items.
- **Cost impact:** higher model use per researched item, partly offset by caching.

### E2: Document knowledge base and RAG

- **Goal:** grounded answers from annual reports and ETF documents; fills the Danish fundamentals gap.
- **Scope outline:** ingestion pipeline with versioning; chunking; pgvector + keyword hybrid and semantic search; citation format; long-term research memory per instrument (previous findings, so research can state what changed); retrieval, memory and injection evaluations.
- **FRs:** FR-110 to FR-114.
- **Entry criteria:** a clear list of questions the current agents cannot answer without documents.
- **Key risk:** document licensing and ingestion effort.
- **Cost impact:** small (embeddings and storage).

### E3: Conversational interface

- **Goal:** ask follow-up questions and explore ideas beyond what `run`, `allocate` and `sell-check` answer.
- **Scope outline:** chat entry point (CLI or simple web UI); routing and handoff to agents or specialists; short-term session memory and long-term user memory (preferences, past questions); context compaction (summaries, entity continuity); semantic caching for repeated questions; human-in-the-loop: the user can override or annotate a recommendation, and that feedback flows into evaluations; sources in every answer.
- **FRs:** FR-120 to FR-127.
- **Entry criteria:** Phase 5 stable; E1 preferred so handoff has specialists to route to.
- **Key risk:** scope creep into transaction recording (explicitly excluded); memory holding sensitive data (memory follows brd/09).
- **Cost impact:** moderate, per conversation; reduced by compaction and caching.

### E4: Interoperability (MCP and A2A)

- **Goal:** let other agents and tools, such as a cloud chat agent, use the research capabilities, rules and calculations safely, and let agents use external knowledge sources.
- **Scope outline:** MCP server exposing the read-only research tools (instrument data, technicals, policy check in %); MCP client for approved external knowledge sources; A2A endpoint so external agents can request research; authentication on every endpoint; same data rules as brd/09.
- **FRs:** FR-130 to FR-133.
- **Entry criteria:** Phase 5 stable.
- **Key risk:** a larger attack surface; endpoints stay read-only and authenticated.
- **Cost impact:** low when self-hosted.

### E7: Safety and quality hardening

- **Goal:** catch unsafe, misleading or manipulated output before it reaches the user.
- **Scope outline:** builds on the core guardrail (ADR-0012) and Foundry evaluators (ADR-0010). AI Red Teaming Agent in Foundry run before releases (Foundry resource in Sweden Central or France Central); guardrails extended from input and output (core) to tool call and tool response, by calling the Azure AI Content Safety Prompt Shields API from the app on tool results; Foundry safety evaluators (for example indirect attack) in live evaluations, once their price is confirmed; custom domain guardrails (for example no guaranteed-return language, no recommendation without a source, no amounts in currency in prompts); synthetic data for guardrail and evaluation tests.
- **FRs:** FR-160 to FR-162, FR-164, FR-165.
- **Entry criteria:** any time after Phase 5.
- **Key risk:** false positives blocking useful output.
- **Cost impact:** tokens per red-team run, within the evaluation allowance.

### E8: Backtesting

- **Goal:** test rules, thresholds and later the agents on past data, without fooling ourselves.
- **Scope outline:** point-in-time data access that refuses data from after the simulated decision time; rules backtest over stored history for a universe fixed at the start date; execution at the next trading day's close with fees and spread (settings); scoring with the track-record code; bias report per backtest; walk-forward check before any settings change; then agent replay only on events after each model's training cutoff, within a per-backtest budget.
- **FRs:** FR-170 to FR-175.
- **Entry criteria:** Phase 5 done and the track record running; enough stored history per market (free Copenhagen history starts at about 1 year, brd/05).
- **Key risk:** false confidence from short, biased or hindsight-selected history.
- **Cost impact:** rules backtests are free; agent replay costs about the same per event as a daily research item (brd/06), capped by a setting.

## Per-phase protocol

For each phase, the coding assistant splits the brief into slices in `docs/phases/phase-XX-<name>.md` and waits for approval. Each slice then gets a spec, plan and tasks under `specs/` (requirements by FR id, non-goals, design, contracts, data changes, security, evaluations, acceptance criteria), approved before implementation. After the last slice it adds a completion note to the phase file, stops and waits for approval before the next phase.

## Out of scope: future options

These are **out of scope** for this product. The app, agents and PostgreSQL run locally in Docker Compose, and only the model deployments are in Azure Foundry (ADR-0002, decision-log row 27). They are recorded so the design does not block them. Taking one up needs a new decision, a separate hosting budget and new requirements. Former extension numbers E5 and E6 are not reused.

- **Hosting the agents in Azure (formerly E5).** Only relevant if the app must run without the user's computer, for example from a phone. It would cover:
    - infrastructure as code (Bicep or Terraform);
    - Azure Container Apps or Foundry Hosted Agents, and managed PostgreSQL;
    - Key Vault, with a managed identity added to the credential chain (ADR-0015);
    - RBAC with a separate identity per agent, and network boundaries.
  With agents in Foundry Agent Service, guardrails could also check tool calls and tool responses natively. The local design covers this with marked documents (ADR-0012) and the Content Safety call in E7.
- **Release management and observability (formerly E6).** Only relevant once there is a hosted system to change safely. It would cover:
    - development, test, acceptance and production environments;
    - blue/green or canary releases with automated rollback;
    - Foundry tracing, dashboards and alerts.
  Quality drift is already caught locally by the monthly live evaluation (ADR-0010) and the track record (ADR-0013).
- **Human review in Foundry (formerly in E7, FR-163).** A portal queue where people rate sampled outputs, and the ratings feed the evaluation baseline. Only relevant with several reviewers; as a single user, the maintainer already hand-labels the judge calibration cases (ADR-0010) and reads every report.

