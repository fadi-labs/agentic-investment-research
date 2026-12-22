# Implementation Plan: Concentration and caps across listings

**Branch**: `feat/spec-020-concentration-across-listings` | **Date**: 2026-12-17 | **Spec**: [spec.md](spec.md)

**Status**: Draft

**Input**: Feature specification from `specs/020-concentration-across-listings/spec.md`

## Summary

Add a derived ISIN grouping layer to valuation and policy calculations. Preserve instrument identities and listing-level values, costs, returns, FX effects, reconciliation, review results and trading-currency exposure. Use group weights for instrument exposure, top-N/effective holdings and stock/ETF caps; classify and calculate a purchase on a second listing as a top-up of the held ISIN. No persistence or new setting is needed. The phase file resolves conflicting listing classifications by applying the strictest applicable non-null position cap to group weight and reporting the disagreement.

## Technical Context

**Language/Version**: Python 3.13; `uv`

**Primary Dependencies**: Existing dependencies only: stdlib `Decimal`, pytest and Hypothesis; SQLAlchemy/PostgreSQL are read-only source-data dependencies already used by the status use cases. No new dependency.

**Storage**: PostgreSQL 16 is read only. Reuse resolved instruments, positions, valuation and policy inputs; no migration or stored group/evaluation.

**Testing**: pytest. Test-first for financial grouping, weights, caps, simulation classification, incomplete values and privacy. Fixed independent hand-calculated cases plus Hypothesis properties with at least 200 generated portfolios. Integration coverage reuses existing synthetic demo and PostgreSQL test patterns.

**Target Platform**: Windows 11 locally; `ubuntu-24.04` in CI.

**Project Type**: Single-package, layered Python CLI application.

**Performance Goals**: No numeric goal is specified for this slice. Group in one in-memory pass over valued holdings; add no per-listing database query.

**Constraints**:

- Financial aggregation and comparisons use exact `Decimal` arithmetic and the established 34-significant-digit context; round only for display.
- Group by non-null ISIN across MIC and trading currency. No-ISIN instruments retain prior singleton behavior.
- Keep group-level concentration/caps separate from per-listing financial facts and currency exposure.
- Apply each applicable configured stock/ETF position cap to combined group weight; strictest non-null applicable cap governs a conflict. Do not merge sleeves or review drops.
- Preserve missing/stale provenance and incomplete coverage. Never substitute a missing listing value.
- Domain code is pure; application assembles inputs and renders status; no writes, provider/model calls, trade command or logging of protected data.

**Scale/Scope**: Current portfolio and one purchase candidate in the existing one-account installation. Derived grouping over the holdings already loaded for `status`; synthetic references include multiple ISIN groups, multiple listings, foreign currencies, missing values, conflicting classifications and no-ISIN instruments.

## Constitution Check

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. Group weights, concentration, cap selection and simulation remain pure domain calculations on `Decimal`. |
| II. Tested behaviour | Pass. Each acceptance scenario maps to automated tests; money/weight/cap and privacy cases are test-first with independent reference values and generated invariants. |
| III. Private by default | Pass. All new fixtures are synthetic; logs and traces remain counts/reasons only. |
| IV. Configuration over constants | Pass. Existing N, caps, limit scope and settings provenance are passed as values; no business setting is added. |
| V. Layered modular monolith | Pass. Domain grouping; application orchestration/projection; interface rendering. No inward dependency. |
| VI. Evidence with provenance | Pass. Listing provenance remains intact and group omissions retain reason/coverage. |
| VII. Untrusted input, read-only tools | Pass. No model or agent tool; simulation remains a read-only what-if. |
| VIII. Bounded and idempotent | Pass. No external calls or writes; stable deterministic output. |
| IX. One slice at a time | Pass. No sale simulation, cross-company grouping, missing currency/exchange resolution or pooled cost basis. |

ADR-0001 and ADR-0005 are followed. No complexity exception is required.

## Design

### Decisions

1. **Use a derived group value.** Add a small immutable domain representation of a listing group, keyed by ISIN when present and by exact identity when ISIN is absent. Do not change `Identity` or instrument storage.
2. **Derive from existing holding values.** Build groups after spec 016's per-listing valuation. Sum only available base values; preserve the current denominator and incomplete-coverage semantics. Currency, sector, geography, return and reconciliation calculations keep their established listing inputs.
3. **Move only concentration's instrument unit.** Compute top-N and effective holdings over group weights, and instrument exposure by ISIN group. Leave trading-currency exposure per listing. Retain component listing values and identities for status output.
4. **Evaluate caps over group inputs.** For each group, collect listing type/ETF-kind classifications, derive applicable non-null position-cap rules, calculate them against the group weight, and resolve the displayed group status using the strictest applicable configured limit. Keep per-listing review results and sleeves unchanged. Preserve incomplete/unavailable reasons.
5. **Classify candidate top-ups by ISIN.** A non-null candidate ISIN is held if any positive rebuilt position has that ISIN, irrespective of MIC/currency. Simulation increments only candidate listing value, then recomputes group values, weights and caps. Other listing-specific simulation fields retain spec 019 behavior.
6. **Render under existing status surfaces.** Extend current valuation instrument-exposure output and current-policy output to show group rows and conflict metadata; the listings stay in the holdings section. No command, report type or persistent record is added.
7. **No reader/migration by default.** The current valuation and policy paths already load instrument reference fields and positions. Verify existing application inputs suffice; add only a read-only field to an existing query if listing metadata is genuinely missing.

### Components

| File or area | Responsibility |
| --- | --- |
| `domain/valuation.py` | Add derived exposure-group values and deterministic grouping; calculate instrument exposure, top-N and effective holdings using group weights while preserving other dimensions. |
| `domain/investment_policy.py` | Group position cap evaluation by ISIN; calculate every applicable cap for classification conflicts; resolve strictest applicable cap status; classify cross-listing purchase candidate as top-up and recompute group outcomes. |
| `application/valuation.py`, `application/policy.py` | Supply listing metadata already read for valuation/policy; assemble group projections only if domain result needs display names or status-specific details; keep domain free of storage/settings. |
| `application/status.py` | Carry grouped instrument-exposure and grouped-cap projections, with component listings and coverage. |
| `interfaces/cli/main.py`, `interfaces/cli/formatting.py`, `interfaces/cli/status_markdown.py` | Render one ISIN row without its listings; show classification conflicts and selected cap; preserve existing local output privacy rules. |
| `tests/unit/test_valuation_reference.py` or focused new group tests | Hand-calculated exposure and concentration references, missing listing coverage, no-ISIN regression and deterministic ties. |
| `tests/unit/test_investment_policy_reference.py`, `tests/unit/test_purchase_simulation.py` | Combined cap cases, classification conflict rules, top-up across listing/currency and status-scope outcomes. |
| `tests/unit/*property*`, privacy tests | Generated grouping/concentration invariants, input-order stability and protected-log-field assertions. |
| `tests/integration/test_valuation.py`, `tests/integration/test_policy.py` | Existing PostgreSQL and demo status paths expose one ISIN row, each listing as a holding, and consolidated cap results. |
| `tests/fixtures/synthetic/valuation/`, `tests/fixtures/synthetic/policy/` | Add synthetic multi-listing cases and independent expected outcomes; do not use portfolio data. |
| `docs/architecture/domain-model.md`, `docs/guide/reference.md`, `docs/guide/investment-settings.md` | Document derived ISIN grouping, cap conflict resolution and unchanged listing-level measures. |
| `docs/brd/02-investment-policy.md`, `docs/brd/03-functional-requirements.md` | Keep the slice's approved ISIN-once semantics in product requirements. |

### Flow

1. Existing readers and rebuild create per-listing inputs and valuation values.
2. Pure domain grouping maps each valued holding to ISIN group or no-ISIN singleton, retaining component holdings.
3. Valuation calculates instrument exposure and concentration from group values/weights; other exposure dimensions stay on listings.
4. Policy evaluation groups positive positions and valued weights; applies applicable position caps to group weight and produces per-listing review results.
5. Purchase simulation checks candidate ISIN against held positive positions, updates only candidate listing, and evaluates before/after group analytics.
6. Application/status formatting emits stable ISIN group rows with the count of unavailable members, and conflicting cap metadata.

## Project Structure

### Documentation (this feature)

```text
specs/020-concentration-across-listings/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── status.md
└── tasks.md              # /speckit-tasks output; not created by /speckit-plan
```

### Source Code (repository root)

```text
src/agentic_investment_research/
├── domain/{valuation.py,investment_policy.py}
├── application/{valuation.py,policy.py,status.py}
└── interfaces/cli/{main.py,formatting.py,status_markdown.py}

tests/{unit,integration}/
tests/fixtures/synthetic/{valuation,policy}/
docs/{architecture/domain-model.md,guide/reference.md,guide/investment-settings.md}
```

**Structure Decision**: Extend existing modules and test suites in the layered single-package layout. Do not add a separate aggregation subsystem or database object: the groups are derived output values.

## Complexity Tracking

No constitution violations.
