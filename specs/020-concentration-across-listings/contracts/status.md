# Status contract: ISIN groups

This contract extends existing local `status` portfolio analytics and current-policy output. It adds no command, external API or persisted result.

## Instrument exposure

- Emit one group row for each non-null ISIN, with summed available base-currency value and weight.
- Under each group row, show every listing using its unchanged identity (ISIN, MIC, trading currency), its per-listing value, weight and source/as-of/freshness already supplied by valuation.
- Include unavailable listing children with their stable reason. Mark the aggregate incomplete and show omitted counts; never present a partial sum as complete.
- No-ISIN holdings remain singleton rows using current behavior.
- Trading-currency exposure remains one contribution per listing and is not consolidated by ISIN.

## Concentration and caps

- Top-N and effective number operate on one weight per ISIN group and one per no-ISIN singleton.
- Show group ordering deterministically: descending exact weight, then stable group key; listing children are in stable identity order.
- Evaluate applicable stock/ETF caps against combined group weight. For conflicting classifications show the conflict, component listing classifications, each applicable cap result and the strictest non-null governing limit.
- Preserve `limit_scope` status wording from spec 019. Cap comparisons use unrounded weights; formatted percentages are display only.
- Review drops remain separate per listing, with that listing's sleeve and basis.

## Purchase simulation

- If a non-null ISIN is held on any positive-quantity listing, a candidate on another listing displays as a top-up.
- After values add the hypothetical amount to the candidate listing. Group cap/concentration outputs use the recomputed combined ISIN group; listing-level values and review evidence retain spec 019 behavior.
- Preserve unavailable reasons and incomplete coverage in before and after results.

## Privacy and side effects

Local terminal/report output may show actual holdings and values under existing rules. Logs and traces contain counts/reason codes only, never identifiers, ISINs, quantities, prices, rates, amounts, values or weights. Rendering/simulation makes no provider/model call and writes no portfolio or policy-history data.
