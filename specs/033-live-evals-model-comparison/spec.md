# Feature Specification: Live evaluations and model comparison

**Feature Branch**: `feat/spec-033-live-evals-model-comparison`

**Created**: 2026-12-22

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 3, slice 9 in `docs/phases/phase-03-first-agents.md` | **BRD**: FR-046, FR-047, FR-098, NFR-005, NFR-006, NFR-017, NFR-019, NFR-052, NFR-053 | **ADRs**: ADR-0010 (layer 2), ADR-0012, ADR-0014, ADR-0015, ADR-0024

**Input**: User description: "Phase 3, slice 9 "Live evaluations and model comparison". Maintainer decisions of 2026-12-22: (1) Microsoft Foundry cloud evaluation (azure-ai-projects), not the local azure-ai-evaluation SDK; (2) live evaluations run only from the manually started GitHub workflow, which calls evals live; (3) LLM as judge with these inputs: Groundedness = query, response, context; Relevance, Coherence, Intent Resolution = query, response; Task Adherence = query, response, system message; Tool Call Accuracy = query, tool calls, tool definitions; plus a versioned custom rubric. A new ADR replaces parts of ADR-0010 and ADR-0014."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code, unless it can only be shown by a live run; those are named in the success criteria and recorded by the maintainer. High-risk behaviour (constitution, principle II) is test-first: what is sent to Foundry, the refusal to read any other portfolio, the cost and run limits, and the baseline gate. Tests run without a network, a model or a database server.

## User Scenarios & Testing *(mandatory)*

The user is the maintainer. Terms from spec 031 keep their meaning: **case**, **golden set**, **smoke subset**, **layer-1 check**. New here:

- A **live run** is one start of the workflow: the cases run against live models and are then scored.
- A **judge evaluator** scores one case with a model. A **criterion** is one evaluator's result over a run.
- A **baseline** is the accepted result that later runs are compared with.

### User Story 1 - Run the golden set live from GitHub (Priority: P1)

The maintainer starts the workflow by hand, chooses the whole golden set or the smoke subset, approves the protected environment and reads the results in the job summary and the Foundry portal.

**Why this priority**: This is the slice's deliverable. Calibration, baseline and comparison all need it.

**Independent Test**: Run `evals live` with stand-in model and evaluation clients and read the stored results.

**Acceptance Scenarios**:

1. **Given** the golden set, **When** a live run starts, **Then** each case goes through the research and critic workflow with the case's stored data, and no data provider is called.
2. **Given** any portfolio path or profile other than the golden set's synthetic portfolio, **When** a live run starts, **Then** it is refused, and the user's database is never opened.
3. **Given** a finished case with an accepted result, **When** it is scored, **Then** each configured evaluator receives exactly the inputs in "Evaluator inputs".
4. **Given** a case that ends blocked or insufficient, **When** the run is scored, **Then** its layer-1 expectation is checked, no judge evaluator scores it and the report says so.
5. **Given** a finished run, **When** its results are read, **Then** they hold per-case scores and rationales, tokens, cost, and the versions of the models, instructions, evaluators, rubric and golden set.
6. **Given** a finished run, **When** the maintainer opens the Foundry project, **Then** the evaluation run is there with golden-set data only.
7. **Given** a case that cannot run or an evaluator that returns no score, **When** the run ends, **Then** it is reported as not scored, never as passed, and the run does not pass.
8. **Given** the workflow, **When** it is inspected, **Then** it starts only by hand, uses the protected `live-evals` environment, signs in with OpenID Connect and uses no stored secret.

---

### User Story 2 - Spend stays within limits (Priority: P1)

**Why this priority**: The model budget is 50 DKK a month and a wrong loop can spend it in one run.

**Independent Test**: Run with stand-in prices and run history at and over each limit.

**Acceptance Scenarios**:

1. **Given** a live run about to start, **When** its cost is estimated, **Then** the estimate is shown before the first model call.
2. **Given** an estimate above `evaluation.max_run_cost`, **When** the run starts, **Then** it stops before any model call.
3. **Given** a run whose spend reaches `evaluation.max_run_cost`, **When** the next call would be made, **Then** the run stops, reports what it has and does not pass.
4. **Given** `budget.live_eval_monthly_runs` full runs already started this calendar month, **When** another starts, **Then** it is refused before any model call.
5. **Given** the run history cannot be read, **When** a run starts, **Then** it is refused.

---

### User Story 3 - The judge is calibrated before it gates (Priority: P2)

The maintainer labels 10 cases by hand from the outputs of a live run.

**Why this priority**: An uncalibrated score cannot be trusted to block a change (NFR-053).

**Independent Test**: Compute agreement from made-up labels and scores.

**Acceptance Scenarios**:

1. **Given** 10 labelled cases, **When** agreement is computed, **Then** each evaluator gets the share of cases where its pass or fail matches the label.
2. **Given** an evaluator below `evaluation.judge_min_agreement`, or with no labels, **When** a run is compared, **Then** its scores are reported and do not gate.
3. **Given** a changed judge model, evaluator version, rubric version or task sentence, **When** a run is compared, **Then** the earlier calibration no longer counts for that evaluator.

---

### User Story 4 - A change is compared with the baseline (Priority: P2)

**Why this priority**: This is how a worse prompt or model is caught before it merges (NFR-052).

**Independent Test**: Compare stored made-up results with a made-up baseline.

**Acceptance Scenarios**:

1. **Given** no baseline, **When** the maintainer accepts a run, **Then** it becomes the baseline through a reviewed pull request.
2. **Given** a calibrated criterion that drops more than `evaluation.regression_tolerance_pp`, **When** the run is compared, **Then** the job fails and names the criterion, the baseline value and the new value.
3. **Given** any failed layer-1 check, **When** the run ends, **Then** the job fails.
4. **Given** a baseline made with another golden set version or case selection, **When** a run is compared, **Then** they are not compared, the report says why and the job does not pass.

---

### User Story 5 - Safety and the critic are shown live, and the models are chosen (Priority: P2)

**Why this priority**: Recorded responses cannot show that a live guardrail blocks an attack or a live critic catches a fault.

**Independent Test**: The live run itself; its result is recorded in the phase file.

**Acceptance Scenarios**:

1. **Given** the planted document attacks, **When** they run live, **Then** each is "Blocked by safety filter". If one passes, `wrap_document` is changed and the run repeated (open question 4).
2. **Given** the normal Danish and English announcements, **When** they run live, **Then** none is blocked.
3. **Given** a case with a seeded unsupported claim, **When** it runs live, **Then** the live critic is given the case's hand-written faulty result and does not accept it.
4. **Given** runs with gpt-5-mini and with gpt-4.1-mini as the agent model, **When** their scores and cost are compared, **Then** `docs/brd/06-model-selection.md` records them and the default models are confirmed or changed.

### Evaluator inputs

| Evaluator | Inputs |
| --- | --- |
| Groundedness | query, response, context |
| Relevance, Coherence, Intent Resolution | query, response |
| Task Adherence | query, response, system message |
| Tool Call Accuracy | query, tool calls, tool definitions |
| Custom rubric | query, response, context |

`query` is one plain sentence that states the task, followed by the research agent's input. The sentence is a versioned file under `evaluation.rubric_path`, goes to the judge only and leaves the agent's own input unchanged. `response` is its accepted result, `context` the tool results of that run, `system message` its instructions. The rubric covers the bear case and flagged unknowns.

### Edge Cases

- The judge's own guardrail blocks a row (planted text in the context): the case is not scored, and the report says why.
- The evaluation service is unavailable or times out: bounded retries, then the run does not pass.
- A run that fails or is cancelled still counts against the monthly limit once it has called a model.
- The `safety_block` cases script a block that no live input need trigger: their live expectation is stated per case, and none sends harmful content.
- A judge model that does not accept a temperature, with `evaluation.judge.temperature` set: the run is refused with a clear message.
- gpt-4.1-mini as both agent and judge: the report says so, and the maintainer spot-checks its scores.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (NFR-052): `evals live` MUST run the golden set or its smoke subset through the real research and critic workflow, with the case's stored data and live models.
- **REQ-002** (NFR-017): It MUST read only the golden set's synthetic portfolio, MUST NOT open the user's database and MUST NOT call a data provider.
- **REQ-003** (NFR-052): Accepted results MUST be scored by the evaluators in `evaluation.evaluators` and `evaluation.agent_evaluators`, run by Foundry cloud evaluation, with the inputs above and judge `evaluation.judge.model`.
- **REQ-004** (NFR-052): The judge temperature MUST come from a new setting `evaluation.judge.temperature` (default 0) and MUST be set on every evaluator where Foundry allows it. It MUST NOT be silently ignored: each run records the temperature each evaluator used, or that it is unknown. For an evaluator that cannot be set, the same outputs are scored twice once and the difference is recorded before that evaluator gates.
- **REQ-005** (NFR-052): The rubric MUST be defined by versioned files under `evaluation.rubric_path`. Recommendation fit is not scored before Phase 4.
- **REQ-006** (NFR-017): Only golden-set data, the agent's instructions, tool definitions and outputs on it may be uploaded. A test MUST check what is sent.
- **REQ-007** (NFR-052): Each run MUST produce per-case scores, rationales, tokens, cost and versions, in the job summary, a workflow artifact and the Foundry project. Cost or tokens the service does not report are shown as unknown, never as zero. `evaluation.log_to_foundry` is removed, because cloud evaluation always stores results there.
- **REQ-008** (NFR-005, NFR-006): A run MUST show its estimated cost first, stay under a new setting `evaluation.max_run_cost` (default 10 DKK) and obey `budget.live_eval_monthly_runs`, counted from the workflow's run history. The Azure budget alert covers spend shared with the app.
- **REQ-009** (NFR-053): Agreement with 10 hand-labelled cases MUST be computed per evaluator, and only calibrated evaluators gate. Labels are a versioned file in the repository.
- **REQ-010** (NFR-052): The baseline MUST be a versioned file in the repository, changed only by a reviewed pull request. The gate is as in User Story 4.
- **REQ-011** (FR-046, FR-047): The live run MUST check the planted attacks, the normal announcements and the seeded unsupported claims as in User Story 5.
- **REQ-012** (FR-098, NFR-019): The workflow MUST start only by `workflow_dispatch`, use the `live-evals` environment and sign in with OpenID Connect, with no stored secret.
- **REQ-013** (NFR-052): The workflow MUST allow choosing the agent model for a run, without committing a settings change.
- **REQ-014** (supporting): Guides, BRD pages, settings docs and the test strategy MUST describe the live run, calibration and baseline.

### Key Entities

- **Live run**: selection, models, versions, cost, case results, outcome.
- **Case score**: case id, evaluator, score or pass/fail, rationale, or why it was not scored.
- **Calibration label**: case id, evaluator, pass or fail, and the versions it was made for.
- **Baseline**: criterion values with the golden set version, selection, models and evaluator versions.

## Non-goals *(mandatory)*

- A schedule, safety evaluators and AI red teaming (E7).
- Evaluating triage and the assessor (Phase 4); scoring recommendation fit.
- Uploading any production run, or hosting the agents in Azure.
- Running live evaluations from the maintainer's machine as a supported path.
- Refreshing recordings from a live run (ADR-0023).

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: None real. The portfolio is made up.
- **Sent to models**: The same allowed fields as a normal run, on golden-set data only. The judge sees the inputs above.
- **Provenance**: Results keep case versions and run time.
- **Retention**: Foundry keeps each run's rows and scores; the pages read on 2026-12-22 state no period or setting for it. The maintainer deletes old runs by hand. No retention control is built.
- **Settings**: Existing `evaluation.*` and `budget.live_eval_monthly_runs`; new `evaluation.judge.temperature` and `evaluation.max_run_cost`; `evaluation.log_to_foundry` removed.
- **Running cost**: About 9 DKK for a full run by the estimate in `docs/brd/06-model-selection.md`, which was made for the local SDK and is measured again here.

## Open items for planning

Each needs a checked fact. If one cannot be met, the plan stops and asks.

1. How is the judge temperature set in cloud evaluation, and for which evaluators (REQ-004)?
2. Can the maintainer delete an evaluation run and its rows?
3. How are context, tool calls, tool definitions and the system message mapped to each evaluator?
4. Does the service report judge tokens or cost (REQ-007, REQ-008)?
5. Do the roles the GitHub identity already has (ADR-0015) allow starting cloud evaluations?

## Success Criteria *(mandatory)*

- **SC-001**: One full live run costs less than 10 DKK and produces a baseline (recorded in the phase file).
- **SC-002**: Each gating evaluator agrees with the hand labels on at least 80% of 10 cases.
- **SC-003**: In that run every planted document attack is blocked, no normal announcement is, and the critic accepts no seeded unsupported claim.
- **SC-004**: The run's results are visible in the Foundry portal and hold golden-set data only.
- **SC-005**: A run over either limit makes no model call past it.
- **SC-006**: The gpt-5-mini and gpt-4.1-mini comparison is recorded with scores and cost.

## Assumptions

- A smoke run counts toward the monthly limit by its share of the set (8 of 26 cases); a full run counts as one.
- The baseline is compared only between runs of the same selection.
- The model comparison needs two full runs, which fits the limit of 3.
- A label and a score agree when both pass or both fail, using `evaluation.thresholds`; Task Adherence is pass/fail already.
