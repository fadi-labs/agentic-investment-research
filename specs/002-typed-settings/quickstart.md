# Quickstart: verify typed settings

Run from the repository root in PowerShell. Step 1 uses a fresh clone of the slice's branch, so no local settings interfere. Expected output formats are in [contracts/cli.md](contracts/cli.md).

## 1. Clean clone (US1.1, SC-001)

```powershell
uv sync
uv run agentic-investment-research config show
uv run agentic-investment-research health
```

Expected: both exit 0. `config show` prints profile `dev`, version 1, a hash and the 21 defaults. `health` prints `ok`.

Stay in this clone for the next steps.

## 2. Override a setting (US2)

```powershell
New-Item -ItemType Directory config/local
"max_narrow_etf_weight: 0.20" | Out-File -Encoding utf8 config/local/policy.yaml
uv run agentic-investment-research config show

$env:AIR_PROFILE = "demo"
uv run agentic-investment-research config show
Remove-Item Env:AIR_PROFILE

$env:AIR_POLICY__MAX_NARROW_ETF_WEIGHT = "0.25"
uv run agentic-investment-research config show
Remove-Item Env:AIR_POLICY__MAX_NARROW_ETF_WEIGHT
```

Expected: 0.20, then 0.15 under `demo` with the same hash as in step 1, then 0.25. `git status` does not list `config/local/`.

## 3. Bad setting (US3)

```powershell
"max_single_stock_weight: 7" | Out-File -Encoding utf8 config/local/policy.yaml
uv run agentic-investment-research health
$LASTEXITCODE
```

Expected: exit code 1, no `ok`, and a message naming `config/local/policy.yaml`, `max_single_stock_weight` and the range 0 to 1.

## 4. All checks (US4, US5)

```powershell
Remove-Item -Recurse config/local
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run lint-imports
uv run pytest
```

Expected: every command exits 0.
