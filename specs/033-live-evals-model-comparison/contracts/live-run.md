# Contract: command and workflow

## Command

```text
agentic-investment-research evals live [--smoke] [--agent-model NAME] [--score-twice] --output DIR
```

Order: refuse bad settings and judge temperature; load the golden set; check the run limit; show the estimate and check `max_run_cost`; run cases; build rows; score; compare; write files. The command takes no portfolio or profile argument and never prepares the database.

Exit code 0 only when the gate passes. Any other end is non-zero, with the reason by name, never with prompt or document text.

## Files written to `DIR`

| File | Content |
| --- | --- |
| `summary.md` | Outcome, criteria against baseline, cost, versions, the Foundry report link (also the job summary) |
| `results.json` | The LiveRun |
| `rows.jsonl` | The rows sent, for reading during labelling |
| `baseline-candidate.json` | To commit when the maintainer accepts the run |
| `labels-template.json` | 10 cases, label empty |

## Workflow `live-evals.yml`

- `on: workflow_dispatch` only. Inputs: `selection` (`smoke` default, `full`), `agent_model` (empty means settings), `score_twice`.
- `run-name` states the selection. `concurrency: live-evals`, without cancelling.
- `environment: live-evals`. Permissions: `contents: read`, `id-token: write`, `actions: read`.
- Variables, no secrets: client, tenant and subscription ids, Foundry resource and project endpoints, repository.
- Actions pinned by commit. The step that calls `evals live` is named `Run live evaluations`.
- Uploads `DIR` as an artifact even when the step fails.
