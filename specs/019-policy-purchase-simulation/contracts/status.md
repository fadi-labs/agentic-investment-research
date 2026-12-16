# CLI contract: current policy section

This contract extends the existing local terminal `status` output and the separate local Markdown document written by `status --report`. It adds no command-line arguments, simulation command, HTTP API, agent contract, or policy section to generated research reports.

## Section content

When policy data is available, terminal `status` prints a policy section alongside the existing portfolio valuation, and `status --report` renders the same policy evaluation in its Markdown file:

- valuation date and effective settings hash/version;
- each held identity's applicable position cap and review-drop result;
- one portfolio-level opportunity-sleeve cap result when the evaluation is non-empty;
- exact rule name, percentage value and configured limit/threshold, status and severity;
- review sleeve, basis, basis price, current price, relevant entry/high/current dates, and source;
- stale marker and input as-of/source information for each stale result;
- incomplete coverage/omitted count and a `To fix` entry for each missing input.

Both renderers include the effective settings version/hash. Display percentages are half-even to two decimal places. Display rounding never changes policy comparisons. Results use stable order by instrument identity, then cap before review; the aggregate opportunity-sleeve result follows the per-instrument results. Rule/holding names and values are permitted in local terminal output and in the local report file.

## Status wording

- Existing result above a cap with `limit_scope: new_positions`: `over_limit_existing — info (above cap)`.
- New simulated position above its own cap with the default scope: `warn`/flag.
- Top-up above a cap with the default scope: `over_limit_existing` with an allowed-with-info note.
- Any cap result above its limit with `limit_scope: all_positions`: `breach`.
- Review drop at or above threshold: `warn`, independent of `limit_scope`.
- Missing required data: `unavailable (<reason>)`, with no numeric value.
- Stale results retain their calculated value and status and are marked stale.
- Empty portfolio: `nothing to check`; command succeeds.

No recommendation category or reduction/buy/sell wording is attached to policy outcomes.

## Privacy and side effects

Terminal output and the `status --report` file remain local and may contain real holdings and amounts. Evaluation emits only counts and reason codes to logs/traces; never instrument/account identifiers, quantities, prices, rates, amounts, values, weights, or purchase basis. Rendering performs no provider fetch, model call, or settings mutation.
