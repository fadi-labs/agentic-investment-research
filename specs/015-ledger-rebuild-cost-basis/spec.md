# Feature Specification: Ledger rebuild, lots and cost basis

**Feature Branch**: `feat/spec-015-ledger-rebuild-cost-basis`

**Created**: 2026-12-12

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 2, slice 6 in `docs/phases/phase-02-data-foundation.md` | **BRD**: FR-052, FR-053, NFR-030, NFR-031 | **ADRs**: ADR-0005

**Input**: User description: "Phase 2, slice 6 "Ledger rebuild, lots and cost basis" from docs/phases/phase-02-data-foundation.md. Rebuild daily positions, cash and cost basis from the transaction ledger, keep one lot per purchase with average cost (default) or FIFO from analytics.yaml, compute realised results labelled "not a tax calculation", and reconcile against the latest holdings snapshot within analytics.reconcile_tolerance. Test against hand-calculated cases and with property tests. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-052, FR-053, NFR-030, NFR-031, ADR-0005."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: every rule that moves quantity, cost or cash (each transaction type, cancellation pairing, corporate events, split with redemption), average cost and FIFO, realised results, the reconciliation tolerance, and keeping holdings, quantities and amounts out of logs and traces. The hand-calculated reference cases below are fixed expected values, worked out by hand and written into the tests. Property tests cover the invariants in User Story 5 (NFR-031). Storage, if the plan stores rebuilt results, is tested against a real PostgreSQL.

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation. Terms from specs 009 to 012 keep their meaning: **account**, **ledger** (the stored, append-only transactions of an account), **transaction row** and its canonical **type**, **reversal**, **`pair_ref`**, **snapshot** and its **holding rows**, **current snapshot**, **instrument**, **instrument link**. New here:

- A **rebuild** works out, from one account's ledger and the settings alone, its lots, positions, cash and realised results on every date. It never changes a stored row and never reads the holdings snapshots, except to reconcile.
- A **lot** is one purchase, or one block of shares received, of one instrument: trade date, quantity, price and its currency, fees, the FX rate as the broker gave it, the amount paid, and the **remaining quantity** still held.
- The **cost basis** of an instrument is what its held shares cost, including purchase fees, kept in two currencies: the **trading currency** (the price's currency, as the broker's average purchase price) and the **settlement currency** (the currency of the transaction's amount, what was actually paid). A conversion between them only ever uses the FX rate on the transaction row itself, never a market rate.
- The **cost basis method** is `analytics.cost_basis_method`: `average` (default) or `fifo`.
- A **realised result** is what a sale (or a redemption) brought in, net of its fees, minus the cost basis of the shares that left, in both currencies. It is always shown with the label "not a tax calculation".
- A **daily position** is, for one account, instrument and date, the quantity held and its cost basis at the end of that date.
- **Cash** is the balance of one account in each currency, at the end of each date.
- A **corporate event** is the group of share transfers (`transfer_in`, `transfer_out`) of one account on one trade date that carry no cash. The broker books splits, share exchanges and redemption shares this way (brd/07).
- A **not-applied row** is a transaction row the rebuild leaves out of positions, with its reason (for example `corporate_action`, `unclassified`, `unpaired_reversal`, `instrument_unresolved`, `currency_changed`, `mixed_currency`, `quantity_missing`). It is listed, never guessed.
- A **reconciliation** compares the rebuilt positions on the current snapshot's date with that snapshot's holding rows, and flags each difference above `analytics.reconcile_tolerance`.

### User Story 1 - Rebuild positions and cash from the ledger (Priority: P1)

For each account, every row of the ledger is applied in date order to give the quantity of each instrument and the cash in each currency, at the end of every date from the first transaction to today. Rows that would need a guess are listed as not applied, with their reason.

**Why this priority**: Every later figure (valuation in slice 7, policy checks in slice 8) rests on knowing what is held (FR-052).

**Independent Test**: Load a synthetic ledger with every canonical type into the rebuild, with no database, and compare positions, cash and the not-applied list with values worked out by hand.

**Acceptance Scenarios**:

1. **Given** an account whose ledger has, all in DKK, a deposit of 10,000, a buy of 10 shares of A at 100 with fees 29 (amount −1,029), a dividend of 50, withheld tax of −13.50, interest of 2, a fee of −10 and a withdrawal of −1,000, **When** the account is rebuilt, **Then** A's position is 10 shares from its trade date on, and cash at the end is 7,999.50 DKK.
2. **Given** a sell of 4 of those shares at 130 with fees 29 (amount 491), **When** rebuilt, **Then** A's position is 6 from the sale's trade date and cash rises by 491 that date; the days before still show 10.
3. **Given** rows in USD and DKK in one account, **When** rebuilt, **Then** cash is kept per currency and nothing is converted.
4. **Given** a `corporate_action` row that is not part of a recognised redemption or a spin-off (User Story 4, REQ-024), and an `unclassified` row, **When** rebuilt, **Then** neither changes any position, both are listed as not applied with reasons `corporate_action` and `unclassified`, and their cash amounts still count in cash.
5. **Given** a buy whose instrument link is unresolved (spec 010), **When** rebuilt, **Then** its cash counts, its shares do not, and it is listed as not applied with reason `instrument_unresolved`.
6. **Given** the date asked for is before the first transaction, **When** positions are read, **Then** the account holds nothing and its cash is 0.

---

### User Story 2 - One lot per purchase, cost basis by the configured method (Priority: P1)

Every purchase keeps its own lot. The cost basis of each instrument, and the realised result of each sale, follow `analytics.cost_basis_method`.

**Why this priority**: Cost basis and realised results are what the investor checks against the broker, and slice 7 needs them for unrealised return (FR-053).

**Independent Test**: Run the hand-calculated reference cases with the method set to `average`, then `fifo`, and compare every lot, cost basis and realised result with the written expected values.

**Acceptance Scenarios** (reference case R1, all in DKK):

1. **Given** buys of 10 A at 100 with fees 29 and 10 A at 120 with fees 29, **When** rebuilt, **Then** there are two lots (cost 1,029 and 1,229), and A's cost basis is 2,258 for 20 shares, an average of 112.90, under either method.
2. **Given** R1 then a sale of 5 A at 130 with fees 29 (net proceeds 621) and `cost_basis_method: average`, **When** rebuilt, **Then** the cost basis that leaves is 564.50, the realised result is 56.50, and 15 shares remain with cost basis 1,693.50 (average 112.90).
3. **Given** the same with `cost_basis_method: fifo`, **When** rebuilt, **Then** the cost basis that leaves is 514.50 (5 shares of the first lot at 102.90), the realised result is 106.50, and 15 shares remain with cost basis 1,743.50.
4. **Given** either method, **When** the lots are read after that sale, **Then** the first lot has 5 remaining and the second 10, so the open lots always sum to the position.
5. **Given** realised results or cost basis are shown anywhere (`status`, a report, a later tool), **When** they are displayed, **Then** the label "not a tax calculation" is shown with them.

---

### User Story 3 - Hand-calculated cases for splits, foreign currency and cancellations (Priority: P1)

Average cost and realised results match worked reference cases for a split, a purchase in a foreign currency and a cancelled trade.

**Why this priority**: These are the cases that usually go wrong, and the slice's acceptance criterion 3 names them (NFR-031).

**Independent Test**: As User Story 2, with the reference cases below.

**Acceptance Scenarios**:

1. **Given** R1 after the sale in User Story 2 (15 shares, cost basis 1,693.50), then a 2-for-1 split booked as a corporate event (15 A out and 30 A in on one date, no cash), **When** rebuilt, **Then** the position is 30 shares, the cost basis stays 1,693.50, the average becomes 56.45, no realised result arises, and each open lot's remaining quantity doubles and its price per share halves.
2. **Given** the same split booked as a single `split` row (from a broker whose mapping uses that type), **When** rebuilt, **Then** the result is the same as scenario 1.
3. **Given** a buy of 10 B (trading currency USD) at 50 USD, fees 34 DKK, FX rate 6.80 DKK per USD and amount −3,434 DKK, **When** rebuilt, **Then** the lot's cost is 505 USD and 3,434 DKK, and B's average is 50.50 USD and 343.40 DKK.
4. **Given** then a sale of 4 B at 60 USD, FX rate 7.00, fees 35 DKK, amount 1,645 DKK, **When** rebuilt, **Then** the realised result is 33 USD and 271.40 DKK (the DKK figure includes the currency move), and 6 shares remain at 303 USD and 2,060.40 DKK.
5. **Given** a buy of 10 C and its cancellation (a reversal row with the same `pair_ref`, both with `cancelled_on` set), **When** rebuilt, **Then** neither row creates a lot or changes C's position, cost basis or realised results, while cash takes both amounts as the broker booked them, so cash nets to 0 when the refund is whole.
6. **Given** a reversal row with no partner of the same type and `pair_ref`, or a cancelled row with no reversal, **When** rebuilt, **Then** it is listed as not applied with reason `unpaired_reversal` or `unpaired_cancellation`; an unpaired cancelled buy still does not create a lot.
7. **Given** a dividend and its reversal (`Annulering af udbytte`), **When** rebuilt, **Then** cash takes both amounts and nothing else changes.

---

### User Story 4 - Corporate events and the split with redemption (Priority: P1)

Same-day share transfers with no cash are read as one corporate event, not as shares the investor moved. The Nordnet split with redemption is recognised as one event: the redemption shares leave once and their cash comes in once.

**Why this priority**: Seen in real exports. A naive rebuild counts the shares or the cash twice (phase file, known case).

**Independent Test**: A synthetic Nordnet transactions sample of the whole sequence, parsed by the Nordnet mapping and rebuilt, with expected values worked out by hand.

**Acceptance Scenarios**:

1. **Given** a corporate event in which shares of D go out and shares of D2 come in (an exchange), **When** rebuilt, **Then** D's position ends, D2's begins with D's whole cost basis, the lots keep their original trade dates, and no realised result arises.
2. **Given** a split with redemption: 100 E held at cost 10,000 DKK; on day 1, redemption shares R come in with no cash (alongside any transfers of E that day); on day 2 a `transfer_out` of the R shares and a `corporate_action` row each carrying the same cash amount of 1,200 DKK; on day 5 a `tax_withheld` row with the same quantity, **When** rebuilt, **Then** R's shares net to 0, cash rises by 1,200 once (then falls by the tax once), the `corporate_action` row's quantity is not counted as shares, and the pair is not listed as not applied.
3. **Given** that same sequence and a cost allocation entry giving R 0.10 of E's cost, **When** rebuilt, **Then** R's lot costs 1,000 DKK, E keeps 9,000 DKK, the realised result on day 2 is 200 DKK, and E's cost basis plus R's realised cost equals 10,000.
4. **Given** that same sequence and no cost allocation entry for it, **When** rebuilt, **Then** the shares and cash are applied as in scenario 2, E's cost basis and the redemption's realised result are unavailable (never estimated), and the event is listed with reason `allocation_missing`.
5. **Given** an allocation entry that matches no event in the ledger, or a fraction outside 0 to 1, **When** settings are loaded or `status` runs, **Then** a fraction outside 0 to 1 stops start-up with a message naming the file and key, and an entry that matches nothing is reported by `status` as unused.
6. **Given** a `transfer_in` of shares with no matching `transfer_out` that day (shares moved in from another broker), **When** rebuilt, **Then** a lot is created with the quantity, its cost is `unknown`, the instrument's cost basis is shown as unavailable rather than a number, and the row is listed with reason `cost_unknown`.
7. **Given** a `transfer_out` with no matching `transfer_in` that day, **When** rebuilt, **Then** the shares leave by the configured method, no realised result is computed, and the row is listed with reason `transferred_out`.
8. **Given** an event in which 10 D (cost 1,000 DKK) go out and 10 D2 and 10 R come in, and an allocation entry giving R 0.1 of D's cost and none for D2, **When** rebuilt, **Then** R's lot costs 100 DKK, D2 keeps the rest, 900 DKK, and nothing is listed. With no entry for either, both costs are unavailable, both are listed `allocation_missing`, and `status` asks for an entry for every incoming line except the one that carries on.
9. **Given** that same event with entries for both D2 (0.5) and R (0.1), so that no incoming line is left to keep the rest, **When** rebuilt, **Then** the fractions from D do not sum to 1, so the cost carried from D is unavailable on both D2 and R, the event is listed with reason `allocation_incomplete`, and no cost is dropped. With fractions summing to exactly 1 (0.9 and 0.1), D2 costs 900 DKK and R 100 DKK. With a third incoming line R2 without an entry beside D2 (0.9) and R (0.1), R2 would keep nothing, so the event is also `allocation_incomplete`.
10. **Given** 10 M held at cost 1,000 DKK and, on day 1, a `corporate_action` row of 5 S with an amount of 0 (a spin-off, Nordnet `FISSION INDLÆG`), then on day 2 a sale of the 5 S for 300 DKK, **When** rebuilt with an allocation entry giving S 0.2 of M's cost, **Then** S's lot costs 200 DKK with M's lots' trade dates, M keeps its 10 shares at 800 DKK, the sale's realised result is 100 DKK, and nothing is listed. Without an entry, S's 5 shares still count, its cost and the sale's realised result are unavailable, the row is listed `allocation_missing` (not `corporate_action`), the sale is not listed `history_incomplete`, M's cost is unchanged, and `status` gives the entry to copy with `original_isin` and `cost_fraction` blank.

---

### User Story 5 - Same ledger, same result (Priority: P1)

The rebuild is deterministic and does not depend on the order rows were imported.

**Why this priority**: NFR-031 and acceptance criterion 5. Slice 2 already shows that any import order gives the same ledger.

**Independent Test**: Property tests on generated synthetic ledgers.

**Acceptance Scenarios**:

1. **Given** any generated ledger, **When** rebuilt under either method, **Then** on every date each position's quantity equals the sum of the remaining quantities of its open lots, and its cost basis equals the sum of their remaining cost (for `fifo`). Under either method, for each account and each currency in which no figure involved is unavailable, the cost of the shares bought equals the cost basis still held plus the cost basis that left (in sales, redemptions, `transfer_out` moves and `history_incomplete` rows), to the exact decimal. Carried lots of an event are not counted again. The rebuild reports the cost that leaves without a sale (through `transfer_out` moves, `history_incomplete` rows and splits to 0), per row and currency, so that this equality can be checked; a currency with an unavailable figure is skipped for that account, not the whole account. The generated ledgers include corporate events, `split` rows, redemptions with and without entries, and moves; for `average`, the average times the quantity equals the cost basis to within the last digit of the working precision, because the average is a quotient.
2. **Given** the same transactions in any order, **When** rebuilt, **Then** positions, lots, cash and realised results are identical.
3. **Given** the same ledger and settings, **When** rebuilt twice, **Then** the results are identical, including the order of the not-applied list.
4. **Given** any generated ledger, **When** rebuilt, **Then** cash in each currency equals the sum of the amounts of the rows applied to cash, and cost is conserved per account as in scenario 1.

---

### User Story 6 - Reconcile with the latest holdings export (Priority: P1)

The rebuilt positions are compared with the current snapshot of each account, on that snapshot's date, and every difference above `analytics.reconcile_tolerance` is flagged.

**Why this priority**: It is the check that the ledger is complete and the rules are right, and replaces `scripts/sql/reconcile_holdings.sql` (FR-052).

**Independent Test**: The synthetic demo portfolio with one planted difference, rebuilt and reconciled against its snapshot.

**Acceptance Scenarios**:

1. **Given** a snapshot dated D, **When** reconciled, **Then** it is compared with the rebuilt positions at the end of D, not with today's.
2. **Given** `reconcile_tolerance: {quantity: 0, value_pct: 0.5}` and a holding whose rebuilt quantity is 10 against 11 in the snapshot, **When** reconciled, **Then** it is flagged `quantity_difference` with both quantities and the difference.
3. **Given** equal quantities, a snapshot average purchase price of 100 and a rebuilt average of 100.40 in the trading currency, **When** reconciled, **Then** it is within tolerance (0.4%); at 100.60 it is flagged `value_difference` (0.6%).
4. **Given** a holding in the snapshot with no rebuilt position, and a rebuilt position with no holding, **When** reconciled, **Then** they are flagged `held_without_history` and `not_in_holdings`.
5. **Given** a holding row whose instrument is unresolved, **When** reconciled, **Then** it is flagged `instrument_unresolved` and not compared.
6. **Given** the synthetic demo portfolio with one quantity difference planted in its fixtures (the example account's `Merger` row, which its mapping leaves `unclassified`, so 20 Motors shares are rebuilt against 25 held), **When** reconciled, **Then** exactly that holding is flagged and every other holding matches.
7. **Given** an account with no snapshot, **When** reconciled, **Then** the result is `no_snapshot`, not an error. Cash is not reconciled, because the holdings export carries none (brd/07).
8. **Given** equal quantities and a rebuilt cost basis that is unavailable (for example `cost_unknown`) or in another currency than the holding's, **When** reconciled, **Then** it is flagged `cost_unavailable`: neither a match nor a value difference.

---

### User Story 7 - See the reconciliation in `status` (Priority: P2)

`status` shows, for each account, the result of the reconciliation, the cost basis method in use, and what the rebuild did not apply.

**Why this priority**: Acceptance criterion 6. It is how the investor sees that the data can be trusted before any agent exists.

**Independent Test**: Run `status` on the synthetic demo portfolio in a throwaway database and read the output; run it on an empty database.

**Acceptance Scenarios**:

1. **Given** imported synthetic accounts, **When** `status` runs, **Then** for each account it shows the snapshot date reconciled against, the number of holdings that match, each flagged holding with its reason and figures, the number of not-applied rows by reason, the cost basis method, and the label "not a tax calculation" next to any cost basis or realised result.
2. **Given** an empty database, **When** `status` runs, **Then** the section says there is nothing to reconcile and the command succeeds.
3. **Given** `status` runs, **When** its logs and traces are read, **Then** they hold counts only: no instrument identifier, quantity, price, amount, cost basis or account number.
4. **Given** a split with redemption with no cost allocation entry, **When** `status` runs, **Then** it lists the event under "to fix" with the file to edit (`config/local/cost_allocations.yaml`, or the profile file under `demo`) and the entry to copy, filled in except for the fraction, as it already does for instrument override gaps. An event listed `allocation_incomplete` (User Story 4, scenario 9) is listed with the file and the advice in REQ-011, with no entry to copy.
5. **Given** a holding flagged `held_without_history`, a lot with cost `unknown` (`cost_unknown`) and a sale flagged `history_incomplete`, **When** `status` runs, **Then** each is listed under "to fix" with what it means and what to do: for missing history, export the account's transactions from its start and import them; for shares moved in from another broker, that their cost is unknown, so cost basis and realised results for that instrument stay unavailable.

### Edge Cases

- Missing history (the export was cut short, or rows were never imported). Nothing is guessed and no opening lot is made from a snapshot. A holding with no rebuilt position is flagged `held_without_history` by the reconciliation. A sale or `transfer_out` of more shares than are held removes only what is held, so a quantity never goes below 0. The excess is listed with reason `history_incomplete`, and that sale's realised result is unavailable.
- Shares moved in from another broker: a `transfer_in` with no matching `transfer_out` that day. They count in the position, with cost `unknown` (User Story 4, scenario 6). This is reported apart from missing history, because exporting more history cannot fix it.
- Several rows of one instrument on one date: applied in a fixed order (purchases and incoming shares before sales and outgoing shares, then by `dedup_key`), so the result never depends on import order.
- A buy with fees in another currency than the price and no FX rate on the row: the lot keeps its cost in the settlement currency, its trading-currency cost is `unknown`, and the row is listed with reason `fx_rate_missing`. No market rate is used.
- Fractional quantities (such as fund units) are kept exactly as given.
- A sale of the whole position closes it; an average from before the sale is not carried into a later new purchase.
- Two holding rows of the same instrument in one snapshot are summed before comparing, as the interim SQL check does.
- Rows of an instrument held in two accounts are rebuilt per account and never mixed.
- A snapshot that is empty (the account holds nothing) flags every rebuilt position as `not_in_holdings`.
- An event whose incoming shares trade in another currency than the outgoing ones: the settlement cost carries over, the trading-currency cost is `unknown`, and the event is listed with reason `currency_changed`.
- Lots of one position paid in two settlement currencies: the position's settlement cost basis is unavailable, with reason `mixed_currency`, until the position closes. Currencies are never mixed.
- A row that should move shares but has no quantity is listed with reason `quantity_missing` and moves none.
- A `split` row that would take a position to 0 or below: the position becomes 0, its cost basis leaves with no realised result, and the row is listed with reason `history_incomplete`. A split never ends a position, so this means rows are missing.
- A fee of 0, in any currency, needs no conversion: it never makes a row `fx_rate_missing`.
- Redemption shares that arrive alone (no transfers of another line that day) with no cost allocation entry: the original line is unknown, so no other line's cost basis is made unavailable; the redemption shares' cost is unavailable, the event is listed with reason `allocation_missing`, and the entry to copy in `status` leaves `original_isin` blank as well as the fraction.
- `analytics.cost_basis_method` changes between runs: the next rebuild uses the new method throughout; nothing from the old method is kept.

## Requirements *(mandatory)*

### Functional Requirements

**Rebuild**

- **REQ-001** (FR-052): The system MUST rebuild, for each account and from its ledger alone, the quantity and cost basis of each instrument and the cash in each currency at the end of every date from its first transaction to today, in the order: trade date, then the fixed order in the edge cases, then `dedup_key`.
- **REQ-002** (FR-052): Each canonical type MUST be applied as follows. `buy`: adds a lot and its amount to cash. `sell`: removes shares by the method, adds its amount to cash, gives a realised result. `dividend`, `interest`, `fee`, `tax_withheld`, `deposit`, `withdrawal`: cash only. `transfer_in` and `transfer_out`: shares only, read as a corporate event when REQ-007 applies and as a move otherwise (User Story 4, scenarios 6 and 7). `split`: changes the quantity of the position and its open lots with the cost basis unchanged. `corporate_action` and `unclassified`: cash only, listed as not applied for shares, except the redemption cash row in REQ-008 and the spin-off in REQ-024.
- **REQ-003** (FR-052): Cancellations MUST be paired by `pair_ref` and type. A paired original and reversal MUST change no position, lot, cost basis or realised result; cash MUST take both amounts as booked. An unpaired row MUST be listed as not applied (User Story 3, scenario 6).
- **REQ-004** (FR-052): A row whose instrument link is unresolved MUST count in cash and be listed as not applied for shares, with reason `instrument_unresolved`. This applies to a spin-off-shaped row too (REQ-024): it is listed `instrument_unresolved` alone, not `corporate_action`, and becomes a spin-off once its instrument resolves.
- **REQ-005** (FR-052): The rebuild MUST NOT change any stored row, and MUST NOT guess: every row it does not fully apply is listed with its row reference (`dedup_key`), type, date and reason.
- **REQ-006** (FR-052): Rebuilt lots, positions, cash and realised results MUST be reproducible from the ledger and the settings at any time. Whether they are also stored is a plan decision; stored results MUST NOT be edited, only replaced by a new rebuild.

**Corporate events**

- **REQ-007** (FR-052, FR-053): The `transfer_in` and `transfer_out` rows of one account on one trade date that carry no cash MUST form one corporate event. Its outgoing cost basis MUST carry over to its incoming shares, the incoming lots MUST keep the original trade dates, and it MUST give no realised result. With several incoming instruments, an allocation entry gives an incoming instrument its fraction of the original line's carried cost, and the one incoming instrument without an entry keeps the rest. When two or more have no entry, their carried cost is unavailable and each is listed `allocation_missing`. For each original line, the entries MUST sum to exactly 1 when every incoming instrument has an entry, and to less than 1 when any incoming instrument has none; otherwise the cost carried from that line is unavailable on every incoming instrument and the event is listed with reason `allocation_incomplete`, whatever the number of incoming instruments without an entry. Carried cost is never dropped (User Story 4, scenarios 8 and 9).
- **REQ-008** (FR-052, FR-053): A `transfer_out` and a `corporate_action` row of the same account, instrument and trade date carrying the same cash amount MUST be read as one redemption: the shares leave once, the cash counts once (from the `corporate_action` row), the `corporate_action` row's quantity is not counted as shares, and the realised result is the cash minus the redeemed shares' cost basis. The redemption shares MUST get the fraction of the original line's cost basis that the user's cost allocation entry gives, and the original line keeps the rest. Without a matching entry, the original line's cost basis and the redemption's realised result MUST be unavailable and the event listed with reason `allocation_missing`. No fraction is ever guessed.
- **REQ-009** (supporting): A synthetic Nordnet transactions sample MUST reproduce the split-with-redemption sequence, with tests that its shares net to 0 and its cash is counted once, with and without an allocation entry.
- **REQ-010** (FR-053): Cost allocation entries MUST come from a new settings file `cost_allocations.yaml`, read like `instrument_overrides.yaml`: the shipped file is empty, the user's own entries are in `config/local/cost_allocations.yaml` under `dev` and `prod`, and synthetic entries for the demo portfolio would go in `config/profiles/demo.yaml`. The demo portfolio has no split with redemption, so that file gets none, and `status` under `demo` names the shipped file. Each entry has the ISIN of the redemption shares, the ISIN of the original line, the trade date the redemption shares came in, and `cost_fraction`, a decimal above 0 and below 1. Entries are validated at start-up (unknown keys, valid ISINs with check digits, a valid date, the fraction's range, no two entries for the same event); an error names the file and key, never a value. An entry matches an event by the incoming ISIN, the original ISIN and the date, so one incoming line may take fractions from two original lines through two entries. The file is added to brd/08.
- **REQ-011** (FR-053): `status` MUST list each event with reason `allocation_missing`, the file to edit and the entry to copy without its fraction, and each entry that matches no event as unused (User Story 7). When an event has two or more incoming lines without an entry, it MUST say to add an entry for each except the line that carries on, which keeps the rest, whatever the number of original lines. When the event has two or more original lines, the entry to copy leaves `original_isin` blank. An event with reason `allocation_incomplete` is listed with the file, the sum of its fractions and the rule from REQ-007, with no entry to copy.

**Lots, cost basis and realised results**

- **REQ-012** (FR-053): Each purchase, and each block of shares received from outside, MUST keep one lot: account, instrument, trade date, quantity, price and its currency, fees and their currency, FX rate and direction as given, amount, cost in the trading and settlement currencies (or `unknown`), and remaining quantity.
- **REQ-013** (FR-053): The cost of a lot MUST include its purchase fees. Fees in another currency MUST be converted only with the row's own FX rate; without one, the cost in that currency is `unknown` (Edge cases).
- **REQ-014** (FR-053): With `average`, the cost basis of shares sold MUST be the position's average cost times the quantity sold, and the average MUST NOT change on a sale. With `fifo`, it MUST be the cost of the oldest open lots first. Either way, lot remaining quantities MUST be reduced oldest first, so the open lots always sum to the position.
- **REQ-015** (FR-053): A realised result MUST be the amount received net of fees minus the cost basis that left, in both currencies, and MUST use the same method as the cost basis. If any part of that cost basis is `unknown`, the result MUST be unavailable, never partial.
- **REQ-016** (FR-053): Wherever cost basis or a realised result is shown, the label "not a tax calculation" MUST be shown with it.
- **REQ-017** (FR-053): The method MUST come from `analytics.cost_basis_method`, passed into the domain as a value (constitution IV).
- **REQ-024** (FR-052, FR-053): A `corporate_action` row with a positive quantity and an amount of 0 that is not part of a redemption MUST be read as shares received in a spin-off, applied as a lone arrival (research R8): with an allocation entry (the received ISIN, the original ISIN, the trade date), the received shares get that fraction of the original line's cost, with its lots' trade dates, and the original line keeps its shares and the rest; without one, the received shares count with their cost unavailable and the row is listed `allocation_missing`, and no other line's cost changes (User Story 4, scenario 10).

**Reconciliation**

- **REQ-018** (FR-052): For each account with a snapshot, the system MUST compare the current snapshot's holding rows (summed per instrument) with the rebuilt positions at the end of the snapshot's date, and flag: `quantity_difference` when the absolute difference exceeds `reconcile_tolerance.quantity`; `value_difference` when the rebuilt cost basis in the trading currency at average cost differs from the snapshot's quantity times its average purchase price by more than `reconcile_tolerance.value_pct` percent of the latter; `held_without_history`; `not_in_holdings`; `instrument_unresolved`; and `cost_unavailable` when the quantities agree but the rebuilt cost basis is unavailable or in another currency than the holding's. An account without a snapshot MUST give `no_snapshot`.
- **REQ-019** (FR-052): The synthetic demo portfolio MUST contain one planted quantity difference, and a test MUST show that exactly it is flagged. The example account's unclassified `Merger` row is that difference; the fixtures do not change.

**Status, privacy and correctness**

- **REQ-020** (FR-052, FR-053): `status` MUST show for each account what User Story 7 lists, and MUST work on an empty database.
- **REQ-021** (NFR-030): Money and quantities MUST be exact decimals throughout, with no rounding inside the rebuild. Rounding happens only for display, as the Assumptions set out. Currencies are never mixed in one figure.
- **REQ-022** (NFR-031, ADR-0005): The rebuild, cost basis, realised results and reconciliation MUST be deterministic domain code with unit tests for each hand-calculated case and property tests for the invariants in User Story 5.
- **REQ-023** (supporting): Logs and traces of the rebuild, reconciliation and `status` MUST hold only counts and reasons: no instrument identifier, quantity, price, amount, cost basis, result or account number.

### Key Entities *(include if feature involves data)*

- **Lot** (domain model, extended): account, instrument, trade date, quantity, price and currency, fees and currency, FX rate and direction, amount, cost in the trading and settlement currencies (each a number or `unknown`), remaining quantity, and the transaction it came from.
- **DailyPosition** (domain model): account, instrument, date, quantity, cost basis in both currencies. `market_value_base` stays empty until slice 7.
- **CashBalance** (new): account, currency, date, balance.
- **RealisedResult** (new): account, instrument, trade date, quantity, proceeds, cost basis that left and result in both currencies (or unavailable), method, and the transaction it came from.
- **NotAppliedRow** (new): account, `dedup_key`, type, trade date, reason.
- **CostAllocation** (new, from settings): redemption share ISIN, original ISIN, trade date, cost fraction. Passed into the domain as a value.
- **ReconciliationResult** (new): account, snapshot and its date, tolerance used, rebuild time, and per instrument the status (`match` or a flag, including `cost_unavailable`), both quantities, both cost figures and the differences.

## Non-goals *(mandatory)*

- Values in the base currency, market value, weights and unrealised return (slice 7). The rebuild never uses a market FX rate.
- Returns and risk (Phase 4).
- Tax: no tax rules, tax reports or tax-lot choices. Realised results are labelled "not a tax calculation".
- Reconciling cash: the holdings export has none.
- Simulating a sale (Phase 4) and policy checks (slice 8).
- Guessing the meaning of `corporate_action` and `unclassified` rows, other than the redemption in REQ-008 and the spin-off in REQ-024.
- Changing stored transactions or snapshots, or editing rows by hand.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: the rebuild works on real holdings, quantities, amounts and results. They stay in the database and in `status` output on the terminal. Logs and traces hold counts and reasons only (REQ-023). Every fixture, reference case and generated ledger is synthetic.
- **Sent to models**: None. No model is used in this slice.
- **Provenance**: every lot, realised result and not-applied row names the transaction it came from (`dedup_key`); a reconciliation names the snapshot, its date, the tolerance and the rebuild time.
- **Settings**: uses `analytics.cost_basis_method` and `analytics.reconcile_tolerance` (already validated, brd/08), and `markets.timezone` for "today". Adds one settings file, `cost_allocations.yaml` (REQ-010), shipped empty, with user entries in `config/local/` (not in git). The demo portfolio needs no entries (REQ-010). It becomes part of the settings hash, and brd/08 documents it.
- **Running cost**: None. No provider or model calls.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001** (AC 1): Every canonical type has a test that shows its effect on positions and cash, and 100% of `corporate_action` rows (other than redemptions and spin-offs, REQ-008 and REQ-024) and `unclassified` rows in the fixtures appear in the not-applied list and change no position.
- **SC-002** (AC 2): Every purchase in the fixtures has exactly one lot, and switching `cost_basis_method` between `average` and `fifo` changes cost basis and realised results with no code change.
- **SC-003** (AC 3): Every hand-calculated reference case (partial sales with fees, a split as an event and as a row, a foreign-currency purchase and sale, a cancelled trade, an exchange, a split with redemption) matches its written expected values to the exact decimal, under both methods where they differ.
- **SC-004** (AC 3): 100% of places that show cost basis or realised results show "not a tax calculation".
- **SC-005** (AC 4): The planted difference in the synthetic demo portfolio is flagged, and no other holding is.
- **SC-006** (AC 5): The property tests in User Story 5 pass on at least 200 generated ledgers each.
- **SC-007** (AC 6): `status` shows a reconciliation result for every account, and runs on an empty database.
- **SC-008**: The split-with-redemption sample nets its redemption shares to 0 and counts its cash once.
- **SC-009**: No log line or trace of the rebuild, reconciliation or `status` contains a seeded instrument identifier, quantity, price or amount.
- **SC-010**: A split with redemption without an allocation entry shows its cost basis and realised result as unavailable and appears in `status` with the entry to copy; with the entry, the reference case matches to the exact decimal.
- **SC-011**: Rebuilding an account with 5,000 transactions over 10 years takes under 2 seconds on the maintainer's machine.

## Assumptions

- Slices 2 and 3 (specs 009 and 010) are merged: the ledger, snapshots and instrument links are read as stored.
- **Cost includes fees**: purchase fees are part of a lot's cost and sale fees reduce proceeds, matching the broker's figures and the Danish average method.
- **Two currencies**: cost basis and realised results are kept in the trading currency (comparable with the broker's average purchase price) and in the settlement currency (what was paid), converting only with each row's own FX rate. Slice 7 turns them into the base currency.
- **Dates**: everything is applied on its trade date, cash too, so a position and the cash that paid for it change together. Dates carry no time; "today" is the current date in `markets.timezone`.
- **Rounding** (NFR-030): no rounding inside the rebuild. For display, amounts are rounded half-even to two decimals and quantities are shown as stored. The exact-decimal precision is a technical constant chosen in the plan, at least 28 significant digits.
- **Lots under `average`**: lot remaining quantities are still reduced oldest first, so lots always sum to the position; only the cost that leaves follows the average.
- **The reconciliation's value check** compares cost basis, not market value: with equal quantities a market value from the snapshot's own last price would always match. It uses the average cost whatever the configured method, because the broker reports an average purchase price. The value difference is measured against the snapshot's figure.
- **Corporate events** are recognised from the same-day, no-cash pattern the Nordnet sample shows (brd/07). A broker that books them differently needs its mapping to give the `split` type, or the rows show up as not applied.
- **Decided 2026-12-12, missing history (Q1)**: no opening lot is made from a snapshot. Nordnet exports transactions from an account's start, so `held_without_history` normally means an export that was cut short. Shares moved in from another broker are a separate case (`cost_unknown`), reported on their own.
- **Decided 2026-12-12, split with redemption (Q2)**: the user enters the fraction of cost for each event, for example from the issuer's notice, in `cost_allocations.yaml`. `status` tells them which events need one and gives the entry to copy.
- **Decided 2026-12-12, spin-offs (found on real data)**: Nordnet books a spin-off as `FISSION INDLÆG`, mapped to `corporate_action`, with a quantity and no cash. Read as a lone arrival with a user-entered fraction, so the received shares and a later sale are not reported as missing history.
- **Decided 2026-12-12, events with several incoming lines (review)**: the incoming line without an entry keeps the rest of the carried cost. Which line carries on is never guessed from quantities or names. If every incoming line has an entry, the fractions must sum to 1, or the event is `allocation_incomplete`.
- The rebuild runs on demand when `status` (or a later step) needs it. It is not a new command.
