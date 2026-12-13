# Implementation Plan: Valuation, exposure and concentration

**Branch**: `feat/spec-016-valuation-exposure-concentration` | **Date**: 2026-12-13 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/016-valuation-exposure-concentration/spec.md`

## Summary

`status` values the rebuilt positions of spec 015 at the end of today in `markets.timezone`, in `portfolio.base_currency`, and prints a sixth section.

**Inputs**:

- **The price used** is the newest stored unadjusted price or snapshot last price on or before the date. A provider beats the export on the same date. The choice is a total order (R5).
- **The rate used** comes from stored base pairs only, direct or inverted. A cross rate always goes through the base currency (R6).
- **Freshness** follows the spec 012 rule. The application layer works it out and passes it into the domain as values (R7).

**Arithmetic** is pure domain code on `Decimal`. Sums and products are exact, and every quotient rounds once at 34 digits (R2). The invariants of US6 then hold by construction:

- the sum of the values equals the portfolio value;
- the unrealised return equals value minus cost;
- the price effect plus the currency effect equals the unrealised return (R4);
- the exposure of each dimension sums to the sum of the weights;
- 1 ≤ the effective number of holdings ≤ n;
- the top-N weight is at least N/n (R12).

**Display rounding** is a domain function: largest remainder for weights and exposure, half-even for the rest (R13).

**Missing values**: a figure that cannot be known is `Missing(reason)`, never a number. It is listed under `To fix` with what to do (R14). Aggregates count what they leave out (REQ-007).

**Income**: realised return, dividends, tax withheld and fees come from the same rebuild. Foreign amounts are converted at their trade date's rate. Spec 015's `Rebuild` gains one additive field, `cash_only`, so that cancelled trades add no fee (R9).

**Nothing is stored** (R1). The rebuild runs once per `status` and is shared with the reconciliation (R8). Logs and spans carry four counts. Two log fields are new, so the settings version becomes 11 (R15).

**Two spec wording changes** were approved while planning: see [Spec changes made while planning](#spec-changes-made-while-planning).

The reasons are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv`

**Primary Dependencies**: existing only: Pydantic 2, SQLAlchemy 2 Core, psycopg 3, `exchange_calendars` (through the spec 012 adapter), and Hypothesis for tests. No new dependency

**Storage**: PostgreSQL 16, read only. No migration and no new table. A new reader reads `instruments`, `price_points`, `fx_rates`, `portfolio_snapshots`, `snapshot_holdings` and `instrument_links` (R17)

**Testing**: pytest.
- **Unit tests**, test-first, for every money, weight and FX rule. The hand-calculated cases come from a JSON fixture (R16).
- **Hypothesis property tests**, with at least 200 examples each.
- **Integration tests** of the reader and of `status` on the demo portfolio, against the PostgreSQL container with `FrozenClock` and recorded provider responses.

**Target Platform**: Windows 11 locally, `ubuntu-24.04` in CI

**Project Type**: CLI application, single package

**Performance Goals**: SC-010: 100 holdings over 3 accounts, with a rebuild of 5,000 rows, in under 3 seconds. That means one read per kind of input and one pass in memory (R17)

**Constraints**:
- No float.
- No rounding except one per quotient.
- No rate from a transaction row, a constant or a direct cross pair.
- `Missing` never carries a number.
- No instrument, quantity, price, rate, value, weight, return or account number in logs or spans.
- `status` never writes, and never calls a provider.

**Scale/Scope**:
- **Domain**: 3 new modules (`conversion`, `valuation`, `income`) and 1 additive field in `ledger`.
- **Application and infrastructure**: 1 application module, 1 reader, 1 status section, 2 log fields and 1 event. A small refactor shares the rebuild.
- **Fixtures**: 1 reference fixture.
- About 20 tasks.

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. Conversion, values, weights, returns, effects, exposure, concentration and display rounding are domain code on `Decimal`, with fixed contexts (R2). No model is involved |
| II. Tested behaviour | Pass. Every scenario maps to a test below. Test-first for every money, weight and FX rule, the price and rate choice, missing and stale handling, and log privacy. The reference values were checked by hand in research (R16) |
| III. Private by default | Pass. Fixtures and generated portfolios are synthetic. Logs and spans carry four counts (R15). Figures reach only the terminal |
| IV. Configuration over constants | Pass. The base currency, the currencies, `top_n`, the staleness age, the calendars, the routing and the FX source come from settings, passed in as `ValuationConfig` and `ValuationInput`. The precision, the tolerance and the labels are marked `# not a setting` |
| V. Layered modular monolith | Pass. The rules are in `domain`. The port, the freshness and the use case are in `application`. The reader is in `infrastructure`. The wiring is in `composition.py` |
| VI. Evidence with provenance | Pass. Every value names its price's and rate's source, as-of date and freshness. Missing values are `Missing` with a reason and are listed. A stale value is marked, and the aggregates count stale values. The valuation records its date and the settings hash |
| VII. Untrusted input | Pass. Stored rows are read as typed values. Names are printed only, in quotes, as in spec 015 |
| VIII. Bounded and idempotent | Pass. No external call. A pure function: running it again gives the same result and stores nothing (US6.7) |
| IX. One slice at a time | Pass. None of these: period returns, risk, value history, policy checks, agent serializers, provider reference data, or a split of realised return. `analytics.return_periods` is not read |

ADR-0001, ADR-0003, ADR-0005, ADR-0006 and ADR-0013 are followed as written, and no ADR is contradicted. The decision not to store (R1) is cheap to reverse.

## Design

### Parts

| File | Responsibility |
| --- | --- |
| `domain/conversion.py` (new) | `PriceCandidate`, `choose_price` (R5). `RateQuote` and `RateBook` with `rate`, `to_base` and `convert` (R6) |
| `domain/valuation.py` (new) | `ValuationReason`, `Missing`, `PriceUsed`, `RateUsed`, `AccountPosition`, `HoldingInput`, `CashInput`, `ValuationInput`, `HoldingValue`, `Coverage`, `PortfolioValue`, `CashLine`, `Exposure`, `Concentration`, `ReturnTotals`, `Valuation`, `UnavailableItem`. Then `value_portfolio`, `display_weights`, `round_money` and `round_percent` (R2, R4, R11 to R13) |
| `domain/income.py` (new) | `IncomeRow`, `income_rows`, `IncomeLine`, `IncomeSummary`, and the summary built with a `RateBook` (R9, R10) |
| `domain/ledger.py` | `Rebuild.cash_only`, filled from `_pair_cancellations` (R9) |
| `application/valuation.py` (new) | The `ValuationReader` port, `InstrumentInfo`, `SnapshotPrice`, `ValuationConfig.from_settings`, the `FixItem` text inputs, `ValuationStatus` (with `counts`), and `valuation_status`, which builds the inputs, works out freshness and calls the domain |
| `application/positions.py` | `AccountRebuild` and `rebuild_accounts`. `reconciliation_status` now takes the rebuilds (R8). `NOT_TAX` is reused |
| `application/market_data.py` | `_freshness_of` becomes the public `value_freshness`, with an `until` argument for trade-date conversions (R7) |
| `application/status.py` | `StatusReport.valuation` |
| `application/log_fields.py`, `application/settings_models.py`, `application/settings.py` | Event `portfolio_valued`, the count fields `holdings` and `stale`, and `SETTINGS_VERSION = 11` ([contracts/settings.md](contracts/settings.md)) |
| `infrastructure/database/valuation.py` (new) | `PostgresValuationReader`, with one read-only query per method (R17) |
| `interfaces/composition.py` | `read_status` rebuilds once, then runs the reconciliation and `valuation_status`. It logs `portfolio_valued`, sets the span's counts, and catches a failure |
| `interfaces/cli/main.py` | `_print_valuation`, following [contracts/cli.md](contracts/cli.md) |
| `config/logging.yaml` | The two new allowed fields |
| `tests/fixtures/synthetic/valuation/portfolio-p.json` (new) | The reference portfolio P with every expected value (R16) |

### Valuation flow

1. **Rebuild** (application): `rebuild_accounts` runs once for the enabled accounts, up to the valuation date (R8).
2. **Read** (application, through the port):
   - the instruments;
   - the stored prices of the held instruments on the newest date on or before the valuation date;
   - each account's current snapshot prices;
   - all stored base-currency rates on or before the valuation date.
3. **Choose** (domain): `choose_price` for each held instrument, and the `RateBook` for its trading currency and for every cash and income currency.
4. **Freshness** (application): `value_freshness` for each chosen price and rate (R7). This gives the `PriceUsed`, `RateUsed`, `HoldingInput`, `CashInput` and `IncomeRow` values.
5. **Value** (domain), in `value_portfolio`:
   1. per holding: the values, the costs, the unrealised return and the effects;
   2. the portfolio value over the valued holdings;
   3. the weights;
   4. the exposure;
   5. the concentration;
   6. the totals;
   7. the income summary;
   8. the unavailable list and the stale count, all sorted.
6. **Shape** (application): the to-fix items, the names, the reconciliation's flagged count, and the counts for the log.

### Test design

| File | Covers |
| --- | --- |
| `tests/unit/test_conversion.py` (new) | Test-first. Newest on or before the date. A date after the valuation date is never used. Provider before export on the same date (US1.7). Latest retrieval, then highest value, in any order (US6.4). The snapshot candidate in the wrong currency (US1.8). Direct and inverted pairs, inversion by division (US6.3). Cross rate through the base currency, with a stored direct X–Y pair ignored (US6.1). Base to base. `currency_not_configured`. `fx_rate_missing` |
| `tests/unit/test_valuation_reference.py` (new) | Test-first. Portfolio P from the fixture, to the exact decimal: US1.1 and US1.2, US2.1 to US2.3, US3.1 to US3.4, US4.1 to US4.4, US5.1 to US5.4. Variants: US1.3 to US1.6, US1.9, US3.5 to US3.7, US4.5 to US4.7, US5.5. Also `no_portfolio_value`, a single holding, fractional quantities, negative cash, `mixed_currency`, `cost_not_in_base`, and the label on every block with cost or returns (SC-003) |
| `tests/unit/test_valuation_property.py` (new) | Hypothesis, at least 200 examples each (R16). Weights sum to 1 within `TOLERANCE`, and the displayed weights sum to exactly 100.00% (US2.4, SC-002). Round trip within `TOLERANCE` (US6.2). The exact equalities of US6.5, and the currency-effect formula within `TOLERANCE` (R4). The bounds of US6.6. The same result for shuffled inputs and for two runs (US6.7) |
| `tests/unit/test_valuation_use_case.py` (new) | `valuation_status` with in-memory readers and a fake calendar: freshness of prices and rates, including trade-date rates (R7). Snapshot prices across two accounts. The cash line per account and currency (US7.2). The to-fix items and their texts' inputs (US7.5). The reconciliation note (US7.6). Empty (US7.7). `top_n` taken from the settings (SC-005) |
| `tests/unit/test_ledger_rebuild.py` | Test-first. `cash_only` holds the paired and unpaired cancellations, and nothing else |
| `tests/unit/test_positions_use_case.py` | `reconciliation_status` on shared rebuilds gives the same result as before |
| `tests/unit/test_cli.py` | The section from the contract: heading and label, incomplete and stale marks, unavailable never shown as 0, cash, exposure lines, concentration with `covers`, income, `To fix`, `nothing to value`, and the failure line |
| `tests/unit/test_valuation_privacy.py` (new) | Test-first. A seeded ISIN, quantity, price, rate, value and weight appear in no log record or span after `status` (US7.8, SC-009) |
| `tests/unit/test_valuation_speed.py` (new, `slow`) | SC-010 |
| `tests/unit/test_settings.py` | Version 11. The new fields are accepted and narrowed like the others |
| `tests/integration/test_valuation.py` (new) | The reader on PostgreSQL: unadjusted points only, the newest on or before the date, exact decimals, current snapshots only. `status` on the imported demo portfolio with recorded prices and rates shows a value for each held instrument, `holdings_export` labels, as-of dates, the stale marks and the reconciliation note (SC-008). Empty database (US7.7) |

Every fixture is synthetic. The expected values are the spec's worked numbers, checked by hand in research R16.

### Documentation

| File | Change |
| --- | --- |
| `docs/architecture/domain-model.md` | `Holding` and `DailyPosition` as built (not stored). New `Valuation`, `IncomeSummary`, `Exposure` and `Concentration` |
| `docs/brd/08-configuration.md` | The log fields `holdings` and `stale`, the event, and settings version 11 |
| `docs/guide/logs-and-traces.md` | The `portfolio_valued` event |
| `docs/guide/how-it-works.md` (or a new `docs/guide/portfolio-summary.md` if that page grows too long) | What the valuation section shows, the price and rate rules, stale and unavailable, cash outside the weights, and how to read `To fix` |
| `docs/phases/phase-02-data-foundation.md` | The status column only, per the workflow |

## Project Structure

### Documentation (this feature)

```text
specs/016-valuation-exposure-concentration/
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
├── domain/{conversion.py, valuation.py, income.py} (+ ledger.py: Rebuild.cash_only)
├── application/
│   ├── valuation.py
│   └── positions.py, market_data.py, status.py, log_fields.py, settings_models.py, settings.py
├── infrastructure/database/valuation.py
└── interfaces/{composition.py, cli/main.py}

config/logging.yaml

tests/
├── unit/        test_conversion.py, test_valuation_reference.py, test_valuation_property.py,
│                test_valuation_use_case.py, test_valuation_privacy.py, test_valuation_speed.py
│                (+ changes to ledger_rebuild, positions_use_case, cli and settings tests)
├── integration/ test_valuation.py
└── fixtures/synthetic/valuation/portfolio-p.json
```

**Structure Decision**: the existing single-package layered layout. Conversion, valuation and income get their own domain modules beside `ledger.py` and `market_data.py`, so that slice 8's policy checks can import the valuation without the rest of `status`.

## Spec changes made while planning

Approved by the maintainer on 2026-12-13 and written into the spec (US2.4, US6.2, REQ-015, Conventions, SC-002).

1. **Tolerances (US2.4, US6.2, SC-002)** (research R3). Replace "to within one unit in the last digit of the working precision" with "to within 10⁻³⁰ (relative, for the round trip), far below any displayed digit". With 34-digit quotients, the error grows with the number of weights and of conversions, so one unit cannot be guaranteed.
2. **The currency effect (REQ-015)** (research R4). Replace "the currency effect MUST be market value in the trading currency × (rate used − purchase rate)" with "the currency effect MUST be the unrealised return minus the price effect, which equals market value in the trading currency × (rate used − purchase rate) to within the working precision". The purchase rate is a quotient, so both formulas and an exact sum cannot all hold. The hand-calculated cases do not change.
3. **Working precision named** (Conventions): 34 significant digits, the same as spec 015. Sums, differences and products are exact, and each quotient rounds once.

## Complexity Tracking

No constitution violations.
