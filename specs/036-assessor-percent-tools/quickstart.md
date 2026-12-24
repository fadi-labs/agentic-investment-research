# Quickstart: validate the assessor tools

No command exists; tests are the validation. All data is synthetic.

## Fast checks

```bash
uv run pytest tests/unit/test_assessor_arguments.py tests/unit/test_assessor_results.py tests/unit/test_allowlist.py
uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run lint-imports
```

## Store-backed (needs Docker or PostgreSQL)

```bash
uv run pytest tests/integration/test_assessor_tools.py
uv run pytest tests/integration/test_assessor_tools_privacy.py
```

## Expected

- The reference cases of the spec on portfolio R: N 16.00%, D 10.00%; a 10% purchase of a new candidate ends at 9.09%; selling 5% of D sells 50.00% of it and leaves 5.26%.
- A correlated candidate raises volatility.
- No seeded account number, quantity, value, cost total or cash balance in any result, error or log.
- Row counts are unchanged and no network call is made.

Shapes: [contracts/assessor-tools.md](contracts/assessor-tools.md), [data-model.md](data-model.md).
