# Quickstart: Enforce one broker and one account

Run from the repository root. Tests use synthetic settings and fixtures; integration tests use their own throwaway database. Do not run these commands against a maintainer database or real portfolio data.

## Validate settings-model and CLI behavior

```powershell
uv run pytest tests/unit/test_settings.py tests/unit/test_settings_loader.py tests/unit/test_cli.py
```

Expected: valid effective settings with one broker and one matching account pass; empty or multiple entries and a broker mismatch fail before command work; errors identify the setting and rule without printing seeded values; help-only invocation remains available.

## Validate parser generality and isolated broker integration

```powershell
uv run pytest tests/contract/test_broker_mappings.py
uv run pytest tests/integration/test_demo_portfolio.py tests/integration/test_reconciliation.py
```

Expected: Nordnet demo scenarios use one broker/account. The synthetic `examplebroker` samples continue to pass mapping contract tests and any import integration scenario uses its own single-broker settings and empty test database.

## Run repository checks

Use the checks in `CLAUDE.md` after implementation. The full pytest suite is allowed because tests create synthetic data and throwaway databases. Do not run the app or Compose stack against local settings or the maintainer's database.
