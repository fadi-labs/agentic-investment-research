# Quickstart: Import command and ledger storage

Runnable checks that the slice works. Formats are in [contracts/cli.md](contracts/cli.md), tables in [data-model.md](data-model.md).

## Prerequisites

- `uv sync`, Docker running, `.env` with `AIR_DATABASE__USER`, `AIR_DATABASE__PASSWORD` and `AIR_BROKERS__ACCOUNT_HASH_KEY` (a random value of 32 or more characters).
- `docker compose up --wait postgres`
- `config/local/portfolio.yaml` with one Nordnet account:

  ```yaml
  accounts:
    - {id: nordnet, broker: nordnet, type: regular, label: Nordnet depot}
  ```

## Automated

```text
uv run pytest tests/unit -k "portfolio or importing or import_folder or detect or status"
uv run pytest tests/integration -k "ledger or import or demo"
uv run pytest -n auto
```

All checks in `CLAUDE.md` must pass, including `lint-imports` and `scripts/check_broker_signatures.py`.

## By hand, with the synthetic samples (dev profile)

1. `uv run agentic-investment-research status` → the `nordnet` account with `no imports yet` for both kinds. Exit 0.
2. Copy `tests/fixtures/synthetic/brokers/nordnet/holdings.csv` and `transactions.csv` into `data/imports/`.
3. `uv run agentic-investment-research import` → a prompt for the holdings snapshot date; press Enter. Both files `imported`, moved to `data/imports/processed/`. Exit 0.
4. Copy the same two files in again and run `import --yes` → both `duplicate file`. Exit 0. `status` shows the first import's counts and no failures.
5. Save a text file as `data/imports/notes.txt` and run `import` → `failed, matched no enabled mapping`, with `data/imports/failed/notes.txt.error.txt`. Exit 1.
6. Copy a sample from `tests/fixtures/synthetic/brokers/nordnet/faults/` in and run `import` → `failed` with row errors; open its report and check that it names rows and columns but no values. `status` shows `1 failed since` on transactions.
7. Remove the account from `config/local/portfolio.yaml`, copy a sample in and run `import` → `held back: no account for nordnet`; the file stays in `data/imports/`. Exit 1.
8. Set `retention.imports_days: 1` in `config/local/retention.yaml`, set a file's modification time in `processed/` to two days ago, and run `import` → `Deleted 1 old files.`

Afterwards, remove `data/imports/` contents and the dev database if you want a clean state; nothing real was used.
