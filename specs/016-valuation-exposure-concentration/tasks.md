# Tasks: Valuation, exposure and concentration

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/016-valuation-exposure-concentration/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/cli.md](contracts/cli.md), [contracts/settings.md](contracts/settings.md), [quickstart.md](quickstart.md)

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Pure configuration or fixtures with no behaviour of their own may use a named verification command instead.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel (different files, no dependencies).
- **[Story]**: the user story the task belongs to. Only in user story phases.
- `US1-AS2` means User Story 1, acceptance scenario 2.
- **TEST-FIRST**: high-risk behaviour, as listed in the constitution (principle II) and the spec's Testing line:
  - every money, weight and FX rule: conversion, round trips and cross rates, market value, weights and their rounding, returns, dividends and fees, exposure, top-N weight, effective number of holdings, and the price and currency effect;
  - the choice of price and rate;
  - missing and stale values;
  - keeping holdings, quantities and values out of logs and traces.

**Conventions**:

- **Short paths**: `domain/`, `application/`, `infrastructure/` and `interfaces/` are under `src/agentic_investment_research/`. `db/` is `infrastructure/database/`. `fixtures/` is `tests/fixtures/synthetic/`.
- **Made-up data**: every instrument, ISIN (with valid check digits), quantity, price, rate, amount and date in fixtures and tests is made up. No test reads `data/`, `.env` or `config/local/`.
- **Decimals**:
  - no `float` anywhere;
  - expected values are decimal strings and are compared exactly, except where research R3 and R4 allow `TOLERANCE = Decimal("1e-30")  # not a setting`, which the tests define once in `tests/valuation_helpers.py`;
  - the domain reuses `CONTEXT` (34 digits) and `_EXACT` from `domain/ledger.py` (research R2). Expose `_EXACT` under a public name `EXACT` there, without changing behaviour.
- **Unit tests** build `ValuationInput` and ledgers with helpers in `tests/valuation_helpers.py` (new), reusing `tests/ledger_helpers.py` for ledger rows.
- **Integration tests** use a new database each and a `FrozenClock`, as in specs 012 and 015. They import the demo portfolio the way `tests/integration/test_demo_portfolio.py` does.
- **Nothing is stored** (research R1): no migration and no table. `status` never writes and never calls a provider.

---

## Phase 1: Setup

- [X] T001 [P] Add `fixtures/valuation/portfolio-p.json` and a `README.md` beside it (research R16). The fixture holds:
  - **`ledger`**: one account, DKK settlement. Rows `b1`, `b2`, `s1` (spec 015 `r1_sale`), `f1`, `f2` (`us3_fx_buy_sell`), `e1` (buy 10 E at 100 EUR, `fx` 7.45 `amount_per_price`, amount −7,450 DKK, no fees), a `dividend` on B of 195 DKK, and a `tax_withheld` on B of −29.25 DKK.
  - **`instruments`**:
    - A: DKK, XCSE, stock, Industrials, DK;
    - B: USD, XNAS, stock, Technology, US;
    - E: EUR, XETR, etf broad, no sector, IE.
  - **`prices`**: A 140 DKK, B 55 USD, E 110 EUR, each dated V.
  - **`rates`**: USD/DKK 6.50 and EUR/DKK 7.46, dated V.
  - **`valuation_date`**: V.
  - **`expected`**: every value of US1-AS1, US2-AS1 and US2-AS2, US3-AS1 to US3-AS4, US4-AS1 to US4-AS4, and US5-AS1 to US5-AS4, as decimal strings.

  The README says the values are worked by hand from the spec and checked in research R16. Verify: `uv run python -c "import json,pathlib; json.loads(pathlib.Path('tests/fixtures/synthetic/valuation/portfolio-p.json').read_text())"`.

---

## Phase 2: Foundational

**Purpose**: settings, domain values, the rate book, the reader and the shared rebuild, which every story needs.

- [X] T002 [P] Add the log fields and event ([contracts/settings.md](contracts/settings.md), research R15):
  - `holdings` and `stale` in `LogFieldName` (`application/settings_models.py`), in `COUNT_FIELDS` (`application/log_fields.py`), and in `config/logging.yaml` after `matched`;
  - the event `portfolio_valued` in `Event`;
  - `SETTINGS_VERSION = 11` in `application/settings.py`.

  Tests:
  - `tests/unit/test_log_fields.py`: the event and fields are accepted as counts, a non-integer is dropped, and a user list without them drops them;
  - `tests/unit/test_settings.py`: version 11, and the shipped `logging.yaml` loads.
- [X] T003 [P] TEST-FIRST: add data-model.md `Rebuild.cash_only` to `domain/ledger.py`. It is filled from `_pair_cancellations` with every paired and unpaired cancelled row's `dedup_key`, defaults to empty, and changes no other output. Add `EXACT` (see Conventions).

  Tests in `tests/unit/test_ledger_rebuild.py::test_cash_only_*`:
  - `us3_cancelled_buy` and `us3_dividend_reversal` list exactly their paired rows;
  - an unpaired reversal is listed;
  - an ordinary buy is not.

  The existing ledger tests still pass.
- [X] T004 [P] Add the domain values of `domain/valuation.py`, with only their own checks (data-model.md "Shared", "Inputs" and "Results"):
  - data-model.md `ValuationReason` and `Missing` (`Missing.detail` is set only with `cost_unavailable`), and the `Num` and `Money` aliases;
  - `PriceUsed`, `RateUsed`, `AccountPosition`, `HoldingInput`, `CashInput` and `ValuationInput`;
  - `HoldingValue`, `AccountShare`, `Coverage`, `PortfolioValue`, `CashLine`, `ExposureGroup`, `Exposure`, `Concentration`, `ReturnTotals`, `Valuation` and `UnavailableItem`.

  Add `round_money` and `round_percent` (half-even, two decimals; research R13).

  Tests in `tests/unit/test_valuation_values.py`:
  - `Missing` refuses a detail with any other reason, with a message that carries no value;
  - `round_money` and `round_percent` on half-even ties (0.125 → 0.12, 0.135 → 0.14, −0.125 → −0.12).
- [X] T005 TEST-FIRST: implement data-model.md `RateQuote` and `RateBook` in `domain/conversion.py` (research R6):
  - `RateBook.rate`: data-model.md `RateBook.configured` gives `currency_not_configured`, nothing on or before the date gives `fx_rate_missing`, and otherwise the R6 key decides, with the newest date on or before the given day;
  - `RateBook.to_base`: direct pairs multiply exactly, inverted pairs divide once, and the base currency needs no rate;
  - `RateBook.convert`: through the base currency, with one quotient.

  Tests in `tests/unit/test_conversion.py::test_rate_*`:
  - US6-AS1: 100 USD → EUR = 100 × 6.50 ÷ 7.46, and a stored USD/EUR row is ignored;
  - US6-AS3: DKK→USD stored and used by division, base → base with no rate;
  - US6-AS4 (rates): two rates on one date in either order give the same choice; `providers.fx` beats another source, then `retrieved_at`, then the direct pair;
  - a rate dated after the date is never used;
  - the newest earlier rate is used for a date without one;
  - `currency_not_configured` and `fx_rate_missing`.
- [X] T006 Make `market_data._freshness_of` the public `value_freshness(calendars, calendar, as_of, until, max_age)` in `application/market_data.py`, where `until` is now or the end of a trade date (research R7). `market_data_status` calls it with now and gives the same output as before.

  Tests in `tests/unit/test_market_data_status.py`:
  - a value 1 session past `max_age` before `until` is stale, and fresh at `max_age`;
  - a calendar that is None or unknown gives stale;
  - the existing spec 012 status tests still pass.
- [X] T007 Add the `ValuationReader` port, `InstrumentInfo` and `SnapshotPrice` to `application/valuation.py` (data-model.md "Application values"). Add `PostgresValuationReader` in `db/valuation.py` (research R17), with one read-only transaction per call:
  - `instruments()`: identity, id, name, mic and `ReferenceFields` (data-model.md `InstrumentInfo.reference`);
  - `stored_prices(ids, on)`: per instrument, the `adjusted = false` points on the newest `as_of` on or before `on`, all of them on that date;
  - `snapshot_prices(broker)`: the linked holding rows' `last_price` and currency in the account's current snapshot, with `as_of` and `imported_at`;
  - `base_rates(base, on)`: every `fx_rates` row with `base` on one side, dated on or before `on`.

  Integration tests in `tests/integration/test_valuation_reader.py`, on synthetic rows written through the spec 012 store:
  - exact decimals round-trip;
  - adjusted bars are left out;
  - a price after `on` is left out;
  - two points on the newest date both come back;
  - only the current snapshot is read;
  - both rate directions come back;
  - nothing is written.
- [X] T008 Share the rebuild (research R8) in `application/positions.py`:
  - add `AccountRebuild` (account settings, entries, `Rebuild`) and `rebuild_accounts(reader, accounts, mappings, config, today)`;
  - change `reconciliation_status` to take the rebuilds instead of rebuilding;
  - update `positions_status` in `interfaces/composition.py`.

  Tests: the existing `tests/unit/test_positions_use_case.py` and `tests/integration/test_reconciliation.py` pass unchanged in what they assert. One new unit test checks that `rebuild_accounts` rebuilds each enabled account once, in `Imports` order.

**Checkpoint**: the settings load, the values and the rate book exist, the reader returns typed rows, and the reconciliation runs on shared rebuilds.

---

## Phase 3: User Story 1 - Value the portfolio in the base currency (Priority: P1) 🎯 MVP

**Goal**: market value per holding, in the trading currency and the base currency, with the source, as-of date and freshness of its inputs, and the portfolio value.

**Independent Test**: portfolio P valued in memory, against the fixture.

- [X] T009 [US1] TEST-FIRST: implement data-model.md `PriceCandidate` and `choose_price` in `domain/conversion.py` (research R5). It leaves out candidates after the date or in another currency, then applies the R5 key.

  Tests in `tests/unit/test_conversion.py::test_price_*`:
  - US1-AS7: a snapshot price at V−1 beats a provider price at V−3, and the provider wins on the same date;
  - US1-AS8: a snapshot price in another currency is ignored;
  - US6-AS4 (prices): the same date and source in any order gives the latest retrieval, then the highest close;
  - the routed source beats another provider on the same date;
  - a future date is ignored;
  - no candidates gives None.
- [X] T010 [US1] TEST-FIRST: implement the value part of `value_portfolio(inputs)` in `domain/valuation.py` (REQ-001, REQ-003, REQ-005, REQ-006, REQ-008, REQ-021; research R2, R11):
  - quantities are summed over the accounts (data-model.md `HoldingValue.quantity`, `HoldingValue.accounts`);
  - data-model.md `HoldingValue.value_trading` is `quantity × close`, exact;
  - `HoldingValue.value_base` goes through the `RateUsed`: a direct rate multiplies, an inverted one divides;
  - `Missing(price_missing)` makes both values missing, and a missing rate makes only `value_base` missing;
  - `HoldingValue.stale` is set when the price or the rate is stale;
  - data-model.md `PortfolioValue.value` is the exact sum of the available values, with `PortfolioValue.coverage`;
  - the cash lines are passed through outside it (data-model.md `CashLine`);
  - data-model.md `Valuation.unavailable` is sorted, and holdings are sorted by `identity_key`.

  Tests in `tests/unit/test_valuation_reference.py`:
  - US1-AS1: A 2,100.00, B 330.00 USD and 2,145.00, E 1,100.00 EUR and 8,206.00, total 12,451.00;
  - US1-AS2: each value carries its sources, dates and freshness, and A has no rate;
  - US1-AS4: `price_missing`, listed;
  - US1-AS5: `fx_rate_missing` on `value_base` only;
  - US1-AS6: E stale makes the portfolio stale, with the stale count;
  - US1-AS9: empty input gives value 0 and no error;
  - `currency_not_configured`;
  - fractional quantities;
  - one instrument in two accounts gives one holding with the account split (US4-AS6 values part);
  - negative cash shown as it is.
- [X] T011 [US1] Implement `ValuationConfig.from_settings` and the input building of `valuation_status` in `application/valuation.py` (research R5 to R7):
  - collect the held identities from the shared rebuilds at the end of today in `markets.timezone`;
  - read the prices and snapshot prices, and choose with `choose_price`, using the route from `providers.prices.routing`;
  - build the `RateBook` from `base_rates`;
  - work out freshness with `value_freshness`, using the instrument's calendar for prices and `providers.fx_calendar` for rates;
  - build the `CashInput`s from each rebuild's `cash_on(today)`, converted at today's rate;
  - pass `settings_hash` through.

  Tests in `tests/unit/test_valuation_use_case.py`, with in-memory readers and a fake `MarketCalendars`:
  - US1-AS3: a snapshot price of 54 USD gives 324.00 USD and 2,106.00 DKK, labelled `holdings_export`, with freshness from date D;
  - two accounts' snapshot prices on different dates give the newer;
  - a past instrument (no mic) is stale;
  - a price in another currency is left out;
  - cash per account and currency is converted (US7-AS2 values part);
  - `top_n` and the base currency come from the settings.

**Checkpoint**: portfolio P is valued, with provenance and missing and stale values marked.

---

## Phase 4: User Story 2 - Weights that add up (Priority: P1)

**Goal**: exact weights, and displayed weights that sum to exactly 100.00%.

**Independent Test**: portfolio P's weights and display, and B left out.

- [X] T012 [US2] TEST-FIRST: add the weights to `value_portfolio`, and `display_weights`, in `domain/valuation.py` (REQ-008 to REQ-010; research R12, R13):
  - data-model.md `HoldingValue.weight` is `value_base ÷ portfolio value`, one quotient;
  - a holding without `value_base` has `Missing` as its weight, and the coverage counts it;
  - a portfolio value of 0 or less gives `Missing(no_portfolio_value)`;
  - `display_weights` uses the largest-remainder rule with the target from R13, and breaks ties by `identity_key`.

  Tests in `tests/unit/test_valuation_reference.py`:
  - US2-AS1: 2,100/12,451, 2,145/12,451 and 8,206/12,451 at 34 digits;
  - US2-AS2: 16.86%, 17.23% and 65.91%, not 16.87%;
  - US2-AS3: B unavailable gives 10,306.00, incomplete with 1 left out, and A 2,100/10,306 and E 8,206/10,306;
  - `test_display_*`: equal remainders are broken by instrument id, and a single holding shows 100.00%;
  - `no_portfolio_value`.

---

## Phase 5: User Story 3 - Returns, dividends and fees in the base currency (Priority: P1)

**Goal**: unrealised return per holding and in total, plus realised return, dividends, tax withheld and fees.

**Independent Test**: portfolio P with its ledger, against the fixture.

- [X] T013 [US3] TEST-FIRST: add the costs and the unrealised return to `value_portfolio` in `domain/valuation.py` (REQ-011, REQ-012; research R11):
  - data-model.md `HoldingValue.cost_trading` is summed over the accounts when every account has it in one currency, else `Missing(mixed_currency)` or `Missing(cost_unavailable, detail)`;
  - data-model.md `HoldingValue.cost_base` is the settlement cost when it is in the base currency, else `Missing(cost_not_in_base)`;
  - data-model.md `HoldingValue.unrealised` is `value_base − cost_base`, exact, and `HoldingValue.unrealised_pct` is a quotient;
  - data-model.md `ReturnTotals` gives the totals with their coverage.

  Tests in `tests/unit/test_valuation_reference.py`:
  - US3-AS1: 406.50 (24.00%), 84.60 (4.11%), 756.00 (10.15%), and 1,247.10 on 11,203.90 (11.13%);
  - US3-AS5: a `cost_unknown` position keeps its value and weight, its unrealised return is unavailable with the reason, and the total says 1 left out;
  - `cost_not_in_base`;
  - `mixed_currency` across two accounts.
- [X] T014 [US3] TEST-FIRST: implement `domain/income.py` (REQ-013; research R9, R10):
  - `income_rows(entries, rebuilt, on)`: realised results from data-model.md `RealisedResult.result_settlement`, signed dividend amounts, negated `tax_withheld` and `fee` amounts, and trading fees (`fees or brokerage`) of `buy` and `sell` rows not in data-model.md `Rebuild.cash_only`, all dated on or before `on`;
  - the `IncomeSummary` per instrument and in total, each amount converted with `RateBook.to_base` at its trade date (data-model.md `IncomeRow.amount`, `IncomeLine`, `IncomeSummary`);
  - `value_portfolio` puts it in data-model.md `Valuation.income`.

  In `application/valuation.py`, the freshness of trade-date rates is judged at the end of the trade date (research R7).

  Tests in `tests/unit/test_income.py`:
  - US3-AS2: realised 56.50, 271.40 and 327.90 in total;
  - US3-AS3: trading fees 87.00, 69.00 and 156.00, with `fee` rows on their own line;
  - US3-AS4: gross 195.00, tax 29.25 and net 165.75;
  - US3-AS6: a USD dividend uses its trade date's rate, and without one it is `fx_rate_missing` and counted as left out;
  - US3-AS7: a closed position keeps realised, dividends and fees, and has no value;
  - a cancelled buy adds no fee;
  - a dividend reversal nets to 0;
  - an unlinked dividend counts in the total only.

---

## Phase 6: User Story 4 - Exposure and concentration (Priority: P1)

**Goal**: exposure by instrument, currency, sector and geography, the top-N weight and the effective number of holdings.

**Independent Test**: portfolio P, against the fixture.

- [X] T015 [US4] TEST-FIRST: add exposure and concentration to `value_portfolio` in `domain/valuation.py` (REQ-016 to REQ-019; research R12):
  - data-model.md `ExposureGroup.weight` is the exact sum of the group's weights, and a reference field that is unset goes to `unknown`;
  - data-model.md `Exposure.groups` are ordered as data-model.md says, with `unknown` last;
  - data-model.md `Concentration.top_n_weight` is (the sum of the N largest values) ÷ the portfolio value, with ties by `identity_key`, and `Concentration.covered`;
  - data-model.md `Concentration.effective_holdings` is the portfolio value² ÷ the sum of the squared values;
  - with no portfolio value, all of these are `Missing(no_portfolio_value)`.

  Tests in `tests/unit/test_valuation_reference.py`:
  - US4-AS1: DKK 16.86%, USD 17.23% and EUR 65.91% (exact values);
  - US4-AS2: sector with `unknown`, and geography;
  - US4-AS3: top 2 is 83.13%; the default 5 is 100.00% and covers 3;
  - US4-AS4: 2.03;
  - US4-AS5: two equal weights at the N-th place give the same result in any order, and the listed holdings are chosen by instrument id;
  - US4-AS6: two accounts appear once, with the split;
  - US4-AS7: B left out is counted in each figure;
  - a single holding gives 100%, 100% and 1.

---

## Phase 7: User Story 5 - Price effect and currency effect (Priority: P1)

**Goal**: each holding's unrealised return split into price effect and currency effect, summing exactly.

**Independent Test**: portfolio P, against the fixture.

- [X] T016 [US5] TEST-FIRST: add the effects to `value_portfolio` in `domain/valuation.py` (REQ-015; research R4):
  - the purchase rate is `cost_base ÷ cost_trading`;
  - data-model.md `HoldingValue.price_effect` is `(value_trading − cost_trading) × purchase rate`;
  - data-model.md `HoldingValue.currency_effect` is the unrealised return minus the price effect;
  - for a base-currency holding, the price effect is the unrealised return and the currency effect is 0;
  - if any input is missing, both effects are missing with its reason;
  - data-model.md `ReturnTotals` adds the totals and their coverage.

  Tests in `tests/unit/test_valuation_reference.py`:
  - US5-AS1: B 183.60 and −99.00;
  - US5-AS2: E 745.00 and 11.00;
  - US5-AS3: A 406.50 and 0;
  - US5-AS4: totals 1,335.10 and −88.00, summing to 1,247.10;
  - US5-AS5: a missing cost or rate leaves both effects out of the totals, counted.

**Checkpoint**: every hand-calculated value of the spec matches (SC-001, SC-003 to SC-006).

---

## Phase 8: User Story 6 - Conversion and the invariants (Priority: P1)

**Goal**: the calculations keep their invariants on any input.

**Independent Test**: property tests on generated portfolios.

- [X] T017 [US6] TEST-FIRST: add Hypothesis strategies to `tests/valuation_helpers.py` (research R16):
  - 1 to 30 holdings, 1 to 3 accounts and 1 to 4 currencies;
  - quantities, prices and rates with up to 6 decimals;
  - optional missing prices and rates;
  - duplicate prices and rates on one date.

  Add `tests/unit/test_valuation_property.py`, with at least 200 examples each:
  - **US2-AS4 and SC-002**: `|Σ weights − 1| ≤ TOLERANCE`, and `display_weights` sums to exactly 100.00;
  - **US6-AS2**: `|back − amount| ≤ |amount| × TOLERANCE` for any two configured currencies;
  - **US6-AS5**: for every complete holding, effects sum exactly to the unrealised return, the unrealised return equals value − cost exactly, and the values sum exactly to the portfolio value. The currency effect is within `|cost_trading| × TOLERANCE` of `value_trading × (rate − purchase rate)` (research R4);
  - **US6-AS6**: each exposure dimension sums exactly to Σ weights, `N/n ≤ top-N ≤ 1` when n ≥ N, and `1 ≤ effective ≤ n`;
  - **US6-AS7**: shuffled inputs and two runs give equal `Valuation`s.

  Fix any rule in `domain/` that the properties expose, with a unit test for each fix in `tests/unit/test_valuation_reference.py` or `tests/unit/test_conversion.py`.
- [X] T018 [P] [US6] Add `tests/unit/test_valuation_speed.py`, marked `slow` (SC-010): 100 holdings over 3 accounts, built from 5,000 generated rows, run through `rebuild_accounts` and `valuation_status` with in-memory readers, in under 3 seconds. Verify: `uv run pytest -m slow tests/unit/test_valuation_speed.py`.

---

## Phase 9: User Story 7 - The portfolio summary in `status` (Priority: P2)

**Goal**: the `Portfolio valuation` section of [contracts/cli.md](contracts/cli.md).

**Independent Test**: `status` on the demo portfolio and on an empty database.

- [X] T019 [US7] Complete `valuation_status` in `application/valuation.py` (REQ-020; research R14, R15):
  - data-model.md `FixItem` (valuation), one per holding and reason in `ValuationReason` order, with its detail: the routed price source, the pair, the currency, or the rebuild's reason;
  - data-model.md `ValuationStatus` with `reconciliation_flagged` (from the reconciliation's `counts["flagged"]`), `empty`, `names` and `counts` (`accounts`, `holdings`, `unavailable`, `stale`);
  - `StatusReport.valuation` in `application/status.py`.

  In `interfaces/composition.py`, `read_status` rebuilds once (T008), runs the reconciliation, then `valuation_status` with `PostgresValuationReader`, `ExchangeCalendars` and the settings hash. It logs `portfolio_valued` with the counts, sets them on the span, and on a failure logs `unexpected_error` with the type only and returns `failed=True`.

  Tests in `tests/unit/test_valuation_use_case.py`:
  - US7-AS3 and US7-AS5: the to-fix items for each reason, with their details;
  - US7-AS6: the flagged count;
  - US7-AS7: empty;
  - US7-AS4: the stale count;
  - the counts.

  A test in `tests/unit/test_valuation_privacy.py` (beside the composition run it already drives) checks that a raising reader gives `failed` and leaves the exit code unchanged.
- [X] T020 [US7] Add `_print_valuation` to `interfaces/cli/main.py`, following [contracts/cli.md](contracts/cli.md) exactly. It is called from `_print_status` after `_print_reconciliation`. Number formats come from `round_money`, `round_percent` and `display_weights`.

  Tests in `tests/unit/test_cli.py::test_status_valuation_*`:
  - US7-AS1: the heading with the base, the date and `not a tax calculation` (REQ-014, SC-003), and every line of the contract example;
  - US7-AS2: the cash block and its label;
  - US7-AS3: `incomplete: 1 holding left out` in the summary, exposure and concentration;
  - US7-AS4: `stale` marks and the count;
  - US7-AS5: `unavailable (<reason>)`, never 0 or blank, and the `To fix` texts;
  - US7-AS6: the reconciliation note;
  - US7-AS7: `nothing to value`;
  - `no_portfolio_value`;
  - `covers 3 holdings`;
  - the failure line.
- [X] T021 [P] [US7] TEST-FIRST: add `tests/unit/test_valuation_privacy.py` (REQ-023, US7-AS8, SC-009). Run `status` through the composition with in-memory readers seeded with a distinctive ISIN, quantity, price, rate and account label, and capture every log record and span attribute. None of the seeded values, nor any value, weight or return of the valuation, appears. Only the four counts and the event do.
- [X] T022 [US7] Add `tests/integration/test_valuation.py` (SC-008):
  - import the demo portfolio, resolve instruments, and fetch prices and rates through the recorded responses in `fixtures/recordings/providers/demo/` with a `FrozenClock`;
  - `status` then values each held demo instrument that has a price, labels the `holdings_export` prices, shows every as-of date, marks stale values once the clock is moved past `max_data_age_trading_days`, and shows the reconciliation note flagging 1 holding;
  - the weights display sums to 100.00%;
  - on an empty database the section says `nothing to value` and the command exits 0 (US7-AS7).

**Checkpoint**: `status` shows the portfolio summary end to end.

---

## Phase 10: Polish

- [X] T023 [P] Update the documentation ([plan.md](plan.md) "Documentation"):
  - `docs/architecture/domain-model.md`: `Holding` and `DailyPosition` as built, and the new rows;
  - `docs/brd/08-configuration.md`: the log fields, the event and version 11;
  - `docs/guide/logs-and-traces.md`: the event;
  - `docs/guide/how-it-works.md`: the valuation section, its price and rate rules, stale and unavailable, cash outside the weights, and `To fix`;
  - the phase file's status column, per the workflow.

  Verify: every row of the plan's documentation table is done, and the links resolve.
- [X] T024 Run every check in `CLAUDE.md`, with `--ignore` for `tests/integration/test_stack.py`, `test_image.py` and `test_compose.py`, then `uv run pytest -m slow tests/unit/test_valuation_speed.py`. Fix what fails. Verify: all pass.
- [X] T025 Walk through [quickstart.md](quickstart.md) "Automated checks". Every listed test exists, has the listed name pattern and passes. The "By hand" sections are for the maintainer (`.claude/rules/data-access.md`).

---

## Phase 11: Review fixes

Findings of the spec review, after the maintainer's decisions A to D on `spec.md` and `contracts/cli.md`.

- [X] R01 TEST-FIRST: one conversion function. `figures.apply_rate` is the only place a stored rate is applied; `to_base` and `RateBook.to_base` both use it. Reference tests with B stored DKK to USD (a holding, an account share, an income amount) in `test_valuation_reference.py::test_req004_*` and `test_income.py::test_req004_*`.
- [X] R02 TEST-FIRST: with holdings and none valued, `PortfolioValue.value` is `Missing` with the first reason, never `Amount(0)` (REQ-006). `test_valuation_reference.py::test_req006_*`.
- [X] R03 TEST-FIRST: decision C. `IncomeLine.stale_rates` and the `stale (rate <currency> <date>)` mark on an income line and on the total. `test_income.py::test_us7_as4_*`, `test_valuation_use_case.py`, `test_cli.py::test_status_valuation_an_income_line_*`.
- [X] R04 TEST-FIRST: decision D. With nothing to value, the income block, the stale count and `To fix` still print. `test_cli.py::test_status_valuation_nothing_to_value_*`, `test_valuation_use_case.py::test_us7_as7_every_position_sold_*`.
- [X] R05 Decision B: net dividends on every income line. `test_cli.py::test_status_valuation_shows_the_contract_example`. Tests for the `incomplete: <k> left out` mark on the concentration line and the `stale` mark on a cash line.
- [X] R06 `tests/integration/test_valuation.py` fetches the demo prices and rates from the recorded responses (T022), so USD holdings are valued from provider prices and converted; the direct writes use each instrument's trading currency.
- [X] R07 `quickstart.md` names the real tests.
- [X] R08 `docs/architecture/domain-model.md`: `DailyPosition`, `Exposure` and `Concentration` rows.
- [X] R09 TEST-FIRST: a foreign holding with a known cost of 0 has no purchase rate, so its effects are `cost_unavailable` with no rebuild reason; `To fix` says the cost is 0. `test_valuation_use_case.py::test_a_foreign_holding_with_a_known_cost_of_zero_*`, `test_cli.py::test_status_valuation_a_foreign_cost_of_zero_*`.
- [X] R10 TEST-FIRST: an income amount without a rate at its trade date is its own `fx_rate_missing` item (`FixItem.income_since`), after the holding items, one per instrument and currency, naming the oldest trade date without a rate, with the contract's wording; the holding has no false fx item. `test_valuation_use_case.py::test_an_income_amount_without_a_trade_date_rate_*`, `test_an_income_item_follows_the_holding_items_*`, `test_cli.py::test_status_valuation_an_income_fx_item_*`.
- [X] R11 TEST-FIRST: a cost of 0 gives one `cost_unavailable` item per holding, in the base currency too (`UnavailableFigure.PERCENT`), with the explicit marker `COST_IS_ZERO` as its detail; the CLI chooses its text from the marker. `test_valuation_use_case.py::test_a_cost_of_zero_in_the_base_currency_*`, `test_a_foreign_holding_with_a_known_cost_of_zero_*`, `test_cli.py::test_status_valuation_a_base_currency_cost_of_zero_*`, `test_status_valuation_a_foreign_cost_of_zero_*`.
- [X] R12 An income line converted from two currencies repeats the stale mark once per currency, in currency order. `test_cli.py::test_status_valuation_an_income_line_from_two_currencies_repeats_the_mark`.
- [X] R13 An income to-fix item follows the holding items even when its instrument sorts first. `test_valuation_use_case.py::test_a_holding_item_comes_before_an_income_item_of_an_earlier_name` (fails with the sort key removed).
- [X] R14 TEST-FIRST: the cost-of-0 text names which cost is 0 and only the figures unavailable: markers `COST_IS_ZERO` (both, and the base currency), `COST_TRADING_IS_ZERO` (purchase rate and effects), `COST_SETTLEMENT_IS_ZERO` (percentage), derived from the holding's unavailable figures. `test_valuation_use_case.py::test_a_trading_cost_of_zero_alone_*`, `test_a_settlement_cost_of_zero_alone_*`, `test_both_costs_of_zero_*`; `test_cli.py::test_status_valuation_a_trading_cost_of_zero_*`, `test_status_valuation_a_settlement_cost_of_zero_*`.
- [X] R15 TEST-FIRST: a base-currency holding with a cost of 0 names only the unrealised percentage: marker `COST_IS_ZERO_IN_BASE`, text `the cost is 0, so the unrealised percentage cannot be worked out` (the foreign both-costs-0 case keeps the full text). `test_valuation_use_case.py::test_a_cost_of_zero_in_the_base_currency_is_listed_with_the_marker`; `test_cli.py::test_status_valuation_a_base_currency_cost_of_zero_names_only_the_percentage`.

---

## Dependencies & Execution Order

- **Phase order**: Setup (T001), then Foundational (T002 to T008), then the user stories in order, then Polish.
- **Foundational**:
  - T002, T003 and T004 touch different files and can run together;
  - T005 needs T004;
  - T007 needs T004;
  - T008 needs nothing new.
- **`domain/valuation.py` tasks** run in order: T010, T012, T013, T015, T016. T014 (`domain/income.py`) needs T003, T005 and T010.
- **US1**: T009 needs T005. T010 needs T004, T005 and T009. T011 needs T006, T007, T008 and T010.
- **US6**: T017 needs T016 and T014. T018 needs T011 and T014.
- **US7**: T019 needs T002, T011 and T017. T020 needs T019. T021 needs T019. T022 needs T020.
- **Within a task**: finish it, with its tests passing, before starting the next.

## Parallel opportunities

- Foundational: T002, T003 and T004. T006 and T007 alongside T005.
- T014 (`domain/income.py`) alongside T012 or T015 once T010 is done.
- T018 alongside T019 to T020. T021 alongside T020.
- Polish: T023 alongside T024's first runs.

## Implementation strategy

- **MVP**: Phases 1 to 3 (US1). Portfolio P is valued in the base currency with provenance, and missing and stale values are marked.
- **US2 to US5** add weights, returns, exposure and the effects, each against the fixture. **US6** proves the whole by properties. **US7** makes it visible in `status`.
- 25 tasks.

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1, US1-AS2, US1-AS4 to US1-AS6, US1-AS9 (REQ-001, REQ-003, REQ-005 to REQ-007) | T010 | tests/unit/test_valuation_reference.py |
| US1-AS3 (REQ-002) | T011 | tests/unit/test_valuation_use_case.py |
| US1-AS7, US1-AS8 (REQ-002) | T009 | tests/unit/test_conversion.py |
| US2-AS1 to US2-AS3 (REQ-008 to REQ-010) | T012 | tests/unit/test_valuation_reference.py |
| US2-AS4 | T017 | tests/unit/test_valuation_property.py |
| US3-AS1, US3-AS5 (REQ-011, REQ-012) | T013 | tests/unit/test_valuation_reference.py |
| US3-AS2 to US3-AS4, US3-AS6, US3-AS7 (REQ-013) | T003, T014 | tests/unit/test_income.py, test_ledger_rebuild.py |
| US4-AS1 to US4-AS7 (REQ-016 to REQ-019) | T010, T015 | tests/unit/test_valuation_reference.py |
| US5-AS1 to US5-AS5 (REQ-015) | T016 | tests/unit/test_valuation_reference.py |
| US6-AS1, US6-AS3, US6-AS4 (REQ-004) | T005, T009 | tests/unit/test_conversion.py |
| US6-AS2, US6-AS5 to US6-AS7 (REQ-021, REQ-022) | T017 | tests/unit/test_valuation_property.py |
| US7-AS1 to US7-AS7 (REQ-010, REQ-014, REQ-020) | T019, T020, T022 | tests/unit/test_valuation_use_case.py, test_cli.py, tests/integration/test_valuation.py |
| US7-AS8 (REQ-023) | T002, T021 | tests/unit/test_log_fields.py, test_valuation_privacy.py |
| REQ-005 (freshness rule, trade dates) | T006, T011, T014 | tests/unit/test_market_data_status.py, test_valuation_use_case.py |
| REQ-001 (rebuilt positions, not the snapshot; shared rebuild) | T008, T011 | tests/unit/test_positions_use_case.py, test_valuation_use_case.py |
| Reader (research R17; nothing stored, R1) | T007 | tests/integration/test_valuation_reader.py |
| Edge cases: missing price and rate, `currency_not_configured`, future-dated values, stale and fresh mixed, duplicates, two accounts, fractional quantities, negative cash, `held_without_history` only in the note, zero total, single holding, base currency change (all costs `cost_not_in_base` under a new base), ETF geography from `country` | T005, T009 to T016, T019 | tests/unit/test_conversion.py, test_valuation_reference.py, test_valuation_use_case.py |
| SC-001, SC-003 to SC-006 | T010, T012 to T016 | tests/unit/test_valuation_reference.py, test_income.py |
| SC-002, SC-007 | T005, T009, T012, T017 | tests/unit/test_conversion.py, test_valuation_property.py |
| SC-008 | T022 | tests/integration/test_valuation.py |
| SC-009 | T021 | tests/unit/test_valuation_privacy.py |
| SC-010 | T018 | tests/unit/test_valuation_speed.py |
| Settings version and log fields ([contracts/settings.md](contracts/settings.md)) | T002 | tests/unit/test_settings.py, test_log_fields.py |
| Documentation (plan.md) | T023 | verify: the plan's docs table is done |
| Fixture (research R16) | T001 | verify: the JSON loads |
