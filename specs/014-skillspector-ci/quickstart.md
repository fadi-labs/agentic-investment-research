# Quickstart: Verify SkillSpector CI Security Check

Run from the repository root in PowerShell. Requires Git and `uv`. The scanner uses static analysis; its dependency vulnerability lookup may query OSV.dev.

## 1. Install the optional scanner dependency group

```powershell
uv sync --locked --group skillspector
```

Expected: the pinned SkillSpector source and dependencies install from `uv.lock`; application runtime dependencies are not changed.

## 2. Scan repository skills

```powershell
$reportPath = Join-Path $env:TEMP ("skillspector-" + [guid]::NewGuid().ToString("N") + ".json")
$report = uv run --locked --group skillspector skillspector scan .claude\skills --recursive --no-llm --fail-on-incomplete --format json
$scanCode = $LASTEXITCODE
if ($report) { [IO.File]::WriteAllText($reportPath, ($report -join "`n")) }
uv run --locked --group skillspector python scripts/summarize_skillspector_report.py --report $reportPath --scanner-exit-code $scanCode
```

Expected: the helper reports coverage, unsuppressed findings, approved suppressions and their reasons, and scanner errors. It does not fail for findings, incomplete coverage, invalid/missing reports, or scanner errors; the CI job retains the unchanged JSON report as an artifact.

## 3. Run focused report-summary tests

```powershell
uv run --locked --group skillspector pytest tests/unit/test_skillspector_report.py
```

Expected: all synthetic report-summary cases pass without external network access, including exact suppression matches, unmatched findings, and incomplete/error reports.
