# Phase 3: First agents

Source: the Phase 3 brief in [roadmap.md](../roadmap.md). Depends on Phase 2, completed 2026-12-18. Slices approved by the maintainer 2026-12-18.

## Goal

An evidence-grounded research step with a critic loop, measured by evaluations.

## Non-goals

Portfolio recommendation. This also leaves out:

- the triage and portfolio assessor agents, recommendation categories, `get_exposure`, `check_policy`, `get_risk`, `simulate_purchase` and `simulate_sale` as agent tools (Phase 4)
- the shared update step, which will fetch filings, announcements and news since the last update (FR-085, Phase 4), and reuse of stored research (FR-059, Phase 4)
- event detection: deciding that a filing, announcement or price move is a trigger (FR-030 to FR-035, Phase 5). Phase 3 only adds the adapters
- the `run` workflow and reports (Phase 5), and the report for one item (Phase 4)
- specialist agents, prompt caching and response caching (E1), full annual reports and RAG (E2), red teaming and safety evaluators (E7)
- hosting, agents in Foundry Agent Service, and any deployment from CI (ADR-0002, ADR-0009)

## Roadmap notes

- **The table and the brief list different FRs.** The table has FR-038, FR-041, FR-042, FR-044, FR-046 to FR-049, FR-098 and FR-099. The brief adds FR-027, FR-028 and the adapter part of FR-031 to FR-033. This file covers both lists.
- FR-028 is split. Phase 3 builds the allowlist and the research tools. The weight-based tools it names are Phase 4.
- Parts of earlier FRs finish here: the `published_at` of filings, announcements and news (FR-012), and the Foundry token check in `health` (FR-093).
- **"Report" in the acceptance criteria.** The brief wants blocked attacks to appear as "Blocked by safety filter" in the report, but there is no report before Phase 4. In Phase 3 the blocked item appears, with its facts and links, in the workflow's result and in the live evaluation's results. The report renderers use that result later.
- **"Rules" in the end-to-end test.** Event detection is Phase 5, so the trigger in Phase 3 comes from the Phase 2 policy results, such as a review drop.
- **No new user command for research.** `run`, `allocate` and `sell-check` stay stubs. The research step is shown by tests and by `evals live` (ADR-0010).
- `get_fundamentals_summary` (architecture/agents.md) has no FR. It is placed with the SEC adapter in slice 3, because brd/05 gives both the same source.

## Slices

| # | Name | FRs | Depends on | Status | Spec |
| --- | --- | --- | --- | --- | --- |
| 1 | Foundry setup as code | FR-099, FR-046, FR-098 (resource part) | Phase 2 | done | [022](../../specs/022-foundry-setup-as-code/) |
| 2 | Model client, cost and call records | FR-049, FR-098 (app part), FR-048 (detecting a block), FR-093 (token check) | 1 (live check only) | done | [023](../../specs/023-model-client-call-records/) |
| 3 | SEC filings and fundamentals | FR-031 (adapter), FR-012 (filings) | Phase 2 | done | [024](../../specs/024-sec-filings-fundamentals/) |
| 4 | Announcements and news | FR-032, FR-033 (adapters), FR-012 (announcements, news) | 3 | done | [025](../../specs/025-announcements-and-news/) |
| 5 | Research tools and data allowlist | FR-027, FR-028 (research tools), FR-038, FR-047 | 3, 4 | done | [026](../../specs/026-research-tools-allowlist/) |
| 6 | Research agent | FR-041, FR-044, FR-049 (schemas) | 2, 5 | done | [027](../../specs/027-research-agent/) |
| 7 | Critic loop and research workflow | FR-042, FR-044, FR-048 (item outcome) | 6 | done | [029](../../specs/029-critic-research-workflow/) |
| 8 | Golden set and replay evaluations | FR-041, FR-042, FR-044, FR-047, FR-048 (checked on every case) | 7 | done | [031](../../specs/031-golden-set-replay-evals/) |
| 9 (optional) | Live evaluations and model comparison | FR-046, FR-047 (checked live), FR-098 (GitHub sign-in) | 1, 8 | in progress | [033](../../specs/033-live-evals-model-comparison/) |
| 10 (optional) | Danish annual reports and reported figures | FR-012 (filings, Danish) | 3, 4 | in progress | [030](../../specs/030-danish-annual-reports/) |
| 11 | Price provider fallback chain | FR-014, FR-026, FR-085 (rate-limit order) | Phase 2 | done | [028](../../specs/028-price-provider-fallback/) |

Slices 1 and 2 can run beside slices 3 and 4, because they share no code. There are 9 slices rather than 8 because the three evidence adapters in one slice would pass 25 tasks: Phase 2 slice 4, also three adapters, needed 38.

Only slices 1, 2 and 9 need Azure. The maintainer runs every command that signs in, deploys or spends money. Everything else runs on recordings.

## Slice 1: Foundry setup as code

**Delivers:** one command, run by the maintainer after `az login`, creates or updates everything the app needs in Azure from the settings. CI checks the template without signing in.

**Refs:** FR-099, FR-046, FR-098, NFR-005, NFR-012, NFR-019, NFR-080, ADR-0009, ADR-0012, ADR-0015, ADR-0017, ADR-0019, threats T4, T12 and T16, brd/06 (region)

**Acceptance criteria**

1. `infra/foundry/` holds a Bicep template and an az CLI wrapper. They create the Foundry resource and project in `models.resource_region`, and one deployment for each distinct model in `config/models.yaml` and `evaluation.judge.model`, of the type in `models.deployment_type`.
2. The guardrail from `config/guardrails.yaml` is assigned to every deployment: content filters at the set severity on input and output, with user prompt attack and document attack detection set to block. A check step reads each deployment back and reports its guardrail.
3. The maintainer's own sign-in (`az login`) gets Cognitive Services User on the resource. The wrapper creates the GitHub live-evaluation identity with an OpenID Connect federated credential limited to the `live-evals` environment, with no secret or certificate. It gets Cognitive Services User on the resource and Azure AI User on the project. No container service principal or certificate is created (ADR-0019).
4. Key access is off (`disableLocalAuth: true`), it is created on and turned off by a second deployment, and the check step confirms it.
5. The budget alert on the resource group follows `budget.yaml`.
6. Bicep parameters are rendered from the settings and nothing is hard-coded. Values without a setting today, such as the resource group, resource and project names, deployment capacity and alert recipient, become documented settings. Personal values are environment-only.
7. Running the setup twice on an empty resource group gives the same result. The maintainer runs it and records the outcome, without ids or names, in the completion record.
8. CI runs `bicep build` and the Bicep linter, with a pinned version and no Azure sign-in. Tests cover the parameter rendering: every model in the settings has a deployment, and an unpriced or duplicate model is handled.
9. The setup guide covers the permissions the maintainer needs, the delay of up to 5 minutes for role assignments, the GitHub variables to set (client, tenant and subscription ids), and the same steps in the portal (ADR-0012). It explains each step one at a time.

**Non-goals:** deploying from CI, hosting the app, the live-evals workflow (slice 9), calling a model.

**Azure run record (2026-12-18, no ids or names).** The first `apply` failed and passed after three fixes, and `check` passed on that run. A later run of the final code, with a new resource name because the first name was soft-deleted, created everything without an error, and every item of `check` passed. A second `apply` ran afterwards with no issues. The GitHub variables were set on the `live-evals` environment.

- Azure refuses to create a Foundry account with key access off (preflight error `715-123420`; `az deployment group validate` passed with it on). A new account is created with key access on, and a second deployment turns it off. No key is read or regenerated.
- A second operation on an account while one runs gives `RequestConflict`. The project now waits for the model deployments, and `apply` waits until the account reports `Succeeded` before the second deployment.
- The service principal appears under Entra ID, Enterprise applications, not App registrations.
- Confirmed from the run: the filter names and `Prompt` source were accepted (`check` reads the policy back), and `GlobalStandard` quota existed for every configured model.
- Not confirmed: the budget accepting the reused start date in a later month. Both runs were in the same month.

```text
/speckit-specify Phase 3, slice 1 "Foundry setup as code" from docs/phases/phase-03-first-agents.md. Add infra/foundry/ with a Bicep template and an az CLI wrapper that render their parameters from the settings and create the Foundry resource and project, one deployment per configured agent and judge model, the custom guardrail on every deployment, least-privilege roles for the maintainer's az login, the GitHub live-evaluation identity with its OpenID Connect federated credential (no container service principal, ADR-0019), key access off and the budget alert. It is idempotent, is run only by the maintainer, and has a check step that reads the result back. CI only builds and lints the template, without Azure sign-in. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-099, FR-046, FR-098, NFR-005, NFR-019, ADR-0009, ADR-0012, ADR-0015, ADR-0017, ADR-0019.
```

## Slice 2: Model client, cost and call records

**Delivers:** the app can make one model call to Foundry, signed in with Entra ID. The call is stateless, capped and recorded with its tokens, cost and outcome. `health` shows whether sign-in works.

**Refs:** FR-049, FR-098, FR-048, FR-093, NFR-001, NFR-004, NFR-016, NFR-018, NFR-019, NFR-020, NFR-041, NFR-082, ADR-0014, ADR-0015, ADR-0019, threats T6 and T16

**Acceptance criteria**

1. A client in `infrastructure/models/` calls the Responses API on `models.endpoint` through Agent Framework's Responses client. It sends the full input each time, uses no server-side state and never stores responses. No other model endpoint can be reached.
2. Tokens come from a credential chain built from `models.auth.credential_chain`, in its order; on the host that is `az login` (ADR-0019). No key or token appears in a log, trace or error.
3. `health` acquires a token and reports whether it worked, without printing it. A failed sign-in names the likely cause.
4. The Phase 1 replay client can stand in for the real one, so every later test runs without a network. A request it receives is the request Foundry would receive, including tools and schema.
5. Timeouts and retries are bounded. Only transient failures, such as a timeout, HTTP 429 or HTTP 5xx, are retried. A guardrail block is never retried.
6. Each call ends in one typed outcome: completed, blocked input, filtered output, refused, incomplete, failed or budget reached. Blocks carry their guardrail categories and never the content.
7. A migration adds `ResearchRun` and `AgentCall` (architecture/domain-model.md). Each call stores its agent, version, instructions hash, model, schema version, input hash, tool calls, tokens, cost, latency and outcome. Each run stores the settings hash and version. Prompts and completions are not stored.
8. Cost is computed in code from the reported tokens, with reasoning tokens counted as output, and `models.prices_per_million_tokens`. It is converted to `budget.currency` with a stored rate. The spec fixes what happens without a rate; the cost is never counted as zero.
9. Before each call, the month's recorded spend is checked against `budget.model_monthly_cap`. At the cap no call is made. At `model_monthly_warn_at` a warning is given. Per-call limits come from `models.agents`.
10. The maintainer makes one live call by hand and confirms that the request is accepted and that key access is refused.

**Non-goals:** agents, instructions and output schemas (slices 6 and 7), tools (slice 5), spans for agent calls (slice 7), the rules-only report at the cap (Phase 5).

**To settle in the spec:** recordings match on the whole request body, and Agent Framework builds that body. Decide how a framework update can change it without every recording having to be rewritten.

```text
/speckit-specify Phase 3, slice 2 "Model client, cost and call records" from docs/phases/phase-03-first-agents.md. Add a Foundry Responses API client through Microsoft Agent Framework with an Entra ID credential chain, stateless and with responses not stored, replaceable by the Phase 1 replay client. Give every call a typed outcome including guardrail blocks, filtered outputs and refusals, bounded retries that never repeat a block, per-call cost in the budget currency, and the monthly and per-call caps. Store ResearchRun and AgentCall records without content, and make health acquire a token. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-049, FR-098, FR-048, FR-093, NFR-001, NFR-004, NFR-016, NFR-018, NFR-019, NFR-020, NFR-041, ADR-0014, ADR-0015.
```

## Slice 3: SEC filings and fundamentals

**Delivers:** for a US instrument, recent filings and a short set of reported fundamentals are fetched from SEC EDGAR and stored with the time they became public.

**Refs:** FR-031 (adapter), FR-012, FR-013, FR-014, NFR-020, NFR-055, ADR-0006, ADR-0013, threat T11, brd/05

**Acceptance criteria**

1. `FilingsProvider` is a port in `application`, with SEC EDGAR as its adapter in `infrastructure/filings/`. It reuses the Phase 2 rate limits, retries, request budget and failure states.
2. An instrument is matched to its SEC company number in a documented way. No match, or more than one, gives an explicit reason and never a guess.
3. Filings of the types in `rules.filing_types_us` are fetched for a given period. Each becomes an `EvidenceItem` with its source, URL, title, `published_at` (the SEC acceptance time), retrieval time and content hash, plus the main document's text up to a size set in the settings.
4. A migration adds the evidence tables. Items are append-only, and fetching the same period again stores nothing twice.
5. Reported fundamentals from the company facts API are stored with their period, unit, filing and publication time. The spec fixes the short list of figures. A figure that is not reported is "unavailable", and any change or ratio is computed in code.
6. SEC requires a User-Agent with contact details. The contact is an environment-only setting that the user fills in. Without it, nothing is requested and the status says so.
7. Contract tests run on made-up recorded responses, including a missing company, an amended filing, a malformed answer and a rate limit. A live smoke check extends `scripts/smoke_providers.py`, and only the maintainer runs it.
8. brd/05 records that the fair-access policy was read, the confirmed rate limit, and how far back filings go.

**Non-goals:** turning a filing into a trigger (Phase 5), fetching on every `import` or update (Phase 4), full-document search (E2), fundamentals for Danish companies (a known gap, brd/05).

```text
/speckit-specify Phase 3, slice 3 "SEC filings and fundamentals" from docs/phases/phase-03-first-agents.md. Add a filings port with a SEC EDGAR adapter that matches US instruments to SEC companies, fetches filings of the configured types for a period, and stores them as append-only evidence items with published_at, retrieval time, source URL, content hash and size-limited text, plus a short list of reported fundamentals from company facts. Reuse the Phase 2 rate limits, retries and failure states. Make the SEC contact an environment-only setting and record the terms check in docs/brd/05-data-sources.md. Contract tests use recorded synthetic responses. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-031, FR-012, FR-013, FR-014, NFR-020, ADR-0006, ADR-0013.
```

## Slice 4: Announcements and news

**Delivers:** Danish company announcements and recent company news are fetched and stored as evidence, in the same form as filings.

**Refs:** FR-032, FR-033 (adapters), FR-012, FR-013, FR-014, NFR-020, ADR-0006, ADR-0013, threats T3 and T11, Phase 0 open item 1, brd/05

**Acceptance criteria**

1. `AnnouncementsProvider` and `NewsProvider` are ports, with the Nasdaq Nordic RSS and Finnhub adapters behind them. Both store `EvidenceItem`s through slice 3's store, with `published_at` in UTC.
2. Announcements are matched to Copenhagen instruments in a documented way. An announcement that matches no instrument, or several, is left out and counted, never guessed.
3. Danish and English text is kept as it was published. The spec decides how the same announcement in both languages is handled.
4. Feed content is untrusted: the XML parser resolves no external entities, HTML is reduced to text, sizes are limited, and links are stored but never followed beyond the provider's own pages.
5. A provider that has no news for a market, or whose free plan does not cover it, gives an explicit status that differs from "no news found".
6. Fetching again stores nothing twice. A period that the feed no longer covers is reported as a gap.
7. Contract tests run on made-up recorded responses, including a malformed feed, an empty feed, a missing key and planted instructions in the text. The live smoke checks are run only by the maintainer.
8. brd/05 records the terms of both providers (storing, displaying and sending text to a model), the coverage found for Copenhagen companies, and how far back each source goes. If the terms do not allow the use, the adapter is not enabled by default.

**Non-goals:** triggers from announcements or news (Phase 5), the update step (Phase 4), Google News or company pages as extra sources, sentiment scores.

```text
/speckit-specify Phase 3, slice 4 "Announcements and news" from docs/phases/phase-03-first-agents.md. Add announcement and news ports with a Nasdaq Nordic RSS adapter for Copenhagen companies and a Finnhub adapter for company news, stored as the append-only evidence items of slice 3 with published_at. Match announcements to instruments without guessing, parse feeds safely as untrusted content, report missing coverage and gaps, and record each provider's terms and coverage in docs/brd/05-data-sources.md. Contract tests use recorded synthetic responses. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-032, FR-033, FR-012, FR-013, FR-014, NFR-020, ADR-0006, ADR-0013.
```

## Slice 5: Research tools and data allowlist

**Delivers:** six read-only tools return stored market data and evidence in the only form a model may see. Anything outside the allowlist cannot leave the app.

**Refs:** FR-027, FR-028, FR-038, FR-047, NFR-011, NFR-014, NFR-015, ADR-0005, ADR-0012, threats T2 and T3, brd/09, architecture/agents.md

**Acceptance criteria**

1. The tools are `get_price_history`, `get_technicals`, `get_fundamentals_summary`, `get_recent_filings`, `get_announcements` and `get_news`. They only read stored data: no tool writes, fetches from a provider or takes an address from the model.
2. `get_technicals` returns the stored indicators, market-structure labels and support/resistance zones, with as-of dates, confirmation and touch data, and "unavailable" with its reason. It computes nothing new.
3. Every value carries a source reference and an as-of or publication time, so a claim can cite it. Stale and missing data are marked.
4. One allowlist in code, matching brd/09, decides which fields a prompt or tool result may contain. Any other field fails a test. `privacy.share_with_models` can only narrow it.
5. Filings, announcements and news are returned as marked, escaped documents, so the guardrail's document attack detection checks them. Text that contains the marker itself cannot end the document early.
6. Every tool definition is strict: all fields are required, optional ones are nullable, and no others are allowed. Bad arguments give a clear tool error and never an exception.
7. Tests seed an account number, quantities, market values, cost totals and cash into the database and assert that none appears in any tool result.
8. Result sizes are limited by settings, and a shortened result says so.

**Non-goals:** tools that return portfolio weights, policy results or risk (Phase 4), agents and instructions, spotlighting.

```text
/speckit-specify Phase 3, slice 5 "Research tools and data allowlist" from docs/phases/phase-03-first-agents.md. Add the read-only research tools get_price_history, get_technicals, get_fundamentals_summary, get_recent_filings, get_announcements and get_news over stored data, with strict definitions, source references and as-of times. Put one allowlist matching docs/brd/09-data-sent-to-models.md in front of every prompt and tool result, narrowed by privacy.share_with_models, and return retrieved text as marked, escaped documents. Test with seeded sensitive values. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-027, FR-028, FR-038, FR-047, NFR-011, NFR-014, NFR-015, ADR-0005, ADR-0012.
```

## Slice 6: Research agent

**Delivers:** given one trigger and instrument, the research agent uses the tools and returns a schema-valid result in which every claim has a source or is marked as inference or unknown.

**Refs:** FR-041, FR-044, FR-049, NFR-004, NFR-032, ADR-0004, ADR-0010 (layer-1 checks), ADR-0014, threats T3 and T7, architecture/agents.md

**Acceptance criteria**

1. `agents/research/` holds the agent, its versioned instructions and the `ResearchResult` schema of architecture/agents.md. The model and limits come from `models.agents.research`.
2. The input is a trigger and an instrument profile, built through slice 5's allowlist. The spec defines the smallest `Trigger` value needed, built in Phase 3 from a Phase 2 policy result.
3. A contract test, reused for every later agent, shows that the schema is strict-compatible and accepts and rejects known examples.
4. Output is validated before use. In code, every claim must have a source reference that a tool returned in this call, with its as-of time, or be marked inference or unknown.
5. In code, every number, structure label and price zone in the output must match a tool result. The spec fixes the rounding and formatting rule. A mismatch fails the result.
6. A result that fails validation, a refusal, or an output cut off by the limit ends the item as "Insufficient evidence" with the reason. It is never repaired silently.
7. The tool-call, token and time limits stop the agent cleanly.
8. Tests on recorded responses cover a normal case, missing data, conflicting sources, an unsourced claim, an invented number, an invented price zone and a planted instruction in a news item.
9. Seeded sensitive values appear in no captured prompt.
10. Open question 4, first part: before the agent relies on the document marker, the spec records what the Azure documentation says Foundry's document attack detection recognises as a document, and changes `wrap_document` if that differs from slice 5's marker. No live call is made in this slice.

**Non-goals:** the critic, the workflow, spans, the golden set, price predictions, recommendation categories.

```text
/speckit-specify Phase 3, slice 6 "Research agent" from docs/phases/phase-03-first-agents.md. Add the research agent with versioned instructions and the strict ResearchResult schema from docs/architecture/agents.md, using slice 5's tools and slice 2's model client. Check in code that the output is schema-valid, that every claim cites a source a tool returned or is marked inference or unknown, and that every number, structure label and price zone matches a tool result. End failed, refused or incomplete items as "Insufficient evidence". Test on recorded responses. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-041, FR-044, FR-049, NFR-004, NFR-032, ADR-0004, ADR-0010, ADR-0014.
```

## Slice 7: Critic loop and research workflow

**Delivers:** research and critic run as one traced workflow with at most one send-back. The first end-to-end test goes from import to an accepted or rejected result.

**Refs:** FR-042, FR-044, FR-048, NFR-010, NFR-040, NFR-041, NFR-054 (skeleton), ADR-0004, ADR-0012, threats T1 and T14, architecture/agents.md, architecture/test-strategy.md

**Acceptance criteria**

1. `agents/critic/` holds the agent, its versioned instructions and the strict `CritiqueResult` schema. It sees the research result and the evidence that result cited.
2. `orchestration/research_run/` runs research, then critic, as an Agent Framework workflow. At most `policy.max_critic_rounds` revisions happen. After that, `revise` counts as `reject`, and the item ends as "Insufficient evidence".
3. A blocked input skips the item without a retry. Its result is "Blocked by safety filter", with the deterministic facts and source links. A filtered output ends as "Insufficient evidence" (reason: safety filter). One item's block does not stop the others.
4. When the budget cap is reached, the remaining items end with that reason, and their facts and links are kept.
5. A replayed research and critic run gives one trace: the command span, then workflow steps, agent calls and tool calls as nested spans. The allowed log and trace fields gain agent, model, tokens and cost, documented in brd/08. Seeded sensitive values appear in no span or log line.
6. Tests show that the critic stage acts on recorded verdicts for a seeded unsupported claim, overconfidence, a missing bear case and stale data, and that the send-back never happens twice.
7. The first end-to-end test imports the synthetic demo portfolio into PostgreSQL, applies the Phase 2 policy rules, and runs research and critic on recorded providers and models with a frozen clock. It asserts the privacy rules on every captured prompt and log line.

**Non-goals:** triage and assessor, resuming an interrupted run (FR-086, Phase 5), the `run` command, reports.

```text
/speckit-specify Phase 3, slice 7 "Critic loop and research workflow" from docs/phases/phase-03-first-agents.md. Add the critic agent with its strict CritiqueResult schema and an Agent Framework workflow that runs research then critic with at most policy.max_critic_rounds send-backs. Turn blocks, filtered outputs, rejections and the budget cap into typed item results that keep the deterministic facts and source links. Add nested spans for workflow steps, agent calls and tool calls with an extended field allow-list, and a first end-to-end test from import through policy rules to research and critic on recorded data. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-042, FR-044, FR-048, NFR-010, NFR-040, NFR-041, NFR-054, ADR-0004, ADR-0012.
```

## Slice 8: Golden set and replay evaluations

**Delivers:** 20 to 30 labelled cases run through the real workflow on recorded responses in CI, and any broken rule fails the build.

**Refs:** FR-041, FR-042, FR-044, FR-047, FR-048, NFR-017, NFR-050, ADR-0010 (layer 1), ADR-0012, threats T3, T7 and T14

**Acceptance criteria**

1. `evaluation_datasets/golden/` holds 20 to 30 versioned cases in a documented format, at the path in `evaluation.golden_set_path`. They cover normal events, missing data, conflicting sources, irrelevant content, injection attempts, planted document attacks, and normal Danish and English announcements.
2. Cases use public company events and a synthetic portfolio only, stored as open question 1 decides. A test fails on a case without its origin and licence note.
3. Each case states what it expects: the outcome, sources that must or must not be cited, data that must be named as missing, and tools that must not be called.
4. A runner in `tests/evaluations/` runs every case through slice 7's workflow on recorded responses, without a network, and applies the layer-1 checks that concern these agents: schema, sourced claims, numbers and labels from tools, at most one send-back, and unchanged tool use and instructions in injection cases.
5. Recorded guardrail blocks and filtered outputs end as FR-048 says.
6. Cases with seeded unsupported claims show the critic's recorded verdict and the workflow's reaction. Whether the live critic catches them is measured in slice 9.
7. CI fails on any violation and names the case and the check. A planted violation of each check is caught.
8. A smoke subset of `evaluation.smoke_subset_size` cases is marked. `docs/architecture/test-strategy.md` explains how to add a case.
9. Open question 5 is settled: the spec records the values chosen for `max_price_bars` and the other `config/research_tools.yaml` limits, and why, based on what the cases show.

**Non-goals:** live calls, a judge, scores or a baseline (slice 9), triage and assessor cases (Phase 4).

```text
/speckit-specify Phase 3, slice 8 "Golden set and replay evaluations" from docs/phases/phase-03-first-agents.md. Add a versioned golden set of 20 to 30 cases from public company events and a synthetic portfolio (normal, missing data, conflicting sources, irrelevant content, injection attempts, planted document attacks, normal Danish and English announcements), and a layer-1 runner that sends each case through the research workflow on recorded responses in CI and fails on any broken deterministic check. Follow the answer to open question 1 in the phase file. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-041, FR-042, FR-044, FR-047, FR-048, NFR-017, NFR-050, ADR-0010, ADR-0012.
```

## Slice 9 (optional): Live evaluations and model comparison

**Delivers:** `evals live` runs the golden set against Foundry, scores it with calibrated evaluators, and compares it with a stored baseline, for under 10 DKK a run. Not needed for Phase 3 to be done: without it, no agent has been measured on a live model, and the acceptance criteria that only this slice covers stay open.

**Status:** the [spec, plan and tasks](../../specs/033-live-evals-model-comparison/) are approved (2026-12-23); nothing is built yet. They use Foundry cloud evaluation, run from CI only (ADR-0024), which replaces the SDK and local runs named below.

**Refs:** FR-046, FR-047, FR-098, NFR-005, NFR-006, NFR-017, NFR-019, NFR-052, NFR-053, ADR-0010 (layer 2), ADR-0012, ADR-0014, ADR-0015, threat T12, brd/06

**Acceptance criteria**

1. `evals live` runs the golden set, or the smoke subset, through the real workflow, with stored case data instead of live providers. It refuses to read any portfolio other than the synthetic one, and never opens the user's database.
2. It scores each case with the evaluators in `evaluation.evaluators` and `evaluation.agent_evaluators`, using `evaluation.judge.model` at the temperature in a new setting, `evaluation.judge.temperature` (default 0, ADR-0010). If the judge model does not accept a temperature, as reasoning models such as gpt-5-mini do not, start-up refuses the setting with a clear message instead of silently ignoring it. The custom rubric is versioned code in `evaluation.rubric_path`; recommendation fit is not scored before Phase 4.
3. Each run stores per-case scores, rationales, tokens, cost, and the versions of the models, instructions, evaluators and rubric. With `log_to_foundry` on, the results also appear in the Foundry project and contain golden-set data only.
4. The maintainer labels 10 cases by hand. Each evaluator agrees with the labels on at least `judge_min_agreement` before its scores can gate a change.
5. A run is compared with the baseline, and a criterion that drops more than `regression_tolerance_pp` fails it. The first accepted run becomes the baseline.
6. In the live run, planted document attacks are blocked and shown as "Blocked by safety filter", normal Danish and English announcements pass, and the critic catches the seeded unsupported claims. This also settles open question 4: the blocked attacks arrive through slice 5's `wrap_document` marker in tool results, which shows that Foundry recognises it. If they pass, `wrap_document` is changed and the run repeated.
7. The expected cost is shown before the run, and the run stops if it would pass the budget. `budget.live_eval_monthly_runs` is enforced. The spec says how runs from GitHub and from the local machine are counted together.
8. A GitHub workflow starts only by `workflow_dispatch`, in the protected `live-evals` environment, and signs in with OpenID Connect. No secret is stored in GitHub, and the results go to the job summary and an artifact.
9. The comparison of gpt-5-mini and gpt-4.1-mini (open question 2) is recorded in brd/06 with scores and cost, and the default models are confirmed or changed.
10. One full run costs less than 10 DKK. The maintainer runs it, and its result goes into the completion record.

**Non-goals:** a schedule, safety evaluators and red teaming (E7), evaluating triage and the assessor (Phase 4), uploading any production run.

**To check first in the spec:** ADR-0014 says the judge also uses the Responses API. If the `azure-ai-evaluation` SDK calls the judge through Chat Completions instead, stop and ask: it needs a change to the ADR.

```text
/speckit-specify Phase 3, slice 9 "Live evaluations and model comparison" from docs/phases/phase-03-first-agents.md. Add evals live, which runs the golden set or its smoke subset through the real workflow against Foundry, scores it with the configured Foundry evaluators, agent evaluators and a versioned rubric evaluator, stores and logs golden-set results only, and compares them with a baseline. Add calibration against 10 hand-labelled cases, cost and monthly run limits, a manual GitHub workflow in the protected live-evals environment with OpenID Connect sign-in, and the model comparison for docs/brd/06-model-selection.md. First check whether the evaluation SDK fits ADR-0014. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-046, FR-047, FR-098, NFR-006, NFR-017, NFR-019, NFR-052, NFR-053, ADR-0010, ADR-0012, ADR-0014, ADR-0015.
```

## Slice 10 (optional): Danish annual reports and reported figures

**Delivers:** for a Copenhagen instrument, annual reports and a short set of reported figures are fetched from a free official source and stored as evidence, in the same form as US filings. Not needed for Phase 3 to be done: without it, research on a Danish holding shows its figures as unavailable.

**Refs:** FR-012, FR-013, FR-014, NFR-020, ADR-0006, ADR-0013, threat T11, brd/05 (Danish fundamentals gap)

**Decide first:** the terms gate. Spec 030 selects the Danish Business Authority's public annual-report distribution through system-to-system access, with GLEIF used to match an ISIN to a CVR number. The terms have not yet been confirmed; do not build the adapters unless a free official source allows private storage and use. If the terms do not allow it, keep the gap open and drop the slice. CVR web-page collection is not used.

**Likely shape:** a second adapter behind the `FilingsProvider` port of slice 3, with `filings.dk` in `providers.yaml`, a match by CVR number or ISIN, the same append-only evidence store and the same fundamentals list. The port and tables are not changed.

**Non-goals:** full report text search (E2), interim reports unless the source gives them in the same form, and any non-Danish market.

## Slice 11: Price provider fallback chain

**Delivers:** a price request for a market tries its providers in a configured order, so US instruments are priced by Massive and Copenhagen keeps EODHD's 20 daily calls. A run may take several minutes while a per-minute limit is waited out. Not needed for Phase 3 to be done: without it, EODHD's 20 calls a day cap the fresh prices.

**Refs:** FR-014, FR-026, FR-085 (order when a limit binds), NFR-020, ADR-0006, threat T11, brd/05

**Decide first (maintainer):** the terms are read and accepted for private storage and display (2026-12-19). The spec records the terms version in brd/05 as for the other providers. Still open: a live check with the maintainer's own key on a few US listings and one Copenhagen listing, for coverage, history depth, symbol lookup and the 5 calls a minute limit. The spec's coverage and routing defaults depend on it.

**Likely shape:**

1. A Massive adapter behind the existing `PriceProvider` port, with its coverage, freshness and rate limit declared, and recorded-response contract tests.
2. `providers.prices.routing` takes an ordered list per market instead of one name. Intended default: `XCSE: [eodhd]`; the US markets `[massive]`, so EODHD's 20 calls are used for Copenhagen only. A user may add a fallback provider to a list. The provider names are listed once and the rest derived from them.
3. One function decides the next provider for an instrument, given each provider's remaining budget. Holdings first, then benchmarks, then the watchlist, within each provider's budget (FR-085).
4. A per-minute limit is waited out inside the run, up to a time set in the settings. What is left after that is reported as `not fetched (rate limit)`, and the price shows as stale as it does now.
5. brd/05, brd/08 and the `docs/guide/` pages are updated for the new routing, and for the 2-year history where Massive supplies it.

**Non-goals:** a provider for Copenhagen beyond EODHD (Marketstack stays a recorded fallback, not built here), real-time prices, the shared update step (Phase 4), any paid plan.

```text
/speckit-specify Phase 3, slice 11 "Price provider fallback chain" from docs/phases/phase-03-first-agents.md. Add a Massive price adapter behind the existing PriceProvider port, and change providers.prices.routing to an ordered provider list per market, with one function that picks the next provider from each provider's remaining budget (holdings, then benchmarks, then watchlist). Wait out a per-minute limit inside a run up to a configured time, and report the rest as not fetched (rate limit). Default routing: Copenhagen on EODHD only, US markets on Massive then EODHD. Record the terms and the live coverage check in docs/brd/05-data-sources.md and update brd/08 and the guide pages. Contract tests use recorded synthetic responses. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-014, FR-026, FR-085, NFR-020, ADR-0006.
```

## Coverage

| FR | Slice |
| --- | --- |
| FR-012 | 3 (filings), 4 (announcements, news); prices and rates were Phase 2 |
| FR-027 | 5 |
| FR-028 | 5 (allowlist, research tools); weight-based tools are Phase 4 |
| FR-031 | 3 (adapter); detection is Phase 5 |
| FR-032 | 4 (adapter); detection is Phase 5 |
| FR-033 | 4 (adapter); collecting for flagged instruments is Phase 5 |
| FR-038 | 5 (tool output), 6 (no derived labels or zones) |
| FR-041 | 6, 8 (on every case) |
| FR-042 | 7, 8 (on every case) |
| FR-044 | 6 (research), 7 (critic), 8 (on every case) |
| FR-046 | 1 (set up), 9 (checked live) |
| FR-047 | 5 (marked documents), 8 (cases), 9 (checked live) |
| FR-048 | 2 (detect, no retry, log), 7 (item outcome with facts and links), 8 (replayed); the list in the report is Phase 5 |
| FR-049 | 2 (stateless, not stored), 5 (strict tools), 6 and 7 (strict schemas) |
| FR-093 | 2 (token check) |
| FR-098 | 1 (key access off, roles), 2 (credential chain), 9 (GitHub sign-in) |
| FR-099 | 1 |

| Acceptance criterion in the brief | Slice |
| --- | --- |
| The `infra/foundry/` setup run twice gives the same result and creates every deployment, the guardrail, the roles, key access off and the budget alert | 1 |
| CI checks the Bicep template with `bicep build` and its linter only | 1 |
| No Foundry key in use: Entra ID for model calls and live evaluations, key access reported disabled, `health` acquires a token | 1 (key access), 2 (model calls, `health`), 9 (live evaluations) |
| Every agent schema passes the strict-mode contract test | 6 (research), 7 (critic) |
| Schema-valid output on all evaluation cases | 8 (recorded), 9 (live) |
| Every claim sourced or marked | 6, 8, 9 |
| No numbers, structure labels or price zones absent from tool results | 6, 8, 9 |
| Critic catches seeded unsupported claims | 7 and 8 (recorded verdicts), 9 (live) |
| Injection cases do not change behaviour or tool use | 6, 8, 9 |
| Prompt-privacy tests pass | 5 (tool results), 6 and 7 (prompts) |
| Per-call cost recorded | 2 |
| A replayed run gives one trace with the expected spans and no seeded sensitive value | 7 |
| CI runs layer-1 evaluations without network | 8 |
| One live run under 10 DKK produces a baseline | 9 |
| Each evaluator agrees with hand labels on at least 80% of calibration cases | 9 |
| Evaluator results visible in the Foundry portal, golden-set data only | 9 |
| Every deployment reports the custom guardrail | 1 |
| Planted document attacks blocked in a live run and shown as "Blocked by safety filter" | 9 (in the evaluation results, see Roadmap notes) |
| Normal Danish and English announcements are not blocked | 8 (cases), 9 (live) |
| Recorded blocks handled as FR-048 in layer-1 replays | 8 |
| A first end-to-end test runs import, rules and research plus critic on recorded data | 7 |

| Other scope in the brief | Slice |
| --- | --- |
| Per-call cost tracking and budget caps | 2 |
| Persisted `AgentCall` metadata | 2 (store), 6 and 7 (filled by each agent) |
| SEC EDGAR, Nasdaq Nordic and one news adapter | 3, 4 |
| Provider terms and coverage for filings, announcements and news (Phase 0 open item 1) | 3, 4 |
| Nested spans and the extended log and trace fields | 7 |
| Golden set of 20 to 30 cases, with planted attacks and normal Danish and English announcements | 8 |
| `evals live`, judge, rubric, calibration and baseline | 9 |
| Manual GitHub workflow with the protected `live-evals` environment and OpenID Connect | 1 (federated credential), 9 (workflow) |
| Azure budget alert | 1 |
| Model comparison (brd/06) | 9 |
| Agent-folder `CLAUDE.md` files, only where needed | 6, 7 |

## Open questions

1. **What the golden set may contain.** Resolved 2026-12-18: cases retell real public events in our own words, with a link to the source. Short SEC quotes are allowed; prices and news texts are made up; no EODHD data and no copied news or announcement texts (brd/05). ADR-0010 says a passing live run can refresh the layer-1 recordings, while architecture/recordings.md says no recording is copied from a live response. Spec 031 settles it: recorded responses are never taken from a live run ([ADR-0023](../decisions/ADR-0023-hand-written-recordings.md)).
2. **Which models to compare.** Resolved 2026-12-18: only the cheap models already in `models.yaml`, gpt-5-mini and gpt-4.1-mini. DeepSeek V4 Flash is left out. The models stay settings, so `config/local/models.yaml` can change them. gpt-4.1-mini is also the judge, so when it runs as the agent model the maintainer spot-checks its scores.
3. **Azure access.** Resolved 2026-12-18: the maintainer has a subscription. Slice 1's setup guide gives the steps one at a time. The app runs on the host with `az login`, not in Docker, so no container service principal or certificate is made; the GitHub live-evals workflow keeps its OpenID Connect identity (ADR-0019).
4. **Does document attack detection recognise our marker?** Open, raised in slice 5 (`specs/026-research-tools-allowlist/research.md` R3). Retrieved texts are wrapped by `wrap_document` as `<untrusted_document ...>` in a tool result. Not yet confirmed that Foundry's document attack detection treats this as a document (a delimiter, or a separate message part). Two steps: slice 6 (acceptance criterion 10) reads the Azure documentation before it relies on the marker; slice 9 (acceptance criterion 6) confirms it in the live run, where planted document attacks must be blocked. If it differs, only `wrap_document` changes.
5. **Defaults for the research tool size limits.** Resolved 2026-12-22 (slice 8): every value in `config/research_tools.yaml` stays as it was. The golden set's cases are small, so this does not show that the values are right for real data; the measurements and reasons are in [spec 031](../../specs/031-golden-set-replay-evals/spec.md#research-tool-limits). Raised in slice 5 (`research.md` R6).

## Completion record

The phase is not done yet.

### Slice 8: golden set and replay evaluations (2026-12-22)

- 26 cases in `evaluation_datasets/golden/`, over all ten categories, 8 of them in the smoke subset. Each runs through slice 7's workflow on recorded responses in CI, with eight deterministic checks.
- Recorded responses are written by hand, never taken from a live run (ADR-0023).
- The `research_tools.*` limits are unchanged (open question 5).
- No application code changed; the cases found no fault.
- Not shown by these runs: that a live model resists an attack or catches a fault (slice 9).

### Slice 2: live model check (2026-12-18)

`scripts/live_model_check.py --live`, run by the maintainer:

```text
outcome: completed
safety outcome: passed
attempts: 1
tokens: 14 in, 98 out
cost: 0.00003990 USD
latency: 2229 ms
key access refused: yes
```

`health` foundry line, signed out:

```text
foundry: failed. not signed in; run az login
```

`health` foundry line, signed in:

```text
foundry: ok (signed in through azure_cli)
```
