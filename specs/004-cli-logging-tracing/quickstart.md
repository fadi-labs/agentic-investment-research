# Quickstart: verify CLI stubs, logging and tracing

Run from the repository root in PowerShell, in a fresh clone of the slice's branch. Expected output is in [contracts/cli.md](contracts/cli.md).

## 1. Stubs and logs (US2, US3)

```powershell
uv sync
uv run agentic-investment-research --help
uv run agentic-investment-research allocate 20000
$LASTEXITCODE
git status --short
```

Expected: eight commands in the help, counting `config`. Then two JSON lines with the same run id, `allocate is not implemented yet` and exit code 1. `20000` is not printed, and git shows no changes.

## 2. Levels and piping (US2)

```powershell
$env:AIR_LOGGING__LEVEL = "ERROR"
uv run agentic-investment-research health
uv run agentic-investment-research config show 2>$null
Remove-Item Env:AIR_LOGGING__LEVEL
```

Expected: `health` prints one JSON line, `command_started`, and `ok`. `config show` prints only the settings, with version 3.

## 3. Refused field (US1)

```powershell
New-Item -ItemType Directory config/local
"allowed_fields: [timestamp, event, run_id, correlation_id, settings_hash, settings_version, quantity]" | Out-File -Encoding utf8 config/local/logging.yaml
uv run agentic-investment-research health
Remove-Item -Recurse config/local
```

Expected: exit code 1 and a message that names `config/local/logging.yaml` and `allowed_fields`, but not `quantity`.

## 4. Traces (US4)

```powershell
$env:AIR_LOGGING__TRACING = "{exporter: console}"
uv run agentic-investment-research health
$env:AIR_LOGGING__TRACING = "{exporter: otlp, otlp_endpoint: 'http://localhost:9/v1/traces', otlp_timeout_seconds: 1}"
uv run agentic-investment-research health
Remove-Item Env:AIR_LOGGING__TRACING
```

Expected: first a span named `health` with the run id from the log lines. Then a `trace_export_failed` line within about two seconds. Both print `ok` and exit 0.

## 5. Private data (US1, US4)

```powershell
uv run pytest tests/unit/test_log_fields.py tests/unit/test_logs.py tests/unit/test_traces.py
```

Expected: all tests pass. They seed fake account numbers, quantities, amounts and tokens.

## 6. All checks

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run lint-imports
uv run pytest
```

Expected: every command exits 0.
