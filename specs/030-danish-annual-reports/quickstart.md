# Validation

## Automated (no network)

```bash
uv run pytest tests/contract/test_virk.py tests/contract/test_gleif.py tests/contract/test_sec_edgar.py
uv run pytest --ignore=tests/integration -n auto
```

Store and use case tests need PostgreSQL; CI runs them.

## Maintainer, once

1. Read the terms of the source and of GLEIF and record them in `docs/brd/05-data-sources.md`. Stop here if private storage and use are not allowed.
2. `uv run python scripts/smoke_providers.py --live --provider virk`, on one fixed public company. Expected: one CVR number from the ISIN, at least one annual and one interim report, a parsed text and figures in DKK. Record the block in brd/05.
