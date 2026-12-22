# Quickstart: validate zone strength

## Automated (agent or maintainer)

The two integration files need Docker and use their own throwaway database.

```powershell
uv run pytest tests/unit -k "structure or zone_strength"
uv run pytest -m slow tests/unit/test_structure_speed.py
uv run pytest tests/integration/test_structure_store.py tests/integration/test_structure_update.py
uv run pytest tests/evaluations
```

Then the fast checks in `CLAUDE.md`. Expected: all pass.

## On your own installation (maintainer only)

It uses the database (`.claude/rules/data-access.md`). Share only output without real data.

1. `uv run agentic-investment-research status` before an import: `none computed`, because the settings changed.
2. `uv run agentic-investment-research import`: the `Structure:` block counts new results as `computed`.
3. Run it again: only `already stored`.
4. `status --report`: each zone reads `strong` or says why not, and broken zones show a date ([contracts/cli.md](contracts/cli.md)). Expect fewer strong zones than before.
5. Set `structure.zones.strong.break_margin_pct: 2.0` in your local `technicals.yaml`, then `import`: new results and no extra provider request.
6. Set `structure.zones.strong.rejection_min_atr: 0`: start-up fails and names the key.
