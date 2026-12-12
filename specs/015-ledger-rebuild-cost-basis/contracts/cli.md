# Contract: `status` output for positions and reconciliation

Adds to `specs/013-price-history-technicals/contracts/cli.md`. Everything here is printed to the investor's terminal only. Logs and spans get counts (research R18). No new command is added, and `import` output does not change.

## `status`

A fifth section, after `Price history and indicators`:

```text
Positions and reconciliation (cost basis: average; not a tax calculation)
  Demo depot (nordnet)  reconciled with holdings of 2026-09-30
    4 of 4 holdings match
    not applied: 0
  Demo pension (examplebroker)  reconciled with holdings of 2026-06-30
    1 of 2 holdings match
    "Synthetic Motors Inc"  XNYS  quantity_difference  rebuilt 20  holdings 25  difference -5
    not applied: 1 unclassified
  To fix
    "Synthetic Redeem Rights"  allocation_missing  2026-04-20
      the cost of the original line cannot be split without the fraction; add to config/local/cost_allocations.yaml, filling in cost_fraction:
        - {isin: DK0000000035, original_isin: DK0000000019, date: 2026-04-20, cost_fraction: }
    "Synthetic Old Holding"  held_without_history
      the holdings show it but the ledger never bought it: export the account's transactions from its start and import them
    "Synthetic Moved In"  cost_unknown  2026-02-03
      shares moved in from another broker: their cost is unknown, so cost basis and realised results for this instrument stay unavailable
    "Synthetic Shipping A/S"  history_incomplete  2026-05-12
      a sale of more shares than the ledger holds: export the account's transactions from its start and import them
    cost_allocations entry 2 matches no event
```

### Heading

The heading shows the method in use and the label `not a tax calculation` (REQ-016, research R19). The label is on the heading of every block that shows a cost basis or a realised result.

### Per account

One block per configured account whose broker is enabled, in the `Imports` order.

- **First line**: the label, the broker, and `reconciled with holdings of <as_of>`. Without a snapshot it reads `no holdings snapshot: nothing to reconcile` (`no_snapshot`), and the holdings count and flag lines are left out. The `not applied` line is still shown, because the rebuild still runs (US7-AS1).
- **Counts line**: `<n> of <m> holdings match`. Here `m` counts the compared instruments: the snapshot's resolved instruments plus the rebuilt positions not in it.
- **One line per flagged instrument**: the name in quotes, the MIC (or `—` for a past instrument), the flag, and its figures.
  - `quantity_difference`: `rebuilt <q>  holdings <q>  difference <±q>`.
  - `value_difference`: `cost <amount> <CCY>  holdings <amount> <CCY>  difference <±p>%`.
  - `held_without_history`: `holdings <q>`.
  - `not_in_holdings`: `rebuilt <q>`.
  - `cost_unavailable`: `quantities agree; cost unavailable (<reason>)`.
  - `instrument_unresolved`: the holding row's name and `see Instruments`. The holding is not compared.
- **Not applied**: `not applied: 0` when nothing is left out. Otherwise `not applied: ` followed by the count per reason in `NotAppliedReason` order, with no total and a count of 0 left out (`not applied: 2 unclassified, 1 corporate_action`).

### Number formats

- Quantities are shown as stored, with no rounding.
- Amounts are rounded half-even to two decimals, with the currency code.
- Percentages are rounded to two decimals.

This applies only to the terminal (spec Assumptions).

### To fix

`To fix` is shown only when there is something to fix, after all accounts. Items are grouped by kind, in this order: `allocation_missing`, `allocation_incomplete`, `held_without_history`, `cost_unknown`, `history_incomplete`, then unused entries.

- **`allocation_missing`** names the file that applies under the profile (`area_file("cost_allocations", …)`). It gives the entry to copy, filled in except `cost_fraction`. When the original line is unknown (a lone arrival, research R8), `original_isin` is also left empty and the hint reads `fill in original_isin and cost_fraction`. When one event has two or more incoming lines without an entry, the hint adds: `add an entry for each except the line that carries on, which keeps the rest`.
- **`allocation_incomplete`** names the same file and says: `the fractions from <original_isin> sum to <s>: they must sum to exactly 1 when every incoming line has an entry, and to less than 1 otherwise, so the line without an entry keeps the rest`. No entry to copy.
- **`held_without_history`** and **`history_incomplete`** both say: export the account's transactions from its start and import them.
- **`cost_unknown`** says that the cost of shares moved in from another broker is unknown, so cost basis and realised results for that instrument stay unavailable. Exporting more history cannot fix it.
- **An unused entry** is shown by position only: `cost_allocations entry <n> matches no event`.

### Empty and failure cases

- **No account** with an imported transaction or snapshot: the heading, then `  nothing to reconcile`. The command succeeds (US7.2, REQ-020).
- **A failure of this section** prints `Reconciliation could not be computed.` under the heading. It is logged as `unexpected_error` with the error type only, and does not change the exit code (research R14).
- `status` never writes, and never fetches for this section.

## Logs and traces

One event per `status` run with at least one account:

```json
{"event": "positions_reconciled", "accounts": 2, "transactions": 26, "not_applied": 1, "flagged": 1, "matched": 5}
```

The same counts are attributes of the command span. No instrument identifier, quantity, price, amount, cost, result or account number appears in a log record or span (REQ-023, SC-009).
