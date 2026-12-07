# Conventions

- Python 3.13, `uv` only (no pip or poetry). Full type hints; ruff and mypy clean.
- `Decimal` for money and quantities, never `float`. Datetimes are timezone-aware.
- Pydantic at boundaries; plain Python in `domain/`.
- Commits: `feat:`, `fix:`, `chore:`, `ci:`, `docs:`. One coherent change each.
