# Architecture: context and components

## Runtime

Everything runs on the user's own host in Docker Compose except the models, which are Microsoft Foundry deployments on a resource in an EU region. By default, prompts may be processed outside the EU. See ADR-0002 and ADR-0017.

```mermaid
flowchart LR
  subgraph Local["User host, self-hosted (Docker Compose)"]
    CLI[CLI / scheduler] --> APP[Application use cases]
    CLI --> ORCH[Orchestration: daily research workflow]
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
  INFRA --> SMTP[Email SMTP]
  GH[GitHub Actions] -. tests and image build .-> Local
```

## Daily workflow (sequential)

1. **Load**: effective settings and latest portfolio snapshot and ledger; warn if the snapshot is older than the configured age.
2. **Gather**: EOD prices, FX, filings, announcements, news for holdings + watchlist.
3. **Validate freshness**: mark stale data; stale instruments cannot get "Consider buying".
4. **Detect** (rules): price moves, drops from basis, new filings/announcements, policy breaches.
5. **Triage agent**: pick up to N items worth research.
6. **Research agent** per item, then **critic agent** (at most one send-back).
7. **Portfolio assessor** per item, using deterministic policy tools.
8. **Report**: build digest and full report; update paper log.
9. **Notify**: digest; immediate alert for big holding events; idempotency keys per run date and event.

Each step persists its state so a retried or catch-up run resumes and never duplicates notifications.

## Package layout (clean architecture, one repo)

```text
agentic-investment-research/
├── CLAUDE.md                      # repo-wide rules for the coding assistant
├── .claude/                       # rules, skills and agents for the coding assistant
├── .specify/                      # spec-kit templates, scripts and constitution
├── docs/                          # this documentation
├── specs/                         # spec, plan and tasks per slice
├── src/agentic_investment_research/
│   ├── domain/                    # pure Python: instruments, portfolio, policy, recommendations
│   ├── application/               # use cases: import, allocate_cash, report, analytics, score_track_record
│   ├── agents/
│   │   ├── triage/                # agent.py, instructions.md, schema.py (CLAUDE.md only where needed, from Phase 3)
│   │   ├── research/
│   │   ├── critic/
│   │   └── portfolio_assessor/
│   ├── orchestration/daily_research/
│   ├── infrastructure/
│   │   ├── brokers/
│   │   │   ├── mapping_importer/  # generic: reads any export through its mapping file
│   │   │   └── adapters/          # code only for formats a mapping cannot describe
│   │   ├── market_data/           # twelvedata, eodhd, ...
│   │   ├── fx/ filings/ announcements/ news/
│   │   ├── database/              # SQLAlchemy models, Alembic migrations
│   │   ├── models/                # Foundry Responses client, Entra credential chain, cost tracking
│   │   ├── telemetry/             # JSON logs and OpenTelemetry traces, known fields only
│   │   └── notifications/email/
│   └── interfaces/cli/
├── tests/{unit,contract,integration,evaluations,fixtures}/
├── evaluation_datasets/
├── config/                        # settings with defaults (brd/08-configuration.md), brokers/ (mapping files, nordnet.yaml first), profiles/, local/ (git-ignored)
├── data/                          # git-ignored: imports (with processed/ and failed/), reports, backups
├── infra/foundry/                 # Bicep template + az CLI wrapper for the Foundry setup, run manually (FR-099)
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
| Scheduling | APScheduler inside the app container, with catch-up on start; times from `config/schedule.yaml` |
| Settings | Pydantic models and a small loader over `config/*.yaml`, `.env` and environment variables; profiles dev, test, demo, prod |
| Email | SMTP with any user-supplied provider, behind a `Notifier` port |
| Tracing | OpenTelemetry; local collector or console exporter |
| Indicators | pandas/numpy behind an interface (own code or a maintained library) |
| CI | GitHub Actions: ruff, mypy, pytest, contract tests, recorded evaluations, Docker build |
