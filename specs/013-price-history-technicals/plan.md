# Implementation Plan: Price history and technical indicators

**Branch**: `feat/spec-013-price-history-technicals` | **Date**: 2026-12-11 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/013-price-history-technicals/spec.md`

## Summary

Stretch slice 4's price request so it asks for the whole history window: one request still costs one call, and every bar it returns is stored with its high and low. This makes backfill, extension and gap filling free for every instrument whose price is due.

After the price pass, a second pass spends the leftover budget on what slice 4 skipped: history-only requests for instruments whose price was already current, and split lists.

Bars are stored as the provider gives them. EODHD's prices are raw and its volume is already split-adjusted. The split-only series (FR-024, decided with the maintainer) is worked out in code from the bars and the newest split list. A changed volume for a stored session signals a split and triggers one split list request.

The domain gets pure, Decimal-only indicator functions in TA-Lib's conventions. A standalone script produces TA-Lib reference values for a synthetic series, beside hand-worked cases.

At the end of every update, each held, benchmark and watchlist target gets its indicators computed and inserted once per input set: a hash of the inputs is part of the unique key. Values that lack data are stored as `unavailable` with a reason.

Migration `0005` adds high, low and `volume_adjusted` to `price_points`, plus `split_lists`, `split_events`, `price_histories` and `indicator_values`. `import` and `status` gain their lines. A settings validator stops start-up when `history_days` is too short for a configured indicator.

The reasons are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv`

**Primary Dependencies**: existing only (Pydantic 2, SQLAlchemy 2 Core, Alembic, psycopg 3, `httpx`, `exchange-calendars`). TA-Lib and numpy are pinned in the reference script's own PEP 723 metadata and never imported by the package or the tests (R9)

**Storage**: PostgreSQL 16, migration `0005_price_history`: one table changed, four added ([data-model.md](data-model.md))

**Testing**: pytest.
- Unit tests of the domain functions against reference fixtures, test-first.
- Hypothesis property tests on bounds and on split adjustment.
- Contract tests of the window and split list answers through `ReplayProviderTransport`, with the network guard on.
- Integration tests of the update, stores and idempotency on the PostgreSQL container with `FrozenClock` (NFR-055).

**Target Platform**: Windows 11 locally, `ubuntu-24.04` in CI

**Project Type**: CLI application, single package

**Performance Goals**: SC-011: every default indicator for 100 instruments × 260 sessions in under 5 seconds. One update reads each target's window once

**Constraints**:
- No float anywhere from response to stored value.
- No instrument, symbol, price, volume or indicator value in logs or spans.
- History and split list requests never take budget from a due price.
- `unavailable` never carries a number.

**Scale/Scope**: 8 indicator functions, plus `split_adjust`, `history_window`, `needs`, `series_key` and `history_state`; 2 adapters changed; 3 ports extended; 1 new store; 4 tables added and 1 changed; 2 command outputs; 1 settings check; 1 new script and 1 extended script. About 22 tasks

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. Indicators are pure domain functions on `Decimal` in a fixed local context (R8). Split ratios are exact pairs. No model is involved (NFR-033) |
| II. Tested behaviour | Pass. Every scenario maps to a test below. Formulas, the `unavailable` boundary, split adjustment, store-once, budget order and log privacy are test-first. References come from an independent implementation and hand-worked cases (R9) |
| III. Private by default | Pass. Logs and spans carry counts only (R12). Fixtures and recordings are synthetic; the smoke script uses its own public listings |
| IV. Configuration over constants | Pass. Every period, lookback, window and switch comes from `technicals.yaml`; TTLs and budgets from `providers.yaml`. The decimal precision, the 364-day span of "52 weeks" and provider paths are marked `# not a setting` |
| V. Layered modular monolith | Pass. Formulas in `domain`; passes, ports and status in `application`; adapters and stores in `infrastructure`; wiring in `composition.py` |
| VI. Evidence with provenance | Pass. Bars are kept as given, split lists are versioned, and each indicator value names its exact inputs (R6). Missing data is `unavailable` with a reason |
| VII. Untrusted input | Pass. Responses are parsed into typed values; an invalid bar or split ratio rejects the answer |
| VIII. Bounded and idempotent | Pass. Slice 4's timeouts, retries and budget; unique keys with `on conflict do nothing`; computing again adds nothing |
| IX. One slice at a time | Pass. No `get_technicals` tool, no triggers or paper trades, no dividend adjustment |

ADR-0003, ADR-0005, ADR-0006, ADR-0013 and ADR-0018 are followed as written. No ADR is contradicted and no dependency is added.

## Design

### Parts

| File | Responsibility |
| --- | --- |
| `domain/technicals.py` (new) | Values and pure functions in [data-model.md](data-model.md) |
| `domain/market_data.py` | `PricePoint.high`, `low`, `volume_adjusted` and their checks; `same_value` |
| `application/market_data.py` | `ProviderDescriptor` flags; `latest(..., first)`; `PriceResult.bars`; `MarketCalendars.session_back` and `sessions_between`; `MarketDataStore.add_bars` and `bars`; the price pass stores every bar, detects split signals, and the update then runs the history pass and the indicator step; `MarketDataSummary` carries their summaries |
| `application/price_history.py` (new) | `PriceHistoryStore` port (with `add_indicator_values` and `current_indicators`), the history pass (R4), the indicator step (R10), `price_history_status` |
| `application/settings_models.py` | `TechnicalsSettings` validator for `history_days` (R11) |
| `application/status.py`, `importing.py`, `log_fields.py` | Carry the new status and summary; events `price_history_updated` and `indicators_computed` |
| `infrastructure/market_data/eodhd.py` | `from=<first>`; bars with high, low, volume; `/splits/{symbol}` and its parser; `volume_split_adjusted=True`, `has_split_list=True` |
| `infrastructure/market_data/twelvedata.py` | `start_date=<first>` and the provider's one-request maximum; bars; `has_split_list=False`, `volume_split_adjusted=False` |
| `infrastructure/market_data/calendars.py` | `session_back`, `sessions_between` |
| `infrastructure/database/market_data.py` | Bars with high, low and `volume_adjusted`; `add_bars`, `bars` |
| `infrastructure/database/price_history.py` (new) | `PostgresPriceHistoryStore` |
| `infrastructure/database/tables.py`, `migrations/versions/0005_price_history.py` (new) | Tables, keys, checks, append-only triggers |
| `interfaces/composition.py`, `interfaces/cli/main.py` | Wiring; the `import` lines and the `status` section ([contracts/cli.md](contracts/cli.md)) |
| `scripts/make_indicator_references.py` (new), `scripts/smoke_providers.py` | Reference values (R9); live history and split checks (R13) |
| `tests/fixtures/synthetic/technicals/` (new), `tests/fixtures/synthetic/recordings/providers/{eodhd,twelvedata}/` | Reference and hand-worked fixtures; new scenario folders; `from` and `high`/`low` in existing ones |

### Update flow (after slice 4's FX step)

1. **Price pass** (slice 4, changed). For each due target, the price request asks from the window's first session.
   - Every valid bar is compared with the stored bar of its date, to detect a split signal (R5), then stored.
   - The newest closed bar is the current price, as before.
   - The history state is saved: `asked_from`, sessions, oldest and newest.
2. **History pass** (R4). Over provider targets in `fetch_order`, fewest sessions first within a group:
   - a history-only request where the window was never filled;
   - then a split list request when `use_adjusted_prices` is on, the provider has a split list, and the list is missing or a split was signalled.

   It uses the same budget and attempts. When the day budget is full, the rest are `pending (rate_limit)`.
3. **Indicator step** (R10). For every target:
   - read its window and the newest split list, adjust, and read the benchmark of its market likewise;
   - compute every configured indicator, and insert the results once per `series_key`.
4. Log `price_history_updated` per provider and `indicators_computed`. Return the summary.

### Test design

| File | Covers |
| --- | --- |
| `tests/unit/test_technicals.py` (new) | `split_adjust` (forward, reverse, `104/100`, volume already adjusted, a split outside the window), `history_window`, `needs`, each indicator's boundary and reasons (US4.1 to US4.9), units (US3.4), `series_key` stability (US6.4). Test-first |
| `tests/unit/test_technicals_reference.py` (new) | Every indicator against `reference-series.json` (TA-Lib and the `Fraction` work) and `hand-worked.json` (US5.1 to US5.3, SC-005). Test-first |
| `tests/unit/test_technicals_property.py` (new) | Hypothesis: SMA within the window's range, RSI in 0 to 100, ATR ≥ 0, distance from high ≤ 0 and from low ≥ 0 (US5.4); `split_adjust` with a split and its inverse gives the input |
| `tests/unit/test_technicals_speed.py` (new, `slow`) | SC-011 |
| `tests/unit/test_settings.py` | The `history_days` check for each count-based indicator, its message without values (REQ-019); defaults pass |
| `tests/unit/test_price_history_use_case.py` (new) | History pass with in-memory store and budget: order, a due price before any history request (US1.6), resume (US1.9), `no_source` (US1.8), failures (US1.10), split list rules (US2.4 to US2.6, including a provider with no split list), `use_adjusted_prices` switch (US2.7); the indicator step: all three groups (US3.5), configured parameters only (US3.1 to US3.3), `no_benchmark`, `own_benchmark`, `benchmark_history` (US4.3, US4.4), `splits_pending`. Test-first for the budget order |
| `tests/contract/test_eodhd.py`, `test_twelvedata.py` | Window request parameters; bars with and without high, low and volume; an invalid bar (`high < low`, close outside, non-positive) rejects the answer; EODHD split lists with forward, reverse and non-standard ratios, empty, malformed; each failure kind (REQ-022). Twelve Data: the window request and bars only |
| `tests/unit/test_calendars.py` | `session_back` across holidays; `sessions_between` |
| `tests/unit/test_cli.py` | The `import` lines and the `status` section from the contract, including `none yet`, hints and suffixes |
| `tests/unit/test_price_history_privacy.py` (new), `test_log_fields.py` | Seeded ISIN, symbol, price, volume and indicator value appear in no log record or span after an update and a failed one (SC-010). Test-first |
| `tests/integration/test_price_history_store.py` (new) | Migration `0005` on `0004` with slice 4 rows; bars round trip with exact decimals; checks and unique keys; split list versions; computing again adds nothing (US6.1, SC-006); a parameter change adds a value and keeps the old one (US6.2); the current value rule |
| `tests/integration/test_price_history_update.py` (new) | On PostgreSQL with replay and a frozen clock: 10 instruments in 20 requests (US1.2); 15 instruments over two days (US1.3); prices current after upgrading, then the Saturday after (US1.4, US1.5); 249 rows `limited` (US1.7); extension and a 3-week gap with no extra request (US2.1 to US2.3, SC-009); the split signal and a new list, then indicators on the new series (US2.4, US2.6, SC-008, US6.3) |
| `tests/integration/test_market_data_import.py` | `import` then `status` on the demo portfolio shows the new lines (US7.1 to US7.5) |

- Recordings are hand-written and synthetic. A window recording is generated from the reference series by the script, never from real data.
- The slice 4 tests that call `latest` gain the `first` argument; their recordings change only in `from` (R3).

### Documentation

| File | Change |
| --- | --- |
| `docs/brd/05-data-sources.md` | EODHD: raw prices, split-adjusted volume, split list on the free plan, one call per request whatever its length; 249 sessions is below 260, so such histories stay `limited` until they grow; indicators become available one by one (REQ-023); the smoke results (R13) |
| `docs/brd/08-configuration.md` | `technicals.history_days` must cover every configured count-based indicator; `use_adjusted_prices` means split-only |
| `docs/architecture/domain-model.md` | `PricePoint` high, low, `volume_adjusted`; `SplitEvent`, `PriceHistory`; `IndicatorValue` with component, reason and series key |
| `docs/architecture/test-strategy.md` | Reference values come from a script outside the suite, with its provenance in the fixture |
| `README.md` | What `Price history and indicators` in `status` means, and why histories take a day or two on the free plan |
| `docs/phases/phase-02-data-foundation.md` | Status column only, per the workflow |

## Project Structure

### Documentation (this feature)

```text
specs/013-price-history-technicals/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── cli.md
├── checklists/requirements.md
└── tasks.md             # /speckit-tasks
```

### Source Code (repository root)

```text
src/agentic_investment_research/
├── domain/{technicals.py, market_data.py}
├── application/
│   ├── price_history.py
│   ├── market_data.py, settings_models.py, status.py, importing.py, log_fields.py
├── infrastructure/
│   ├── market_data/{eodhd,twelvedata,calendars}.py
│   └── database/{price_history.py, market_data.py, tables.py, migrations/versions/0005_price_history.py}
└── interfaces/{composition.py, cli/main.py}

scripts/{make_indicator_references.py, smoke_providers.py}

tests/
├── unit/        test_technicals.py, test_technicals_reference.py, test_technicals_property.py,
│                test_technicals_speed.py, test_price_history_use_case.py,
│                test_price_history_privacy.py (+ changes to settings, calendars, cli, log tests)
├── contract/    test_eodhd.py, test_twelvedata.py
├── integration/ test_price_history_store.py, test_price_history_update.py (+ test_market_data_import.py)
└── fixtures/synthetic/{technicals/, recordings/providers/{eodhd,twelvedata}/<scenario>/}
```

**Structure Decision**: the existing single-package layered layout. Technicals get their own domain module; the history pass sits beside the market data update it extends.

## Spec changes made while planning

- **Twelve Data gets no split list** (maintainer, 2026-12-11): no market is routed to it, so its instruments stay `splits_pending` when adjusted prices are on (US2.5, REQ-005, Assumptions).

All three are in the spec, which stays `Draft` until approved:

- **Split-only adjustment**: from raw bars and EODHD's split list, at one extra request per instrument. This was decided with the maintainer (REQ-002, REQ-005, US1, US2, SC-008, SC-009, Running cost).
- **Hand-worked reference cases instead of a published Wilder example**: the published examples are images, and their spreadsheets are gone (US5.2, REQ-020, SC-005).
- **MACD seeding stated in TA-Lib's convention**: this is what the independent reference uses. Also, a `limited` history causes no history-only requests (REQ-006).

## Complexity Tracking

No constitution violations.
