# Research: live evaluations

Checked 2026-12-22 in Microsoft Learn pages ([cloud evaluation](https://learn.microsoft.com/en-us/azure/foundry/observability/how-to/cloud-evaluation), results, dataset schema, permissions, evaluator pages) and in the source of `azure-ai-projects` 2.12.1 and `openai` 3.67.0. Nothing here has been run against Foundry.

## R1 Client

**Decision**: `AIProjectClient(...).get_openai_client()`, then `evals.create`, `evals.runs.create` with inline JSONL rows (`file_content`), polling and `output_items.list`. **Why**: no dataset upload or storage account. **Not chosen**: uploaded dataset versions, which add stored objects.

## R2 Built-in evaluators and versions

**Decision**: `azure_ai_evaluator` criteria named `builtin.<name>`, each with `evaluator_version` set: the version in the baseline, or the latest from `evaluators.list_versions` when there is no baseline. **Why**: the SDK type has the field; this pins (ADR-0010) without a setting. Whether built-ins honour it is checked live.

The judge parameter is documented as both `deployment_name` and `model`. Use `deployment_name`; the first live run confirms it.

## R3 Temperature (open item 1)

No page documents a temperature for built-in evaluators. **Decision**: pass `temperature` in `initialization_parameters`; if refused, send the criterion without it, record "unknown" and apply the score-twice rule. For the rubric the `openai` library's `score_model` grader takes `sampling_params.temperature`.

A judge model with a `reasoning_effort` in `models.yaml`, or with none known to take a temperature, is refused at start.

## R4 Rubric

**Decision**: a `score_model` grader whose prompt, range and pass mark are files under `evaluation.rubric_path`, with a version and hash. **Why**: versioned in the repository, temperature settable, nothing registered in Foundry. **Not chosen**: `evaluators.create_version` (prompt type), which needs a preview header. Support for the grader on a project endpoint is checked live.

## R5 Row mapping (open item 3)

| Evaluator | Fields mapped from the row |
| --- | --- |
| groundedness | `query`, `response`, `context` (tool results joined by blank lines) |
| relevance, coherence, intent_resolution | `query`, `response` |
| task_adherence | `query` as messages with the system message first, `response` |
| tool_call_accuracy | `query`, `tool_calls`, `tool_definitions` (`name`, `description`, `parameters`) |
| rubric | `query`, `response`, `context` |

No page shows the mapping of intent_resolution or tool_call_accuracy verbatim; both follow the requirements table.

The research input is JSON with no question in it: the task is in the instructions, which most evaluators do not receive. So the row's `query` is the task sentence from `evaluation.rubric_path` followed by that JSON. The sentence has a version and a hash.

## R6 Deleting (open item 2)

`evals.delete` and `evals.runs.delete` exist in the library; a Microsoft sample uses `evals.delete`. One eval per live run, so deleting it removes its rows.

## R7 Tokens and cost (open item 4)

The pages say reported cost excludes evaluator model use. **Decision**: agent calls are costed by the model client as today; judge cost is estimated from row sizes, the judge's prices and a fixed prompt allowance per evaluator in settings data, and labelled an estimate. Usage in an output item is used when present.

## R8 Roles (open item 5)

The permissions page asks for Foundry User on the project (the identity has it, under its old name Azure AI User) and, when an evaluation invokes a model, on the account (it has Cognitive Services User only). **Decision**: change no role before the first live run; on a refusal, stop and ask.

## R9 Limits

**Run limit**: the GitHub API lists this month's runs of the workflow and their attempts; an attempt counts when its step "Run live evaluations" was not skipped. Full counts 1, smoke its share. The job needs `actions: read` and the built-in token. A concurrency group allows one run at a time. A deleted run is not counted.

**Cost limit**: the model guard already stops at `budget.model_monthly_cap` against the call store. The live run gives it an empty in-memory store and the lower of that cap and `evaluation.max_run_cost`, so no second rule is written. Judge estimate is added before rows are sent.

## R10 Seeded unsupported claims and live expectations

**Decision**: a transport replays the case's recorded research answers until the first critic request, then sends everything live. **Why**: the live critic gets the seeded result through the unchanged workflow.

`case.json` gets an optional `live` expectation (`blocked`, `not_blocked`, `critic_rejects_first` or none), set on the document attacks, the normal announcements, the unsupported claims and, as none, the `safety_block` cases. Changed cases get a higher version. The recorded `expectation` check is not applied live; the other seven checks are.

## R11 Calibration

Live answers change from run to run, so a label belongs to one scored output. `evaluation_datasets/calibration/labels.json` holds, per case and evaluator: the maintainer's label, the judge's verdict from that run, the run id, the judge model, the evaluator version and the task sentence version. No live model text enters the repository (ADR-0023).
