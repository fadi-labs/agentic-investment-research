# CLI contract: current policy section

This contract extends the existing local terminal `status` output and the separate local Markdown document written by `status --report`. It adds no command-line arguments, simulation command, HTTP API, agent contract, or policy section to generated research reports.

## Section content

When policy data is available, terminal `status` prints a policy section alongside the existing portfolio valuation, and `status --report` renders the same policy evaluation in its Markdown file:

- valuation date and effective settings hash/version;
- a `Position size` table with the cap result of each position and, last, of the opportunity sleeve: `Instrument`, `Type` (stock, broad ETF, narrow ETF or sleeve, which names the rule), `Weight`, `Limit`, `Status`, `Note`;
- a `Price drop` table with the review-drop result of each held identity: `Instrument`, `Drop`, `Review at`, `Status`, `Compared with` (the basis price and what it is: `average cost`, or `highest close` with its date and the entry date), `Price now` (with its date);
- for each stale result, the as-of/source of its own stale inputs, in `Note` or `Price now`;
- below the `Position size` table, one line that lists each stale as-of/source behind the portfolio total with the holdings valued on it, when there is one. A cap that is stale only through other holdings has no mark of its own;
- incomplete coverage/omitted count and a `To fix` entry for each missing input.

Both renderers include the effective settings version/hash. Display percentages and review prices are half-even to two decimal places. Display rounding never changes policy comparisons. In each table, results with a status other than `ok` come first, then the `ok` ones. Within each part the order is stable: by instrument identity, and the opportunity sleeve last. Rule/holding names and values are permitted in local terminal output and in the local report file.

## Status wording

The status words are for display; the values in the code do not change.

- Existing result above a cap with `limit_scope: new_positions` (`over_limit_existing`): `above limit (info)`.
- Any cap result above its limit with `limit_scope: all_positions` (`breach`): `above limit (breach)`.
- A cap result with `warn`, which only a simulated new position has: `above limit (flag)`.
- Top-up above a cap with the default scope: `over_limit_existing` with an allowed-with-info note.
- Review drop at or above threshold (`warn`), independent of `limit_scope`: `review flag`.
- Missing required data: `unavailable (<reason>)`, with no numeric value.
- Stale results retain their calculated value and status.
- Empty portfolio: `nothing to check`; command succeeds.

No recommendation category or reduction/buy/sell wording is attached to policy outcomes.

## Privacy and side effects

Terminal output and the `status --report` file remain local and may contain real holdings and amounts. Evaluation emits only counts and reason codes to logs/traces; never instrument/account identifiers, quantities, prices, rates, amounts, values, weights, or purchase basis. Rendering performs no provider fetch, model call, or settings mutation.
