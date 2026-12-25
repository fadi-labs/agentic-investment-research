# Quickstart: validate the slice

No real holdings, no `.env`, no live model. Run from the repository root.

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run lint-imports
uv run python scripts/check_broker_signatures.py
uv run pytest --ignore=tests/integration -n auto
uv run pytest tests/integration/research/test_research_run_e2e.py   # needs Docker
```

| Check | Expected |
| --- | --- |
| [Category rules](contracts/category-rules.md) tests | Every row and every order rule has a case |
| Assessor agent tests | A wrong policy result, a new figure and a bare statement each end "Insufficient evidence" |
| Golden set | All cases pass with a final category; a planted rule break fails `category_rules` |
| End-to-end | Import to report; no seeded value in any request, span, log line or report |
