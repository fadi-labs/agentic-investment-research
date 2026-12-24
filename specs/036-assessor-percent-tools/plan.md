# Implementation Plan: Assessor tools in percent

**Branch**: `feat/spec-036-assessor-percent-tools` | **Date**: 2026-12-24 | **Spec**: [spec.md](spec.md)

**Input**: `specs/036-assessor-percent-tools/spec.md` (Approved)

## Summary

Add a second tool set, `AssessorTools`, beside the research tools. Each call checks strict arguments, reads stored data through the existing policy, valuation, risk and simulation services, turns the domain results into percentages, and passes the one allowlist as its last step. Decisions: [research.md](research.md). Shapes: [data-model.md](data-model.md) and [contracts/assessor-tools.md](contracts/assessor-tools.md).

## Technical Context

**Language/Version**: Python 3.13, `uv`
**Primary Dependencies**: Pydantic (arguments), existing domain and application services. No new package
**Storage**: PostgreSQL, read only. No migration
**Testing**: pytest; unit tests with in-memory ports, store-backed tests in `tests/integration`
**Target Platform**: the existing CLI app; no new command
**Project Type**: modular monolith (ADR-0001)
**Performance Goals**: none set. Each call rebuilds the portfolio from stored rows, as a simulation does today
**Constraints**: no provider, model or network call; no write; no size in or out
**Scale/Scope**: one user, tens of holdings

## Constitution Check

| Principle | Result |
| --- | --- |
| I Deterministic finance | Pass. All conversion and figures are `Decimal` code; no new rule or measure |
| II Tested behaviour | Pass. Allowlist, narrowing, conversion, seeded values and read-only are test-first |
| III Private by default | Pass with one accepted limit, research R7. Synthetic fixtures only |
| IV Configuration over constants | Pass. One new result-size setting (R9) |
| V Layered monolith | Pass. New code is in `application`; wiring in `interfaces/composition.py` |
| VI Provenance | Pass. As-of dates and stale or unavailable marks on every figure |
| VII Read-only tools | Pass. An import contract forbids writing and fetching modules |
| VIII Bounded | Pass. Results are limited; no external call |
| IX One slice | Pass. No assessor, command, span wrapper or update step |

Re-checked after design: unchanged.

## Project Structure

### Documentation (this feature)

```text
specs/036-assessor-percent-tools/
├── plan.md, research.md, data-model.md, quickstart.md
├── contracts/assessor-tools.md
└── tasks.md          # /speckit-tasks
```

### Source Code

```text
src/agentic_investment_research/
├── domain/allowlist.py                  # new fields and narrowing paths
├── application/
│   ├── assessor_tools.py                # new: definitions, arguments, call(), errors
│   ├── assessor_results.py              # new: domain results to percent payloads
│   ├── assessor_tool_names.py           # new: the five names, once
│   ├── simulation.py                    # make the input assembly public
│   ├── log_fields.py                    # the new event and tool names
│   └── settings_models.py               # research_tools.max_holdings
└── interfaces/composition.py            # make_assessor_tools
config/            # the new setting
pyproject.toml     # import contract for the new modules
tests/unit/        # test_assessor_arguments.py, test_assessor_results.py, test_allowlist.py
tests/integration/ # test_assessor_tools.py, test_assessor_tools_privacy.py
```

**Structure Decision**: the single existing package. The research tools are not changed; the new module imports their public `ToolDefinition`, `ToolResult` and `ToolError`.

## Documents to update

`docs/architecture/agents.md` (tool arguments, code location), `docs/brd/09-data-sent-to-models.md` (result metadata, narrowing of derived figures), `docs/brd/08-configuration.md`, `config/README.md`, `docs/architecture/threat-model.md` (T2, the limit of R7).

## Complexity Tracking

No violations.
