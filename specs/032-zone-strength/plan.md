# Implementation Plan: Zone strength from independent touches, breaks and rejection

**Branch**: `feat/spec-032-zone-strength` | **Date**: 2026-12-22 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/032-zone-strength/spec.md`

## Summary

A pure domain function judges each zone that spec 021 finds: it looks for the last close through the zone, counts the touches after it that are apart in time, measures the move away after each, and returns the reasons the zone is not strong. The result is stored inside the zone's existing JSON, shown in `status`, and reaches the agent only as the existing `strength` label.

## Technical Context

**Language/Version**: Python 3.13

**Primary Dependencies**: none new

**Storage**: PostgreSQL, the existing `structure_results` table; no migration (research R4)

**Testing**: pytest and Hypothesis. Domain tests against hand-worked fixtures, test-first; store and update tests on the PostgreSQL container with a frozen clock and replayed providers (NFR-055)

**Target Platform**: Windows 11 locally, `ubuntu-24.04` in CI

**Project Type**: CLI application, single package

**Performance Goals**: SC-008: 100 instruments × 260 sessions in under 5 seconds

**Constraints**: no float; no look-ahead; no new provider request; old results unchanged and readable; no break date, rejection or reason in logs, spans or agent tools

**Scale/Scope**: 1 new domain module, 5 settings, 1 new key in stored JSON, 2 outputs changed

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. Pure domain function on `Decimal`; no model |
| II. Tested behaviour | Pass. Every scenario maps to a test below; the rule, no look-ahead, store-once and privacy are test-first |
| III. Private by default | Pass. No new log field; fixtures are synthetic; the agent gets no new zone field |
| IV. Configuration over constants | Pass. All seven values of the rule are settings |
| V. Layered modular monolith | Pass. Rule in `domain`, settings in `application`, JSON in `infrastructure`, words in `interfaces` |
| VI. Evidence with provenance | Pass. Parameters, break date and rejections are stored; an unknown rejection is said, never estimated |
| VII. Untrusted input | Pass. Reads only stored, validated values |
| VIII. Bounded and idempotent | Pass. No external call; a rerun adds nothing |
| IX. One slice at a time | Pass. No volume, score or new agent field |

ADR-0005, ADR-0013 and ADR-0023 are followed. No ADR is contradicted and none is needed. No violations to track.

## Design

### Parts

| File | Change |
| --- | --- |
| `domain/zone_strength.py` (new) | The rule, its values and `assess_zone` ([data-model.md](data-model.md)) |
| `domain/technicals.py` | The true range of one session, now inside `atr`, becomes the public function `true_range`; `atr` and `zone_strength.py` both call it. Indicator values do not change |
| `domain/structure.py` | Five parameters, `PriceZone.assessment`, `find_zones` calls `assess_zone`, the parameters key leaves out `None` |
| `application/settings_models.py`, `settings.py` | Five keys in `StrongZoneSettings`; settings version 21 |
| `infrastructure/database/structure.py` | Write and read `assessment`; read rows without it |
| `interfaces/cli/formatting.py`, `status_markdown.py` | The words of [contracts/cli.md](contracts/cli.md), decided once in `formatting.py` |
| `config/technicals.yaml` | The defaults ([contracts/settings.md](contracts/settings.md)) |
| `tests/fixtures/synthetic/recordings/agents/`, the golden set's recordings | Generated again, because tool results list the parameters (research R6) |

`application/structure.py`, `application/research_market.py` and `domain/allowlist.py` need no change.

### Judging one zone

1. Order a copy of the touches by session, a low before a high in the same one. The first sets the side. `PriceZone.touches` keeps its stored order (session, then high before low), because touches must not change (REQ-008).
2. Walk the closes after that session. Each close beyond the zone on the other side is a break and flips the side. Keep the last one.
3. From the touches after the last break, keep each that is at least `min_gap_sessions` after the one kept before it.
4. Measure each kept touch's rejection, or mark it unknown (research R2).
5. Check the four conditions of REQ-006 and collect the reasons by REQ-007.

### Test design

| File | Covers |
| --- | --- |
| `tests/unit/test_zone_strength.py` (new) | US1, US2, US3 and the edge cases, each at its boundary, including a window that moves on; test-first |
| `tests/unit/test_structure_reference.py`, `tests/fixtures/synthetic/structure/` | REQ-014 cases; existing files keep bands, touches and roles (SC-005) |
| `tests/unit/test_structure_property.py` | US5.4: cut series and later splits; no counted touch on or before the last break; counted touches at least the gap apart; strong exactly when there are no reasons |
| `tests/unit/test_technicals.py` | `true_range` in each of its three cases; the existing ATR references still pass unchanged |
| `tests/unit/test_structure.py` | Parameters key with and without `None`; computing with `None` fails |
| `tests/unit/test_structure_speed.py` (`slow`) | SC-008 |
| `tests/unit/test_settings.py` | Defaults, each check at its boundary, a local file with only the old keys |
| `tests/integration/test_structure_store.py` | Round trip with exact decimals; an old row stays unchanged, readable and not current (US5.1); store once (US5.2) |
| `tests/integration/test_structure_update.py` | US5.1 to US5.3: request counts after a changed new setting |
| `tests/unit/test_structure_status.py` | US4.1 to US4.4 in both outputs, `none computed` when only old results exist, column count unchanged |
| `tests/unit/test_structure_privacy.py` | No break date, rejection or reason in logs or spans; test-first |
| `tests/integration/test_research_tools_market.py` | `get_technicals` zone fields unchanged; an old result is not returned |

### Documentation

| File | Change |
| --- | --- |
| `docs/brd/08-configuration.md` | Five keys and defaults, the checks, settings version 21 |
| `docs/brd/decision-log.md` | The new rule, with the old one as history |
| `docs/architecture/domain-model.md` | The zone's assessment |
| `docs/guide/market-data.md`, `investment-settings.md` | What strong means, the reasons, the new keys |
| `specs/021-market-structure-levels/` | A pointer at REQ-008, in `contracts/cli.md`, in `contracts/settings.md` (the `strong` keys) and in `data-model.md` (the parameters and `PriceZone`). Claude makes the `spec.md` edit in the main session, since the `implementer` never edits a `spec.md` |

## Project Structure

### Documentation (this feature)

```text
specs/032-zone-strength/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── checklists/requirements.md
├── contracts/
│   ├── cli.md
│   └── settings.md
└── tasks.md          # /speckit-tasks
```

### Source Code (repository root)

```text
src/agentic_investment_research/
├── domain/zone_strength.py      # new
├── domain/structure.py
├── application/
├── infrastructure/database/structure.py
└── interfaces/cli/
tests/
├── unit/
├── integration/
├── evaluations/
└── fixtures/synthetic/structure/
```

**Structure Decision**: the existing single package and its layers.
