# Quickstart: Concentration and caps across listings

## Verify the existing prerequisites

1. Use the existing test profile and PostgreSQL test service for integration tests.
2. Load only synthetic valuation/policy fixtures. Do not use a real portfolio export or local portfolio database as a test fixture.
3. Keep the tests offline: no provider, model or external HTTP calls.

## Core reference case to implement

Use a 100,000 DKK portfolio with these valued holdings:

| Listing | ISIN group | Type | Value DKK | Trading currency |
| --- | --- | --- | ---: | --- |
| A | X | stock | 4,000 | DKK |
| B | X | stock | 5,000 | USD |
| C | Y | stock | 6,000 | DKK |
| D | absent | stock | 85,000 | EUR |

Expected grouping: X has value 9,000 and weight 9%; Y has 6,000 and 6%; D remains its own 85% singleton. With top-N=2, top-N is 94%; effective holdings is `1 / (0.09² + 0.06² + 0.85²)`, displayed to two decimals. Currency exposure remains DKK 10%, USD 5%, EUR 85% (the X listings are not merged for this result; denominators use the same portfolio value).

Then add independent cases for unavailable B, mixed classification in X, no-ISIN duplicate instruments, deterministic input permutations, and a purchase on a distinct second listing of X.

## Implementation sequence

1. Add failing domain reference tests for group creation, exact group sums, instrument exposure and concentration.
2. Implement domain exposure grouping and rerun those tests.
3. Add failing policy tests for combined cap, type/kind conflict, unknown ETF kind, missing member coverage and both `limit_scope` values; implement group cap evaluation.
4. Add failing simulation tests proving cross-listing top-up classification and candidate-listing-only value adjustment; implement simulation grouping.
5. Extend application/status projections and terminal/Markdown renderers with ISIN group rows and conflict detail.
6. Add/reuse integration tests over the synthetic demo, generated invariants, ordering permutation and log privacy assertions.
7. Update domain model and user guides to match implemented output.

## Focused test commands

Run the focused unit modules and integration modules from the project workflow, then the full CI suite. Tests should be written before the corresponding behavior and should use exact expected `Decimal` values.
