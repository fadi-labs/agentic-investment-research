# Implementation Plan: Policy checks and purchase simulation

**Branch**: `feat/spec-019-policy-purchase-simulation` | **Date**: 2026-12-16 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/019-policy-purchase-simulation/spec.md`

## Summary

Add deterministic, read-only policy evaluation and purchase simulation on top of the rebuilt positions and valuation from specs 015 and 016. An immutable policy value is assembled from effective settings; pure domain functions calculate cap and review results and complete before/after simulations. The application reads only stored valuation, lot, history, and split inputs, calculates freshness, and adds policy results to terminal `status` and its local Markdown `status --report` output. The existing Nordnet synthetic demo is extended to cover the slice; no database schema, setting key, provider call, model call, or trade-facing command is added. Shipped market defaults are narrowed to the configured research markets.

## Technical Context

**Language/Version**: Python 3.13; `uv`

**Primary Dependencies**: Existing dependencies only: Pydantic 2 at settings and CLI boundaries, SQLAlchemy 2 Core and psycopg 3 for read-only PostgreSQL access, `exchange_calendars` through the existing calendar port, pytest and Hypothesis. No new dependency.

**Storage**: PostgreSQL 16 is read only for these calculations. Reuse ledger, valuation, stored price history, and split-list tables. No migration, policy-result table, or persisted simulation.

**Testing**: pytest. Test-first unit cases for arithmetic, `limit_scope`, review basis, FX, split/history completeness, stale dependencies, missing data, and no-write/privacy guarantees; Hypothesis invariants for at least 200 generated portfolios; integration tests against the throwaway PostgreSQL database and synthetic demo; exact CLI/status assertions.

**Target Platform**: Windows 11 locally; `ubuntu-24.04` in CI.

**Project Type**: Single-package, layered Python CLI application.

**Performance Goals**: No numeric latency target is specified. Keep status reads bounded and batched by data kind, reuse the existing account rebuild and valuation, and process only held instruments plus the selected candidate and the history windows needed for recent-high checks.

**Constraints**:

- All financial calculations are pure domain code on `Decimal`, using the established 34-significant-digit working context and no display rounding in comparisons.
- The domain receives policy, valuation, rebuild, and history evidence as values; it never reads settings, storage, clocks, or environment variables.
- Evaluation and simulation are read-only: no table writes, provider requests, model calls, cash checks, order or recommendation creation.
- Keep missing values unavailable, retain incomplete coverage, and mark only results dependent on stale inputs.
- Logs and traces contain counts and reason codes only, not identifiers or financial values.
- Output order is stable regardless of storage/input order. Terminal and Markdown display use two-decimal half-even percentages.

**Scale/Scope**: One installation's currently configured single broker/account, current portfolio, and one candidate. Recent-high windows run from the earliest current open-lot entry through the valuation price's as-of date. The synthetic demo has eight held Nordnet instruments and two unheld candidates; property tests use at least 200 generated portfolios. Other listings remain separate in this slice.

## Constitution Check

*GATE: passed before Phase 0 research and again after Phase 1 design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. Caps, weights, review drops, FX-sensitive simulation arithmetic, and status decisions stay in pure domain code using exact decimals. |
| II. Tested behaviour | Pass. Each acceptance scenario maps to automated tests; high-risk arithmetic, freshness, privacy, and read-only behaviour are test-first, with independently hand-calculated references and property tests. |
| III. Private by default | Pass. All fixtures are synthetic. Sensitive values may appear only in the local status output; logs and traces carry counts and reason codes only. No model input is introduced. |
| IV. Configuration over constants | Pass. All policy values and the settings hash/version come from effective settings and are passed as an immutable value. No new business setting is introduced. |
| V. Layered modular monolith | Pass. Pure values/functions in `domain`; orchestration and freshness in `application`; stored-row reads in `infrastructure`; wiring and terminal formatting in `interfaces`. No inward layer imports. |
| VI. Evidence with provenance | Pass. Results retain dates, price/rate sources, stale dependencies, history/split provenance, coverage, settings hash/version, and stable unavailable reasons. |
| VII. Untrusted input, read-only tools | Pass. No retrieved content, model call, agent tool, or write path is added. Stored history is treated as data, and simulation cannot execute an order. |
| VIII. Bounded and idempotent | Pass. No external calls or persistent run; identical inputs produce the same ordered results. |
| IX. One slice at a time | Pass. No sale simulation, allocation, recommendation, agent serializer, cross-listing aggregation, or risk analytics. |

ADR-0001 and ADR-0005 are followed. No accepted ADR is contradicted. No complexity exception is required.

## Design

### Decisions

1. **Compute on demand; store nothing.** Extend the current status read path and use case. Do not add a migration or policy-history table.
2. **Take one immutable settings snapshot.** Convert the existing `PolicySettings` and effective settings hash/version to an `InvestmentPolicy`; keep research-only settings outside it.
3. **Reuse spec 016's valuation and spec 015's rebuild.** Feed exact valued weights, coverage, current price/rate provenance, average cost, and open lots into the policy path. Reuse the rebuild rather than rebuilding once per status section.
4. **Reuse spec 013's split-aware history logic.** Read stored bars and the newest split list for the one valid provider series, use the existing split adjustment function and market calendar sessions, and never fetch or mix sources.
5. **Keep simulation as a capability, not a command.** The domain/application API accepts one resolved candidate and a positive base-currency amount; this slice adds no `allocate`, order, agent tool, or new CLI command.
6. **Keep results complete and explainable.** Return one cap and one review result per held instrument, the aggregate opportunity result where applicable, and full before/after evaluations. Preserve unavailable values, incomplete coverage, exact statuses, and input provenance.
7. **Extend the existing demo only.** Add the four specified held instruments, candidate reference data and recorded market history in the Nordnet demo. Keep the examplebroker fixture and its planted reconciliation difference unchanged.

### Components

| File or area | Responsibility |
| --- | --- |
| `domain/investment_policy.py` (new) | Frozen `InvestmentPolicy`, `PolicyResult`, `PolicyEvaluation`, `PurchaseSimulation` and evidence values; exact cap/review evaluation and purchase-simulation functions. Reuse domain `Decimal` contexts, `Identity`, `PositionState`, `Lot`, `Valuation`, `PriceUsed`, `RateUsed`, and split-adjustment values. |
| `application/policy.py` (new) | Build policy values from settings, assemble domain inputs from the shared rebuild/valuation and stored history, calculate freshness in the application, validate the simulation amount/currency boundary, and return a `PolicyStatus`/“to fix” projection. |
| `application/valuation.py`, `application/price_history.py`, `application/positions.py`, `application/status.py` | Expose the valuation, stored history/split evidence, and shared rebuild inputs needed by policy; add the policy section to `StatusReport` without duplicating rebuild work. Preserve existing behavior of other sections. |
| `infrastructure/database/policy.py` (new) | Read-only access to required source-specific bars, history-state/source metadata, newest split lists/events, and stored candidate price evidence for held positions and candidates. Reuse existing market-data and price-history table conventions. No writes or provider access. |
| `interfaces/composition.py` | Wire the policy reader and policy use case into `read_status` and the in-memory simulation capability, reusing existing settings hash and frozen clock/calendar setup. |
| `interfaces/cli/main.py`, `interfaces/cli/formatting.py`, `interfaces/cli/status_markdown.py` | Render deterministic terminal and `status --report` current-policy sections, stale/incomplete/unavailable details, basis dates, settings hash/version, and “to fix” entries; no recommendation language. Generated research reports remain unchanged. |
| `config/profiles/demo.yaml` and `tests/fixtures/synthetic/demo/` | Add the specified synthetic overrides, exports, recorded prices/history/splits and README mapping every case to expected results. Do not alter examplebroker samples. |
| `config/markets.yaml`, settings/default tests | Ship research markets XCSE/XNAS, tracked-only XETR, and null benchmarks only for XCSE/XNAS; preserve local override behavior. |
| `docs/architecture/domain-model.md`, `docs/guide/investment-settings.md`, `docs/guide/reference.md`, `docs/guide/importing.md` | Document the active policy value/result/evaluation/simulation, terminal and Markdown status behavior, and shipped market defaults without changing policy defaults or settings keys. |

### Test design

| Test area | Coverage |
| --- | --- |
| `tests/unit/test_investment_policy_reference.py` | Reference portfolio R, candidates C/P and foreign holding F against hand-worked expected decimals; each cap, null broad cap, both `limit_scope` values, exact cap/review boundaries, basis selection, and status/severity. |
| `tests/unit/test_investment_policy_history.py` | Earliest open-lot entry, top-up does not move entry, closed/reopened lots, current price included, split adjustment, complete session coverage, selected provider only, all unavailable reasons. |
| `tests/unit/test_purchase_simulation.py` | New position, top-up, foreign-currency average-cost formulas, empty portfolio, missing candidate inputs, stale FX/price dependencies, complete before/after sets, no input mutation. |
| `tests/unit/test_purchase_simulation_property.py` | At least 200 generated portfolios for value conservation, weight sum tolerance, unchanged non-candidate values, deterministic order/results, and `limit_scope` independence of review results. |
| `tests/unit/test_policy_status.py`, `tests/unit/test_policy_privacy.py` | Status projection/rendering for fresh, stale, incomplete, unavailable and empty data; stable display order and percentages; seeded sensitive values absent from logs/traces. |
| `tests/unit/test_policy_status_markdown.py` | Markdown policy section for populated, stale, unavailable, incomplete and empty evaluations; settings provenance, escaping, deterministic formatting, and no generated research-report changes. |
| Settings/market tests | `tests/unit/test_settings.py`, `tests/unit/test_settings_loader.py`, `tests/unit/test_instruments_use_case.py`, and `tests/integration/test_instruments.py` verify exact shipped research/tracked-only market lists and benchmark map, local override behavior, and updated market-status expectations. |
| `tests/integration/test_policy.py` | Read-only policy reader on throwaway PostgreSQL; imported extended Nordnet demo, fresh and stale status/simulation, settings overrides, empty database, and examplebroker unchanged. |
| Existing settings/status/demo tests | Update expectations required for the expanded Nordnet demo, the Markdown policy section, and shipped market defaults; verify no policy setting/version change and no regression to existing status sections or telemetry schema. |

All expected fixture values come from the spec's independent calculations, not from the implementation. Tests use synthetic data, frozen clocks, recorded provider responses, and the project's throwaway database fixtures.

### Documentation and contracts

The terminal `status` CLI and its separate local `status --report` Markdown document are the user-facing interfaces changed; [contracts/status.md](contracts/status.md) defines the policy projection. Generated research reports remain out of scope. Shipped market defaults change as specified in REQ-026 while the settings schema and local override contract remain unchanged. No public HTTP API, new command, policy setting key, or external agent contract is added. The simulation remains an application capability for a later consumer.

## Project Structure

### Documentation (this feature)

```text
specs/019-policy-purchase-simulation/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── status.md
├── checklists/
│   └── requirements.md
└── tasks.md              # /speckit-tasks; not created by this command
```

### Source Code (repository root)

```text
src/agentic_investment_research/
├── domain/
│   └── investment_policy.py
├── application/
│   ├── policy.py
│   ├── valuation.py
│   ├── positions.py
│   └── status.py
├── infrastructure/database/
│   └── policy.py
└── interfaces/
    ├── composition.py
    └── cli/{main.py,formatting.py,status_markdown.py}

config/{markets.yaml,profiles/demo.yaml}
tests/
├── unit/
│   ├── test_investment_policy_reference.py
│   ├── test_investment_policy_history.py
│   ├── test_purchase_simulation.py
│   ├── test_purchase_simulation_property.py
│   ├── test_policy_status.py
│   └── test_policy_privacy.py
├── integration/test_policy.py
└── fixtures/synthetic/
    ├── policy/
    └── demo/

docs/architecture/domain-model.md
docs/guide/{how-it-works.md,importing.md,investment-settings.md,reference.md}
```

**Structure Decision**: Follow the existing six-layer single-package layout. Financial rules and immutable result types are in `domain`; stored evidence assembly/freshness are in `application`; SQL reads are isolated in `infrastructure`; composition and terminal output stay in `interfaces`. No module sits beside the existing layers.

## Complexity Tracking

No constitution violations.
