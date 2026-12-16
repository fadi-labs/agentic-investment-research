# Quickstart: Policy checks and purchase simulation

This guide validates the slice with synthetic fixtures and the project's throwaway test database. It does not run the application against a maintainer database or real portfolio data.

## Prerequisites

- Python 3.13 and `uv`
- Docker available for integration tests that use the throwaway PostgreSQL fixture
- Repository dependencies installed:

```powershell
uv sync
```

## Validate policy arithmetic and simulation

Run the domain/reference/property tests. The reference suite compares against hand-calculated values; the property suite checks at least 200 generated portfolios.

```powershell
uv run pytest tests/unit/test_investment_policy_reference.py tests/unit/test_investment_policy_history.py tests/unit/test_purchase_simulation.py tests/unit/test_purchase_simulation_property.py
```

Expected: all reference scenarios pass, including exact cap/review boundaries, both `limit_scope` modes, split-adjusted histories, incomplete/missing inputs, foreign-currency top-ups, and simulation invariants.

## Validate status output and privacy

```powershell
uv run pytest tests/unit/test_policy_status.py tests/unit/test_policy_privacy.py
```

Expected: status is deterministic for the same inputs, shows stale/incomplete/unavailable data without hiding calculated values, succeeds on an empty portfolio, and logs/traces contain no seeded identifiers or financial values.

## Validate stored-data integration and synthetic demo

```powershell
uv run pytest tests/integration/test_policy.py
```

Expected: tests import the extended Nordnet demo into an isolated throwaway database, validate current policy and named simulations under default/overridden settings and frozen freshness dates, then confirm the separate examplebroker fixture remains unchanged. No provider or model is called.

## Validate Markdown status and shipped market defaults

```powershell
uv run pytest tests/unit/test_policy_status_markdown.py tests/unit/test_settings_loader.py tests/unit/test_policy_documentation.py
```

Expected: `status --report` contains the deterministic, complete policy projection without changing research reports; shipped markets and benchmark defaults match REQ-026, and local override behavior remains covered.

## Run repository checks

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run lint-imports
uv run pytest -n auto
```

The complete suite uses only synthetic data and throwaway databases. Do not use `health`, a real installation's `status`, or the Compose stack for validation.

See [the data model](data-model.md) for calculation/provenance values and [the status contract](contracts/status.md) for terminal expectations.
