# Implementation Plan: Exchange-rate history and returns

**Branch**: `feat/spec-034-fx-history-returns` | **Date**: 2026-12-23 | **Spec**: [spec.md](spec.md)

## Summary

The market data update fetches daily rates per calendar year from the existing FX provider and records which years it has. A new pure domain module turns the rebuild, stored prices and stored rates into flows, daily values, TWR, XIRR and benchmark returns. `status` and its report get one new section with its own failure boundary. Returns are never stored. Decisions are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv`; `Decimal` only

**Primary Dependencies**: existing ones; none added

**Storage**: PostgreSQL; one new append-only table, `fx_history_fetches` ([data-model.md](data-model.md))

**Testing**: pytest (reference cases, property tests, contract tests on hand-written recordings, one integration file per new store method)

**Target Platform**: the user's host, CLI

**Project Type**: CLI, layered modular monolith

**Performance Goals**: none beyond `status` staying interactive; dozens of instruments and a few years of days

**Constraints**: `status` sends no request; no floats; no amounts, instruments or returns in logs

**Scale/Scope**: one account, one FX provider, five periods; about 22 tasks

## Constitution Check

| Principle | Result |
| --- | --- |
| I Deterministic finance | Pass: pure domain code, `Decimal`, XIRR by bisection without floats |
| II Tested behaviour | Pass: reference and flow-rule tests written first |
| III Private by default | Pass: nothing to models; counts only in logs; synthetic fixtures; requests carry currencies and year ranges |
| IV Configuration over constants | Pass: no new setting; fixed numbers are calendar or solver facts, marked as such |
| V Layered monolith | Pass: calculation in `domain`, ports in `application`, adapter and table in `infrastructure` |
| VI Provenance | Pass: rates keep source and times; each figure names its dates |
| VII Untrusted input | Pass: provider answers validated whole before anything is stored |
| VIII Bounded and idempotent | Pass: existing timeouts, retries and rate limit; a second run stores nothing |
| IX One slice | Pass: no risk measures, tools or stored results |

No violations. Checked again after design: unchanged. No ADR is needed or contradicted.

## Project Structure

### Documentation (this feature)

```text
specs/034-fx-history-returns/
├── plan.md  research.md  data-model.md  quickstart.md
├── contracts/   # cli.md, provider.md
└── tasks.md     # /speckit-tasks
```

### Source Code (under `src/agentic_investment_research/`)

```text
domain/
├── returns.py            # new: flows, daily values, TWR, XIRR, benchmark, reasons
└── ledger.py             # `Rebuild.moves`: shares that came from or went outside
application/
├── market_data.py        # FxProvider.history / parse_history, store methods, summary
├── fx_history.py         # new: which years are due, send, validate, store
├── market_update.py      # calls fx_history inside its own failure boundary
├── returns.py            # new: read, choose prices and rates, call the domain
├── status.py  status_report.py   # new section and its failure boundary
infrastructure/
├── market_data/frankfurter.py    # range request and parser
└── database/              # migration 0011, store and reader methods
interfaces/
├── composition.py         # wiring only
└── cli/                   # render/returns.py, render/status.py, import summary, status report
```

Tests sit in `tests/{unit,contract,integration}` beside the existing market data and valuation tests.

**Structure Decision**: `domain/returns.py` does all arithmetic. `application/returns.py` reuses `choose_price`, `RateBook`, `value_freshness` and `split_adjust`, so a price or rate is chosen by one rule everywhere.

## Docs to update with the code

README (limits, what you get), `docs/guide/reference.md` and `market-data.md`, `docs/brd/05-data-sources.md` (rate history), `docs/architecture/domain-model.md`, decision log (the three spec choices), the phase file.
