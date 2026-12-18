# Quickstart: checking the slice

## In CI and for any contributor (no Azure)

```shell
uv run pytest tests/unit/test_foundry_parameters.py tests/unit/test_foundry_check.py tests/unit/test_foundry_setup.py tests/unit/test_foundry_template.py
uv run ruff check . ; uv run ruff format --check . ; uv run mypy src ; uv run lint-imports
```

The CI job `bicep` builds and lints the template with the pinned Bicep version. Locally, with Bicep installed: `bicep build infra/foundry/main.bicep --stdout` and `bicep lint infra/foundry/main.bicep`.

Expected: all pass. The wrapper tests use a fake `az` and never sign in.

## By the maintainer (once, with Azure)

Follow `docs/guide/foundry-setup.md`. In short:

1. `az login`, and set the six environment variables in `.env` ([contracts/settings.md](contracts/settings.md)).
2. `uv run python infra/foundry/setup.py render`, and read the parameters it wrote.
3. `uv run python infra/foundry/setup.py apply --billing-currency DKK --dry-run`, and read what would change.
4. `uv run python infra/foundry/setup.py apply --billing-currency DKK`. Wait up to 5 minutes for the role assignments.
5. `uv run python infra/foundry/setup.py check`. Expected: exit code 0.
6. Run step 4 again. Expected: the same result, nothing created twice.
7. Set the three GitHub variables it printed on the `live-evals` environment.
8. Record the outcome, without ids or names, in the completion record of `docs/phases/phase-03-first-agents.md`, including the three items "To confirm on the first run" in [research.md](research.md).
