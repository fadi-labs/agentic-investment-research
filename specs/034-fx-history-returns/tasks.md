# Tasks: Exchange-rate history and returns

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/034-fx-history-returns/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/provider.md](contracts/provider.md), [contracts/cli.md](contracts/cli.md), [quickstart.md](quickstart.md)

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel (different files, no dependencies)
- **Short paths**: `domain/`, `application/`, `infrastructure/` and `interfaces/` are under `src/agentic_investment_research/`
- **Made-up data** only. No test reads `data/`, `.env` or `config/local/`. No `float`; expected values are decimal strings.

---

## Phase 1: Setup

None: no new dependency or setting.

---

## Phase 2: Foundational

- [X] T001 [P] TEST-FIRST: create `domain/returns.py` with the period dates of the spec's "period" term (`1m`, `3m`, `ytd`, `1y`, `since_start`; month-end clamping; S is the day before the first share movement for `since_start`) and the reasons of data-model.md "Reasons" with their precedence. Test leap years, month ends and precedence in `tests/unit/test_returns_periods.py`
- [X] T002 [P] TEST-FIRST: add `moves` to `Rebuild` in `domain/ledger.py` (data-model.md "Move"; research R6): the shares applied as arriving from or leaving to outside, never those of a corporate event, redemption, split or spin-off. No existing result changes. Test each case in `tests/unit/test_ledger_rebuild.py`

**Checkpoint**: all tests pass

---

## Phase 3: User Story 1 - Exchange-rate history (P1)

**Goal**: the daily rates the periods need are fetched once and kept.

**Independent Test**: update twice on recordings; the second run stores and asks nothing.

- [X] T003 [P] [US1] Add `history` and `parse_history` to `FxProvider` in `application/market_data.py` and to `infrastructure/market_data/frankfurter.py`, with `RateSeriesResult`, per contracts/provider.md and research R1 and R3 (US1-AS5, REQ-001). Contract cases listed in the contract, on hand-written recordings, in `tests/contract/test_frankfurter.py`
- [X] T004 [P] [US1] Add migration `0011` and the table in `infrastructure/database/tables.py` for data-model.md `fx_history_fetches` (all fields; append-only trigger), and to `MarketDataStore` and `infrastructure/database/market_data.py`: read the fetch rows, read the first transaction date, and store one answer's rates and row in one transaction, adding no rate twice (REQ-002, REQ-003). Update `tests/market_data_fakes.py`. Test in `tests/integration/test_fx_history_store.py` (run by path)
- [X] T005 [US1] TEST-FIRST (the request's date range is privacy, the dates of rates are FX): create `application/fx_history.py`: the start of the history needed (REQ-002, using T001 and the FX calendar), the years due (data-model.md `fx_history_fetches`; research R2), one request per currency and year from 1 January or the last publication date, through the existing send path; `published_at` as for latest rates (US1-AS1 to AS3, REQ-002). Depends on T003, T004. Test in `tests/unit/test_fx_history.py`
- [X] T006 [US1] Call it from `application/market_update.py` after the latest rates, with its own failure boundary per currency and as a step; add the outcome to `MarketDataSummary`, the log event to `application/log_fields.py` (counts and currency codes only) and the `Rate history` line of contracts/cli.md to the import summary in `interfaces/cli/render/import_summary.py` (US1-AS4, REQ-004, REQ-018). Test failure, rate limit and unchanged exit code in `tests/unit/test_fx_history.py` and `tests/unit/test_market_data_use_case.py`

**Checkpoint**: US1 works on its own

---

## Phase 4: User Story 2 - Time-weighted return (P1)

**Goal**: TWR per period for the portfolio and each holding.

**Independent Test**: the reference cases in memory.

- [X] T007 [US2] TEST-FIRST: in `domain/returns.py`, build flows (data-model.md "Flow") from the ledger entries and the `Rebuild`, per REQ-008, REQ-009, REQ-011 and research R6: each canonical transaction type, cancelled pairs, unpaired dividend reversals, fees with and without an instrument, tax on interest (no flow), moves valued at market value. Depends on T001, T002. One test per type in `tests/unit/test_returns_flows.py`
- [X] T008 [US2] TEST-FIRST: in `domain/returns.py`, chain TWR over day values and flows for a listing and for the portfolio (research R7; data-model.md "Which instruments and dates"), leaving out zero-denominator days and flagging a holding not held all period (US2-AS1 to AS7; spec edge cases: sold and rebought, closed before E, two listings). Reference values in `tests/unit/test_returns_reference.py`, with helpers in `tests/returns_helpers.py`
- [X] T009 [US2] TEST-FIRST: create `application/returns.py`: a `ReturnsReader` port (the `ValuationReader` reads plus all stored price points up to E), choose each date's price and rate with `choose_price` and `RateBook`, refuse stale ones (research R4), and hand day values to the domain for every configured period (REQ-005, REQ-006, REQ-011). Test the choice and the dates asked for in `tests/unit/test_returns_use_case.py`
- [X] T010 [P] [US2] Implement the price point read in `infrastructure/database/valuation.py`, read-only, unadjusted points only (REQ-006). Test in `tests/integration/test_valuation_reader.py` (run by path)

**Checkpoint**: US2 works on its own

---

## Phase 5: User Story 3 - Money-weighted return (P1)

- [X] T011 [US3] TEST-FIRST: add XIRR to `domain/returns.py` per research R8 and REQ-013: growth factor over the span, fixed grid and bisection, `no_solution` for none or several roots or a span of 0, per year from 365 days (US3-AS1 to AS3). Reference values in `tests/unit/test_returns_xirr.py`. Depends on T007, T008

**Checkpoint**: US3 works on its own

---

## Phase 6: User Story 4 - Never estimated, never shortened (P1)

**Goal**: every figure that cannot be worked out has its reason.

**Independent Test**: remove one input at a time.

- [X] T012 [US4] TEST-FIRST: in `domain/returns.py`, `period_before_start`, `price_missing` and `fx_rate_missing` with their date and pair, `no_portfolio_value`; the portfolio is unavailable when any instrument held in the period lacks a needed input, naming it, while other holdings keep their figures (US4-AS1, AS2, AS3, AS6; REQ-012). A later price or rate is never used. Test in `tests/unit/test_returns_unavailable.py`
- [X] T013 [US4] TEST-FIRST: `ledger_incomplete` from not-applied rows of share types, per REQ-010, for the instrument and portfolio, or the portfolio alone without an instrument; cost-only reasons change nothing (US4-AS4, AS5). Test each `NotAppliedReason` in `tests/unit/test_returns_unavailable.py`
- [X] T014 [US4] TEST-FIRST: `splits_pending` per research R5: match listed splits to ledger share changes within 7 days, a price before an ex-date never values a date on or after it; load split lists in `application/returns.py` (REQ-006, REQ-012; spec edge case). Test booked early, on time, late and not at all in `tests/unit/test_returns_splits.py`
- [X] T015 [P] [US4] Property tests of REQ-017 in `tests/unit/test_returns_property.py`: no flows gives the change in value; splitting a period chains to the same TWR; scaling changes nothing; storage order changes nothing; a removed price or rate never gives a number

**Checkpoint**: US4 works on its own

---

## Phase 7: User Story 5 - Benchmark and `status` (P2)

**Goal**: the returns are shown beside their benchmarks, with the basis.

**Independent Test**: `status` on the demo portfolio and on an empty database.

- [X] T016 [US5] TEST-FIRST: benchmark price return in the base currency over S and E, split-adjusted with `split_adjust`; per holding by its exchange, for the portfolio one per exchange held in the period; `no_benchmark`, `benchmark_history`, `splits_pending`; difference in points (US5-AS2 to AS4; REQ-014; data-model.md "BenchmarkReturn"), in `domain/returns.py` and `application/returns.py`. Test in `tests/unit/test_returns_benchmark.py`
- [X] T017 [US5] Add the returns section to `application/status.py` and `application/status_report.py` with its own failure boundary, reusing the account rebuilds, and the `returns_computed` log event with counts only (research R9); wire in `interfaces/composition.py`; `status` sends no request (US5-AS5, AS6, AS7, AS8; REQ-015, REQ-018). Test failure isolation, empty database, identical reruns and logs and traces with seeded values in `tests/unit/test_returns_status.py` and `tests/unit/test_returns_privacy.py`
- [X] T018 [US5] Render the section of contracts/cli.md in a new `interfaces/cli/render/returns.py`, called from `render/status.py`, with the basis lines (REQ-016), XIRR labels, two decimals, reasons and the reconciliation note; add it to `interfaces/cli/status_markdown.py` for `--report` with escaped names (US5-AS1; REQ-015). Test in `tests/unit/test_returns_render.py`
- [X] T019 [US5] End to end on the demo portfolio with recorded prices and rates: `import` twice, then `status` and `status --report` (SC-001, SC-002, SC-005) in `tests/integration/test_returns.py` (run by path)

**Checkpoint**: all stories work

---

## Phase 8: Polish

- [X] T020 Update `README.md`, `docs/guide/reference.md`, `docs/guide/market-data.md`, `docs/brd/05-data-sources.md`, `docs/architecture/domain-model.md` and `docs/brd/decision-log.md` per plan.md "Docs to update" and `.claude/rules/docs-sync.md`
- [X] T021 Run every fast check in `CLAUDE.md` and the automated part of `quickstart.md`

---

## Dependencies & Execution Order

- T001 and T002 first. US1 (T003 to T006) and US2 (T007 to T010) can then run side by side.
- US3, US4 and US5 need US2. US5's end-to-end task (T019) also needs US1.
- Parallel: T001 with T002; T003 with T004; T010 and T015 beside their neighbours.
- **First useful increment**: US1 to US4 give correct figures in code; US5 puts them on screen. The slice is delivered only with all five.

## Coverage

| Scenario or requirement | Task | Proved by (tests/) |
| --- | --- | --- |
| US1-AS1 to AS3 (REQ-002, REQ-003) | T004, T005 | unit/test_fx_history.py, integration/test_fx_history_store.py |
| US1-AS4 (REQ-004) | T006 | unit/test_fx_history.py |
| US1-AS5 (REQ-001) | T003 | contract/test_frankfurter.py |
| US2-AS1 to AS7 (REQ-005 to REQ-009, REQ-011) | T007, T008, T009, T010 | unit/test_returns_flows.py, test_returns_reference.py, test_returns_use_case.py |
| US3-AS1 to AS3 (REQ-013) | T011 | unit/test_returns_xirr.py |
| US4-AS1 to AS3, AS6 (REQ-012) | T001, T012 | unit/test_returns_unavailable.py |
| US4-AS4, AS5 (REQ-010) | T002, T013 | unit/test_returns_unavailable.py |
| Splits (REQ-006) | T014 | unit/test_returns_splits.py |
| REQ-017 | T015 | unit/test_returns_property.py |
| US5-AS1 (REQ-015, REQ-016) | T018, T019 | unit/test_returns_render.py, integration/test_returns.py |
| US5-AS2 to AS4 (REQ-014) | T016 | unit/test_returns_benchmark.py |
| US5-AS5 to AS8 (REQ-018) | T017 | unit/test_returns_status.py, test_returns_privacy.py |
