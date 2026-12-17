# Implementation Plan: Market structure and technical levels

**Branch**: `feat/spec-021-market-structure-levels` | **Date**: 2026-12-17 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/021-market-structure-levels/spec.md`

## Summary

At the end of the market data update, each held, benchmark and watchlist instrument gets its swing points, market state and support/resistance zones, computed by pure `Decimal` functions from the stored bars and split events. Every number comes from `technicals.structure`. Results are stored once per input set in one append-only table, and `status` shows the current ones. No provider request and no model call is added.

The reasons are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv`

**Primary Dependencies**: existing only (Pydantic 2, SQLAlchemy 2 Core, Alembic, psycopg 3). None added

**Storage**: PostgreSQL 16, migration `0006_structure_results`, one table ([data-model.md](data-model.md))

**Testing**: pytest and Hypothesis. Domain tests against hand-worked fixtures, test-first; store and update tests on the PostgreSQL container with a frozen clock and replayed providers (NFR-055)

**Target Platform**: Windows 11 locally, `ubuntu-24.04` in CI

**Project Type**: CLI application, single package

**Performance Goals**: SC-008: 100 instruments × 260 sessions in under 5 seconds

**Constraints**: no float; no look-ahead; no instrument, price, date of a swing, band or per-instrument label in logs or spans; `unavailable` never carries content

**Scale/Scope**: 1 domain and 1 application module, 1 store, 1 table, 1 settings group, 2 command outputs

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. Pure domain functions on `Decimal`; no model |
| II. Tested behaviour | Pass. Every scenario maps to a test below; definitions, no look-ahead, `unavailable`, store-once and log privacy are test-first |
| III. Private by default | Pass. Logs carry counts only; fixtures are synthetic |
| IV. Configuration over constants | Pass. All eleven values are settings; the decimal precision is the existing technical constant |
| V. Layered modular monolith | Pass. Definitions in `domain`, step and port in `application`, store in `infrastructure`, wiring in `interfaces` |
| VI. Evidence with provenance | Pass. Each result keeps parameters, source series and time; missing and stale data are shown |
| VII. Untrusted input | Pass. Reads only stored, already validated values |
| VIII. Bounded and idempotent | Pass. No external call; a rerun adds nothing |
| IX. One slice at a time | Pass. No agent tool, triggers, backtests or past as-of dates |

ADR-0005 and ADR-0013 are followed. No ADR is contradicted and none is needed. No violations to track.

## Design

### Parts

| File | Change |
| --- | --- |
| `domain/structure.py` (new) | Values, swings, labels, market state, zones, `compute_structure`, series and parameters keys |
| `application/structure.py` (new) | `StructureStore` port, the structure step, the status reader |
| `application/price_history.py` | `_series` becomes `read_series`, shared with the new step |
| `application/market_data.py` | Run the step after the indicators; `StructureSummary` and `structure_failed` in `MarketDataSummary` |
| `application/settings_models.py`, `settings.py` | `StructureSettings` with the REQ-003 checks; settings version 13 |
| `application/status.py`, `importing.py`, `log_fields.py` | Carry the status and summary; event `structure_computed` |
| `infrastructure/database/structure.py` (new), `tables.py`, `migrations/versions/0006_structure_results.py` (new) | Store, table, checks, append-only triggers |
| `interfaces/composition.py`, `cli/main.py`, `cli/formatting.py`, `cli/status_markdown.py` | Wiring and output ([contracts/cli.md](contracts/cli.md)) |
| `config/technicals.yaml` | The defaults ([contracts/settings.md](contracts/settings.md)) |

### Update flow

After the indicator step, for each target:

1. Read the series at its routed source and keep the split events with an ex-date up to the newest bar (R2).
2. Compute the three results, or the reason there is none (R7).
3. Insert them; rows already stored are skipped (R4).
4. Count per source; a failure is counted and the next target goes on.

Then log `structure_computed` per source.

### Test design

| File | Covers |
| --- | --- |
| `tests/unit/test_structure.py` (new) | US1, US2, US3; the edge cases; test-first |
| `tests/unit/test_structure_reference.py` (new) | US5.1, US5.2 against `tests/fixtures/synthetic/structure/` |
| `tests/unit/test_structure_property.py` (new) | US5.3, US1.8: confirmation delay, zone width, one zone per swing, cut series and later splits |
| `tests/unit/test_structure_speed.py` (new, `slow`) | SC-008 |
| `tests/unit/test_settings.py` | Defaults pass; each REQ-003 check names its keys |
| `tests/unit/test_structure_use_case.py` (new) | All three groups, every series reason, adjustment off, one failing instrument, counts |
| `tests/unit/test_structure_privacy.py` (new), `test_log_fields.py` | No identifier, price, swing date, band or label in logs or spans; test-first |
| `tests/unit/test_structure_status.py` (new), `test_cli.py` | US6.1 to US6.3 in both outputs |
| `tests/integration/test_structure_store.py` (new) | Migration, round trip with exact decimals, checks, append-only, store once (US4.1), current rule including a setting changed back |
| `tests/integration/test_structure_update.py` (new) | US4.2 to US4.4, US6.4: request counts with and without a setting change, a new split, indicator values unchanged, also when no file was imported |

### Documentation

| File | Change |
| --- | --- |
| `docs/brd/08-configuration.md` | The `technicals.structure` keys and defaults; slice 11, not 10; settings version 13 |
| `docs/architecture/domain-model.md` | The structure result |
| `docs/guide/market-data.md`, `investment-settings.md` | What `Market structure` shows and its settings |
| `docs/phases/phase-02-data-foundation.md` | Status column only, per the workflow |

## Project Structure

### Documentation (this feature)

```text
specs/021-market-structure-levels/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── cli.md
│   └── settings.md
└── tasks.md          # /speckit-tasks, not part of this step
```

### Source Code (repository root)

```text
src/agentic_investment_research/
├── domain/structure.py
├── application/structure.py
├── infrastructure/database/structure.py
└── interfaces/cli/
tests/
├── unit/
├── integration/
└── fixtures/synthetic/structure/
```

**Structure Decision**: the existing single package and its layers.
