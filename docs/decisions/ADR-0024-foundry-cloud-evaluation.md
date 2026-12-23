# ADR-0024: Live evaluations use Foundry cloud evaluation, run from CI

- Status: Accepted (2026-12-22). Replaces the parts of [ADR-0010](ADR-0010-two-layer-evaluation.md) and [ADR-0014](ADR-0014-responses-api-structured-outputs.md) named below.
- Context: ADR-0010 scores live cases with the `azure-ai-evaluation` SDK and a rubric evaluator run as local code. ADR-0014 says the judge calls the Responses API. In version 1.18.12 the SDK's built-in evaluators call Chat Completions for an Azure OpenAI deployment (read in the package source, 2026-12-22); its Responses route serves only connected models. Foundry can also run evaluators itself over rows that a client sends ([cloud evaluation](https://learn.microsoft.com/en-us/azure/foundry/how-to/develop/cloud-evaluation), checked 2026-12-22).

## Decision

- **Cloud evaluation** through `azure-ai-projects` scores the live golden set. The agents still run in our process, on the CI runner. This replaces the `azure-ai-evaluation` SDK.
- **The judge's API is the service's choice.** The rule that the judge calls the Responses API no longer applies. Agents keep ADR-0014 in full.
- **The rubric** is defined by versioned files in the repository and run by the service, replacing the local-code evaluator.
- **Judge temperature** is set to 0 where the service allows it. Where it does not, the value used is recorded as far as it is known, and the score noise is measured before that evaluator gates. This replaces ADR-0010's "temperature 0".
- **Retention** of rows and results in the Foundry project is not managed by the application; the maintainer deletes old runs.
- **Live evaluations run from the manual GitHub workflow only.** Running them from a local machine is no longer a supported path.
- Unchanged: the golden set, the judge model, calibration, the regression gate, the cost limit and golden-set data only (ADR-0010), and the sign-in (ADR-0015).

## Alternatives considered

- **Keep the local SDK and allow Chat Completions for the judge:** more control over prompts, versions and temperature, but the maintainer wants Foundry to run and hold the evaluations.
- **The SDK's Responses route:** needs a connected model, and no setting to stop the responses being stored was found in it.
- **Own judge prompts on the Responses API:** keeps ADR-0014, but gives up the Foundry evaluators.

## Consequences

- Golden-set rows and results are stored in the Foundry project on every run, so the setting `evaluation.log_to_foundry` goes.
- Which API and prompt the service uses for the judge can change without a change here. Calibration and recorded evaluator versions are the guard.
- Not yet checked: how the judge temperature is set, whether runs can be deleted, and token reporting. Spec 033 settles them before the build.
- One place starts live runs, so they can be counted from the workflow's history.
