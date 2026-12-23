# Implementation Plan: Risk measures and sale simulation

**Branch**: `feat/spec-035-risk-sale-simulation` | **Date**: 2026-12-23 | **Spec**: [spec.md](spec.md)

## Summary

Pure risk arithmetic in `domain`, one use case that reads stored closes, rates and split lists, a `risk` section in `status`, a sale simulation that re-evaluates the policy on changed inputs, and a before/after effect for purchases and sales. Choices and findings: [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13
**Primary Dependencies**: none new
**Storage**: PostgreSQL, read only for this slice; no migration (FX history uses the existing tables)
**Testing**: pytest, with property tests as in spec 034
**Target Platform**: local CLI
**Project Type**: CLI, layered monolith
**Performance Goals**: `status` stays interactive with 40 holdings and about 260 sessions
**Constraints**: deterministic Decimal; no request from `status` or a simulation; counts and reason codes only in logs
**Scale/Scope**: about 20 to 25 tasks

## Constitution Check

| Principle | How | Before | After design |
| --- | --- | --- | --- |
| I Deterministic finance | `domain/risk.py`, `domain/sale_simulation.py` | pass | pass |
| II Tested behaviour | test-first for every measure, alignment, conversion, sale and privacy | pass | pass |
| III Private by default | synthetic fixtures; logs hold counts; nothing to models | pass | pass |
| IV Configuration | existing settings; √252 is a named convention | pass | pass |
| V Layers | domain pure; composition only builds | pass | pass |
| VI Provenance | dates, counts, stale and left-out marks | pass | pass |
| VII Untrusted input, read-only | simulations read only | pass | pass |
| VIII Bounded, idempotent | only the FX history grows, with existing limits | pass | pass |
| IX One slice | no tools, commands or categories | pass | pass |

No violations. No ADR conflicts and no new ADR.

## Project Structure

```text
specs/035-risk-sale-simulation/  plan, research, data-model, quickstart, contracts/{status,simulation}.md

src/agentic_investment_research/
├── domain/
│   ├── risk.py               # new: series, alignment, measures, coverage, trade effect
│   ├── sale_simulation.py    # new: changed inputs, then evaluate_policy
│   └── valuation.py          # concentration_after_trade
├── application/
│   ├── split_lists.py        # new: moved from returns.py, shared
│   ├── risk.py               # new: stored data to series; RiskStatus
│   ├── simulation.py         # new: the two simulation use cases
│   ├── policy.py             # policy_inputs, moved from status_report.py
│   ├── returns.py            # uses split_lists
│   ├── fx_history.py         # start covers the risk window
│   ├── status.py, status_report.py   # risk section
│   └── log_fields.py         # risk_computed
└── interfaces/
    ├── composition.py        # build and call
    └── cli/                  # render/risk.py, formatting.py, status_markdown.py

tests/unit/         test_risk_*.py, test_sale_simulation.py, test_simulation_use_case.py
tests/integration/  test_risk.py, test_policy.py
```

**Structure Decision**: the existing layout; new modules only where the subject is new.

## Build order

1. Refactors with unchanged behaviour: `split_lists`, `policy_inputs`, `concentration_after_trade`.
2. Risk domain (US1, US2), then the use case and FX history.
3. `status` and report section (US5).
4. Sale simulation (US3), then the trade effect for both (US4).
5. Documents.

## Documents to update

`docs/guide/reference.md` (status table, limitations, `analytics` row), `how-it-works.md`, `investment-settings.md` if it says sales are not simulated, `docs/architecture/domain-model.md`, `config/README.md` and `docs/brd/08-configuration.md` (what the two settings count), a `decision-log.md` row (partial portfolio risk with the weight left out; a short history is used), the root README if it lists what `status` shows, and the phase file.

## Risks

- A stored history shorter than the window gives fewer than 252 returns. So does a calculation across exchanges with different holidays, whatever is stored, because each series is cut to its window (research R3). The count is always shown. With `min_history_days` equal to `risk_window_days`, such a calculation is always `insufficient_history`.
- A single missing session makes a holding unavailable. That matches the recent-high review; if free data proves gappy, it is a later spec change.
