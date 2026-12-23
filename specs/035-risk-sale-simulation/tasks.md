# Tasks: Risk measures and sale simulation

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/035-risk-sale-simulation/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/status.md](contracts/status.md), [contracts/simulation.md](contracts/simulation.md), [quickstart.md](quickstart.md)

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel (different files, no dependencies)
- **Short paths**: `domain/`, `application/` and `interfaces/` are under `src/agentic_investment_research/`
- **Made-up data** only. No test reads `data/`, `.env` or `config/local/`. No `float`; expected values are decimal strings worked out by hand.

---

## Phase 1: Setup

None: no new dependency, setting or migration.

---

## Phase 2: Foundational (refactors, no change in behaviour)

- [ ] T001 [P] Move the split-list loading and the "list usable for this price date" rule from `application/returns.py` to a new `application/split_lists.py` with public names, and use it from returns (research R3). No result changes: `tests/unit/test_returns_splits.py` and the other `test_returns_*.py` pass unchanged
- [ ] T002 [P] Move the assembly of `PolicyEvaluationInput` from `application/status_report.py` `_policy_status` to `policy_inputs` in `application/policy.py` (research R8), keeping the recent-high failure handling. Test that it builds the same inputs in `tests/unit/test_policy_status.py`

**Checkpoint**: all tests pass

---

## Phase 3: User Story 1 - Risk of each holding and of the portfolio (P1)

**Goal**: volatility, drawdown and beta for each holding and the portfolio.

**Independent Test**: the reference cases in memory with `min_history_days` 4.

- [ ] T003 [US1] TEST-FIRST: create `domain/risk.py` with the types of data-model.md (`RiskReason` and its precedence, `RiskGap`, `RiskSeries`, `RiskInput`, `Window`, `HoldingRisk`), daily returns, the window, volatility and maximum drawdown (US1-AS1, AS4 to AS6; REQ-003, REQ-005, REQ-008; research R2). Test in `tests/unit/test_risk_measures.py`
- [ ] T004 [US1] TEST-FIRST: in `domain/risk.py`, beta against each exchange's benchmark on aligned dates, with `no_benchmark`, `benchmark_history` and `no_variation` (data-model.md `BenchmarkBeta`; US1-AS2, AS7; REQ-006). Test in `tests/unit/test_risk_measures.py`
- [ ] T005 [US1] TEST-FIRST: in `domain/risk.py`, coverage and the portfolio series: covered holdings, rescaled weights, weight left out, left-out names and reasons, incomplete mark, `no_covered_holdings`, portfolio volatility, drawdown and betas (data-model.md `PortfolioRisk`; US2-AS8, AS9; REQ-009; research R5). Test in `tests/unit/test_risk_coverage.py`
- [ ] T006 [US1] TEST-FIRST: create `application/risk.py`: one series per instrument from a `ReturnsReader`, the split lists (T001), rates and market calendars, per research R3: one source, split-adjusted, converted at each date's rate, leading dates without a rate dropped, `history_incomplete`, `fx_rate_missing`, `splits_pending`, `insufficient_history` for no provider bars, the stale mark (US1-AS3, AS8; spec edge cases; REQ-001). Test in `tests/unit/test_risk_series.py`
- [ ] T007 [P] [US1] TEST-FIRST (request dates are privacy, rates are FX): extend `history_start` in `application/fx_history.py` to cover the risk window (REQ-004; research R9): earlier than the first transaction when needed, requests still from 1 January or the last date fetched, nothing asked with no transaction. Pass the window length through `MarketDataConfig` in `application/market_data.py`. Test in `tests/unit/test_fx_history.py`

**Checkpoint**: US1 works on its own

---

## Phase 4: User Story 2 - Correlations (P1)

**Goal**: the matrix and each holding's correlation to the rest.

**Independent Test**: as US1.

- [ ] T008 [US2] TEST-FIRST: in `domain/risk.py`, pairwise aligned dates and the correlation matrix, symmetric, diagonal 1, clamped to −1..1, `no_variation` (data-model.md `CorrelationMatrix`; US2-AS1, AS4, AS6; REQ-002, REQ-007; research R4). Test in `tests/unit/test_risk_correlation.py`
- [ ] T009 [US2] TEST-FIRST: in `domain/risk.py`, correlation to the rest, leaving out every listing of the same ISIN, `no_other_holdings`, and the `limited_by` name of a short window (US2-AS2, AS3, AS5, AS7; research R4, R5). Test in `tests/unit/test_risk_correlation.py`

**Checkpoint**: US1 and US2 work

---

## Phase 5: User Story 3 - Simulate a sale (P1)

**Goal**: policy results and concentration before and after a sale.

**Independent Test**: sales on reference portfolio R of spec 019 in memory.

- [ ] T010 [US3] TEST-FIRST: turn `concentration_after_purchase` in `domain/valuation.py` into `concentration_after_trade` with a signed amount: an ISIN group at 0 is dropped, a total of 0 is `no_portfolio_value` (research R7). Purchase results unchanged; new sale cases in `tests/unit/test_sale_simulation.py`
- [ ] T011 [US3] TEST-FIRST: create `domain/sale_simulation.py` with `SaleSimulation`: refuse a share outside (0, 1] or a listing not held (data-model.md "Rules"), change values, weights and portfolio value, drop a sold-out holding, and call `evaluate_policy` again (US3-AS1 to AS3, AS5, AS6; REQ-010, REQ-011). Depends on T010. Test in `tests/unit/test_sale_simulation.py`
- [ ] T012 [US3] TEST-FIRST: in `domain/sale_simulation.py`, take sold shares from the oldest open lots, so that a recent-high review starts at the oldest remaining lot; positions of a partial sale stay as they are, so the purchase-price drop is the same also at exactly the threshold (US3-AS4; research R7). Test both cost methods in `tests/unit/test_sale_simulation.py`
- [ ] T013 [US3] Create `application/simulation.py` with the sale use case: build inputs with `policy_inputs` (T002) from stored data only and return the policy part of `SimulatedSale` per contracts/simulation.md, deterministic and read-only (US3-AS5, AS7; REQ-013). Depends on T002, T011. Test in `tests/unit/test_simulation_use_case.py`

**Checkpoint**: US3 works on its own, without US1 and US2

---

## Phase 6: User Story 4 - Risk and concentration before and after (P1)

**Goal**: the four figures for a purchase and for a sale.

**Independent Test**: the reference cases of US4 in memory.

- [ ] T014 [US4] TEST-FIRST: in `domain/risk.py`, `TradeEffect` and `TradeSide` (data-model.md): one set of dates for both sides, correlation to the whole portfolio, weight left out per side, after figures unavailable when the traded instrument is not covered, concentration with ISIN listings counted once (US4-AS1 to AS7; REQ-012; research R6). Depends on T005, T009, T010. Test in `tests/unit/test_risk_trade_effect.py`
- [ ] T015 [US4] In `application/simulation.py`, give both use cases their effect, loading an unheld candidate's series, with its own failure boundary; build them in `interfaces/composition.py`, replacing `simulate_policy_purchase`, and update `tests/integration/test_policy.py` to the new name (contracts/simulation.md; research R10). Depends on T006, T013, T014. Test in `tests/unit/test_simulation_use_case.py`; run `tests/integration/test_policy.py` by path

**Checkpoint**: both simulations give policy results and effects

---

## Phase 7: User Story 5 - Risk in `status` (P2)

**Goal**: the risk section in `status` and its report.

**Independent Test**: `status` on the demo portfolio and on an empty database.

- [ ] T016 [US5] TEST-FIRST (logs): add `RiskStatus` to `application/risk.py` and `application/status.py`, and a `risk_section` to `application/status_report.py` with its own failure boundary, sharing the rebuilds and the valuation; add `risk_computed` to `application/log_fields.py`, with counts and reasons only (US5-AS2 to AS4; REQ-016). Test empty, failed and log contents in `tests/unit/test_risk_status.py`
- [ ] T017 [US5] Create `interfaces/cli/render/risk.py` per contracts/status.md, with the basis line, two decimals, marks, numbered matrix, empty and failed texts, and call it from `interfaces/cli/formatting.py` after the returns (US5-AS1; REQ-014). Depends on T016. Test in `tests/unit/test_risk_render.py`
- [ ] T018 [US5] Add the same section as tables to `interfaces/cli/status_markdown.py`, using the words of `render/risk.py` (US5-AS1). Test in `tests/unit/test_risk_render.py`
- [ ] T019 [US5] Add `tests/integration/test_risk.py`: `status` and `status --report` on the demo with `analytics.min_history_days` lowered, an empty database, one sale and one purchase on stored data with unchanged table row counts, two runs identical (US5-AS1, AS2; US3-AS7; SC-005). Run by path

**Checkpoint**: every story works

---

## Phase 8: Polish

- [ ] T020 [P] Property tests of REQ-015 in `tests/unit/test_risk_property.py`: symmetry and bounds, non-negative volatility and drawdown, scaling, input order, a missing close or rate never gives a number, a full sale equals never holding it
- [ ] T021 [P] TEST-FIRST: privacy test in `tests/unit/test_risk_privacy.py`: seeded names, ISINs, quantities, amounts, weights and figures appear in no log line or trace from `status` and both simulations (US5-AS4; REQ-016)
- [ ] T022 Update the documents listed in plan.md "Documents to update"
- [ ] T023 Run every fast check listed in `CLAUDE.md`
- [ ] T024 Run the [quickstart.md](quickstart.md) validation

---

## Dependencies & Execution Order

- Foundational, then US1, US2, US3, US4, US5, Polish
- US2 needs T003. US3 needs only Phase 2. US4 needs US1 to US3. US5 needs US1 and US2
- Tasks that share `domain/risk.py` or `domain/sale_simulation.py` run in order

## Parallel opportunities

- T001 with T002; T007 with T003 to T006
- Phase 5 (T010 to T013) beside Phases 3 and 4
- T020 with T021

## Implementation strategy

First usable increment: Phases 2 to 4 and 7 (risk in `status`). Then sale simulation (Phase 5) and the trade effect (Phase 6). The slice ships as one pull request.

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1, AS4 to AS6 | T003 | test_risk_measures.py |
| US1-AS2, AS7 | T004 | test_risk_measures.py |
| US1-AS3, AS8 | T006 | test_risk_series.py |
| US2-AS1, AS4, AS6 | T008 | test_risk_correlation.py |
| US2-AS2, AS3, AS5, AS7 | T009 | test_risk_correlation.py |
| US2-AS8, AS9 | T005 | test_risk_coverage.py |
| US3-AS1 to AS3, AS6 | T011 | test_sale_simulation.py |
| US3-AS4 | T012 | test_sale_simulation.py |
| US3-AS5, AS7 | T011, T013, T019 | test_simulation_use_case.py, test_risk.py |
| US4-AS1 to AS7 | T014, T015 | test_risk_trade_effect.py, test_simulation_use_case.py |
| US5-AS1 | T017, T018, T019 | test_risk_render.py, test_risk.py |
| US5-AS2, AS3 | T016 | test_risk_status.py |
| US5-AS4 | T016, T021 | test_risk_status.py, test_risk_privacy.py |
| REQ-001 | T001, T006 | test_risk_series.py |
| REQ-002 | T008 | test_risk_correlation.py |
| REQ-003, REQ-005, REQ-008 | T003 | test_risk_measures.py |
| REQ-004 | T007 | test_fx_history.py |
| REQ-006 | T004, T005 | test_risk_measures.py, test_risk_coverage.py |
| REQ-007 | T008, T009 | test_risk_correlation.py |
| REQ-009 | T005 | test_risk_coverage.py |
| REQ-010, REQ-011 | T010 to T012 | test_sale_simulation.py |
| REQ-012 | T014 | test_risk_trade_effect.py |
| REQ-013 | T013, T019 | test_simulation_use_case.py, test_risk.py |
| REQ-014 | T017, T018 | test_risk_render.py |
| REQ-015 | T020 | test_risk_property.py |
| REQ-016 | T016, T021 | test_risk_privacy.py |
