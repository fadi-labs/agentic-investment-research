# Quickstart: verify the broker mapping files

Run from the repository root in PowerShell, on the slice's branch. Messages and file shapes are in [contracts/mapping-files.md](contracts/mapping-files.md) and [contracts/signature-check.md](contracts/signature-check.md).

## 1. Checks

```powershell
uv sync
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run lint-imports
uv run pytest -n auto
uv run python scripts/check_broker_signatures.py
```

Expected: all pass, and the signature check prints nothing and exits 0.

## 2. Start-up with the shipped mapping (US2, US4)

```powershell
uv run agentic-investment-research config show
```

Expected: exit 0, `# settings version: 6`, a line `# broker mapping: nordnet, version 1, config/brokers/nordnet.yaml`, and `account_hash_key: null` under `brokers`.

## 3. A broken mapping stops every command (US2)

```powershell
Copy-Item config/brokers/nordnet.yaml $env:TEMP/nordnet.yaml
(Get-Content config/brokers/nordnet.yaml) -replace '^    amount: Beløb$', '' | Set-Content -Encoding utf8 config/brokers/nordnet.yaml
uv run agentic-investment-research health
uv run agentic-investment-research --help
Copy-Item $env:TEMP/nordnet.yaml config/brokers/nordnet.yaml
```

Expected: `health` exits 1 with a message naming `config/brokers/nordnet.yaml` and `transactions.columns`, and no header name. `--help` still prints. `git diff config/brokers` is empty afterwards.

## 4. Parse the synthetic samples (US1, US3, US5)

```powershell
uv run pytest tests/contract/test_broker_mappings.py -v
```

Expected: one passing test per sample, for Nordnet and examplebroker, comparing every field with the `*.expected.json` files.

To recompute an expected `account_ref` by hand, independently of the code under test:

```powershell
uv run python -c "import hmac, hashlib; print(hmac.new(b'synthetic-hash-key-for-tests-only-0001', b'<synthetic account number>', hashlib.sha256).hexdigest())"
```

## 5. A user mapping (US4)

```powershell
New-Item -ItemType Directory -Force config/local/brokers
Copy-Item tests/fixtures/synthetic/brokers/examplebroker/examplebroker.yaml config/local/brokers/
"enabled: [nordnet, examplebroker]" | Out-File -Encoding utf8 config/local/brokers.yaml
uv run agentic-investment-research config show
$env:AIR_PROFILE = "demo"; uv run agentic-investment-research config show; Remove-Item Env:AIR_PROFILE
Remove-Item config/local/brokers.yaml, config/local/brokers -Recurse
```

Expected: under `dev`, two `# broker mapping:` lines and a different hash than in step 2. Under `demo`, only Nordnet.

## 6. The T5 check and hook (US6)

```powershell
git config core.hooksPath .githooks
New-Item -ItemType Directory -Force notes
Copy-Item tests/fixtures/synthetic/brokers/nordnet/holdings.csv notes/export.csv
uv run python scripts/check_broker_signatures.py
git add notes/export.csv
git commit -m "test: should be refused"
git restore --staged notes/export.csv
Remove-Item notes -Recurse
```

Expected: the check passes at first, because `notes/export.csv` is not tracked yet. The commit is refused with `notes/export.csv: contains the header of a nordnet holdings export`, and nothing is committed.
