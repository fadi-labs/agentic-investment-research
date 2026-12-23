# Tasks: Live evaluations and model comparison

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/033-live-evals-model-comparison/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/live-run.md

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- Paths below `src/` are relative to `src/agentic_investment_research/`.

## Rules for every task

- Tests use stand-ins for models, Foundry and GitHub. No network.
- No prompt, document or answer text in logs or error messages.
- Settings come from the settings layer; a new setting goes in `config/evaluation.yaml`, `docs/brd/08-configuration.md`, `config/README.md` and `.env.example` (if environment only) in the same task.
- Layer rules of `pyproject.toml` (`lint-imports`) are not loosened.

## Part 1 (first pull request): move the golden-set code, no behaviour change

## Phase 1: Setup

None.

## Phase 2: Foundational

- [ ] T001 Move the case models of `tests/evaluations/case_format.py` to `application/golden_cases.py` and the file loading to `infrastructure/golden/loader.py`; point every import in `tests/` at them. Verify: `uv run pytest tests/evaluations tests/unit -n auto` passes with no test expectation changed
- [ ] T002 Move the in-memory stores that `tests/evaluations/stand_ins.py` uses (from `tests/research_fakes.py`, `tests/market_data_fakes.py`, `tests/filings_fakes.py`, `tests/research_agent_fakes.py`) and the stand-in builder to `infrastructure/golden/stores.py` and `stand_ins.py`. The test fakes import the moved classes; `src/` imports nothing from `tests/`. Verify as T001
- [ ] T003 Move the eight checks of `tests/evaluations/checks.py` to `orchestration/evaluation/checks.py`, taking the captured run as an argument so that `orchestration` imports no `infrastructure`; `tests/evaluations/runner.py` passes it in. Verify as T001, plus `uv run lint-imports`
- [ ] T004 Update `docs/architecture/test-strategy.md` and `docs/architecture/context.md` for the new places

**Checkpoint**: all fast checks pass. Part 1 can be reviewed and merged.

## Part 2 (second pull request): the live run

## Phase 3: Shared pieces

- [ ] T005 Add settings `evaluation.judge.temperature` (0), `evaluation.max_run_cost` (10), `evaluation.budget_rate` (DKK per USD), `evaluation.judge_prompt_tokens` (research R7), `evaluation.service_timeout_seconds` and `AIR_EVALUATION__PROJECT_ENDPOINT` (only a `https://<resource>.services.ai.azure.com/api/projects/<project>` address); remove `evaluation.log_to_foundry`. Refuse a temperature for a judge model that takes none (spec, Edge Cases). In `application/settings_models.py`; tests in `tests/unit/test_settings.py`
- [ ] T006 Add `azure-ai-projects==2.12.1` to `pyproject.toml` (verify: `uv sync` and `uv run mypy src`)

## Phase 4: User Story 1 - Run the golden set live (Priority: P1)

**Goal**: `evals live` runs cases on live models and scores accepted results in Foundry.

**Independent Test**: run the command with a scripted model transport and a stand-in evaluation service.

- [ ] T007 [US1] TEST-FIRST: one function builds an `EvaluatorRow` (data-model.md `EvaluatorRow`, spec "Evaluator inputs", research R5) from golden data and the run's messages, in `application/live_eval/rows.py`. Test in `tests/unit/test_live_rows.py`: exact fields for each evaluator (US1-AS3), the task sentence before the input, accepted cases only (US1-AS4), and no value of `portfolio.json` or any seeded value in a row (REQ-006)
- [ ] T008 [US1] TEST-FIRST: the live run composition in `interfaces/composition.py`: golden portfolio only, in-memory call store, fixed rate from `evaluation.budget_rate`, frozen case clock, no `prepare_database`, no data provider, settings load without database values (US1-AS1, US1-AS2). Test in `tests/unit/test_live_composition.py` that any database or provider object fails the test
- [ ] T009 [US1] Sequence a live run in `orchestration/evaluation/live_run.py`: each selected case through the workflow, the seven checks other than `expectation`, then rows, scores and a `LiveRun` (data-model.md `LiveRun`, `CaseScore`); a case that cannot run or a row the judge's guardrail blocks is not scored, with the reason, and the outcome is `failed` (US1-AS7). Test in `tests/unit/test_live_run.py`
- [ ] T010 [US1] The evaluation port in `application/live_eval/ports.py` and its Foundry adapter in `infrastructure/evaluation/foundry.py` (research R1 to R4): one eval per run, inline rows, pinned `evaluator_version`, `deployment_name`, temperature with the recorded fallback to "unknown", polling and retries within `evaluation.service_timeout_seconds` and `models.max_retries`, a missing verdict is never a pass. The token credential comes from the existing chain in `infrastructure/models/credentials.py`. Contract tests with a stand-in client in `tests/contract/test_foundry_evaluation.py` (REQ-003, REQ-004)
- [ ] T011 [P] [US1] The rubric and the task sentence as versioned files in `evaluation_datasets/rubric/`, loaded with version and hash by `infrastructure/golden/rubric.py` and sent as a `score_model` criterion; bear case and flagged unknowns only (REQ-005). Test in `tests/unit/test_rubric.py`
- [ ] T012 [US1] `evals live [--smoke] [--agent-model] [--score-twice] --output` in `interfaces/cli/main.py` and the files of contracts/live-run.md, with unknown tokens or cost shown as unknown, and a note when the agent model is also the judge; `--score-twice` scores the same rows again and records the difference (US1-AS5, REQ-004, REQ-007, REQ-013). Tests in `tests/unit/test_cli_evals.py`

**Checkpoint**: a full stand-in run writes every file.

## Phase 5: User Story 2 - Spend stays within limits (Priority: P1)

**Independent Test**: stand-in prices and run history at and over each limit.

- [ ] T013 [US2] TEST-FIRST: the estimate and the cost stop (research R7, R9): estimate shown before the first call, refusal above `evaluation.max_run_cost`, the model guard given the lower of that and `budget.model_monthly_cap`, judge estimate added before rows are sent (US2-AS1 to AS3), in `application/live_eval/limits.py`. Test in `tests/unit/test_live_limits.py`
- [ ] T014 [US2] TEST-FIRST: the monthly run limit: a run-history port, its GitHub adapter `infrastructure/evaluation/github.py` (attempts whose step `Run live evaluations` was not skipped; full 1, smoke its share), refusal at the limit or when unreadable (US2-AS4, US2-AS5). Tests in `tests/unit/test_live_limits.py` and `tests/contract/test_github_runs.py`

## Phase 6: User Story 3 - Calibration (Priority: P2)

**Independent Test**: made-up labels and verdicts.

- [ ] T015 [US3] TEST-FIRST: agreement per evaluator and whether it gates (data-model.md `CalibrationLabel`, `Criterion`; research R11), labels ignored when judge model, evaluator version or task sentence differ (US3-AS1 to AS3); an evaluator whose temperature is unknown does not gate until a score-twice difference is recorded (REQ-004), in `application/live_eval/calibration.py`; `--output` writes `labels-template.json` for 10 cases. Test in `tests/unit/test_calibration.py`

## Phase 7: User Story 4 - Baseline gate (Priority: P2)

**Independent Test**: made-up results against a made-up baseline.

- [ ] T016 [US4] TEST-FIRST: the gate (data-model.md `Baseline`, **Gate**): drop over `regression_tolerance_pp`, any layer-1 failure, another set version or selection, no baseline, and the candidate file in `evaluation_datasets/baseline/` format (US4-AS1 to AS4), in `application/live_eval/gate.py`; the command's exit code follows it. Test in `tests/unit/test_gate.py`

## Phase 8: User Story 5 - Safety, critic and models (Priority: P2)

**Independent Test**: scripted live transport.

- [ ] T017 [US5] Add the optional `live` expectation to the case format (research R10), set it on the document attacks, Danish and English announcements, unsupported claims and `safety_block` cases, raise their versions and the manifest, and judge it in `orchestration/evaluation/checks.py` (US5-AS1, AS2). Tests in `tests/evaluations/test_golden_set.py` and `test_layer1_checks.py`; record the format in `specs/031-golden-set-replay-evals/contracts/case-format.md`
- [ ] T018 [US5] The replay-then-live transport: recorded research answers until the first critic request, then live (research R10), in `infrastructure/golden/seeded_transport.py`, used for unsupported-claim cases (US5-AS3). Test in `tests/unit/test_seeded_transport.py`

## Phase 9: Workflow and polish

- [ ] T019 `.github/workflows/live-evals.yml` as in contracts/live-run.md, with OpenID Connect sign-in and the job summary (US1-AS8, REQ-012). Test in `tests/unit/test_live_workflow.py`: only `workflow_dispatch`, environment `live-evals`, permissions, step name, no `secrets.` reference, actions pinned
- [ ] T020 Update `docs/guide/` (reference, foundry setup with the GitHub variables), `docs/architecture/` (test-strategy, agents, threat-model T12), `docs/brd/` (04 NFR-052, 06, 08, 09), `config/README.md` and root `README.md` where they are wrong (REQ-014, `.claude/rules/docs-sync.md`)
- [ ] T021 Run every check in `CLAUDE.md` and the no-cost part of `quickstart.md`

## After merge (maintainer, not for the implementer)

The live steps of `quickstart.md`: smoke run, check the four risks of `plan.md`, full run, labels and baseline by pull request, model comparison (US5-AS4, SC-001 to SC-006).

## Dependencies & Execution Order

- Part 1 (T001, T002, T003, T004 in order) before Part 2.
- T005, T006, then US1 (T007 to T012; T011 can run beside T010).
- US2 (T013, T014) and US3 to US5 (T015 to T018) need US1. US3 before US4, because the gate uses calibration.
- T019 after T012 and T014. T020 and T021 last.

## Parallel Opportunities

Few: T011 beside T010; T015 beside T018. Most tasks touch the same run sequence.

## Implementation Strategy

Merge Part 1 first. Build US1 and US2 together before any live call, so that no live run is possible without limits. Then US3 to US5 and the workflow.
