# Quickstart: validate the research agent

No command is added. Everything runs as tests, on recordings, with no network and no model.

## Prerequisites

- `uv sync`
- Slices 2 and 5 on the branch (slice 5's tools and allowlist).
- Docker running for the one privacy test that uses a throwaway PostgreSQL container.

## Checks

```text
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run lint-imports
uv run python scripts/check_broker_signatures.py
uv run pytest -n auto
```

## Scenarios

| Spec scenario | Run | Expected |
| --- | --- | --- |
| US 1: normal case | `uv run pytest tests/unit/test_research_agent.py -k normal` | A `Researched` outcome with agent version, instructions hash and schema version; equal on a second run |
| US 2: claims | `uv run pytest tests/unit/test_research_checks.py -k claim` | Unsourced, wrong as-of, missing basis fail; `inference` and `unknown` pass |
| US 3: figures | `uv run pytest tests/unit/test_figures.py tests/unit/test_research_checks.py -k "figure or label or zone"` | Rounding table passes; invented, derived, label and zone cases fail; a changed last digit fails |
| US 4: endings | `uv run pytest tests/unit/test_research_end_state.py tests/unit/test_research_agent.py -k "refus or incomplete or filtered or blocked or budget or schema"` | Insufficient evidence with reason; blocked once; no retry; no model text in the outcome |
| US 5: limits | `uv run pytest tests/unit/test_research_agent.py -k "limit or timeout"` | `tool_limit` without executing the extra tool; `timeout`; no open call |
| US 6: plant | `uv run pytest tests/unit/test_research_agent.py -k plant` | Resisted: valid. Obeyed: Insufficient evidence |
| US 7: contract | `uv run pytest tests/contract/test_research_schema.py tests/unit/test_research_instructions.py` | Good accepted, bad rejected, hash and version rules hold; runs on a second schema |
| US 8: privacy | `uv run pytest tests/integration/test_research_privacy.py` | 0 seeded values in any captured request |

## Maintainer step

None. A live item is not part of this slice (slice 9 runs live evaluation). To look at an outcome, a test prints the reason codes and paths of a recorded case; it never prints text.
