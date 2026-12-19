# Quickstart: validating SEC filings and fundamentals

Everything except step 6 runs without a network, a SEC contact or the real database. Tests start a throwaway PostgreSQL container.

1. **Checks** (CLAUDE.md): `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`, `uv run lint-imports`, `uv run python scripts/check_broker_signatures.py`, `uv run pytest -n auto`.
2. **Pure rules** (test-first): `uv run pytest tests/unit/test_filings_domain.py`. Expect the text cut, the period test, the as-of read with a restatement, and change and ratio with `unavailable` inputs.
3. **Adapter on recordings**: `uv run pytest tests/contract/test_sec_edgar.py`. Expect one test per scenario of User Stories 1 to 5 (match, no match, several matches, after-hours and weekend acceptance, amendment, long and unreadable document, nine figures with one restated and one missing, 429, 5xx, redirect, malformed).
4. **Use case and store**: `uv run pytest tests/unit/test_filings_update.py tests/integration/test_evidence_store.py`. Expect: the second run adds 0 rows and changes 0; an update or delete of an item is refused by the database; with no contact 0 requests are sent; a failed company leaves the others stored.
5. **Privacy and settings**: `uv run pytest tests/unit/test_filings_privacy.py tests/unit/test_settings.py tests/unit/test_env_example.py`. Expect the seeded contact in no log, error, table or `config show`; settings version 16.
6. **The maintainer only** (needs a SEC contact in `.env`):
   - Read the SEC fair-access policy.
   - `uv run --env-file .env python scripts/smoke_providers.py --live`: SEC step parses; paste the printed block into `docs/brd/05-data-sources.md` and update the "Verified" cell and `config/providers.yaml` if the rate differs.
   - Run it once without the contact: it skips the SEC and sends nothing.

Contracts: [filings-provider](contracts/filings-provider.md), [sec-edgar](contracts/sec-edgar.md), [settings](contracts/settings.md), [smoke-check](contracts/smoke-check.md). Tables: [data-model](data-model.md).
