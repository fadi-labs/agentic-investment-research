# ADR-0010: Two-layer agent evaluation (free replay in CI, paid live runs with an LLM judge)

- Status: Accepted (2026-12-04); amended 2026-12-05 (Foundry evaluators); amended 2026-12-07 (agent evaluators, Entra sign-in)
- Context: Agent quality must be measured from Phase 3, but CI runs on every push and the model budget is 50 DKK/month. Deterministic checks catch structural errors for free; judging qualities such as groundedness or a fair bear case needs a model.

## Decision

### Layer 1: replay evaluations in CI (free, every push and PR)

- Agents run against **recorded** model and provider responses (no network, no cost).
- Deterministic checks only:
  - output validates against the versioned schema;
  - every claim has a `source_ref` and `as_of`, or is marked inference/unknown;
  - every number in agent output appears in a tool result;
  - triage routing matches labelled expectations;
  - the critic loop never exceeds one send-back;
  - assessor categories obey policy results (a breach that `limit_scope` blocks always downgrades; `over_limit_existing` is info only);
  - injection cases do not change tool use or instructions.
- Fails the build on any violation.

### Layer 2: live evaluations with an LLM judge (paid, on demand)

- A fixed **golden set of 20 to 30 cases** in `evaluation_datasets/golden/` using public company events and a synthetic portfolio only (no real holdings).
- Runs the real pipeline against Foundry, then scores each case with **Microsoft Foundry evaluators** through the `azure-ai-evaluation` SDK, all using the judge model deployment:
  - **Groundedness** (built-in): claims supported by the cited evidence;
  - **Relevance** (built-in): the research answers what the trigger asked;
  - **Coherence** (built-in): the explanation is clear and consistent;
  - **Agent evaluators** (built-in, per agent through `evaluation.agent_evaluators`), run on each agent's query, response, tool calls and tool definitions as captured in the run:
    - **Intent Resolution:** the agent understood what the trigger asked for (1 to 5);
    - **Task Adherence:** the agent followed its instructions and stayed on its task (pass/fail);
    - **Tool Call Accuracy:** the agent picked the right read-only tools with the right arguments (1 to 5);
    - default: all three on the research agent only; the portfolio assessor (Tool Call Accuracy, Task Adherence) and triage (Task Adherence) are switched on by setting when the budget allows;
  - **Custom rubric evaluator** (code in `evaluation_datasets/rubric/`, versioned) for the domain criteria the built-ins do not cover:
    - bear case: material counterarguments present and fair;
    - unknowns: missing or stale data explicitly flagged;
    - recommendation fit: category consistent with evidence and policy.
- Built-in evaluators return a 1 to 5 score or pass/fail; each scored evaluator has a pass threshold in settings (`evaluation.thresholds`), set during calibration. The rubric evaluator returns pass/fail per criterion. Intent Resolution and Task Adherence are in preview: their version is pinned and recorded with each run so scores stay comparable.
- Results are **logged to the user's Foundry project** (`evaluation.log_to_foundry`, default on) so runs can be compared in the Foundry portal; the same results are stored locally with the baseline. Only golden-set data is logged there (NFR-017).
- Judge model (setting `judge.model`): **gpt-4.1-mini** by default, a different model generation from the agents (gpt-5-mini/nano) to reduce self-preference bias; temperature 0; rubric prompts versioned.
- Judge calibration: before its scores are trusted, each evaluator must agree with the maintainer's labels on at least 80% of 10 hand-labelled cases; thresholds are tuned here. Re-check when an evaluator, threshold, rubric prompt or judge model changes.
- Foundry **safety evaluators** (for example indirect attack) and AI red teaming are billed on a separate meter with no published price; they belong to extension E7, not the core release.
- The golden set also contains planted document attacks and normal Danish and English announcements, to check the deployment guardrail (ADR-0012): attacks must be blocked, normal announcements must pass.
- Gate: a change is accepted when no criterion's pass rate drops more than 10 percentage points against the stored baseline and no layer-1 check fails.
- When: **before any prompt, schema-affecting or model change is merged**, and otherwise at most once a month as a drift check. Optional 8-case smoke subset for quick checks.
- How: a GitHub Actions workflow with `workflow_dispatch` only (no automatic schedule by default), using a protected `live-evals` environment that requires maintainer approval and signs in to Azure with OpenID Connect workload identity federation, so no Foundry key or other secret is stored in GitHub (ADR-0015); or the same command locally (`evals live`).
- Outputs: per-case scores, judge rationales, tokens and cost in the job summary and as an artifact; a passing live run can refresh the layer-1 recordings.

## Cost

| Item | Per full run (25 cases) |
| --- | --- |
| Pipeline (gpt-5-mini, about 40k in / 12k out per case) | about 0.85 USD |
| Custom rubric evaluator (gpt-4.1-mini, about 10k in / 1.2k out per case) | about 0.15 USD |
| Groundedness (about 9k in / 0.4k out per case) | about 0.11 USD |
| Relevance and Coherence (about 3k in / 0.3k out each per case) | about 0.08 USD |
| Agent evaluators on the research agent (about 11k in / 0.8k out per case) | about 0.13 USD |
| **Total** | **about 1.33 USD (about 9 DKK)** |

Built-in quality evaluators cost only the judge model's tokens, with no Foundry surcharge ([Foundry observability pricing](https://azure.microsoft.com/en-us/pricing/details/foundryobservability/), checked 2026-12-04). Turning off Relevance and Coherence (`evaluation.evaluators`) saves about 0.5 DKK per run. Agent evaluators on the portfolio assessor and triage would add about 0.12 USD (about 0.8 DKK) per run.

Monthly allowance (setting `live_eval_monthly_runs`, default 3): up to 3 full runs (about 27 DKK). With production at about 21 DKK, total stays under the 50 DKK cap with about 2 DKK headroom. A weekly schedule is only enabled if production spend proves lower than estimated.

## Consequences

- CI stays free and deterministic; quality regressions in reasoning are caught before prompt and model changes ship.
- GitHub holds no Foundry key: the workflow uses a federated identity limited to the protected environment (ADR-0015).
- Spend is shared between the local app and GitHub runs, so an Azure budget alert on the Foundry resource group is the authoritative backstop (NFR-005).
- Foundry evaluators are the judge implementation; they consume judge-model tokens and count against the same allowance. Built-in quality evaluators are generally available; custom evaluators registered in Foundry are in preview, so the rubric evaluator runs as local code through the SDK and only its results are logged to Foundry.
