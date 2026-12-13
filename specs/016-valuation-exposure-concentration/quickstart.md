# Quickstart: validate Valuation, exposure and concentration

This guide shows how to check that the slice works. The output formats are in [contracts/cli.md](contracts/cli.md), the settings in [contracts/settings.md](contracts/settings.md), and the values in [data-model.md](data-model.md).

## Prerequisites

- Run `uv sync`. There is no new project dependency.
- Docker must be running, for the integration tests' PostgreSQL.

## Automated checks (CI)

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run lint-imports
uv run python scripts/check_broker_signatures.py
uv run pytest -n auto --ignore tests/integration/test_stack.py --ignore tests/integration/test_image.py --ignore tests/integration/test_compose.py
```

Expected: every check passes. No migration runs, because the slice stores nothing (research R1).

| Show | Test |
| --- | --- |
| Price choice: newest on or before the date, provider before export on a tie, the snapshot fallback, a currency mismatch ignored, any storage order (US1.3, US1.7, US1.8, US6.4) | `tests/unit/test_conversion.py::test_price_*` |
| Rates: direct and inverted, through the base currency, base to base, future-dated ignored, duplicates (US6.1, US6.3, US6.4) | `tests/unit/test_conversion.py::test_rate_*` |
| Portfolio P: values, weights, returns, income, exposure, concentration, effects (US1.1, US2.1 to US2.3, US3.1 to US3.4, US4.1 to US4.4, US5.1 to US5.4; SC-001, SC-003 to SC-006) | `tests/unit/test_valuation_reference.py` |
| Missing price, missing rate, stale, unconfigured currency, unavailable cost, closed position, two accounts, empty (US1.4 to US1.6, US1.9, US3.5, US4.5 to US4.7, US5.5) | `tests/unit/test_valuation_reference.py::test_us1_as4_*`, `test_us1_as5_*`, `test_us1_as6_*`, `test_us1_as9_*`, `test_us3_as5_*`, `test_us4_as5_*` to `test_us4_as7_*`, `test_us5_as5_*`, and the unnamed-scenario tests `test_a_currency_that_is_not_configured_*`, `test_costs_in_*`, `test_a_foreign_cost_of_zero_*` and `test_req006_*` (all of them match `-k "us1_as or us3_as or us4_as or us5_as or currency_that_is_not_configured or costs_in or cost_of_zero or req006"`) |
| Income: converted at the trade date, closed positions, reversals, and the stale rate named on a line (US3.2 to US3.4, US3.6, US3.7, US7.4) | `tests/unit/test_income.py::test_us3_as*`, `test_us7_as4_*` |
| Display rounding: largest remainder, ties by instrument (US2.2) | `tests/unit/test_valuation_reference.py::test_display_*` |
| Invariants on 200+ generated portfolios (US2.4, US6.2, US6.5 to US6.7; SC-002, SC-006, SC-007) | `tests/unit/test_valuation_property.py` |
| Use case: freshness from the calendars, the snapshot fallback across accounts, the cash line, the to-fix items, the reconciliation note, empty (US7) | `tests/unit/test_valuation_use_case.py` |
| The `status` section, with the label on it (REQ-014, US7.1 to US7.7) | `tests/unit/test_cli.py::test_status_valuation_*` |
| Nothing sensitive in logs or spans (US7.8, SC-009) | `tests/unit/test_valuation_privacy.py` |
| The demo portfolio valued end to end, and an empty database (SC-008) | `tests/integration/test_valuation.py` |
| 100 holdings over 3 accounts from 5,000 rows in under 3 seconds (SC-010) | `tests/unit/test_valuation_speed.py`, marked `slow`. Run it by hand: `uv run pytest -m slow tests/unit/test_valuation_speed.py` |

## By hand, offline (demo profile)

```bash
AIR_PROFILE=demo uv run agentic-investment-research import
AIR_PROFILE=demo uv run agentic-investment-research status
```

Under `Portfolio valuation (base DKK, valued <today>; not a tax calculation)`, expect:

- **Values and weights**: every held demo instrument that has a recorded price has a value and a weight, and the weights read 100.00% in total.
- **Holdings export prices**: instruments that `providers.prices.routing` sends to `holdings_export` are valued from the holdings export's last price and labelled `holdings_export`. These are the demo ETFs without a recorded price (`IE0000000111`, `LU0000000041`).
- **Staleness**: the recorded prices and rates date from the recordings, so on a later day they show as `stale`, with their as-of dates. The summary counts them.
- **Reconciliation note**: it says the reconciliation flags 1 holding, the planted Motors difference of spec 015.
- **Cash**: there is a cash line per account and currency.

Then change the concentration setting and run `status` again. The concentration line changes, and nothing else does:

```bash
AIR_PROFILE=demo AIR_ANALYTICS__CONCENTRATION__TOP_N=2 uv run agentic-investment-research status
```

On an empty demo database (a new `database.name` ending in `_demo`), the section reads `nothing to value`, and the command exits 0.

## On your own data (maintainer, by hand)

The coding assistant does not run this (`.claude/rules/data-access.md`).

1. Run `uv run agentic-investment-research status` and read `Portfolio valuation`.
2. Check the total against the broker's own figure for the invested value, excluding cash. Differences should be explained by:
   - the reconciliation note;
   - stale prices;
   - the broker valuing at a different time of day.
3. Work through `To fix`: run `import` for missing prices or rates, add any missing currency to `portfolio.currencies`, and see `Positions and reconciliation` for an unavailable cost.
4. Share only counts and reasons, never names, ISINs or figures.
