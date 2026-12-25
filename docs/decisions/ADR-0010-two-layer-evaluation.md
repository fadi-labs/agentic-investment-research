# ADR-0010: Two-layer agent evaluation (free replay in CI, paid live runs with an LLM judge)

- Status: Accepted (2026-12-04); amended 2026-12-05 (Foundry evaluators) and 2026-12-07 (agent evaluators, Entra sign-in). Shortened 2026-12-21: the evaluator lists and the cost table moved to the pages named below, and no decision changed. [ADR-0023](ADR-0023-hand-written-recordings.md) replaces the recording refresh under layer 2. [ADR-0024](ADR-0024-foundry-cloud-evaluation.md) replaces the evaluation SDK, the local rubric code, the judge temperature rule and local live runs. [ADR-0025](ADR-0025-golden-set-size.md) replaces the size of the golden set.
- Context: Agent quality must be measured from Phase 3, but CI runs on every push and the model budget is 50 DKK/month. Deterministic checks catch structural errors for free; judging qualities such as groundedness or a fair bear case needs a model.

## Decision

### Layer 1: replay evaluations in CI (free, every push and PR)

- Agents run against **recorded** model and provider responses: no network, no cost.
- Deterministic checks only, which fail the build on any violation: the output validates against the versioned schema; every claim has a source and an as-of time, or is marked inference or unknown; every number in the output appears in a tool result; the critic loop never exceeds `policy.max_critic_rounds` send-backs; triage routing and assessor categories match the labelled expectations and policy results; injection cases do not change tool use or instructions. The per-agent list is in [architecture/agents.md](../architecture/agents.md#evaluation-phase-3-onwards-see-adr-0010).

### Layer 2: live evaluations with an LLM judge (paid, on demand)

- A fixed **golden set of 20 to 30 cases** (`evaluation.golden_set_path`) of public company events and a synthetic portfolio only. It includes planted document attacks, which must be blocked, and normal Danish and English announcements, which must pass (ADR-0012).
- The real pipeline runs against Foundry, and each case is scored with **Foundry evaluators** through the `azure-ai-evaluation` SDK: Groundedness, Relevance and Coherence, the agent evaluators (Intent Resolution, Task Adherence, Tool Call Accuracy, on the research agent by default, others by setting), and a **custom rubric evaluator** in versioned local code for the bear case, flagged unknowns and recommendation fit. The names and thresholds are settings in `config/evaluation.yaml`. Preview evaluators are pinned and their version is recorded with each run.
- **Judge:** gpt-4.1-mini by default, a different model generation from the agents to reduce self-preference bias, temperature 0. Before its scores gate anything, each evaluator must agree with the maintainer's labels on at least 80% of 10 hand-labelled cases.
- **Gate:** a change is accepted when no criterion drops more than 10 percentage points against the stored baseline and no layer-1 check fails.
- **When:** before any prompt, schema-affecting or model change is merged, and otherwise at most once a month as a drift check. An 8-case smoke subset is available.
- **How:** a GitHub Actions workflow with `workflow_dispatch` only, in the protected `live-evals` environment, signing in with OpenID Connect so that no secret is stored in GitHub (ADR-0015), or the same command locally (`evals live`).
- **Where results go:** per-case scores, rationales, tokens and cost in the job summary and an artifact, and in the user's Foundry project (`evaluation.log_to_foundry`). Only golden-set data is logged there (NFR-017). The rubric evaluator runs as local code because custom evaluators registered in Foundry are in preview. A passing live run can refresh the layer-1 recordings; this conflicts with [recordings.md](../architecture/recordings.md), which says no recording is copied from a live response, and Phase 3 slice 8 settles it: see [ADR-0023](ADR-0023-hand-written-recordings.md).
- Foundry safety evaluators and AI red teaming are billed on a separate meter and belong to extension E7.

## Cost

About 9 DKK for a full run and up to 3 runs a month, which keeps the total under the 50 DKK cap. The per-item estimate and the monthly budget are in [brd/06](../brd/06-model-selection.md#evaluation-budget-adr-0010). Spend is shared between the local app and GitHub runs, so the Azure budget alert on the Foundry resource group is the backstop (NFR-005).

## Consequences

- CI stays free and deterministic, and reasoning regressions are caught before prompt and model changes ship.
- GitHub holds no Foundry key: the workflow uses a federated identity limited to the protected environment.
- Foundry evaluators consume judge-model tokens and count against the same monthly allowance.
