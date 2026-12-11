# 04 Non-functional requirements

| ID | Area | Requirement | Target |
| --- | --- | --- | --- |
| NFR-001 | Cost | Model spend | Hard monthly cap enforced in code; cap is a setting (default 50 DKK/month) |
| NFR-002 | Cost | Data spend | Within a configurable cap (default: free providers, cap 50 DKK/month) |
| NFR-005 | Cost | Azure budget alert on the Foundry resource group, aligned with the configured caps | Default: alert at 40 DKK, review at 50 DKK per month; covers app and live-eval spend together |
| NFR-006 | Cost | Live evaluation spend | Configurable monthly run cap (default 3 full runs, about 27 DKK), see ADR-0010 |
| NFR-004 | Cost | Per-run budget | Token and tool-call limits per agent and per run; run stops gracefully when exceeded |
| NFR-010 | Privacy | Holdings, quantities, values and account numbers never appear in logs or telemetry |  |
| NFR-011 | Privacy | Models receive only the data listed as allowed in brd/09-data-sent-to-models.md |  |
| NFR-012 | Privacy | Foundry resource in an EU region, so data at rest stays there; where prompts are processed follows `models.deployment_type` | Default: Global Standard, any Azure region (ADR-0017) |
| NFR-013 | Privacy | Raw broker exports stay in a local, git-ignored folder, including its `processed/` and `failed/` subfolders, and are deleted after `retention.imports_days` |  |
| NFR-014 | Privacy | Prompt builders and tool serializers use an explicit field allowlist matching brd/09; any other field fails a unit test | Tests seed fake account numbers, quantities and amounts |
| NFR-015 | Privacy | Amounts in currency are converted to % of portfolio in code before reaching any agent or tool result |  |
| NFR-016 | Privacy | Inference only through Foundry deployments in the user's own Azure subscription; no other model endpoint |  |
| NFR-017 | Privacy | Only golden-set data (public company events and a synthetic portfolio) is logged to the Foundry project by evaluations; production runs are never logged there | Checked in the live-evaluation runner |
| NFR-018 | Privacy | Model responses are not stored on the service (`models.store_responses: false`, ADR-0014) |  |
| NFR-019 | Security | No Foundry API key: Entra ID sign-in with least-privilege roles, key access disabled on the resource, no secret stored in GitHub (ADR-0015) | Setup script verifies `disableLocalAuth` is true |
| NFR-020 | Reliability | External calls have timeouts, bounded retries with backoff and explicit failure states |  |
| NFR-021 | Reliability | Run success: a report or an explicit failure message | 95% of runs |
| NFR-022 | Reliability | Idempotent runs: repeating a command with nothing new creates no duplicate data, recommendations or paper trades |  |
| NFR-023 | Reliability | Local database backed up on every day it is used, by the first command that does the update step (FR-085), before it changes anything | Kept for `retention.backups_days` |
| NFR-030 | Correctness | Money in Decimal; currency, rounding and timezone conventions documented |  |
| NFR-031 | Correctness | All financial maths deterministic and unit/property tested |  |
| NFR-033 | Correctness | Technical indicators use documented formulas, are computed in code and tested against reference values; never computed by a model |  |
| NFR-032 | Correctness | Every material claim carries a source and as-of time, or is marked inference/unknown |  |
| NFR-040 | Observability | Structured logs with run and correlation IDs; OpenTelemetry traces for agent calls |  |
| NFR-041 | Observability | Per run: duration, tokens, cost, provider calls, failures persisted |  |
| NFR-050 | Quality | CI: format, lint, type check, unit, contract and layer-1 replay evaluations (deterministic checks on recorded responses) on every push and PR; a separate, advisory static SkillSpector scan checks tracked agent skills without gating CI | Free; tests, providers and models use no external network. SkillSpector may query public OSV.dev with dependency names and versions only |
| NFR-052 | Quality | Layer-2 live evaluations on the golden set before any prompt, schema-affecting or model change, using Foundry evaluators (Groundedness, Relevance, Coherence, and the agent evaluators Intent Resolution, Task Adherence and Tool Call Accuracy) and a custom rubric evaluator (bear case, unknowns, recommendation fit) with an LLM judge | No criterion drops more than 10 pp vs baseline (ADR-0010) |
| NFR-054 | Quality | End-to-end workflow test in CI: synthetic portfolio, a PostgreSQL container, recorded providers and models; covers normal day, idempotent rerun, a gap between runs, provider failure, budget cap, guardrail block and track-record scoring (architecture/test-strategy.md) | Every push; under 3 minutes |
| NFR-055 | Quality | Integration tests run adapters and repositories against a real PostgreSQL container, not mocks | Every push |
| NFR-053 | Quality | LLM judge calibrated against hand-labelled cases before its scores gate changes | At least 80% agreement on 10 cases |
| NFR-051 | Quality | Domain layer has no dependency on Agent Framework, Foundry, database or provider SDKs |  |
| NFR-060 | Portability | Runs locally via Docker Compose; only the model deployments are in Azure (ADR-0002) |  |
| NFR-061 | Performance | `run` completes within 30 minutes for 60 instruments (default watchlist size plus holdings) |  |
| NFR-070 | Maintainability | A single user can operate an installation in under 1 hour/week after setup |  |
| NFR-080 | Configurability | No business-relevant value is hard-coded: policy limits, budgets, markets, currencies, accounts, brokers, providers, models and rules come from validated settings with documented defaults (brd/08-configuration.md) | Enforced by review and a CI check for literals in `domain/` and `application/` |
| NFR-081 | Configurability | Settings are validated at start-up; invalid or unknown keys stop the app with a clear message |  |
| NFR-082 | Configurability | The effective settings (hash and version, secrets excluded) are recorded with every run |  |
| NFR-083 | Configurability | Changing a provider, model, market or limit requires no code change, only settings (plus an adapter for a new provider). A new broker needs only a mapping file, synthetic sample and test; code only for formats a mapping cannot describe (ADR-0011) |  |
