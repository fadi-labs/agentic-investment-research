# Reference portfolio P (spec 016)

`portfolio-p.json` holds reference portfolio P of `specs/016-valuation-exposure-concentration`:
the ledger, the three instruments with their reference fields, the stored prices and rates,
the valuation date V and the expected values of US1 to US5.

Every instrument, ISIN (with valid check digits), quantity, price, rate and amount is made up.
The expected values are worked by hand from the spec and checked in research R16. They are
never taken from what the code returns.

## Form

- `ledger`: rows as in `tests/fixtures/synthetic/ledger/reference-cases.json`. Rows `b1`, `b2`
  and `s1` are spec 015's `r1_sale`, `f1` and `f2` its `us3_fx_buy_sell`. `e1` buys 10 E at
  100 EUR at 7.45 for -7,450 DKK. `d1` is a dividend on B of 195 DKK and `t1` its withheld
  tax of -29.25 DKK.
- `instruments`: name, identity and reference fields. E has no sector.
- `prices` and `rates`: the stored values on V, with their source.
- `expected`: one block per acceptance scenario. A weight is written as a fraction
  `numerator/denominator`, which a test divides at 34 digits. Every other value is a decimal
  text, compared exactly. A display value is in percent with two decimals.
