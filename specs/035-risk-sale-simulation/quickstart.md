# Quickstart: validating risk and sale simulation

Synthetic data only. Never run against `data/` or the real database.

```text
uv run pytest tests/unit -k "risk or sale or returns or policy"
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run lint-imports
uv run python scripts/check_broker_signatures.py
uv run pytest --ignore=tests/integration -n auto
uv run pytest tests/integration/test_risk.py      # needs Docker or PostgreSQL
uv run pytest tests/integration/test_policy.py
```

Expected:

- The reference cases of the spec: volatility 183.30%, drawdown 10.90%, beta 2.00, correlation −1.00, volatility 18.33% to 27.50% for the correlated purchase, effective holdings 3.77 after half a sale.
- The demo portfolio has short histories: with default settings `status` shows `insufficient_history`; the integration test lowers `analytics.min_history_days` to see figures.
- A second run gives identical output, and table row counts are unchanged by a simulation.

The maintainer may run `import` and `status` on real data and share only the section's headings and reason codes.
