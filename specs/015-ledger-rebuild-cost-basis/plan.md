# Implementation Plan: Ledger rebuild, lots and cost basis

**Branch**: `feat/spec-015-ledger-rebuild-cost-basis` | **Date**: 2026-12-12 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/015-ledger-rebuild-cost-basis/spec.md`

## Summary

A pure domain function rebuilds one account from its stored ledger, the rows' instrument links and the settings. It gives:

- lots, with their remaining quantities;
- positions and cash at the end of every date;
- realised results;
- the list of rows it did not fully apply, with the reason for each.

**One pass keeps two books** (R2):

- an **average book**, which the reconciliation always reads;
- a **lot book**, oldest first.

`analytics.cost_basis_method` chooses which book gives the reported cost basis and results.

**Pre-passes** run over the whole ledger before anything is applied:

- they pair cancellations by `pair_ref` and type (R6);
- they recognise the split with redemption (R8).

Rows are then applied in a fixed order: date, phase, `dedup_key` (R5). The result never depends on import order.

**Corporate events** are same-day share transfers with no cash. They carry the outgoing cost to the incoming shares, and the lots keep their trade dates (R7). A cost allocation entry in the new `cost_allocations.yaml` gives the redemption shares their fraction. Without one, the cost is unavailable and `status` gives the entry to copy (R8, R13).

**Figures are kept in two currencies**: the trading currency and the settlement currency. They are converted only with the row's own FX rate (R9). A figure that cannot be known is `Unavailable` with a reason, never a number (R10). Divisions only ever go into the part that moves, so the totals that the property tests check stay exact (R3).

**Reconciliation** compares the rebuild at the end of the current snapshot's date with that snapshot's holdings, within `analytics.reconcile_tolerance` (R12). The demo portfolio's unclassified `Merger` row is the planted difference (R17).

**Nothing is stored** (R1). `status` rebuilds and reconciles each time, after instrument resolution. It prints a fifth section labelled "not a tax calculation", and logs counts only (R14, R18, R19).

The reasons are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv`

**Primary Dependencies**: existing only (Pydantic 2, SQLAlchemy 2 Core, psycopg 3; Hypothesis for tests). No new dependency

**Storage**: PostgreSQL 16, read only. There is no migration and no new table. A new reader joins `transactions`, `instrument_links`, `instruments`, `portfolio_snapshots` and `snapshot_holdings` (R14)

**Testing**: pytest.
- **Unit tests** of the rebuild and the reconciliation, test-first. Hand-calculated cases come from a JSON fixture (R16).
- **Hypothesis property tests** for US5, with at least 200 examples each.
- **A contract test** of the new Nordnet sample through the Nordnet mapping.
- **Integration tests** of the reader and of `status` on the demo portfolio, against the PostgreSQL container with `FrozenClock`.

**Target Platform**: Windows 11 locally, `ubuntu-24.04` in CI

**Project Type**: CLI application, single package

**Performance Goals**: SC-011: rebuilding 5,000 rows over 10 years in under 2 seconds. It takes one query per account and one pass in memory (R15)

**Constraints**:
- No float, and no rounding inside the rebuild except the quotient that moves (R3).
- No market FX rate.
- `Unavailable` never carries a number.
- No instrument, quantity, price, amount, cost, result or account number in logs or spans.
- `status` never writes.

**Scale/Scope**:
- **Domain**: 2 modules: `rebuild`, its pre-passes and `reconcile`.
- **Application and infrastructure**: 1 application module, 1 reader, 1 settings area, 5 log fields and 1 `status` section.
- **Fixtures**: 1 Nordnet sample, 1 reference-case fixture.
- About 20 tasks.

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. Every rule is domain code on `Decimal` in a fixed local context (R3). No model is involved |
| II. Tested behaviour | Pass. Every scenario maps to a test below. Test-first for each type rule, pairing, events, the redemption, both methods, FX conversion, results, tolerance and log privacy. The hand-calculated values were checked in research (R8, R9, R12, R17) |
| III. Private by default | Pass. Fixtures and generated ledgers are synthetic. Logs and spans carry counts (R18). Figures reach only the terminal |
| IV. Configuration over constants | Pass. The method, tolerance and allocations come from settings and are passed in as values. The precision and the label are marked `# not a setting` |
| V. Layered modular monolith | Pass. Rules in `domain`; the port and use case in `application`; the reader in `infrastructure`; wiring in `composition.py` |
| VI. Evidence with provenance | Pass. Every lot, result and not-applied row names its `dedup_key`. A reconciliation names the snapshot, its date, the tolerance and the rebuild time. Missing values are `Unavailable` with a reason |
| VII. Untrusted input | Pass. Stored rows are read as typed values. Text fields are never interpreted |
| VIII. Bounded and idempotent | Pass. No external call. A pure function: running it again gives the same result and stores nothing |
| IX. One slice at a time | Pass. No base currency, market value, returns, tax or stored positions. `market_value_base` waits for slice 7 |

ADR-0001, ADR-0003, ADR-0005 and ADR-0011 are followed as written. No ADR is contradicted. R1 (not storing) is cheap to reverse: a later slice can add a cache without changing the domain.

## Design

### Parts

| File | Responsibility |
| --- | --- |
| `domain/ledger.py` (new) | `LedgerEntry`, `CostAllocation`, `RebuildConfig`, `Lot`, `PositionState`, `CashBalance`, `RealisedResult`, `NotAppliedRow`, `AllocationGap`, `Rebuild`, `Unavailable`. The pre-passes: `pair_cancellations`, `find_redemptions`, `group_events`. Then `rebuild(entries, config, until)` |
| `domain/reconciliation.py` (new) | `HoldingFigure`, `ReconcileFlag`, `ReconcileLine`, `reconcile(holdings, rebuild, as_of, tolerance)` |
| `application/positions.py` (new) | The `PositionsReader` port, `PositionsConfig.from_settings`, `rebuild_account`, `reconciliation_status` (to-fix items, the entry to copy, unused entries), `NOT_TAX` |
| `application/settings_models.py` | `CostAllocationEntry`, `CostAllocationsSettings`, `Settings.cost_allocations`, the five log field names |
| `application/settings.py` | `SETTINGS_VERSION = 10` |
| `application/status.py` | `StatusReport.reconciliation` |
| `application/log_fields.py` | Event `positions_reconciled` |
| `infrastructure/database/positions.py` (new) | `PostgresPositionsReader`: the ledger with links, and the current holdings with links, per broker; instrument names |
| `infrastructure/settings/loader.py` | `cost_allocations` in `_AREAS_WITH_INSTRUMENTS` |
| `interfaces/composition.py` | Runs `reconciliation_status` in `read_status` after resolution, and names the cost allocations file via `area_file` (`StatusFiles.cost_allocations`). Logs the event and sets the span's counts. Catches a failure (R14) |
| `interfaces/cli/main.py` | `_print_reconciliation` ([contracts/cli.md](contracts/cli.md)) |
| `config/cost_allocations.yaml` (new), `config/logging.yaml` | The empty area with its comment; the new allowed fields ([contracts/settings.md](contracts/settings.md)) |
| `tests/fixtures/synthetic/ledger/reference-cases.json` (new) | Hand-calculated cases (R16) |
| `tests/fixtures/synthetic/brokers/nordnet/transactions-split-redemption.csv` and `.expected.json` (new) | The split-with-redemption sample (REQ-009) |

### Rebuild flow (`domain/ledger.py`)

1. **Pair**: pair cancellations (R6). Paired and unpaired rows go to cash only, and the unpaired ones are listed.
2. **Recognise**: find redemptions (R8) and corporate events (R7). Classify the remaining transfers as moves.
3. **Sort**: sort the rest by `(trade_date, phase, dedup_key)` (R5) and leave out rows after `until`.
4. **Apply** each row or group, updating both books and the cash:
   - `buy` adds a lot. Its cost in both currencies follows R9.
   - `sell` takes shares oldest first. The cost that leaves comes from the configured book, and the result from R9 and R10.
   - An event carries the cost over (R7), with allocations (R13).
   - A redemption is a sale whose proceeds are the `corporate_action` amount.
   - A `split` row rescales the position.
   - A move adds a lot of unknown cost, or removes shares with no result.
   - Every other row is cash only. Unresolved, `corporate_action` and `unclassified` rows are listed.
   - Each change appends to the timeline (R11).
5. **Return**: the `Rebuild`, with its lists sorted for determinism (US5.3).

### Test design

| File | Covers |
| --- | --- |
| `tests/unit/test_ledger_rebuild.py` (new) | Test-first. Each canonical type (US1.1 to US1.3, SC-001). Not-applied reasons (US1.4, US1.5, US3.6). Empty before the first row (US1.6). Pairing, including a reversal on a later date and leftovers (US3.5 to US3.7). Moves (US4.6, US4.7). History incomplete (Edge cases). `fx_rate_missing`, `currency_changed`, `mixed_currency`. Close and reopen resets the average. Fractional quantities. Two accounts are never mixed. Same-day order. The Nordnet sample's parsed rows rebuilt with and without an entry (US4.2 to US4.4, SC-008, SC-010) |
| `tests/unit/test_ledger_reference.py` (new) | Test-first. Every case in `reference-cases.json` under each method it names, to the exact decimal: R1 and US2.1 to US2.4, US3.1 to US3.4, US4.1 to US4.3 (SC-003) |
| `tests/unit/test_ledger_property.py` (new) | Hypothesis, at least 200 examples each. Lots sum to the position on every date under both methods. Held cost plus cost that left equals lot cost, exactly, and the average × quantity equals the cost within one unit of the last digit (US5.1, R3). Any order gives the same result (US5.2). Rebuilding twice gives the same result (US5.3). Cash equals the sum of the amounts applied to it (US5.4) |
| `tests/unit/test_ledger_speed.py` (new, `slow`) | SC-011 |
| `tests/unit/test_reconciliation.py` (new) | Test-first. The snapshot's date, not today (US6.1). Quantity tolerance (US6.2). Value tolerance at 0.4% and 0.6% (US6.3). `held_without_history` and `not_in_holdings` (US6.4). Unresolved (US6.5). `no_snapshot` (US6.7). Summed rows. Empty snapshot. Zero snapshot value. `cost_unavailable` |
| `tests/unit/test_positions_use_case.py` (new) | `reconciliation_status` with an in-memory reader: accounts in order, counts per reason, to-fix items and the entry to copy (with and without `original_isin`), unused entries, method from settings (SC-002), empty (US7.2) |
| `tests/unit/test_settings.py` | Test-first. `cost_allocations` entries: valid, fraction 0, 1 and outside, same ISINs, a bad check digit, a bad date, an unknown key, a repeated event. Messages name the file and key and no value (US4.5). The shipped file loads. Version 10 |
| `tests/unit/test_cli.py` | The section from the contract: heading with method and label, each flag's line, not-applied counts, `To fix`, `nothing to reconcile`, the failure line. The label is on every block that shows a cost or result (SC-004) |
| `tests/unit/test_positions_privacy.py` (new) | Test-first. A seeded ISIN, quantity, price and amount appear in no log record or span after `status` (US7.3, SC-009) |
| `tests/contract/test_broker_mappings.py` | The new Nordnet sample parses to its expected rows (REQ-009) |
| `tests/integration/test_reconciliation.py` (new) | The reader on PostgreSQL: links joined, exact decimals, current snapshot only. `status` on the imported demo portfolio flags exactly the Motors line (US6.6, SC-005, SC-007). Empty database (US7.2). A `cost_allocations` entry from the loaded settings clears `allocation_missing` |

- Every fixture is synthetic.
- The reference cases' expected values are the spec's worked numbers, as checked in research R8, R9 and R12.

### Documentation

| File | Change |
| --- | --- |
| `docs/brd/08-configuration.md` | `cost_allocations.yaml` section, the new log fields, settings version 10 |
| `docs/brd/07-broker-import.md` | The rebuild reads same-day zero-cash transfers as one event, and the redemption pair as one. A `split` row's quantity is the number of shares added or removed. Slice 6 done for `pair_ref` |
| `docs/architecture/domain-model.md` | `Lot` and `DailyPosition` as built (rebuilt on demand, not stored). New `CashBalance`, `RealisedResult`, `NotAppliedRow`, `CostAllocation`, `Reconciliation` |
| `docs/guide/importing.md` | What `Positions and reconciliation` in `status` means, what each flag and to-fix item asks for, and how to add a cost allocation |
| `config/README.md` | The new area |
| `tests/fixtures/synthetic/demo/README.md` | The Merger row is the planted difference (R17) |
| `scripts/sql/reconcile_holdings.sql` | Header: replaced by `status` (FR-052). Kept as a cross-check for the maintainer |
| `docs/phases/phase-02-data-foundation.md` | Status column only, per the workflow |

## Project Structure

### Documentation (this feature)

```text
specs/015-ledger-rebuild-cost-basis/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── cli.md
│   └── settings.md
├── checklists/requirements.md
└── tasks.md             # /speckit-tasks
```

### Source Code (repository root)

```text
src/agentic_investment_research/
├── domain/{ledger.py, reconciliation.py}
├── application/
│   ├── positions.py
│   └── settings_models.py, settings.py, status.py, log_fields.py
├── infrastructure/
│   ├── database/positions.py
│   └── settings/loader.py
└── interfaces/{composition.py, cli/main.py}

config/{cost_allocations.yaml, logging.yaml, README.md}

tests/
├── unit/        test_ledger_rebuild.py, test_ledger_reference.py, test_ledger_property.py,
│                test_ledger_speed.py, test_reconciliation.py, test_positions_use_case.py,
│                test_positions_privacy.py (+ changes to settings and cli tests)
├── contract/    test_broker_mappings.py
├── integration/ test_reconciliation.py
└── fixtures/synthetic/{ledger/reference-cases.json,
                        brokers/nordnet/transactions-split-redemption.{csv,expected.json}}
```

**Structure Decision**: the existing single-package layered layout. The rebuild and the reconciliation get their own domain modules, beside `portfolio.py`, which keeps the stored values.

## Spec changes made while planning

Approved by the maintainer on 2026-12-12 and written into the spec (US5.1, US6.6, US6.8, REQ-010, REQ-018, REQ-019, Edge cases, Data, Privacy and Cost):

1. **US5.1, average-method invariant** (R3). Change "the position's average times its quantity (for `average`), to the exact decimal" to:
   - "cost basis held plus cost basis that left equals the cost of all lots, to the exact decimal";
   - "the average times the quantity equals the cost basis to within the last digit of the working precision".

   The average is a quotient, so it cannot be exact for every ledger.
2. **New reconciliation flag `cost_unavailable`** (R12), in REQ-018 and US6.8. Quantities agree, but the value cannot be compared, because the rebuilt cost is unavailable (for example `cost_unknown`), or its currency differs from the holding's.
3. **More not-applied reasons**. REQ-005 lists reasons only "for example". The plan adds:
   - `currency_changed`: an event whose incoming trading currency differs from the outgoing one;
   - `mixed_currency`: lots of one position paid in two settlement currencies;
   - `quantity_missing`: a share-moving row without a quantity.
4. **A lone arrival of redemption shares without an entry** (R8). The entry to copy then leaves `original_isin` blank too, and no other line's cost is made unavailable, because none is known to be the original.
5. **No demo allocation entries** (R13). The demo portfolio has no split with redemption, so `config/profiles/demo.yaml` gets no `cost_allocations` and `status` under `demo` names the shipped file. The spec's Data, Privacy and Cost section says the demo entries are in the profile file.
6. **The planted difference is the existing `Merger` row** of the example account (R17). No fixture changes. The spec says "planted in its fixtures", which this meets.

## Complexity Tracking

No constitution violations.
