# Implementation Plan: Shared Update Step

**Branch**: `feat/spec-037-shared-update-step` | **Date**: 2026-12-24 | **Spec**: [spec.md](spec.md)

**Input**: `specs/037-shared-update-step/spec.md`

## Summary

`application/import_run.py` becomes the update step: after the files, instruments and market data it runs filings, announcements and news, each inside its own failure boundary, still under the import lock. The three existing evidence use cases work out their own start date from the last successful fetch, through one domain function. `import` calls the step and prints periods, counts and gaps. A watchlist entry takes an optional `ticker`, so a US instrument that is only watched gets filings and news. Decisions: [research.md](research.md). Shapes: [data-model.md](data-model.md) and [contracts/cli.md](contracts/cli.md).

## Technical Context

**Language/Version**: Python 3.13, `uv`
**Primary Dependencies**: the existing use cases and adapters. No new package
**Storage**: PostgreSQL, existing `fetch_attempts` table. One migration (`0012`) widens its check on `subject`; no table or column changes
**Testing**: pytest; unit tests with the fakes in `tests/`, store and end-to-end tests in `tests/integration` with recorded answers
**Target Platform**: the existing CLI app; no new command
**Project Type**: modular monolith (ADR-0001)
**Performance Goals**: none set. Provider rate limits decide how long a run takes
**Constraints**: no model call; one new optional setting field (the watchlist `ticker`, settings version 25); logs hold no name, ticker or value
**Scale/Scope**: one user, tens of holdings and watchlist instruments

## Constitution Check

| Principle | Result |
| --- | --- |
| I Deterministic finance | Pass. Periods and gaps are date rules in `domain`; no money figure changes |
| II Tested behaviour | Pass. The period rule and what reaches logs are test-first |
| III Private by default | Pass. Providers get public identifiers and dates only. Synthetic fixtures |
| IV Configuration over constants | Pass. Uses `rules.max_lookback_days` and `evidence.lookback_days`; tickers come from the broker files or the watchlist |
| V Layered monolith | Pass. Rule in `domain`, sequence in `application`, wiring in `interfaces/composition.py` |
| VI Provenance | Pass. Stored items are unchanged; gaps are shown, never filled |
| VII Untrusted input, read-only tools | Pass. No agent or tool is touched |
| VIII Bounded and idempotent | Pass. Existing timeouts, retries and unique keys; rerun tested |
| IX One slice | Pass. No triggers, run state, backup or new command |

Re-checked after design: unchanged.

## Project Structure

### Documentation (this feature)

```text
specs/037-shared-update-step/
├── plan.md, research.md, data-model.md, quickstart.md
├── contracts/cli.md
└── tasks.md          # /speckit-tasks
```

### Source Code

```text
src/agentic_investment_research/
├── domain/update.py                      # new: period rule, gap, instrument order
├── application/
│   ├── update_step.py                    # import_run.py renamed: run_update
│   ├── evidence_update.py                # new: the three kinds, their boundaries, EvidenceSummary
│   ├── filings_update.py                 # period per instrument and section
│   ├── announcements_update.py           # period and per-instrument success
│   ├── news_update.py                    # period per instrument
│   ├── settings_models.py, settings.py   # watchlist ticker, settings version 25
│   ├── instruments.py                    # passes the watchlist ticker on
│   ├── filings.py, feeds.py              # last_success on the ports, max look-back, result fields
│   ├── importing.py                      # ImportSummary.evidence
│   └── progress.py                       # three steps
├── infrastructure/database/evidence.py   # last_success
├── infrastructure/database/migrations/   # 0012: the announcements:<id> subject
└── interfaces/
    ├── composition.py                    # builds the evidence use cases, calls run_update
    └── cli/main.py, render/              # catch SettingsError; new render/evidence.py
tests/unit/          # period rule, order, evidence boundaries, use cases, rendering
tests/integration/   # last_success, import end to end, rerun, gap, rate limit, failure
```

**Structure Decision**: the single existing package.

## Documents to update

`docs/brd/03-functional-requirements.md` (FR-085), `docs/brd/08-configuration.md` and `config/README.md` (`max_lookback_days`, `evidence.lookback_days`), `docs/brd/05-data-sources.md` (gaps), `docs/brd/decision-log.md`, `docs/architecture/context.md` and `domain-model.md`, `docs/guide/` (reference, importing, investment settings), `README.md` if its limits or `import` description become wrong.

## Complexity Tracking

No violations.
