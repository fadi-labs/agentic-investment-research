# Quickstart: validate market structure

## Automated (agent or maintainer)

Docker must run for the integration tests, which use their own throwaway database.

```powershell
uv run pytest tests/unit -k structure
uv run pytest tests/integration -k structure
uv run ruff check .; uv run ruff format --check .; uv run mypy src; uv run lint-imports
uv run python scripts/check_broker_signatures.py
uv run pytest -n auto
```

Expected: all pass.

## On your own installation (maintainer only)

It uses the database (`.claude/rules/data-access.md`). Share only output without real data.

1. `uv run agentic-investment-research import`: a `Structure:` block with counts per provider.
2. Run it again: only `already stored`.
3. `uv run agentic-investment-research status`: a `Market structure` section ([contracts/cli.md](contracts/cli.md)).
4. Set `structure.zones.width_pct` in `config/local/technicals.yaml`, then `import`: new results, and no extra provider request.
5. Set `structure.zones.strong.min_touches: 1`: start-up fails and names the key.
