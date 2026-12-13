# Contract: `status` output for the portfolio valuation

Adds to `specs/015-ledger-rebuild-cost-basis/contracts/cli.md`. Everything here goes to the investor's terminal only. Logs and spans get counts (research R15). No command is added, and `import` output does not change.

## `status`

A sixth section, after `Positions and reconciliation`. Example on a portfolio like reference portfolio P, valued on 2026-12-13:

```text
Portfolio valuation (base DKK, valued 2026-12-13; not a tax calculation)
  Portfolio value  12,451.00 DKK  (3 holdings)
  Values rest on the rebuilt positions; the reconciliation flags 0 holdings
  Cash (outside the portfolio value and the weights)
    Demo depot  DKK  1,234.56  =  1,234.56 DKK
    Demo depot  USD  -10.00  =  -65.00 DKK  (rate 6.50, 2026-12-11)
  Holdings
    "Synthetic A"  15  price 140.00 DKK (eodhd, 2026-12-11, fresh)
      value 2,100.00 DKK  weight 16.86%
      cost 1,693.50 DKK  unrealised 406.50 DKK (24.00%)  price effect 406.50  currency effect 0.00
    "Synthetic B"  6  price 55.00 USD (eodhd, 2026-12-11, fresh)  rate 6.50 (frankfurter, 2026-12-11, fresh)
      value 330.00 USD = 2,145.00 DKK  weight 17.23%
      cost 303.00 USD = 2,060.40 DKK  unrealised 84.60 DKK (4.11%)  price effect 183.60  currency effect -99.00
    "Synthetic E"  10  price 110.00 EUR (holdings_export, 2026-12-10, stale)  rate 7.46 (frankfurter, 2026-12-11, fresh)
      value 1,100.00 EUR = 8,206.00 DKK  weight 65.91%  stale
      cost 1,000.00 EUR = 7,450.00 DKK  unrealised 756.00 DKK (10.15%)  price effect 745.00  currency effect 11.00
  Unrealised  1,247.10 DKK on cost 11,203.90 DKK (11.13%)  price effect 1,335.10  currency effect -88.00
  Exposure by currency    EUR 65.91%  USD 17.23%  DKK 16.86%
  Exposure by sector      Technology 17.23%  Industrials 16.86%  unknown 65.91%
  Exposure by geography   IE 65.91%  US 17.23%  DK 16.86%
  Exposure by instrument  "Synthetic E" 65.91%  "Synthetic B" 17.23%  "Synthetic A" 16.86%
  Concentration  top 5 weight 100.00% (covers 3 holdings)  effective holdings 2.03
  Income since the first transaction
    "Synthetic A"  realised 56.50  dividends 0.00  tax withheld 0.00  net dividends 0.00  trading fees 87.00
    "Synthetic B"  realised 271.40  dividends 195.00  tax withheld 29.25  net dividends 165.75  trading fees 69.00
    Total  realised 327.90  dividends 195.00  tax withheld 29.25  net dividends 165.75  trading fees 156.00  fee rows 0.00
  1 value is stale
```

### Heading and summary

- **Heading**: the base currency, the valuation date, and the label `not a tax calculation` (REQ-014). The label sits on the heading of the section, which holds every cost basis, unrealised return and realised return the section shows.
- **`Portfolio value`**: the amount and the number of holdings valued.
  - When the valuation is incomplete, the line adds `incomplete: <k> holding(s) left out` (REQ-010, US7.3).
  - When any value in it is stale, it adds `stale`.
- **Reconciliation note** (US7.6): `Values rest on the rebuilt positions; the reconciliation flags <f> holding(s)`. It is shown whenever any account was reconciled. `<f>` is the reconciliation's flagged count.

### Cash

One line per account and currency, in account and then currency order: the account label, the currency, the balance as it is (negative balances included), and its value in the base currency, with the rate and its date when one was used. A balance without a rate shows `unavailable (fx_rate_missing)`. The block heading always says it is outside the portfolio value and the weights (REQ-008).

### Holdings

Sorted by name, then ISIN. Each holding has three lines:

1. **Identity and inputs**: the name in quotes, the quantity as stored, the price with its source, as-of date and freshness, and the rate with its source, as-of date and freshness. There is no rate for the base currency. When the account split exists (US4.6), indented lines follow with `<account label>  <quantity>  <value> DKK`.
2. **Value**: the value in the trading currency `=` the value in the base currency, and the weight.
3. **Cost and returns**: the cost in the trading currency `=` the cost in the base currency, the unrealised return as an amount and a percentage, the price effect and the currency effect.

A figure that is unavailable prints `unavailable (<reason>)`, never 0 or blank (US7.5). For `cost_unavailable` the reason includes the rebuild's: `unavailable (cost_unavailable: cost_unknown)`. A stale value ends its line with `stale`.

### Totals, exposure and concentration

- **Unrealised totals**: they add `(<k> left out)` when any holding lacks the figure.
- **Exposure lines**, in the order currency, sector, geography, instrument: groups in descending weight, then by name, with `unknown` last. The percentages come from the largest-remainder rule (REQ-009). An incomplete valuation adds `incomplete: <k> left out`.
- **Concentration**: `top <N> weight <p>%`, plus `(covers <m> holdings)` when there are fewer holdings than N, then `effective holdings <x>`. With no portfolio value, the exposure and concentration lines read `unavailable (no_portfolio_value)`.

### Income

Per instrument, closed positions included, each with realised return, dividends, tax withheld, net dividends and trading fees (US3.4). Then a `not linked to an instrument` line when such rows exist, then the total. Figures are in the base currency, and costs are positive (research R9). A figure that leaves out amounts adds `(<k> left out)`. A line whose amounts were converted with a stale rate at their trade dates ends with `stale (rate <currency> <oldest stale as-of date>)`, and those values count in the stale count (US7.4). A line converted from several currencies repeats the mark once per currency, in currency order: `stale (rate EUR <date>)  stale (rate USD <date>)`.

### Stale count and To fix

- **Stale count**: `<n> value(s) is/are stale` when any is (US7.4).
- **`To fix`**: shown when any value is unavailable. One item per holding and reason, in `ValuationReason` order (research R14):

```text
  To fix
    "Synthetic B"  price_missing
      no price on or before 2026-12-13: its market's price source is eodhd; `import` fetches prices
    "Synthetic B"  fx_rate_missing
      no USD/DKK rate on or before 2026-12-13; `import` fetches rates
    "Synthetic C"  currency_not_configured
      add SEK to portfolio.currencies, then run `import`
    "Synthetic D"  cost_unavailable
      cost_unknown: see Positions and reconciliation
    "Synthetic F"  cost_unavailable
      the cost is 0, so the purchase rate, the price and currency effects and the unrealised percentage cannot be worked out
    "Synthetic E"  income fx_rate_missing
      no EUR/DKK rate on or before 2020-01-10, the oldest income date without one; `import` fetches only the latest rate, so these amounts stay left out of the income figures
```

- A holding item and an income item for the same instrument and pair are separate items. Income items follow the holding items, one per instrument and currency, and name the oldest trade date without a rate, not the valuation date.
- A cost of 0 gives one `cost_unavailable` item for the holding, covering every figure it makes unavailable. The text names only those figures, in this order: the purchase rate, the price and currency effects, the unrealised percentage. The example shows a holding where the trading and settlement costs are both 0. A 0 trading cost alone makes the purchase rate and the effects unavailable. A 0 settlement cost alone makes the unrealised percentage unavailable. Each cost that is 0 is named (`the cost is 0`, `the trading cost is 0`, `the settlement cost is 0`). In the base currency only the unrealised percentage rests on the cost, so a cost of 0 there says `the cost is 0, so the unrealised percentage cannot be worked out`.

### Number formats

- **Money**: half-even to two decimals, with thousands separators and the currency code.
- **Weights and exposure**: largest remainder, two decimals.
- **Other percentages and the effective number of holdings**: half-even to two decimals.
- **Quantities**: as stored.
- **Rates**: as stored.

### Empty and failure cases

- **Nothing to value**: no account has a rebuilt position or cash (US1.9, US7.7). The heading is followed by `  nothing to value`, and the command succeeds. When income exists (realised results, dividends or fees, for example after every position was sold), the `Income since the first transaction` block, the stale count and `To fix` still follow; the holdings, exposure and concentration lines are left out.
- **A failure of the section**: it prints `Valuation could not be computed.` under the heading. It is logged as `unexpected_error` with the error type only, and it does not change the exit code.
- **No writes and no fetches**: `status` never writes, and never fetches for this section.

## Logs and traces

One event per `status` run with at least one account:

```json
{"event": "portfolio_valued", "accounts": 2, "holdings": 6, "unavailable": 1, "stale": 2}
```

The command's span carries the same counts. No reason, instrument, quantity, price, rate, value, weight or return is in either (REQ-023).
