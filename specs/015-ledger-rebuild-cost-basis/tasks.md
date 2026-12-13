# Tasks: Ledger rebuild, lots and cost basis

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/015-ledger-rebuild-cost-basis/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/cli.md](contracts/cli.md), [contracts/settings.md](contracts/settings.md), [quickstart.md](quickstart.md)

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Pure configuration or fixtures with no behaviour of their own may use a named verification command instead.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: The user story this task belongs to; only in user story phases
- `US1-AS2` means User Story 1, acceptance scenario 2
- **TEST-FIRST**: high-risk behaviour, as listed in the constitution (principle II) and in the spec's Testing line:
  - every rule that moves quantity, cost or cash: each type, cancellation pairing, corporate events, and the split with redemption;
  - average cost and FIFO;
  - realised results;
  - the reconciliation tolerance;
  - keeping holdings, quantities and amounts out of logs and traces.

**Conventions**:

- **Short paths**: `domain/`, `application/`, `infrastructure/` and `interfaces/` are under `src/agentic_investment_research/`. `db/` is `infrastructure/database/`. `fixtures/` is `tests/fixtures/synthetic/`.
- **Made-up data**: every instrument, ISIN (valid check digits), quantity, price, amount and date in fixtures and tests is made up. No test reads `data/`, `.env` or `config/local/`.
- **Decimals**:
  - No `float` anywhere.
  - Expected values are decimal strings in fixtures, and are compared exactly, except where US5-AS1 allows one unit in the last digit (research R3).
  - The domain's working context is `prec=34, ROUND_HALF_EVEN` with traps, marked `# not a setting` (research R3).
- **Unit tests** build `LedgerEntry` values with a small helper in `tests/ledger_helpers.py` (new), so a case reads like the spec: type, date, instrument, quantity, price, fees, amount, FX.
- **Integration tests** use a new database each and a `FrozenClock`, as in spec 012. The demo portfolio is imported the way `tests/integration/test_demo_portfolio.py` does it.
- **Not stored** (research R1): no migration and no table. `status` never writes.

---

## Phase 1: Setup

- [X] T001 [P] Add `fixtures/ledger/reference-cases.json` (research R16). It holds the hand-calculated cases, each with:
  - `rows`: canonical fields as strings;
  - `method`: `average`, `fifo` or `both`;
  - `allocations`;
  - `expected`: lots with remaining quantity and cost, positions on named dates, cash, realised results and not-applied rows, all as decimal strings or `"unavailable:<reason>"`.

  The cases are:
  - `us1_types`: US1-AS1 and US1-AS2;
  - `r1_*`: US2-AS1 to US2-AS4, under each method;
  - `us3_split_event` and `us3_split_row`: US3-AS1 and US3-AS2, after R1's average sale;
  - `us3_fx_buy_sell`: US3-AS3 and US3-AS4;
  - `us3_cancelled_buy` and `us3_dividend_reversal`: US3-AS5 and US3-AS7;
  - `us4_exchange`: US4-AS1;
  - `us4_redemption_with_entry` and `us4_redemption_without_entry`: US4-AS2 to US4-AS4.

  A `README.md` beside the file says the values are worked by hand from the spec and research R8, R9 and R12. Verify: `uv run python -c "import json,pathlib; json.loads(pathlib.Path('tests/fixtures/synthetic/ledger/reference-cases.json').read_text())"`.
- [X] T002 [P] Add the Nordnet split-with-redemption sample, `fixtures/brokers/nordnet/transactions-split-redemption.csv` (UTF-8, tab-separated, the 30 columns of brd/07), and its `transactions-split-redemption.expected.json` (REQ-009, research R16). The sequence:
  - the purchase of 100 E for 10,000.00 DKK;
  - on day 1, `SPLIT OVERF.  VP` 100 E and `SPLIT INDLÆG  VP` 100 E, plus R coming in, all with 0.00;
  - on day 2, `INDLØSNING OVERF. VP` R and `INDLØSNING VÆRDIPAPIR LIKVID` R, each with 1,200.00 DKK;
  - on day 5, `UDBYTTESKAT` with R's quantity.

  E and R get made-up ISINs with valid check digits.

  Test in `tests/contract/test_broker_mappings.py::test_nordnet_split_redemption_sample`: the sample parses through `config/brokers/nordnet.yaml` to its expected canonical rows (types `transfer_out`, `transfer_in`, `corporate_action`, `tax_withheld`; outgoing quantities negative). Verify also: `uv run python scripts/check_broker_signatures.py` passes.

---

## Phase 2: Foundational

**Purpose**: settings, domain values, the reader and the port that every story needs.

- [X] T003 [P] TEST-FIRST: add the `cost_allocations` area ([contracts/settings.md](contracts/settings.md), research R13).
  - `CostAllocationEntry` with data-model.md `CostAllocationEntry.isin`, `CostAllocationEntry.original_isin`, `CostAllocationEntry.date` and `CostAllocationEntry.cost_fraction`.
  - `CostAllocationsSettings` with data-model.md `CostAllocationsSettings.entries` (no repeated event).
  - `Settings.cost_allocations`, in `application/settings_models.py`.
  - `SETTINGS_VERSION = 10` in `application/settings.py`.
  - `cost_allocations` added to `_AREAS_WITH_INSTRUMENTS` in `infrastructure/settings/loader.py`.
  - The shipped `config/cost_allocations.yaml` with `entries: []` and the contract's comment.

  Tests in `tests/unit/test_settings.py::test_cost_allocations_*` (US4-AS5, settings part):
  - a valid entry loads, with a `date` and an exact `Decimal`;
  - `cost_fraction` of 0, 1, −0.1 and 1.5, a bad check digit, equal ISINs, a bad date, an unknown key and a repeated event each stop start-up;
  - each message names the file and key path and contains no ISIN, date or fraction;
  - an unknown name inside the area is not shown;
  - the shipped file loads;
  - under `dev` the entries come from `config/local/cost_allocations.yaml`, using a temporary root, never the real folder;
  - the settings hash changes when an entry changes.
- [X] T004 [P] Add the log fields ([contracts/settings.md](contracts/settings.md), research R18):
  - `accounts`, `transactions`, `not_applied`, `flagged` and `matched` in `LogFieldName` (`application/settings_models.py`) and in the default `allowed_fields` of `config/logging.yaml`;
  - the event `positions_reconciled` in `application/log_fields.py`.

  Tests in `tests/unit/test_log_fields.py`: the event and fields are accepted; a user list without them drops them.
- [X] T005 [P] Add the domain values, with no rules yet beyond their own checks:
  - in `domain/ledger.py`:
    - `CostBasisMethod` and `NotAppliedReason` (data-model.md Enumerations);
    - `Unavailable` and `Figure`;
    - `LedgerEntry`: data-model.md `LedgerEntry.instrument` and `LedgerEntry.unresolved` are never both set;
    - `CostAllocation`: data-model.md `CostAllocation.fraction` is strictly between 0 and 1;
    - `RebuildConfig`;
    - `Lot`: data-model.md `Lot.remaining_quantity` is 0 or more;
    - `PositionState`, `CashBalance`, `RealisedResult`, `NotAppliedRow` and `AllocationGap`;
    - the `Rebuild` result with its timeline lookups `position_on`, `positions_on` and `cash_on` (research R11; data-model.md `Rebuild`);
    - the decimal context constant.
  - in `domain/reconciliation.py`: `HoldingFigure`, `ReconcileFlag`, `ReconcileLine` and `Reconciliation` (data-model.md "Values the reconciliation gives").

  Tests in `tests/unit/test_ledger_values.py`:
  - the checks above refuse bad values with messages that carry no value;
  - `Figure` is never a number with a reason;
  - the timeline lookup gives the last change on or before a date, and nothing before the first (bisection on a hand-built timeline).
- [X] T006 Add the `PositionsReader` port and `SnapshotHoldings` in `application/positions.py` (data-model.md "Application values"). Add `PostgresPositionsReader` in `db/positions.py` (research R14). It reads:
  - `ledger_entries(broker)`: the account's transactions left-joined to `instrument_links` and `instruments`, giving data-model.md `LedgerEntry.instrument` as an `Identity`, or `LedgerEntry.unresolved` from the link's reason, or neither for a row without an instrument field;
  - `current_holdings(broker)`: the current snapshot as `current_snapshot` picks it, with each holding row's link (data-model.md `HoldingFigure.instrument` and `HoldingFigure.unresolved`);
  - `instrument_names()`.

  Everything is read in one read-only transaction per call. Integration tests in `tests/integration/test_positions_reader.py`, on an imported synthetic ledger:
  - exact decimals and `pair_ref` round-trip;
  - a resolved row has its identity, an unresolved one its reason, and a deposit has neither;
  - only the current snapshot's rows are returned;
  - an account with no snapshot gives None;
  - nothing is written.

**Checkpoint**: settings load, values exist, and the reader returns typed rows.

---

## Phase 3: User Story 1 - Rebuild positions and cash from the ledger (Priority: P1) 🎯 MVP

**Goal**: quantity per instrument and cash per currency at the end of every date, with the rows not applied listed.

**Independent Test**: a synthetic ledger with every canonical type, rebuilt without a database, against the `us1_types` case.

- [X] T007 [US1] TEST-FIRST: implement `rebuild(entries, config, until)` in `domain/ledger.py` for quantities and cash.
  - **Order** (research R5): sort by `(trade_date, phase, dedup_key)`, and leave out rows after `until`.
  - `buy` adds a lot (cost comes in T008) and `sell` removes shares oldest first. A sale's cash is its amount.
  - `dividend`, `interest`, `fee`, `tax_withheld`, `deposit` and `withdrawal` are cash only.
  - `corporate_action` and `unclassified` are cash only and listed with their reason.
  - A share-moving row with an unresolved link is cash only and listed `instrument_unresolved` (REQ-004).
  - A share-moving row without a quantity is listed `quantity_missing`.
  - Cash is kept per currency, never converted.
  - The timeline records each change (research R11).
  - The not-applied list follows data-model.md `NotAppliedRow` order.

  Tests in `tests/unit/test_ledger_rebuild.py::test_type_*` and `::test_not_applied_*`:
  - US1-AS1 (cash 7,999.50 DKK, 10 A) and US1-AS2 (6 A from the sale's date, 10 the day before);
  - US1-AS3 (USD and DKK kept apart);
  - US1-AS4 and US1-AS5;
  - US1-AS6 (empty before the first row);
  - fractional quantities kept exactly;
  - several rows of one instrument on one date applied in the fixed order;
  - `until` leaves later rows out.

  The rows of `us1_types` in `tests/unit/test_ledger_reference.py` pass for quantities and cash (SC-001).

**Checkpoint**: positions and cash rebuild for ordinary ledgers.

---

## Phase 4: User Story 2 - One lot per purchase, cost basis by the configured method (Priority: P1)

**Goal**: lots with their cost, the two books, and realised results by `analytics.cost_basis_method`.

**Independent Test**: the `r1_*` cases under `average` and `fifo`.

- [X] T008 [US2] TEST-FIRST: add the two books to `rebuild` in `domain/ledger.py` (research R2, R3, R10) for rows whose price, fees and amount share one currency:
  - **Lot cost**: data-model.md `Lot.cost_trading` and `Lot.cost_settlement` are `quantity × price + fees` and `−amount`, with fees taken from `fees`, then `brokerage`, then 0.
  - **The average book** keeps quantity and cost. The cost that leaves is `cost × sold ÷ held`, and what stays is a subtraction.
  - **The lot book** keeps data-model.md `Lot.remaining_cost_trading` and `Lot.remaining_cost_settlement`, oldest first, and the partly sold lot takes the quotient.
  - **Reported figures**: data-model.md `PositionState.cost_trading` and `PositionState.cost_settlement` follow `RebuildConfig.method`, while `PositionState.average_cost_trading` always comes from the average book.
  - **Realised results**: data-model.md `RealisedResult.result_trading` and `RealisedResult.result_settlement` are proceeds net of fees minus the cost that left. They are unavailable when either side is (REQ-015).
  - **A position that closes** resets both books.

  Tests:
  - the `r1_*` cases in `tests/unit/test_ledger_reference.py`: lots 1,029 and 1,229, average 112.90; average sale 564.50 and 56.50; FIFO sale 514.50 and 106.50; lots 5 and 10 remaining (US2-AS1 to US2-AS4, SC-002);
  - in `tests/unit/test_ledger_rebuild.py`: one lot per purchase; the same rows under both methods differ only in cost and result; close then buy again starts a new average.

---

## Phase 5: User Story 3 - Hand-calculated cases for splits, foreign currency and cancellations (Priority: P1)

**Goal**: the cases that usually go wrong match the worked values exactly.

**Independent Test**: the `us3_*` cases.

- [X] T009 [US3] TEST-FIRST: add the two currencies in `domain/ledger.py` (research R9), converting only with the row's own `fx_rate` and `fx_direction`.
  - Fees in the trading currency are used as they are. Fees in the settlement currency are converted, and fees in a third currency give an unavailable trading figure.
  - A sale's trading proceeds are `quantity × price − fees in trading`.
  - Without a needed rate, the trading figure is unavailable and the row is listed `fx_rate_missing` (REQ-013).
  - Lots of one position in two settlement currencies make the position's settlement cost unavailable, listed `mixed_currency`, until it closes.

  Tests: `us3_fx_buy_sell` (505 USD and 3,434 DKK; average 50.50 and 343.40; results 33 USD and 271.40 DKK; 6 left at 303 USD and 2,060.40 DKK; US3-AS3, US3-AS4). Also both directions of the rate, and the `fx_rate_missing` and `mixed_currency` edge cases, in `tests/unit/test_ledger_rebuild.py`.
- [X] T010 [US3] TEST-FIRST: add cancellation pairing to `domain/ledger.py` (research R6, REQ-003), as a pre-pass over the whole ledger.
  - Group by `(type, pair_ref)`. Originals have `reversal` false and `cancelled_on` set; reversals have `reversal` true. Pair in `dedup_key` order.
  - Paired rows count in cash only.
  - A leftover reversal, or one without `pair_ref`, is `unpaired_reversal`. A leftover original is `unpaired_cancellation`, and creates no lot.
  - Both kinds of leftover still count in cash.

  Tests:
  - `us3_cancelled_buy` and `us3_dividend_reversal` (US3-AS5, US3-AS7);
  - in `tests/unit/test_ledger_rebuild.py`: unpaired cases (US3-AS6), a reversal booked on a later date than its original, two pairs under one `pair_ref`, and a cancelled sell.
- [X] T011 [US3] TEST-FIRST: add corporate events and `split` rows to `domain/ledger.py` (research R7, REQ-007).
  - **Grouping**: on one date, transfers with amount 0 form an event when there is at least one in and one out.
  - **Outgoing** rows remove shares oldest first in both books, and the removed lots are carried.
  - **Carried cost** goes to the single incoming instrument. Allocation comes in T013.
  - **Incoming quantity** is spread over the carried lots in proportion to their remaining quantity, with the remainder on the last lot. Lots keep data-model.md `Lot.trade_date` and `Lot.source`.
  - **No realised result** arises.
  - **A `split` row** rescales the position and its lots, with the cost unchanged. Its quantity is the number of shares added or removed.
  - **An incoming trading currency** that differs from the outgoing one gives an unavailable trading cost, listed `currency_changed`.

  Tests:
  - `us3_split_event` and `us3_split_row` (30 shares, 1,693.50, average 56.45; each lot doubles; US3-AS1, US3-AS2);
  - `us4_exchange` (US4-AS1);
  - in `tests/unit/test_ledger_rebuild.py`: a non-integer ratio whose lots still sum exactly, a same-day purchase taking part in the split, and `currency_changed`.

---

## Phase 6: User Story 4 - Corporate events and the split with redemption (Priority: P1)

**Goal**: moves, missing history and the redemption are applied once, with nothing guessed.

**Independent Test**: the Nordnet sample from T002, parsed and rebuilt, with and without an entry.

- [X] T012 [US4] TEST-FIRST: add moves and missing history to `domain/ledger.py` (research R7, Edge cases).
  - A lone `transfer_in` adds a lot whose data-model.md `Lot.cost_trading` and `Lot.cost_settlement` are `Unavailable(cost_unknown)`, and is listed `cost_unknown`.
  - A lone `transfer_out` removes shares by the method, gives no result, and is listed `transferred_out`.
  - A transfer carrying cash outside a redemption is a move whose cash counts.
  - A sale, `transfer_out` or event that asks for more shares than are held removes only what is held. It is listed `history_incomplete`, and its result (or incoming cost) is unavailable.
  - The position's cost stays unavailable while such a lot is open (research R10).

  Tests in `tests/unit/test_ledger_rebuild.py`: US4-AS6, US4-AS7, the history-incomplete edge case (quantity never below 0), and a later sale of a `cost_unknown` position (result unavailable, never partial).
- [X] T013 [US4] TEST-FIRST: add redemptions and cost allocations to `domain/ledger.py` (research R8, REQ-008).
  - **Pre-pass**: recognise the `transfer_out` + `corporate_action` pair of one instrument and date, with equal non-zero amounts.
  - **Applying a redemption**: the shares leave by the method; cash counts only the `corporate_action` amount; that row's quantity is ignored; neither row is listed.
  - **Source and result**: the result's data-model.md `RealisedResult.source` is the `corporate_action` row.
  - **Allocation**: a matching `CostAllocation` (by incoming ISIN, original ISIN and date) gives the redemption shares its fraction in an event. The single unallocated incoming instrument takes the rest.
  - **Missing allocation**: two or more unallocated incoming instruments, or redemption shares with no entry, give unavailable costs and an `AllocationGap`, listed `allocation_missing`. The original line's cost is unavailable when it is known.
  - **A lone arrival with an entry** takes the fraction from the original line held that day, one lot per open lot. Without an entry, data-model.md `AllocationGap.original_isin` is None and no other line is touched.
  - **Used entries**: data-model.md `Rebuild.used_allocations` records the entries that matched.

  Tests:
  - `us4_redemption_with_entry` (R's lot 1,000, E keeps 9,000, result 200 on day 2, 9,000 + 1,000 = 10,000; US4-AS3);
  - `us4_redemption_without_entry` (US4-AS2, US4-AS4);
  - `tests/unit/test_ledger_rebuild.py::test_nordnet_split_redemption_*`: T002's sample parsed through the Nordnet mapping and rebuilt. R nets to 0, cash rises by 1,200 once and falls by the tax once, the `corporate_action` quantity is not shares, and the pair is not listed (SC-008, SC-010);
  - the lone-arrival edge case with and without an entry.

---

## Phase 7: User Story 5 - Same ledger, same result (Priority: P1)

**Goal**: the rebuild is deterministic and independent of order.

**Independent Test**: property tests on generated ledgers.

- [X] T014 [US5] TEST-FIRST: add Hypothesis strategies in `tests/ledger_helpers.py` (research R16). They generate ledgers from a few instruments and two currencies with every type, including cancellation pairs, same-day zero-cash transfers, splits and redemption pairs.

  Add `tests/unit/test_ledger_property.py`, at least 200 examples each (SC-006):
  - **US5-AS1**: on every date, positions equal the open lots' remaining quantities, using `until`. Held cost plus cost that left equals the lot cost exactly. Under `fifo`, cost basis equals the remaining lot cost. Under `average`, average × quantity equals cost basis within one unit of the last digit.
  - **US5-AS2**: any permutation gives equal lots, positions, cash, results and not-applied list.
  - **US5-AS3**: two rebuilds are equal.
  - **US5-AS4**: cash per currency equals the sum of the amounts of data-model.md `Rebuild.applied_to_cash`.

  Fix any rule in `domain/ledger.py` the properties expose, with a unit test for each fix in `tests/unit/test_ledger_rebuild.py`.
- [X] T015 [P] [US5] Add `tests/unit/test_ledger_speed.py`, marked `slow` (SC-011): 5,000 generated rows over 10 years rebuild in under 2 seconds. Verify: `uv run pytest -m slow tests/unit/test_ledger_speed.py`.

---

## Phase 8: User Story 6 - Reconcile with the latest holdings export (Priority: P1)

**Goal**: rebuilt positions compared with the current snapshot on its date, and differences flagged.

**Independent Test**: the imported demo portfolio flags only the Motors line.

- [X] T016 [US6] TEST-FIRST: implement `reconcile(holdings, rebuild, as_of, tolerance)` in `domain/reconciliation.py` (research R12, REQ-018).
  - Holdings rows of one identity are summed (quantity and `quantity × avg_cost`).
  - The rebuild is read at the end of `as_of`.
  - The flags follow research R12: data-model.md `ReconcileLine.flag` with `ReconcileLine.quantity_difference` and `ReconcileLine.value_difference_pct`. Value is compared only when the quantities are within tolerance. A snapshot value of 0 is handled, and `cost_unavailable` arises when the rebuilt average cost is unavailable or in another currency.
  - Lines are ordered as data-model.md `Reconciliation.lines`.

  Tests in `tests/unit/test_reconciliation.py`:
  - US6-AS1: a row after the snapshot's date is ignored;
  - US6-AS2: 10 against 11 with quantity tolerance 0;
  - US6-AS3: 100.40 passes and 100.60 is flagged at `value_pct: 0.5`;
  - US6-AS4, US6-AS5, US6-AS8;
  - two rows of one instrument summed, an empty snapshot, and a rebuilt quantity of 0 not flagged `not_in_holdings`.
- [X] T017 [US6] Add to `application/positions.py`:
  - `PositionsConfig.from_settings`: method, allocations with their positions, tolerance and zone;
  - `rebuild_account(reader, broker, config, today)`;
  - `reconcile_account(...)`, which returns a `Reconciliation` with the snapshot id, its date, the tolerance and `rebuilt_at` from the clock, or `NoSnapshot` (US6-AS7).

  Unit tests in `tests/unit/test_positions_use_case.py` with an in-memory reader:
  - the method comes from settings, and switching it changes cost figures and not the reconciliation (SC-002);
  - `NoSnapshot`;
  - `today` is the date in `markets.timezone`.

  Integration test in `tests/integration/test_reconciliation.py::test_demo_portfolio_flags_only_the_planted_difference`: the demo portfolio is imported and instruments resolved. Then:
  - the example account flags Synthetic Motors `quantity_difference` (20 against 25) and lists the `Merger` row `unclassified`;
  - every other holding of both accounts is `match`;
  - the cancelled index ETF purchase is paired (US6-AS6, REQ-019, SC-005).

---

## Phase 9: User Story 7 - See the reconciliation in `status` (Priority: P2)

**Goal**: the `Positions and reconciliation` section of [contracts/cli.md](contracts/cli.md).

**Independent Test**: `status` on the demo portfolio and on an empty database.

- [X] T018 [US7] Add to `application/positions.py`:
  - `NOT_TAX = "not a tax calculation"  # not a setting: required label (REQ-016)`;
  - `FixItem`, `AccountReconciliation` and `ReconciliationStatus` (data-model.md "Application values");
  - `reconciliation_status(reader, accounts, mappings, config, clock, files)`, which runs for each configured account whose broker is enabled, in `Imports` order.

  It builds:
  - the counts of not-applied rows per reason;
  - the to-fix items in contract order. Each `allocation_missing` item has data-model.md `FixItem.entry`, the entry to copy, without `cost_fraction`, and without `original_isin` when it is unknown;
  - the unused entries, by position only (US4-AS5, status part);
  - `empty` when no account has a transaction or snapshot.

  Add `StatusFiles.cost_allocations` via `area_file("cost_allocations", …)` in `interfaces/composition.py`. Tests in `tests/unit/test_positions_use_case.py`: US7-AS1 (contents), US7-AS4, US7-AS5, unused entries, the empty case, and the file named under `dev`, `demo` and `test`.
- [X] T019 [US7] Wire and print the section.
  - In `application/status.py`, `StatusReport.reconciliation`.
  - In `interfaces/composition.py`, `read_status` runs `reconciliation_status` after instrument resolution, with `PostgresPositionsReader`. It logs `positions_reconciled` with counts only, and sets the same counts on the command span. It catches any failure: `failed=True`, logged as `unexpected_error` with the error type only (research R14).
  - In `interfaces/cli/main.py`, `_print_reconciliation` follows [contracts/cli.md](contracts/cli.md): the heading with method and `NOT_TAX`, the account blocks, each flag's line, the not-applied counts, `To fix`, `nothing to reconcile`, and `Reconciliation could not be computed.` Number formats are as in the contract.

  Tests:
  - `tests/unit/test_cli.py::test_status_positions_*`: every line format in the contract; every printed cost or result is under a heading carrying the label (US2-AS5, SC-004); a failure does not change the exit code;
  - `tests/integration/test_reconciliation.py`: `status` on the demo portfolio prints a result for each account (US7-AS1, SC-007); on an empty database it prints `nothing to reconcile` and exits 0 (US7-AS2, REQ-020); with a `cost_allocations` entry given to the loaded settings, the synthetic redemption leaves `To fix`.
- [X] T020 [US7] TEST-FIRST: add `tests/unit/test_positions_privacy.py` (US7-AS3, REQ-023, SC-009). Run `status` through composition with an in-memory reader seeded with distinctive made-up values (ISINs, names, quantities, prices, amounts and an account ref), on a ledger with each flag and to-fix kind. Then check that:
  - no log record (message and every `extra` field) or span attribute contains any seeded value;
  - `positions_reconciled` has only its five counts.

  Fix the code if it fails.

---

## Phase 10: Polish

- [X] T021 [P] Update the documentation listed in plan.md:
  - `docs/brd/08-configuration.md`: the `cost_allocations.yaml` section, the log fields, settings version 10;
  - `docs/brd/07-broker-import.md`: events, the redemption pair, the meaning of a `split` row's quantity, `pair_ref` paired in slice 6;
  - `docs/architecture/domain-model.md`;
  - `docs/guide/importing.md`: what the section, each flag and each to-fix item mean, and how to add a cost allocation;
  - `config/README.md`;
  - `tests/fixtures/synthetic/demo/README.md`: the `Merger` row is the planted difference;
  - the header of `scripts/sql/reconcile_holdings.sql`: replaced by `status`, kept as a cross-check.

  Verify: every file in plan.md's documentation table is changed.
- [X] T022 Run the checks in [quickstart.md](quickstart.md):
  - ruff, ruff format, mypy, lint-imports, `check_broker_signatures.py`, and pytest with the stack tests ignored;
  - the slow test once.

  The by-hand steps on the demo and on real data are the maintainer's (`.claude/rules/data-access.md`). Fix whatever fails.


---

## Phase 11: Review fixes (spec amended 2026-12-12)

Findings of the first review. Each is test-first: write the failing test, then the fix.

- [X] T023 Events with several incoming instruments (US4-AS8, US4-AS9, REQ-007) in `domain/ledger.py` `_apply_event`. Add `allocation_incomplete` to `NotAppliedReason`. The one incoming instrument without an entry keeps the rest; two or more without an entry stay `allocation_missing`; when all have entries, fractions from one original line must sum to exactly 1, else the cost carried from that line is unavailable on every incoming instrument and the event's rows are listed `allocation_incomplete`. Reference cases in `tests/fixtures/synthetic/ledger/reference-cases.json` under both methods, and tests in `tests/unit/test_ledger_rebuild.py`.
- [X] T024 `status` advice for these events (REQ-011, US7-AS4, contracts/cli.md) in `application/positions.py` and `_print_reconciliation`: the "except the line that carries on" hint, and the `allocation_incomplete` to-fix item after `allocation_missing`. Tests in `tests/unit/test_positions_use_case.py` and `tests/unit/test_cli.py`.
- [X] T025 Edge cases in `domain/ledger.py`: a `split` row that takes a position to exactly 0 is listed `history_incomplete` like one below 0; a fee of 0 never gives `fx_rate_missing`. Tests in `tests/unit/test_ledger_rebuild.py`.
- [X] T026 Cost conservation property (US5-AS1, US5-AS4) in `tests/unit/test_ledger_property.py`: per account and currency, cost of shares bought equals cost held plus cost that left (sales, redemptions, `transfer_out` moves, `history_incomplete`), skipping currencies with an unavailable figure. Run it on generated ledgers with events, `split` rows, redemptions with and without entries, and moves (`tests/ledger_helpers.py`), at least 200 examples. Needs T023 and T025.
- [X] T027 Test that an instrument held in two accounts is rebuilt per account and never mixed (edge case), in `tests/unit/test_ledger_rebuild.py` or `tests/unit/test_positions_use_case.py`.
- [X] T028 `not applied` line (contracts/cli.md): shown for an account with no snapshot too; `not applied: 0` when none, else counts per reason with no total. Tests in `tests/unit/test_cli.py`.
- [X] T029 Docs: `docs/guide/importing.md` line saying `status` never shows an amount or quantity, corrected for the new section; `allocation_incomplete` and the several-lines rule in the guide and `docs/architecture/domain-model.md`. Then run the checks as in T022.
- [X] T030 Amended REQ-007 (US4-AS9, last sentence): when one incoming instrument has no entry but the entries from its original line sum to 1 or more, list the event `allocation_incomplete` and make the cost carried from that line unavailable on every incoming instrument, instead of giving a zero or negative rest. Test-first in `tests/unit/test_ledger_rebuild.py` and a reference case.

### Second review fixes

- [X] T031 `Rebuild.cost_left` (data-model.md `CostLeft`) in `domain/ledger.py`: record the cost that leaves through `transfer_out` moves, `history_incomplete` shortfalls (sales, moves, events) and splits to 0. Add a test that after a `transfer_out` of 2 of 10 shares, the 8 held keep their cost (800 of 1,000) and 200 is in `cost_left`, under both methods. Then finish T026: the property asserts exact equality per account and currency, skipping only a currency with an unavailable figure, and most generated ledgers must reach the exact check (assert or measure it). Needs T030.
- [X] T032 `FixItem.several` from the event having two or more incoming lines without an entry, whatever the number of original lines; with two or more original lines the entry to copy leaves `original_isin` blank (REQ-011). Test in `tests/unit/test_positions_use_case.py` with D and A out, D2 and R in.
- [X] T033 Match an allocation entry by incoming ISIN, original ISIN and date (REQ-010) in `_allocation_for`, so one incoming line can take fractions from two original lines. Test-first in `tests/unit/test_ledger_rebuild.py`, including that `status` no longer reports the second entry as unused.
- [X] T034 The split-to-0 test checks that the cost basis left (and that a later purchase starts a fresh cost basis). Then run the checks as in T022.


### Third review fixes

- [X] T035 Property generator and skipping (US5-AS1; finishes T026 and T031). In `tests/ledger_helpers.py`, draw an event's outgoing quantity from what is held, and give a share of events a single incoming line or entries whose fractions sum to 1. In `tests/unit/test_ledger_property.py`, skip only the affected currency of the affected book (not every currency on an unavailable settlement figure, a `currency_changed` row or an event date). Assert a minimum share of examples in which an event's carried cost is compared exactly. Check that keeping 99% of the carried cost on the line that carries on fails the property on most seeds.
- [X] T036 Allocation rule and advice (REQ-007, REQ-011, US7-AS4, contracts/cli.md). For each original line, entries must sum to exactly 1 when every incoming line has one and to less than 1 otherwise, whatever the number of lines without an entry; else `allocation_incomplete`. Test-first: 10 D (1,000) into D2, R, R2, R3 with R 0.6 and R2 0.6 is `allocation_incomplete`. The `allocation_incomplete` advice gives the sum and the rule, with no entry to copy (`tests/unit/test_cli.py`, `test_positions_use_case.py`).
- [X] T037 Spin-off (REQ-024, US4-AS10) in `domain/ledger.py`, reusing the lone-arrival path (research R8). Test-first: the US4-AS10 reference case under both methods, with and without an entry; a `corporate_action` row with an amount other than 0, or a quantity of 0 or none, stays listed `corporate_action`; the synthetic Nordnet `FISSION INDLÆG` row (`tests/fixtures/synthetic/brokers/nordnet/transactions.csv`) is applied as a spin-off; `status` gives the `allocation_missing` entry. Add a line to research.md R8, and update `docs/brd/07-broker-import.md` (Fission indlæg), `docs/guide/importing.md` and `docs/architecture/domain-model.md`.

### Fourth review fixes

- [X] T038 Unresolved spin-off row (REQ-004, REQ-024). Test-first in `tests/unit/test_ledger_rebuild.py`: a `corporate_action` row with a positive quantity, an amount of 0 and an unresolved instrument link is listed `instrument_unresolved` alone, moves no shares, uses no entry and gives no allocation gap; once resolved, the same row is a spin-off. Add a spin-off action to the generator in `tests/ledger_helpers.py` (with and without an entry) so the conservation property covers REQ-024's cost split, and check that removing 1% of the original line's remaining cost in `_apply_arrival` fails it on most seeds. Then run the checks as in T022.

---

## Dependencies & Execution Order

- **Phase order**: Setup (T001, T002), then Foundational (T003 to T006), then the user stories in order, then Polish.
- **Foundational dependencies**: T005 comes before T006 and every story. T003 comes before T013, T017 and T018. T004 comes before T019.
- **The rebuild tasks** all edit `domain/ledger.py`, so they run in order: T007, T008, T009, T010, T011, T012, T013.
- **US5**: T014 needs T013. T015 needs T007.
- **US6**: T016 needs T008. T017 needs T006, T013 and T016.
- **US7**: T018 needs T017. T019 needs T004 and T018. T020 needs T019.
- **Within a task**: finish it, with its tests passing, before starting the next.

## Parallel opportunities

- Setup: T001 and T002.
- Foundational: T003, T004 and T005 touch different files.
- T015 alongside any task after T007. T016 (`domain/reconciliation.py`) alongside T009 to T013 once T008 is done.
- Polish: T021 alongside T022's first runs.

## Implementation strategy

- **MVP**: Phases 1 to 4 (US1, US2). Positions, cash, lots and cost basis rebuild for ordinary ledgers under both methods.
- **US3 and US4** add the hard cases. **US5** proves the whole by properties. **US6 and US7** compare with the broker and make it visible.
- 22 tasks, plus 16 review fixes (T023 to T038).

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1 to US1-AS6 (REQ-001, REQ-002, REQ-004, REQ-005) | T007 | tests/unit/test_ledger_rebuild.py, test_ledger_reference.py |
| US2-AS1 to US2-AS4 (REQ-012, REQ-014, REQ-015, REQ-017) | T008 | tests/unit/test_ledger_reference.py, test_ledger_rebuild.py |
| US2-AS5 (REQ-016) | T018, T019 | tests/unit/test_cli.py |
| US3-AS1, US3-AS2 (REQ-002) | T011 | tests/unit/test_ledger_reference.py |
| US3-AS3, US3-AS4 (REQ-013) | T009 | tests/unit/test_ledger_reference.py, test_ledger_rebuild.py |
| US3-AS5 to US3-AS7 (REQ-003) | T010 | tests/unit/test_ledger_reference.py, test_ledger_rebuild.py |
| US4-AS1 (REQ-007) | T011 | tests/unit/test_ledger_reference.py |
| US4-AS2 to US4-AS4 (REQ-008, REQ-009) | T002, T013 | tests/contract/test_broker_mappings.py, tests/unit/test_ledger_rebuild.py, test_ledger_reference.py |
| US4-AS5 (REQ-010, REQ-011) | T003, T018 | tests/unit/test_settings.py, test_positions_use_case.py |
| US4-AS6, US4-AS7 | T012 | tests/unit/test_ledger_rebuild.py |
| US5-AS1 to US5-AS4 (REQ-022) | T014 | tests/unit/test_ledger_property.py |
| US6-AS1 to US6-AS5, US6-AS8 (REQ-018) | T016 | tests/unit/test_reconciliation.py |
| US6-AS6 (REQ-019) | T017 | tests/integration/test_reconciliation.py |
| US6-AS7 | T017 | tests/unit/test_positions_use_case.py |
| US7-AS1, US7-AS2 (REQ-020) | T018, T019 | tests/unit/test_positions_use_case.py, test_cli.py, tests/integration/test_reconciliation.py |
| US7-AS3 (REQ-023) | T020 | tests/unit/test_positions_privacy.py |
| US7-AS4, US7-AS5 (REQ-011) | T018, T019 | tests/unit/test_positions_use_case.py, test_cli.py |
| REQ-006 (reproducible, not stored) | T006, T014 | tests/integration/test_positions_reader.py (nothing written), tests/unit/test_ledger_property.py |
| REQ-021 (exact decimals, currencies apart) | T005, T009, T014 | tests/unit/test_ledger_values.py, test_ledger_rebuild.py, test_ledger_property.py |
| Edge cases: missing history, moved-in shares, same-day order, fees without a rate, fractional quantities, close and reopen, two accounts, summed holdings, empty snapshot, method change, `currency_changed`, `mixed_currency`, `quantity_missing`, lone redemption arrival | T007 to T013, T016, T017 | tests/unit/test_ledger_rebuild.py, test_reconciliation.py, test_positions_use_case.py |
| SC-001 to SC-010 | see the rows above | as above |
| SC-011 | T015 | tests/unit/test_ledger_speed.py |
| Documentation (plan.md) | T021 | verify: the docs table in plan.md is done |
| US4-AS8, US4-AS9 (REQ-007) | T023, T030 | tests/unit/test_ledger_rebuild.py, test_ledger_reference.py |
| REQ-011 (several lines, `allocation_incomplete`) | T024 | tests/unit/test_positions_use_case.py, test_cli.py |
| Edge cases: split to 0, fee of 0 | T025 | tests/unit/test_ledger_rebuild.py |
| US5-AS1, US5-AS4 (cost conservation, full ledgers) | T026 | tests/unit/test_ledger_property.py |
| Edge case: two accounts | T027 | tests/unit/test_ledger_rebuild.py |
| contracts/cli.md `not applied` line | T028 | tests/unit/test_cli.py |
| US5-AS1 (cost that left, exact check) | T031, T026 | tests/unit/test_ledger_rebuild.py, test_ledger_property.py |
| REQ-007, REQ-011 (rule for any number of lines, advice) | T036 | tests/unit/test_ledger_rebuild.py, test_positions_use_case.py, test_cli.py |
| REQ-004 with REQ-024 (unresolved spin-off) | T038 | tests/unit/test_ledger_rebuild.py, test_ledger_property.py |
| US4-AS10 (REQ-024, spin-off) | T037 | tests/unit/test_ledger_rebuild.py, test_ledger_reference.py, test_positions_use_case.py |
| US5-AS1 (property reaches events) | T035 | tests/unit/test_ledger_property.py |
| REQ-011 (several original lines) | T032 | tests/unit/test_positions_use_case.py |
| REQ-010 (entry matching) | T033 | tests/unit/test_ledger_rebuild.py |
| Edge case: split to 0 cost | T034 | tests/unit/test_ledger_rebuild.py |
