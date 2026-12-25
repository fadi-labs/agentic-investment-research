# Implementation Plan: News, Filings and Announcements in Status

**Branch**: `feat/spec-038-status-evidence-section` | **Date**: 2026-12-25 | **Spec**: [spec.md](spec.md)

**Input**: `specs/038-status-evidence-section/spec.md`

## Summary

`read_status` gets one more section. For each held and watchlist instrument and each kind it takes what today's settings allow, the stored fetch attempts and a summary of the stored items, and one domain function turns them into a state and a reason. The terminal and `status.md` render the same rows. Decisions: [research.md](research.md). Shapes: [data-model.md](data-model.md) and [contracts/cli.md](contracts/cli.md).

## Technical Context

**Language/Version**: Python 3.13, `uv`
**Primary Dependencies**: the existing use cases and adapters. No new package
**Storage**: PostgreSQL, existing `fetch_attempts` and `evidence_items`, read only. No migration
**Testing**: pytest; unit tests with the fakes in `tests/`, store and end-to-end tests in `tests/integration`
**Target Platform**: the existing `status` command
**Project Type**: modular monolith (ADR-0001)
**Performance Goals**: a fixed number of queries, whatever the number of instruments
**Constraints**: no request, no write, no new setting or log field
**Scale/Scope**: tens of instruments, three rows each

## Constitution Check

| Principle | Result |
| --- | --- |
| I Deterministic finance | Pass. State and dates are code; no money figure |
| II Tested behaviour | Pass. The state rule is tested by table; what reaches logs is test-first |
| III Private by default | Pass. Nothing is sent; the names shown are already in `status` |
| IV Configuration over constants | Pass. `rules.max_lookback_days` and existing provider settings |
| V Layered monolith | Pass. Rule in `domain`, assembly in `application`, wiring in `interfaces/composition.py` |
| VI Provenance | Pass. Each row names its source and last successful fetch |
| VII Untrusted input, read-only tools | Pass. No title or text of an item is shown |
| VIII Bounded and idempotent | Pass. Read only |
| IX One slice | Pass. No fetching, gaps or database change |

Re-checked after design: unchanged.

## Project Structure

### Documentation (this feature)

```text
specs/038-status-evidence-section/
├── plan.md, research.md, data-model.md, quickstart.md
├── contracts/cli.md
└── tasks.md          # /speckit-tasks
```

### Source Code

```text
src/agentic_investment_research/
├── domain/evidence_status.py              # new: the state rule
├── application/
│   ├── evidence_status.py                 # new: rows for the instruments, the reader port
│   ├── filings_update.py, news_update.py,
│   │   announcements_update.py            # public `standing`, used by run() and status
│   ├── evidence_update.py                 # public choice of instruments
│   └── status_report.py, status.py        # the section and its failure boundary
├── infrastructure/database/evidence.py    # attempts and item summaries
└── interfaces/
    ├── composition.py                     # wires the reader and the standings
    └── cli/render/evidence_status.py, status.py, the Markdown report
tests/unit/          # state rule, standings, rows, boundary, rendering, logs
tests/integration/   # reader queries, `status` end to end without requests
```

**Structure Decision**: the single existing package.

## Documents to update

`docs/brd/03-functional-requirements.md` (a new FR for this section), `docs/brd/decision-log.md`, `docs/guide/importing.md` and `reference.md` (`status`), `docs/architecture/context.md` if its `status` description changes, the phase file.

## Complexity Tracking

No violations.
