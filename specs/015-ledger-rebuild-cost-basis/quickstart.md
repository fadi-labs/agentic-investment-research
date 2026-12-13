# Quickstart: validate Ledger rebuild, lots and cost basis

How to show that the slice works. The details are in [contracts/cli.md](contracts/cli.md), [contracts/settings.md](contracts/settings.md) and [data-model.md](data-model.md).

## Prerequisites

- `uv sync`. No new project dependency: Hypothesis is already a dev dependency.
- Docker running, for the integration tests' PostgreSQL.

## Automated checks (CI)

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run lint-imports
uv run python scripts/check_broker_signatures.py
uv run pytest -n auto --ignore tests/integration/test_stack.py --ignore tests/integration/test_image.py --ignore tests/integration/test_compose.py
```

Expected: every check passes. No migration runs, because the slice stores nothing (research R1).

| Show | Test |
| --- | --- |
| Each canonical type's effect on positions and cash (US1, SC-001) | `tests/unit/test_ledger_rebuild.py::test_type_*` |
| Unresolved, `corporate_action` and `unclassified` rows are listed and move no shares (US1.4, US1.5) | `tests/unit/test_ledger_rebuild.py::test_not_applied_*` |
| R1 under `average` and `fifo`, lots and realised results (US2, SC-002) | `tests/unit/test_ledger_reference.py` (case `r1_*`) |
| Split as an event and as a row, foreign-currency purchase and sale, cancellation (US3, SC-003) | `tests/unit/test_ledger_reference.py` (cases `us3_*`) |
| Exchange, split with redemption with and without an entry, moves in and out (US4, SC-010) | `tests/unit/test_ledger_reference.py` (cases `us4_*`) |
| The Nordnet split-with-redemption sample: shares net to 0, cash counted once (REQ-009, SC-008) | `tests/contract/test_broker_mappings.py::test_nordnet_split_redemption_sample`, `tests/unit/test_ledger_rebuild.py::test_nordnet_split_redemption_*` |
| Invariants on generated ledgers, 200+ examples each (US5, SC-006) | `tests/unit/test_ledger_property.py` |
| Reconciliation flags and tolerance (US6.1 to US6.5, US6.7) | `tests/unit/test_reconciliation.py` |
| The planted difference, and only it, is flagged (US6.6, REQ-019, SC-005) | `tests/integration/test_reconciliation.py::test_demo_portfolio_flags_only_the_planted_difference` |
| `status` section, empty database, to-fix hints (US7, SC-004, SC-007) | `tests/unit/test_cli.py::test_status_positions_*`, `tests/integration/test_reconciliation.py` |
| Settings: entries validated, errors without values (US4.5) | `tests/unit/test_settings.py::test_cost_allocations_*` |
| Nothing sensitive in logs or spans (US7.3, SC-009) | `tests/unit/test_positions_privacy.py` |
| 5,000 rows over 10 years in under 2 seconds (SC-011) | `tests/unit/test_ledger_speed.py` (marked `slow`, run by hand: `uv run pytest -m slow tests/unit/test_ledger_speed.py`) |

## By hand, offline (demo profile)

```bash
AIR_PROFILE=demo uv run agentic-investment-research import
AIR_PROFILE=demo uv run agentic-investment-research status
```

Under `Positions and reconciliation (cost basis: average; not a tax calculation)`, expect:

- **Demo depot**: `4 of 4 holdings match` and `not applied: 0`. The cancelled index ETF purchase and its partner are paired.
- **Demo pension**: `1 of 2 holdings match`, and `"Synthetic Motors Inc" … quantity_difference  rebuilt 20  holdings 25  difference -5`. The other line is `not applied: 1 unclassified` (the Merger row).

Then switch the method and run `status` again. The heading shows `cost basis: fifo`, and the reconciliation does not change, because it always compares average cost (research R12):

```bash
AIR_PROFILE=demo AIR_ANALYTICS__COST_BASIS_METHOD=fifo uv run agentic-investment-research status
```

On an empty demo database (a new `database.name` ending in `_demo`), the section reads `nothing to reconcile` and the command exits 0.

## On your own data (maintainer, by hand)

The coding assistant does not run this (`.claude/rules/data-access.md`).

1. Run `uv run agentic-investment-research status` and read `Positions and reconciliation`.
2. **For a split with redemption**: copy the entry `status` gives into `config/local/cost_allocations.yaml`, fill in `cost_fraction` from the issuer's notice, and run `status` again. The item leaves `To fix`, and the original line's cost basis is available again.
3. **Compare with the interim check**, `scripts/sql/reconcile_holdings.sql`. Every difference the script shows should be flagged by `status` too, or be explained by pairing or a redemption.
4. Share only counts and flags, never names, ISINs or figures.
