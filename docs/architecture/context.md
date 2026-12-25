# Architecture: context and components

## Runtime

Everything runs on the user's own host except the models, which are Microsoft Foundry deployments on a resource in an EU region. The app runs on the host and signs in to Foundry with `az login`; Docker Compose runs PostgreSQL, and an app image that has no Azure identity (ADR-0019). By default, prompts may be processed outside the EU. See ADR-0002, ADR-0017 and ADR-0019.

```mermaid
flowchart LR
  subgraph Local["User host, self-hosted (PostgreSQL in Docker Compose)"]
    CLI[CLI] --> APP[Application use cases]
    CLI --> ORCH[Orchestration: research workflow]
    APP --> DOM[Domain: portfolio, policy, recommendations]
    ORCH --> APP
    ORCH --> AG[Agents: triage, research, critic, assessor]
    AG --> TOOLS[Read-only tools]
    TOOLS --> APP
    APP --> INFRA[Infrastructure adapters]
    INFRA --> PG[(PostgreSQL)]
    IMP[/Broker exports folder/] --> APP
    APP --> RPT[/Local reports/]
  end
  AG -- prompts --> FOUNDRY[Microsoft Foundry models]
  INFRA --> PRICES[Price providers]
  INFRA --> FX[Frankfurter FX]
  INFRA --> SEC[SEC EDGAR]
  INFRA --> NASDAQ[Nasdaq Nordic RSS]
  INFRA --> NEWS[News provider]
  GH[GitHub Actions] -. tests and image build .-> Local
```

## The `run` workflow (sequential)

The user starts every run; nothing runs in the background (ADR-0018). Steps 1 to 3 are the update step that `allocate` and `sell-check` also start with (FR-085). It is built as `application/update/update_step.py`, which `import` runs today (spec 037), without the backup, the snapshot warning and the triggers: files, instruments, market data, then filings, announcements and news (`evidence_update.py`), each kind with its own failure boundary. The period of each source and the order (holdings first) are rules in `domain/evidence/update.py`.

1. **Load**: effective settings; back up the database if this is the first update of the day; import new broker files; warn if the portfolio snapshot is older than the configured age.
2. **Gather**: EOD prices, FX, filings, announcements and news for holdings + watchlist since the last update.
3. **Validate freshness**: mark stale data and gaps; stale instruments cannot get "Consider buying".
4. **Detect** (rules): price moves on every trading day since the last run, drops from basis, new filings/announcements, policy breaches.
5. **Triage agent**: pick up to N items worth research.
6. **Research agent** per item, then **critic agent** (at most `policy.max_critic_rounds` send-backs, one by default).
7. **Portfolio assessor** per item, using deterministic policy tools.
8. **Report**: update paper log and track record; write the full report; print a summary in the terminal.

Each step persists its state, so an interrupted run continues where it stopped and each event is handled once (FR-086).

## Package layout (clean architecture, one repo)

```text
agentic-investment-research/
├── CLAUDE.md                      # repo-wide rules for the coding assistant
├── .claude/                       # rules, skills and agents for the coding assistant
├── .specify/                      # spec-kit templates, scripts and constitution
├── docs/                          # this documentation
├── specs/                         # spec, plan and tasks per slice
├── src/agentic_investment_research/
│   ├── domain/                    # pure Python, grouped by feature area
│   │   ├── portfolio/             # broker exports, instruments, ledger, reconciliation
│   │   ├── market/                # prices and FX rules, price routing, technicals, market structure and zones
│   │   ├── evidence/              # filings, announcements and news, evidence status, update date rules
│   │   ├── performance/           # conversion, valuation, income, returns, risk
│   │   ├── policy/                # investment policy, sale simulation, recommendation categories (`recommendation.py`, spec 039)
│   │   ├── research/              # research.py (trigger, reasons, the three ends), research_checks.py (the checks and `end_state`) and written_figures.py (numbers, dates and units as written), spec 027; critic loop and item results
│   │   └── allowlist.py, documents.py, model_calls.py   # what a prompt or tool result may contain (brd/09), marked and escaped documents (spec 026), model outcomes and cost
│   ├── application/               # use cases and ports, grouped by feature area
│   │   ├── update/                # import and the shared update step
│   │   ├── portfolio/             # instruments, positions
│   │   ├── market/                # prices, FX, histories, structure and the market data update
│   │   ├── evidence/              # filings, announcements, news and their status
│   │   ├── performance/           # valuation, returns, risk
│   │   ├── policy/                # policy evaluation and simulation
│   │   ├── status/                # what `status` shows
│   │   ├── research/              # research_tools.py (the six read-only tools and their one entry), research_reader.py (their read port), spec 026; research_trigger.py (trigger and prompt payload) and research_tool_evidence.py (the evidence of one call), spec 027
│   │   ├── assessor/              # assessor_tools.py (the five percent-only portfolio tools and their one entry) and assessor_results.py (their serializers), spec 036; assessment_context.py (the assessor's input) and assessor_evidence.py (what its figures may rest on), spec 039
│   │   ├── models/                # model calls, spans, Foundry setup
│   │   ├── settings/              # settings models, loaded settings, broker mapping model
│   │   └── clock.py, database.py, health.py, log_fields.py, progress.py, transport.py, *_tool_names.py
│   ├── agents/
│   │   ├── triage/                # agent.py, instructions.md, schema.py (CLAUDE.md only where needed, from Phase 3)
│   │   ├── research/              # agent.py, instructions.md, instructions.py, schema.py (spec 027); schema_contract.py beside it makes any agent schema strict
│   │   ├── critic/                # agent.py, instructions.md, instructions.py, schema.py (spec 029)
│   │   └── portfolio_assessor/    # agent.py, instructions.md, instructions.py, schema.py, checks.py (spec 039)
│   ├── orchestration/research_run/ # framework.py (the workflow engine, the only file that imports it, ADR-0022), steps.py (the steps and the end of an item) and run.py (`ResearchRun`), spec 029
│   ├── infrastructure/
│   │   ├── brokers/
│   │   │   ├── mapping_importer/  # generic: reads any export through its mapping file
│   │   │   └── adapters/          # code only for formats a mapping cannot describe
│   │   ├── market_data/           # twelvedata, eodhd, massive, ... (registry.py lists them once)
│   │   ├── filings/               # registry.py (adapters and their address areas), sec_edgar.py (data.sec.gov and www.sec.gov), (spec 024)
│   │   ├── feeds/                 # registry.py (provider addresses, key parameter, adapters), safe_xml.py (no DOCTYPE or entity), common.py (plain text, hash, limits), nasdaq_nordic_rss.py (exchange notices, Copenhagen), finnhub.py (company news) (spec 025)
│   │   ├── plain_text.py          # HTML to text, shared by filings and feeds (moved here in spec 025)
│   │   ├── fx/
│   │   ├── database/              # SQLAlchemy models, Alembic migrations
│   │   ├── models/                # Foundry Responses client, Entra credential chain, cost tracking
│   │   └── telemetry/             # JSON logs and OpenTelemetry traces, known fields only
│   └── interfaces/cli/
├── tests/{unit,contract,integration,evaluations,fixtures,support}/   # unit/ and integration/ are grouped by the same feature areas as domain and application, plus interfaces, platform and tooling; support/ holds shared fakes and helpers
├── evaluation_datasets/
├── config/                        # settings with defaults (brd/08-configuration.md), brokers/ (mapping files, nordnet.yaml first), profiles/, local/ (git-ignored)
├── data/                          # git-ignored: imports (with processed/ and failed/), reports, backups
├── infra/foundry/                 # Bicep template + az CLI wrapper (setup.py: render, apply, check) for the Foundry setup, run manually by the maintainer (FR-099, spec 022); its pure parts are application/models/foundry_setup.py
├── docker-compose.yml
└── .github/workflows/ci.yml
```

Dependency rule: `domain` imports nothing from other layers; `application` depends on `domain` and ports; `agents` depend on `application` ports (tools); `infrastructure` implements ports; `interfaces` wires everything.

Decided in `specs/001-developer-tooling-ci/spec.md`:

- `application` uses no Agent Framework, Foundry, model, database or HTTP packages, like `domain`. It may use Pydantic; `domain` may not.
- Only `interfaces/composition.py` imports `infrastructure`. It creates the real objects and connects them (enforced from slice 2).
- No modules sit beside the six layers, such as `common.py`. Shared business models go in `domain`.

Arrows mean "may import" and crosses mean "must not import"; any other import between layers is forbidden.

```mermaid
flowchart TD
  INT[interfaces]
  ORCH[orchestration]
  AG[agents]
  INF[infrastructure]
  APP["application<br/>(use cases and ports)"]
  DOM[domain]
  PYD[/Pydantic/]
  SDK[/"Agent Framework, Foundry, model,<br/>database and HTTP packages"/]

  INT --> ORCH
  INT --> AG
  INT -- "composition.py only" --> INF
  INT --> APP
  INT --> DOM
  AG --> APP
  INF --> APP
  APP --> DOM

  ORCH --> AG
  ORCH --> APP
  ORCH --> DOM
  AG --> DOM
  INF --> DOM
  AG x-- "no imports either way" --x INF
  DOM -- "not allowed" --x PYD
  APP -- "not allowed" --x SDK
  DOM -- "not allowed" --x SDK
```

## Technology

| Concern | Choice |
| --- | --- |
| Language | Python 3.13, `uv` for dependencies (ADR-0016) |
| Agents | Microsoft Agent Framework (Python, 1.0 GA since April 2026; orchestration patterns 1.0 since July 2026) |
| Models | Microsoft Foundry deployments (see 06-model-selection); Responses API with strict structured outputs (ADR-0014); Entra ID sign-in, key access off (ADR-0015) |
| Database | PostgreSQL 16 in Docker; pgvector only when RAG arrives |
| Settings | Pydantic models and a small loader over `config/*.yaml`, `.env` and environment variables; profiles dev, test, demo, prod |
| Tracing | OpenTelemetry; local collector or console exporter |
| Indicators | pandas/numpy behind an interface (own code or a maintained library) |
| CI | GitHub Actions: ruff, mypy, pytest, contract tests, recorded evaluations, Docker build |
