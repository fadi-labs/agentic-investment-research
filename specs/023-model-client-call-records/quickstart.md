# Quickstart: validating the model client

Everything except step 6 runs without a network, an Azure sign-in or the real database.

1. **Checks** (CLAUDE.md): `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`, `uv run lint-imports`, `uv run python scripts/check_broker_signatures.py`, `uv run pytest -n auto`.
2. **Outcomes and cost**: `uv run pytest tests/unit/test_model_outcomes.py tests/unit/test_model_cost.py tests/unit/test_model_retries.py tests/unit/test_model_budget.py`. Expect one test per scenario of User Stories 2 to 4, including the worked example (12,000 input, 3,000 output tokens, 7 DKK per USD).
3. **Request shape and replay**: `uv run pytest tests/unit/test_model_client.py tests/unit/test_model_replay.py`. Expect `store: false` and no continuation field in every received request, and a failure naming only field names for an unlisted new field.
4. **Records and privacy**: `uv run pytest tests/integration/test_model_calls_db.py tests/unit/test_model_privacy.py`. Expect the seeded marker in no table, log line or error.
5. **Health and the live script without Azure**: `uv run pytest tests/unit/test_token_check.py tests/unit/test_health.py tests/unit/test_live_model_check.py`.
6. **The maintainer only** (needs slice 1's setup, `az login` and the real database):
   - `uv run agentic-investment-research health`: the `foundry` line says `ok`, names `azure_cli` and shows no token. Sign out with `az logout` and run it again: `failed`, `not signed in; run az login`.
   - `uv run --env-file .env python scripts/live_model_check.py --live`: `completed`, tokens and cost shown, `key access refused: yes`.
   - Write the outcome, without ids or names, in the completion record of `docs/phases/phase-03-first-agents.md`.

Contracts: [model-client](contracts/model-client.md), [settings](contracts/settings.md), [recording-match](contracts/recording-match.md), [health](contracts/health.md), [live-check](contracts/live-check.md). Tables: [data-model](data-model.md).
