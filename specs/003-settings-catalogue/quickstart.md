# Quickstart: verify the settings catalogue

Run from the repository root in PowerShell, in a fresh clone of the slice's branch. Expected messages are in [contracts/settings.md](contracts/settings.md).

## 1. Clean clone and `.env.example` (US1, US2)

```powershell
uv sync
uv run agentic-investment-research config show
Copy-Item .env.example .env
uv run agentic-investment-research config show
```

Expected: both exit 0 with 20 areas, version 2 and the same hash. All nine environment-only settings are `null`.

## 2. Secrets (US2, US4)

```powershell
"AIR_PROVIDERS__EODHD_API_KEY='fake-key-123'" | Out-File -Encoding utf8 .env
uv run agentic-investment-research config show

"AIR_NOTIFICATIONS__SMTP_PASSWORDZmFrZQ==" | Out-File -Encoding utf8 .env
uv run agentic-investment-research health
Remove-Item .env

New-Item -ItemType Directory config/local
"eodhd_api_key: fake-key-123" | Out-File -Encoding utf8 config/local/providers.yaml
uv run agentic-investment-research health
Remove-Item config/local/providers.yaml
```

Expected: first `eodhd_api_key: '********'` and the hash from step 1. Then two errors with exit code 1: one for `.env: line 1`, and one that names the variable to use. Neither `fake-key-123` nor `ZmFrZQ` is ever printed.

## 3. Unsafe settings (US3)

```powershell
$env:AIR_MODELS__AUTH = "{mode: api_key}"
uv run agentic-investment-research health
$env:AIR_MODELS__AUTH = "{mode: api_key, disable_local_auth: false}"
uv run agentic-investment-research health
Remove-Item Env:AIR_MODELS__AUTH

"share_with_models: {quantity: true}" | Out-File -Encoding utf8 config/local/privacy.yaml
uv run agentic-investment-research health
Remove-Item -Recurse config/local
```

Expected: an error, then `ok`, then an error that names `share_with_models.quantity`.

## 4. Hard-coded value (US5)

```powershell
"CAP = 0.08" | Out-File -Encoding utf8 src/agentic_investment_research/domain/planted.py
uv run pytest tests/unit/test_hard_coded_values.py
Remove-Item src/agentic_investment_research/domain/planted.py
```

Expected: the test fails and names `planted.py`, line 1.

## 5. All checks

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run lint-imports
uv run pytest
```

Expected: every command exits 0.
