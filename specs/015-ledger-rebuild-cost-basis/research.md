# Research: Ledger rebuild, lots and cost basis

Decisions for [plan.md](plan.md). Each gives the decision, why, and what else was considered. Spec references are to [spec.md](spec.md).

## R1. The rebuild is computed on demand and never stored

**Decision**: No new tables and no migration. The rebuild is a pure domain function over one account's ledger, its instrument links and the settings. `status` runs it each time. Slice 7 calls the same function.

**Rationale**:
- REQ-006 needs the results reproducible at any time. A function of the stored rows and the settings is that by construction.
- Nothing can go stale. A stored rebuild would need replacing whenever a row is imported, a link changes after resolution, `cost_basis_method` changes, or an allocation entry is added. That is four triggers to get right, for no gain.
- SC-011 (5,000 rows in under 2 seconds) holds easily for one pass in memory (R15).

**Alternatives considered**:
- Tables `lots`, `daily_positions`, `cash_balances` and `realised_results`, replaced by each rebuild, with an inputs hash like spec 013's `series_key`. Rejected: a migration, a store and invalidation rules for data the function already gives.
- A cache keyed by an inputs hash. This can be added later if a later slice ever needs it. Nothing needs it now (constitution IX).

## R2. One pass keeps both books

**Decision**: A single pass over the ledger keeps an **average book** (per position: quantity and cost) and a **lot book** (per position: open lots in trade-date order with their remaining quantity and remaining cost). `analytics.cost_basis_method` chooses which book gives the reported cost basis and realised results. Lot remaining quantities are reduced oldest first in both cases (spec Assumptions).

**Rationale**:
- The reconciliation always compares average cost, because the broker reports an average purchase price (REQ-018). Keeping both books avoids a second pass under `fifo`.
- Switching the method changes figures with no code change (SC-002), and nothing from the other method is ever kept (Edge cases), because nothing is stored.
- The open lots are the same in both books. Only the cost that leaves differs.

**Alternatives considered**: rebuild twice, once per method. Rejected as twice the work with the same rules.

## R3. Exact decimals: what is divided, and how totals stay exact

**Decision**:
- Every operation runs in a fixed local context: 34 significant digits, `ROUND_HALF_EVEN`, and traps on invalid operation, division by zero and overflow. This is the same as `domain/technicals.py` (spec 013 R8), and is marked `# not a setting`. Addition, subtraction and multiplication of the inputs stay exact at that precision.
- Only four operations divide:
  - converting fees or proceeds with the row's FX rate (R9);
  - the cost that leaves under `average`: `cost × sold ÷ held`;
  - the cost that leaves a partly sold lot: `lot remaining cost × sold ÷ lot remaining quantity`;
  - spreading an event's incoming quantity and cost over the carried lots (R7).
- **The quotient is always the part that moves. What stays is a subtraction.** So `cost held + cost that left = cost of all lots` holds exactly, and the open lots sum exactly to the position. When a quantity or cost is spread over several lots, the last lot takes the remainder.
- Under `average`, the position keeps its quantity and cost. The average is derived, `cost ÷ quantity`, and only for display and for the reconciliation.

**Rationale**: NFR-030 and REQ-021 forbid rounding inside the rebuild, but no finite precision makes `2,258 ÷ 7` exact. Putting every rounding into the part that moves keeps the totals the property tests check exact. All hand-calculated cases (US2, US3, US4) divide exactly, so they match to the last digit.

**Consequence for the spec**: US5.1 says the average-method cost basis equals "the position's average times its quantity, to the exact decimal". With a derived average, that can differ in the 34th digit. The spec now states the invariant as the two exact equalities above. The average times the quantity is then checked against the cost basis to within one unit in the last digit of the context (approved spec change, US5.1).

**Alternatives considered**:
- `fractions.Fraction` throughout. Rejected: slower, every value would need converting back to `Decimal` at the domain's edge, and the stored inputs are decimals anyway.
- A higher precision such as 100 digits. Rejected: it does not remove the issue, only moves it.

## R4. Positions are keyed by instrument identity from the links

**Decision**: The rebuild reads each transaction with its instrument link (spec 010): an `Identity` (ISIN, MIC or none, currency), or an `Unresolved` reason. A row with no instrument field has no link and is cash only. Positions, lots and realised results are keyed by `Identity`. Snapshot holdings are matched by the `Identity` of their own links.

**Rationale**:
- Transactions and holdings link to the same stored instruments. A past instrument that a holding completes keeps its id, and its links then show the completed identity. Both sides therefore meet on the same key.
- Allocation entries name ISINs, and match on `identity.isin` (R8).

**Alternatives considered**:
- Keying by the row's own ISIN, as `scripts/sql/reconcile_holdings.sql` does. Rejected: it misses rows that an override gave an ISIN, and it mixes two listings of one ISIN in different currencies.
- Keying by instrument id. Rejected: the domain has no ids, and `Identity` is just as unique.

## R5. Order of application

**Decision**: Rows are sorted by `(trade_date, phase, dedup_key)` before any rule runs, and the sort never depends on import order or row id. Within a date there are three phases:

1. purchases (`buy`) and incoming moves (`transfer_in` outside an event);
2. corporate events (R7) and `split` rows;
3. sales (`sell`), outgoing moves (`transfer_out` outside an event) and redemptions (R8).

Cash-only rows have no phase of their own, because cash at the end of a date does not depend on the order within it. The not-applied list is sorted by `(trade_date, dedup_key, reason)`.

**Rationale**: the Edge cases in the spec ("purchases and incoming shares before sales and outgoing shares, then by `dedup_key`") and US5.2 and US5.3. Putting events between the two lets a same-day purchase take part in a split. This matches how the broker reports the position after the split.

**Alternatives considered**: apply in `broker_txn_id` order. Rejected: brokers without an id de-duplicate on a fingerprint, so the order would not be portable.

## R6. Pairing cancellations

**Decision**: A pre-pass groups the rows that take part in cancellation by `(type, pair_ref)`:

- **originals**: `reversal` false and `cancelled_on` set;
- **reversals**: `reversal` true.

Within a group, originals and reversals are each sorted by `dedup_key` and paired in that order. Paired rows count in cash only and move no shares. Leftovers are listed:

- a leftover reversal, or one without `pair_ref`, gets `unpaired_reversal`;
- a leftover original gets `unpaired_cancellation`.

Leftovers still count in cash. A leftover original never creates a lot or moves shares, because the broker cancelled it (US3.6).

**Rationale**:
- REQ-003 and US3.5 to US3.7, and brd/07's Nordnet note: the original `KØBT` and its `ANNULLERET KØB` partner both carry the cancellation date and the same note number.
- Pairing over the whole ledger before applying it makes a later reversal cancel its original on the original's own date. The result is the same in any import order.
- A dividend and its reversal are cash only anyway. They are paired so that an unpaired one is still visible.

**Alternatives considered**: pair on amount equality as well. Rejected: a partial refund is a legitimate case, and the spec says cash takes both amounts "as booked".

## R7. Corporate events

**Decision**:
- **Grouping**: on each trade date, the `transfer_in` and `transfer_out` rows with an amount of 0 form a corporate event when there is at least one of each (REQ-007). Rows taken by a redemption (R8) are excluded.
- **A lone transfer** with no counterpart that day is a **move**:
  - `transfer_in` adds a lot whose cost is unavailable (`cost_unknown`);
  - `transfer_out` removes shares by the method, with no realised result (`transferred_out`).
  - A transfer that carries cash outside a redemption is also a move, and its amount counts in cash.
- **Applying an event** (phase 2):
  1. Each outgoing row removes its shares, oldest lot first, in both books. The removed lots, with their remaining cost, are **carried**.
  2. The carried cost of each outgoing instrument goes to the incoming instruments:
     - an incoming instrument with a matching allocation entry (R13) gets that fraction;
     - the one incoming instrument without an entry gets the rest;
     - with two or more incoming instruments without an entry, their cost is unavailable (`allocation_missing`).
  3. The carried lots become lots of each incoming instrument. They keep their original trade dates and their source `dedup_key`. The incoming quantity is spread over them in proportion to their remaining quantity, and the last lot takes the remainder (R3). The price per share follows from cost over quantity.
  4. No realised result arises.
- A split as a single `split` row (US3.2) changes the quantity of the position and its open lots the same way, with the cost unchanged. Its `quantity` is the number of shares added (positive) or removed (negative). This is the canonical meaning in brd/07; the plan adds that line there.
- If an outgoing row asks for more shares than are held, only what is held leaves (`history_incomplete`), and the incoming cost is unavailable.
- If an incoming instrument's trading currency differs from the outgoing one's, its trading-currency cost is unavailable (`currency_changed`). The settlement cost carries, because no rate is ever looked up.

**Rationale**: US4.1, US3.1 and US3.2, and brd/07: Nordnet books splits and exchanges as same-day transfers with no cash. Spreading the incoming quantity over the carried lots keeps each lot's trade date, which US4.1 requires. Halving the price per share falls out of halving no cost.

**Alternatives considered**: treat a same-instrument event as a ratio and multiply each lot. Rejected as a second code path: with one outgoing and one incoming instrument that are the same, the general rule gives the same result.

## R8. The split with redemption

**Decision**:
- **Recognition** (pre-pass): on one trade date, a `transfer_out` row and a `corporate_action` row of the same instrument with the same non-zero amount (value and currency) form a **redemption** (REQ-008). Several candidates pair in `dedup_key` order.
- **Applied in phase 3**:
  - the shares leave by the method;
  - cash takes only the `corporate_action` amount, and the `transfer_out` amount is not counted;
  - the `corporate_action` row's quantity is ignored, and neither row is listed as not applied;
  - the realised result is the proceeds minus the cost that left.
  - Proceeds in the trading currency are the amount when the currencies are equal; otherwise they are converted with the row's own rate, or are unavailable.
- **Where the redemption shares came from**: the latest dated arrival of the redeemed instrument before the redemption. That is either an incoming line of a corporate event, or a lone `transfer_in`.
  - **In an event** (the usual case, with the original line's split transfers on the same date): R7 applies. The allocation entry gives the redemption shares their fraction, and the original line keeps the rest.
  - **Lone `transfer_in`, with an entry**: it is treated as an event that moves the given fraction of the original line's cost (matched by `original_isin`, held on that date) to the redemption shares. One redemption lot is made per open lot of the original, with that lot's trade date. The original keeps its shares.
  - **Lone `transfer_in`, with no entry**: the redemption shares' cost is unavailable, and the row is listed `allocation_missing`, not `cost_unknown`. No other line's cost is marked unavailable, because none is known to be the original. The entry to copy leaves `original_isin` blank as well as `cost_fraction`.
- **No matching entry** in either case: the original line's cost basis (when known) and the redemption's realised result are unavailable, never estimated (US4.4).
- **A spin-off** (REQ-024): a `corporate_action` row with a positive quantity and an amount of 0, outside a redemption, is a lone arrival and takes the same path, in phase 2 so that a same-day purchase of the original line is held. Any other `corporate_action` row stays listed `corporate_action`.
- A later `tax_withheld` row is cash only, as any other.

**Rationale**: the phase file's known case and US4.2 to US4.4. US4.3 checks out: 10,000 × 0.10 = 1,000 to R and 9,000 to E; the result is 1,200 − 1,000 = 200; and 9,000 + 1,000 = 10,000.

**Alternatives considered**:
- Count the `transfer_out` amount and drop the `corporate_action` row. Rejected: the spec takes the cash from the `corporate_action` row, the broker's cash entry.
- Estimate the fraction from prices. Rejected by Q2: the user enters it.

## R9. Two currencies and the row's own FX rate

**Decision**:
- The **trading currency** is the price's currency. The **settlement currency** is the amount's.
- **Converting** a settlement figure `s` to trading uses only the row's `fx_rate`, by its direction:
  - `amount_per_price`: `s ÷ fx`;
  - `price_per_amount`: `s × fx`.
- **Fees** are `fees`, else `brokerage`, else 0. Fees already in the trading currency are used as they are. Fees in the settlement currency are converted. Fees in a third currency make the trading figure unavailable.
- **A purchase**:
  - lot cost in trading = `quantity × price + fees in trading`;
  - in settlement = `−amount`, as booked, fees included.
- **A sale**:
  - proceeds in trading = `quantity × price − fees in trading`;
  - in settlement = `amount`.
- When the price and amount currencies are the same, no rate is needed and the two figures are the same calculation.
- Without a rate when one is needed, the trading figure is unavailable (`fx_rate_missing`), and the settlement figure stays.
- **Mixed settlement currencies**: a position's settlement cost needs one settlement currency across its open lots. When a lot in another one joins, the position's settlement cost is unavailable (`mixed_currency`) until the position closes. Currencies are never mixed in one figure (REQ-021).

**Rationale**:
- brd/07: Nordnet's fees and amount are in DKK, and `Vekslingskurs` is DKK per unit of the trading currency (`amount_per_price`).
- US3.3 checks out: 10 × 50 + 34 ÷ 6.80 = 505 USD, and 3,434 DKK.
- US3.4 checks out:
  - proceeds 240 − 35 ÷ 7 = 235 USD, and 1,645 DKK;
  - cost that leaves 4 × 50.50 = 202 USD, and 4 × 343.40 = 1,373.60 DKK;
  - results 33 USD and 271.40 DKK.
- REQ-013 forbids a market rate.

**Alternatives considered**: take the trading cost from the broker's `cost_basis` column. Rejected: it is kept for reconciliation (brd/07), and is missing for other brokers.

## R10. Unavailable values

**Decision**:
- A cost figure is a `Decimal` with its currency, or `Unavailable` with a reason. It is never a number with a flag.
- Under `average`, an unavailable cost makes the position's cost unavailable until the position closes. A sale's cost that leaves and its realised result are then unavailable too.
- Under `fifo`, the position's cost is unavailable while any open lot's is. A sale's result is unavailable when any lot it consumes has an unavailable cost, never partial (REQ-015).
- A position that closes (quantity 0) resets both books, so no average from before carries into a later purchase (Edge cases).

**Rationale**: constitution VI and the spec's "unavailable rather than a number". The same pattern is spec 013's `unavailable` value with a reason.

**Alternatives considered**: `None`. Rejected because it loses the reason, which `status` shows.

## R11. Daily positions and cash as a timeline

**Decision**:
- The result keeps, per instrument and per currency, the list of dates on which the figure changed, with the end-of-date value.
- `position_on(identity, day)` and `cash_on(currency, day)` find the last change on or before `day` by bisection.
- Before the first row, the account holds nothing and its cash is 0 (US1.6).
- `rebuild(..., until=day)` applies rows up to and including `day`, so the lots on any date can be read too. This is what the property tests use.

**Rationale**: REQ-001 asks for the figures "at the end of every date". A step function gives every date without making 3,650 × N records, and slice 7 reads it the same way.

**Alternatives considered**: one record per calendar day per instrument. Rejected as wasteful, with nothing gained.

## R12. Reconciliation

**Decision**:
- **Inputs**: the current snapshot's holding rows, each with the `Identity` of its link or an `Unresolved` reason. Rows of one identity are summed: their quantities, and their values (`quantity × avg_cost`). This is the interim SQL's rule.
- **Compared with** the rebuild at the end of the snapshot's `as_of`, never today (US6.1).
- **Per identity**:
  - **`held_without_history`**: in the snapshot, with no rebuilt position or a rebuilt quantity of 0.
  - **`not_in_holdings`**: a rebuilt quantity above 0 that is not in the snapshot. An empty snapshot flags every rebuilt position.
  - **`quantity_difference`**: `|rebuilt − snapshot| > reconcile_tolerance.quantity`.
  - **`value_difference`**: otherwise, the average-book trading cost at that date against the snapshot value, flagged when `|rebuilt − snapshot| ÷ snapshot × 100 > reconcile_tolerance.value_pct`. When the snapshot value is 0, it is flagged unless the rebuilt cost is also 0.
  - **`cost_unavailable`**: the quantities agree but the value cannot be compared, because the rebuilt trading cost is unavailable or its currency is not the holding's. This is neither a match nor a difference.
  - **`match`**: otherwise.
- **`instrument_unresolved`**: each unresolved holding row, not compared.
- **`no_snapshot`**: an account without a snapshot.
- Cash is never reconciled (US6.7).

**Rationale**:
- REQ-018 and US6.1 to US6.7.
- US6.3 checks out: 100.40 ÷ 100 is 0.4%, under 0.5; 100.60 is 0.6%, over it.
- `cost_unavailable` is needed because a `cost_unknown` lot (US4.6) would otherwise have to be called a match or a difference, and either would be untrue. It is in the spec as US6.8.

**Alternatives considered**: compare market values. Rejected by the spec's Assumptions.

## R13. `cost_allocations.yaml`

**Decision**:
- A new settings area `cost_allocations` with one key, `entries`: a list of entries. Each has:
  - `isin`: the redemption shares;
  - `original_isin`;
  - `date`: the trade date the redemption shares came in;
  - `cost_fraction`.
- Validation, all at start-up:
  - unknown keys are an error;
  - both ISINs are checked, with their check digit, and must differ;
  - `date` is an ISO date (the YAML loader keeps dates as text, and the model parses it);
  - `cost_fraction` is above 0 and below 1;
  - no two entries for the same `(isin, original_isin, date)`.
- Errors name the file and the key path (`cost_allocations.entries.<n>.cost_fraction`), never a value. The area joins `_AREAS_WITH_INSTRUMENTS`, so unknown names inside it are not shown.
- The shipped `config/cost_allocations.yaml` is `entries: []`. The user's entries go in `config/local/cost_allocations.yaml` (read under `dev` and `prod`, like every area).
- The demo portfolio has no redemption, so `config/profiles/demo.yaml` gets no entries. Under `demo` and `test`, `area_file` then names the shipped file. Tests that need an entry give it to the loaded settings, as tests do for the example broker mapping.
- `SETTINGS_VERSION` goes from 9 to 10. The area becomes part of the settings hash automatically, as every area is.

**Rationale**: REQ-010 and US4.5. It follows `instrument_overrides.yaml` in every respect, so the loader needs only the area name.

**Alternatives considered**: keying an entry by event date only. Rejected: two events can share a date.

## R14. Where the code lives, and how `status` runs it

**Decision**:
- **`domain/ledger.py`** (new): the rebuild (R2 to R11) and its values.
- **`domain/reconciliation.py`** (new): the reconciliation (R12).
- **`application/positions.py`** (new):
  - the `PositionsReader` port;
  - `PositionsConfig.from_settings`;
  - `rebuild_account`;
  - `reconciliation_status`, which builds the "to fix" items and the allocation hints;
  - the `NOT_TAX` label.
- **`infrastructure/database/positions.py`** (new): `PostgresPositionsReader`. In one read-only transaction per call, it reads an account's transactions left-joined to their links and instruments, and its current snapshot's holdings likewise.
- **`status`** (in `composition.py`): after instrument resolution, `reconciliation_status` runs for each configured account whose broker is enabled. Its result is the fifth part of `StatusReport`. `status` never writes.
- A failure in this part prints `Reconciliation could not be computed.`, is logged by error type only, and leaves the exit code unchanged (spec 013's pattern).

**Rationale**: constitution V. The rules stay pure. The reader is the only new adapter, and resolution runs first, so links are current.

**Alternatives considered**: extend `PostgresLedger`'s session. Rejected: it serves `import`, and its `transactions()` returns no row ids to join links on.

## R15. Performance

**Decision**:
- One sort, then one pass with a deque of lots per instrument. The cost is O(n log n) for n rows. Event and redemption recognition each group rows by date once.
- SC-011 is a `slow`-marked unit test: 5,000 generated rows over 10 years, under 2 seconds. It is like spec 013's speed test.

**Rationale**: everything is in memory, there is no I/O inside the rebuild, and the reader is a single query.

## R16. Fixtures

**Decision**:
- **Hand-calculated cases**: in `tests/fixtures/synthetic/ledger/reference-cases.json`. Each case has its rows (canonical fields), the method, any allocation entries, and every expected lot, position, cost, cash and realised result as a decimal string. The cases are R1, US2, US3, US4 and US1.1/US1.2.
- **Split-with-redemption sample**: `tests/fixtures/synthetic/brokers/nordnet/transactions-split-redemption.csv`, with `.expected.json` (REQ-009). It runs the whole sequence as Nordnet exports it:
  - the purchase of 100 E;
  - on day 1, `SPLIT OVERF.  VP` and `SPLIT INDLÆG  VP` of E, and the R shares coming in;
  - on day 2, `INDLØSNING OVERF. VP` and `INDLØSNING VÆRDIPAPIR LIKVID`, each with 1,200.00 DKK;
  - on day 5, `UDBYTTESKAT` with the same quantity.

  The ISINs are made up with valid check digits, like the spec 008 samples. The sample passes the header signature check, because it sits under `tests/fixtures/synthetic/`.
- **Property tests**: generated with Hypothesis from a small vocabulary of instruments, currencies and types, including cancellation pairs and same-day transfers. US5.1 to US5.4 and SC-006 run at least 200 examples each.

**Rationale**: REQ-009, REQ-022 and SC-003. JSON keeps the expected values out of code and readable beside the spec's worked numbers.

## R17. The planted difference in the demo portfolio

**Decision**: The example broker's `Merger` row (10 April 2026, 5 Synthetic Motors shares) is the planted difference (REQ-019).
- The example mapping does not list `Merger`, so the row is `unclassified`. The rebuild therefore holds 20 Motors shares against 25 in the holdings export, and flags `quantity_difference` (and lists the row as not applied).
- Every other demo holding matches within the default tolerance. The average costs, with fees included, differ from the broker's figures by at most 0.31%:

| Holding | Rebuilt average | Snapshot | Difference |
| --- | --- | --- | --- |
| Shipping | 520.725 | 520.00 | 0.14% |
| Index ETF | 95.29 | 95.00 | 0.31% |
| Software | 120.168… | 120.00 | 0.14% |
| Europe ETF | 50.085… | 50.00 | 0.17% |
| Euro Bond Fund | 98.7875 | 98.75 | 0.04% |

  The cancelled index ETF purchase pairs with its partner.
- The fixtures do not change. The demo README is updated to name the Merger row as the planted difference.

**Rationale**: the fixture already contains exactly what US6.6 asks for. Adding a second difference would break the spec 009 test that the demo "adds up", which it still does for import.

**Alternatives considered**: change a quantity in the Nordnet holdings export. Rejected: it changes spec 009's expected values and leaves the Merger row flagged too, so there would be two differences, not one.

## R18. Logs and traces

**Decision**:
- `status` logs one event, `positions_reconciled`, with counts only: `accounts`, `transactions`, `not_applied`, `flagged`, `matched`. It adds the same counts to the command span.
- These five field names join `LogFieldName` and the default `logging.allowed_fields`.
- Nothing in the rebuild logs. The domain has no logger.

**Rationale**: REQ-023 and SC-009. This is the same pattern as `instruments_resolved` and `indicators_computed`.

**Alternatives considered**: log per account. Rejected: one line with totals tells enough, and a per-account line would carry the account's id.

## R19. The label "not a tax calculation"

**Decision**:
- `NOT_TAX = "not a tax calculation"` sits in `application/positions.py`, with `# not a setting: required label (REQ-016)`.
- `status` prints it on the heading line of every block that shows a cost basis or a realised result.
- A CLI test checks that every printed line with such a figure is under a heading with the label.

**Rationale**: REQ-016 and SC-004. Later tools and reports will import the same constant.
