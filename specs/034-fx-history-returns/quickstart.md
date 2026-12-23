# Quickstart: checking the slice

All checks use synthetic data. Agents never run the app; see `.claude/rules/data-access.md`.

## Tests

```bash
uv run pytest tests/unit -k "returns or fx_history"
uv run pytest tests/contract -k frankfurter
```

Then the fast checks in `CLAUDE.md`. A new integration test file for the table and the reads is run by its path when it changes.

Expected:

- The reference cases of spec User Stories 2, 3 and 5 match to two decimals (21.00%, 5.00%, −2.82%, 10.00%, −1.00%, XIRR 10.00% with TWR 15.50%, benchmark −5.50%).
- A second update stores no rate and sends no history request.
- A dividend paid after a holding was sold in full counts on the day of the sale (10.00%); a period starting after the sale reads `income_not_held`.
- Removing any price or rate a figure needs turns that figure into its reason.
- A split of a holding or a benchmark is never a price move, with `technicals.use_adjusted_prices` on or off; without a stored split list the figure reads `splits_pending`.

## By the maintainer, on real data

1. `uv run agentic-investment-research import`: the rate history line appears once.
2. Run it again the same day: no rate history line.
3. `uv run agentic-investment-research status`: the Returns section shows a figure or a reason for every period. Share only output without real data.

The `examplebroker` demo has an unclassified `Merger` row, so periods that contain it or start after it read `ledger_incomplete` for that holding and the portfolio. That is expected.
