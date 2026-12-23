# Implementation Plan: Live evaluations and model comparison

**Branch**: `feat/spec-033-live-evals-model-comparison` | **Date**: 2026-12-22 | **Spec**: [spec.md](spec.md)

## Summary

`evals live` runs the golden set through the existing research and critic workflow with live models and the case's stored data, sends one row per accepted case to Foundry cloud evaluation, and compares the verdicts with a committed baseline. A manual GitHub workflow is the only supported way to start it. Facts and choices are in [research.md](research.md).

## Technical Context

- **Language**: Python 3.13, `uv`. **New dependency**: `azure-ai-projects==2.12.1` (needs `openai>=3.0.0`; the project pins 3.67.0).
- **Storage**: no database. Calls are kept in memory for the run; results are files (workflow artifact) and the Foundry project; baseline and labels are committed files.
- **Testing**: pytest with stand-ins for models, the evaluation service and the run history. No network.
- **Target**: GitHub Actions `ubuntu-24.04`, environment `live-evals`, OpenID Connect, then `azure_cli` in the existing credential chain.
- **Scale**: 26 cases, at most about 26 rows and 7 criteria per run.
- **Constraints**: under 10 DKK a run; only golden-set data leaves the runner.

## Constitution Check

| Principle | Result |
| --- | --- |
| I Deterministic finance | Pass: cost, agreement and gate are `Decimal` code; the judge gives scores, never money |
| II Tested behaviour | Pass: test-first for the upload allowlist, the portfolio refusal, the limits and the gate |
| III Private by default | Pass: one function builds rows, from golden data only, with a seeded-value test |
| IV Configuration | Pass: new settings, no constants |
| V Layered monolith | Pass: see the layout; no contract is loosened |
| VI Provenance | Pass: results hold case, model, evaluator, rubric and set versions |
| VII Untrusted input | Pass: texts stay marked documents; agent tools unchanged |
| VIII Bounded | Pass: timeouts, bounded polling and retries, two cost limits |
| IX One slice | Pass, but large (see below) |

Re-checked after design: unchanged.

## Project Structure

```text
src/agentic_investment_research/
├── application/
│   ├── golden_cases.py        # case models (moved from tests/evaluations/case_format.py)
│   ├── live_eval/             # ports, evaluator rows, cost and run limits, agreement, gate
├── orchestration/evaluation/  # layer-1 checks (moved) and the order of a live run
├── infrastructure/
│   ├── golden/                # case loader and in-memory stores (moved from tests)
│   └── evaluation/            # Foundry evaluation client, GitHub run history
├── interfaces/cli/            # `evals live`
evaluation_datasets/{golden,rubric,baseline,calibration}/
.github/workflows/live-evals.yml
tests/{unit,evaluations}/
```

`evals live` is product code and cannot import `tests/`, so the case loader, the in-memory stores and the layer-1 checks move into `src/`. CI's replay tests then use the moved code, so there is still one version of each rule (spec 031, REQ-014).

## Delivery

The slice is large. Build it in two parts, each its own pull request:

1. Move the golden-set code to `src/` with no behaviour change (the existing 031 tests prove it).
2. The live run, evaluators, limits, calibration, baseline and workflow.

## Settings

New: `evaluation.judge.temperature` (0), `evaluation.max_run_cost` (10), `evaluation.budget_rate` (DKK per USD, because no stored FX rate exists on the runner), `AIR_EVALUATION__PROJECT_ENDPOINT` (environment only). Removed: `evaluation.log_to_foundry`.

## Risks checked at the first live run

| Risk | If it happens |
| --- | --- |
| The GitHub identity is refused (docs ask for Foundry User on the account; it has Cognitive Services User) | Stop and ask: the role change amends ADR-0015 |
| Built-in evaluators reject `temperature` | Record "unknown" and score twice (REQ-004) |
| The service rejects the `score_model` rubric | Stop and ask: the fallback is a registered prompt evaluator (preview header) |
| Judge tokens are not reported | Cost stays an estimate, shown as such |

## Complexity Tracking

No violation.
