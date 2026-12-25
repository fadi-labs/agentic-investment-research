# Hand-calculated ledger cases

`reference-cases.json` holds the cases of spec 015 (ledger rebuild, lots and cost basis).
Every instrument, quantity, price and amount is made up. The expected values are worked by
hand from the spec (US1 to US4) and from research R8, R9 and R12. They are never taken from
what the code returns.

## Form

Each case has:

- `method`: `average`, `fifo` or `both` (the case runs under each method).
- `allocations`: cost allocation entries (`isin`, `original_isin`, `date`, `fraction`).
- `rows`: canonical transaction fields as text. `instrument` is a name from
  `tests/support/ledger_helpers.py` (`A` to `S`). `price`, `fees` and `amount` read `<number> <CCY>`.
- `expected`: a block per method name, or `both` when the methods agree. A block can hold:
  - `lots`: the open lots (remaining quantity above 0), with their source row and costs;
  - `positions`: the position of an instrument on a date, with quantity and costs;
  - `no_position`: instruments that hold nothing at all on a date (before their first row);
  - `cash`: the balance of a currency on a date;
  - `realised`: each realised result;
  - `not_applied`: each row listed as not applied, with its reason;
  - `allocation_gaps`: the entries that `status` asks the investor for.

A value is a decimal text, compared exactly, or `unavailable:<reason>`. `average_trading` and
`average_settlement` are the cost divided by the quantity.
