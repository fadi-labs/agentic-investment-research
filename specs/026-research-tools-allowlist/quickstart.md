# Quickstart: validating research tools and allowlist

No command is added; validation is by tests. Needs Docker for the throwaway PostgreSQL container.

1. `uv sync`
2. Pure rules: `uv run pytest tests/unit/test_allowlist.py tests/unit/test_documents.py tests/unit/test_research_tool_definitions.py tests/unit/test_research_tools_errors.py`. Expect: all pass, including every narrowing combination and the marker-in-text cases.
3. Store-backed tests: `uv run pytest tests/integration/test_research_tools_privacy.py tests/integration/test_research_tools_market.py tests/integration/test_research_tools_evidence.py tests/integration/test_research_tools_readonly.py tests/integration/test_research_tools_limits.py`. Expect: no seeded account number, quantity, market value, cost total or cash in any result; row counts unchanged; 0 network requests.
4. Full checks as in `CLAUDE.md`: `ruff check`, `ruff format --check`, `mypy src`, `lint-imports`, `scripts/check_broker_signatures.py`, `pytest -n auto`.

Success: every scenario of [spec.md](spec.md) has a passing test; see [contracts/tools.md](contracts/tools.md) for the result shapes.
