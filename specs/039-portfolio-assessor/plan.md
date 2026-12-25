# Implementation Plan: Portfolio assessor and item report

**Branch**: `feat/spec-039-portfolio-assessor` | **Date**: 2026-12-25 | **Spec**: [spec.md](spec.md)

## Summary

Add the fourth agent after an accepted critique. It gets the research result and a percent-only portfolio summary, may call the five assessor tools, and answers in a strict `Assessment`. Code checks its figures and policy results, and one domain function decides the final category. A renderer turns one item result into report lines. Decisions: [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv`

**Primary Dependencies**: Pydantic; Agent Framework (model client and workflow engine only, ADR-0021). No new dependency.

**Storage**: PostgreSQL, read only; no migration

**Testing**: pytest; recorded and scripted model answers; a throwaway database for the end-to-end test

**Target Platform**: the maintainer's machine (CLI), CI on Linux

**Project Type**: CLI, layered modular monolith

**Performance Goals**: none beyond the agent's time limit

**Constraints**: no size or identity to a model, log or span; no figure from a model; no live call in tests

**Scale/Scope**: one assessor run per accepted item

## Constitution Check

Checked before research and again after design: **pass**, no violations.

| Principle | How |
| --- | --- |
| I Deterministic finance | Policy results, sizes and categories are domain code; model figures are checked against evidence |
| II Tested behaviour | Category rules, figure and policy checks, prompt contents and log fields are test-first |
| III Private by default | Input built from the allowlisted tools; synthetic fixtures; seeded-value tests |
| IV Configuration | `models.agents.portfolio_assessor`, `policy.*`, `reports.disclaimer`; no new business value |
| V Layering | Rule in `domain`, context in `application`, agent in `agents`, sequencing in `orchestration`, lines in `interfaces` |
| VI Provenance | Claims keep source and as-of; missing and stale inputs give "Insufficient evidence" |
| VII Untrusted input, read-only | Research result passed as marked evidence; tools read only |
| VIII Bounded | The agent's tool, time, token and cost limits; no retry or repair |
| IX One slice | No command, storage, triage or report file |

ADR-0010's golden-set size is replaced by ADR-0025; no other accepted ADR is affected. ADR-0004's "only for rule-triggered items" is not touched: this slice adds no trigger path.

## Project Structure

### Documentation

```text
specs/039-portfolio-assessor/
├── spec.md, plan.md, research.md, data-model.md, quickstart.md
├── contracts/  assessment.md, category-rules.md, workflow-report.md
└── tasks.md    (next: /speckit-tasks)
```

### Source Code

```text
src/agentic_investment_research/
├── domain/policy/recommendation.py                  new
├── domain/research/{item_results,research,research_checks}.py
├── agents/portfolio_assessor/                       new: agent, schema, instructions(.md)
├── application/assessor/assessment_context.py       new
├── application/assessor/assessor_evidence.py        new
├── application/research/critic_input.py             public escaping of the result
├── application/{log_fields,models/spans,models/traced}.py
├── application/settings/settings.py                 version 26
├── orchestration/research_run/{steps,framework,run}.py
├── interfaces/composition.py                        builds only
└── interfaces/cli/render/item_report.py             new
config/logging.yaml
evaluation_datasets/golden/                          assessor answers and new cases
tests/{unit,evaluations,integration,support}/
```

**Structure Decision**: the existing layers; no new package besides `agents/portfolio_assessor/`.

## Build order

1. Category rules (domain).
2. Schema, instructions, evidence walker and checks.
3. Context reader and agent loop.
4. Workflow step, item results, logging fields.
5. Renderer.
6. Golden set and end-to-end test.
7. Documents.

## Documents the build must update

- `docs/architecture/`: `agents.md` (assessor section; in the diagram only accepted research reaches the assessor), `test-strategy.md`, `recordings.md` if it lists the answer forms, `domain-model.md` if it names item results.
- `docs/brd/`: `02-investment-policy.md` (a fired rule raises to "Review"; stale inputs), `06-model-selection.md` (research R12), `08-configuration.md` (log fields, settings version), `09-data-sent-to-models.md` (the research result passed to the assessor), `decision-log.md`.
- `config/README.md`; `README.md`, `docs/assets/` and `docs/guide/` where they say the assessor is not built; the phase file.

## Risks

- **Strict figure checks may end many items.** The assessor writes prose over percentages. It is only measured live in slice 9 (roadmap note on NFR-052); the instructions tell it to add no figure.
- **Golden set size.** Spec 031 says 20 to 30 cases; this slice raises the limit to 40.

## Complexity Tracking

None.
