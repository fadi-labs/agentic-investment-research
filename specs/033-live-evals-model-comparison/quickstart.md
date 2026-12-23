# Quickstart: validate the slice

## Without cost (CI and locally)

```bash
uv run pytest tests/unit tests/evaluations -n auto
uv run lint-imports
```

Expected: the golden replay still passes after the move; limits, gate, agreement and row tests pass with stand-ins.

## Live (maintainer, after merge to `main`, because the workflow can only be started once it is there)

1. In GitHub, set the `live-evals` environment's variables (see the [contract](contracts/live-run.md)).
2. Actions, `live-evals`, Run workflow, `smoke`. Approve the environment.
3. Check: the estimate is in the log, the job summary lists the criteria, the Foundry portal shows the evaluation, and the risks in [plan.md](plan.md) are settled.
4. Run `full` with `score_twice` if a temperature was refused.
5. Fill `labels-template.json` for 10 cases, commit it and `baseline-candidate.json` by pull request.
6. Run `full` with `agent_model` `gpt-4.1-mini`; record both in `docs/brd/06-model-selection.md`.

Note: 3 full runs a month. Smoke runs count 8/26 each. Steps 4 and 6 may need a second month.
