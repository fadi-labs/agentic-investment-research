# Implementation Plan: Model client, cost and call records

**Branch**: `feat/spec-023-model-client-call-records` | **Date**: 2026-12-18 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/023-model-client-call-records/spec.md`

## Summary

A `ModelClient` port in `application` makes one capped, recorded model call. Its implementation in `infrastructure/models/` builds the request with Agent Framework's Responses client and sends it through our own transport, so every HTTP attempt passes one guard: the monthly cap check, the bounded retry, the outcome classification, the cost and the `AgentCall` record. The transport below the guard is the Phase 1 `ModelTransport` port. The real one signs in with an Entra credential chain and talks to `models.endpoint`. The replay one answers from recordings. `health` gets a token through the same chain. A migration adds `research_runs` and `agent_calls`.

Why this shape, and the facts checked in the framework's source, are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv`

**Primary Dependencies**: new, pinned exactly: `agent-framework-openai==1.19.1` (brings `agent-framework-core` 1.29.0 and `openai`), `azure-identity==1.27.1`. Existing: `httpx`, `sqlalchemy`, `alembic`, `pydantic`

**Storage**: PostgreSQL, migration `0007`: `research_runs`, `agent_calls`. FX rates are read from the existing `fx_rates` table

**Testing**: pytest. Pure functions test-first. The guard runs on the Phase 1 replay client and a fake `TokenSource`. Database tests use the throwaway container. No test signs in to Azure or opens a connection (network guard)

**Target Platform**: the maintainer's Windows 11 host; `ubuntu-24.04` in CI

**Project Type**: CLI application, single project

**Performance Goals**: none. A call is bounded by `models.agents.<agent>.timeout_seconds`

**Constraints**: stateless (`store: false`, no continuation); no key; one endpoint; no content stored or logged; idempotent migration; async port, because Agent Framework and the slice 7 workflow are async

**Scale/Scope**: 1 domain module, 2 application modules, 5 infrastructure modules, 1 migration, 3 settings, 1 script, about 10 test files

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. Cost, conversion and spend are `Decimal` code in `domain`; the model produces no number the app uses |
| II. Tested behaviour | Pass. Every scenario has a test below. Test-first: cost and conversion, the cap check, outcome classification, retry rules, and the content-free records and logs. Only the live check and the real token check are manual, and are recorded in the completion record |
| III. Private by default | Pass. Only hashes, counts, names and numbers are stored. Tokens, prompts and completions never reach a log, record or error. Fixtures are synthetic |
| IV. Configuration over constants | Pass. Prices, caps, limits, retry bounds and the credential chain come from settings. Three settings are added. The constants left are technical (the Responses path, header names) and are marked `# not a setting:` |
| V. Layered modular monolith | Pass. `application` imports no framework, `azure`, `openai` or `httpx`; `infrastructure/models/` holds all of them and only `interfaces/composition.py` imports it |
| VI. Evidence with provenance | Pass. Each call keeps the price currency, the rate and the rate's date, and the run keeps the settings hash and version |
| VII. Untrusted input | Pass. Model answers are returned as data and never run. No tool executes here |
| VIII. Bounded and idempotent | Pass. Timeout for the whole call, bounded retries, cap checked before every attempt. A migration reruns safely |
| IX. One slice at a time | Pass. No agent, schema, tool, span or report. `chat_completions` and streaming stay out |

ADR-0014, ADR-0015, ADR-0019 and ADR-0020 are followed. `models.api: chat_completions` stays an accepted setting but is refused at client start-up, as ADR-0014 keeps it as a fallback only. No ADR is contradicted. One fact the spec did not know: the framework's Responses client stores by default (`STORES_BY_DEFAULT = True`), so the client always passes `store=False` and a test pins it (research R3). No violations to track.

## Design

### Parts

| File | Change |
| --- | --- |
| `domain/model_calls.py` (new) | `ModelOutcome`, `SafetyOutcome`, `FailureReason`, `TokenUsage`, `CallCost`, `call_cost()` ([data-model.md](data-model.md)) |
| `application/model_calls.py` (new) | Ports (`ModelClient`, `CallStore`, `RateSource`, `TokenCheck`), `CallContext`, `CallResult`, `RetryPolicy`, `ModelGuard` (budget, retry, classify, cost, record), `month_window()` ([contracts/model-client.md](contracts/model-client.md)) |
| `application/model_responses.py` (new) | `classify(Response) -> Classified`: one pure function from the raw answer to the outcome, safety outcome, categories, usage, text and tool-call names |
| `application/transport.py` | `ModelRequest` gains `timeout_seconds` (not part of matching) |
| `application/health.py` | `foundry_check` takes a `TokenCheck` and reports `ok`, `failed` with a cause, or `not needed` for recorded profiles ([contracts/health.md](contracts/health.md)) |
| `application/settings_models.py`, `settings.py`, `config/models.yaml`, `config/README.md`, `docs/brd/08-configuration.md` | `models.max_retries`, `retry_backoff_seconds`, `token_check_timeout_seconds`; `SETTINGS_VERSION` 15 ([contracts/settings.md](contracts/settings.md)) |
| `infrastructure/models/credentials.py` (new) | Builds the `ChainedTokenCredential` from `models.auth.credential_chain`; `TokenSource` and the `TokenCheck` implementation |
| `infrastructure/models/transport.py` (new) | `HttpModelTransport`: sync `httpx.Client`, no redirects, `POST {endpoint}responses` with `Authorization: Bearer`, per-request timeout |
| `infrastructure/models/framework.py` (new) | `FrameworkModelClient`: the framework Responses client over an injected `AsyncOpenAI` whose HTTP layer is the guard |
| `infrastructure/models/request_shape.py` (new) | `FRAMEWORK_OWNED_FIELDS` and `without_framework_fields()` ([contracts/recording-match.md](contracts/recording-match.md)) |
| `infrastructure/replay/recordings.py` | `model_form` and the loader of model recordings drop the framework-owned fields on both sides |
| `infrastructure/database/tables.py`, `migrations/versions/0007_model_calls.py` (new), `infrastructure/database/model_calls.py` (new) | Tables, migration, the `CallStore` and `RateSource` implementations |
| `interfaces/composition.py` | Builds the real or replay client by profile; builds the `TokenCheck` for `health` |
| `scripts/live_model_check.py` (new) | The maintainer's one live call ([contracts/live-check.md](contracts/live-check.md)) |
| `docs/architecture/recordings.md`, `docs/architecture/domain-model.md`, `docs/brd/08-configuration.md`, `docs/guide/` | The framework-owned list, the extra `AgentCall` fields, the settings, and a short section on `health` and the live check |
| `pyproject.toml`, `uv.lock` | The two pinned dependencies |

### Behaviour

- **Call**: `ModelClient.call(context, request)` first opens the call: the run must exist, the model must have a price, and a rate must exist when the currencies differ (otherwise `failed`, `no_price` or `no_rate`, nothing sent). It then loops over attempts. Before each attempt it reads the month's spend: at the cap the outcome is `budget_reached` and nothing is sent; at the warn level it adds a warning once. Each attempt goes to `ModelTransport.send` in a worker thread with the time left. A timeout, lost connection, 429 or 5xx is retried after the backoff (`Retry-After` if longer, never past the deadline) up to `models.max_retries`. Anything else ends the loop. The final response goes to `classify`, then `call_cost`, then `CallStore.record`.
- **Classify** is the only place that reads a Responses answer: HTTP 400 with code `content_filter` is `blocked_input`; status `incomplete` with reason `content_filter` is `filtered_output`; a `refusal` content part is `refused` (it wins over text); status `incomplete` otherwise is `incomplete`; `completed` is `completed`; other statuses and unreadable bodies are `failed` with a reason from the fixed list. Annotations without a block give `annotated`. Categories come from the guardrail result and are cut to letters, digits and underscores.
- **Framework**: `FrameworkModelClient` builds the framework's Responses client with `async_client=AsyncOpenAI(base_url=models.endpoint, api_key=<placeholder>, max_retries=0, http_client=httpx.AsyncClient(transport=<adapter>))`. The adapter drops every header, derives the deployment from `body["model"]`, hands the body to the guard and returns the guard's response to the SDK. The placeholder never leaves the process. Options set on every call: `store=False`, `max_output_tokens` and `reasoning` from the agent's settings. The caller's tools are declaration-only and its `response_format` is the strict schema.
- **Records**: `CallStore.record` writes one `agent_calls` row per call after the final attempt, also for `failed` and `budget_reached`. `close_run` sets the totals from the sum of the run's calls, in SQL, so the sum is exact.
- **Spend**: the sum of `cost_budget` of rows whose `started_at` falls in the current calendar month of `markets.timezone`, computed by `month_window()`.
- **Health**: `TokenCheck.acquire()` runs the chain in a worker thread with `models.token_check_timeout_seconds`, never prints the token, and maps the credential errors to a fixed list of causes.
- **Logs**: events use only fields already in `logging.allowed_fields` (`event`, `run_id`, `outcome`, `reason`, `attempt`, `duration_ms`). No cost or token field is added here; slice 7 does that.

### Tests

| Scenario | Test |
| --- | --- |
| US1-1, 2, 6; SC-002 | `test_model_client.py` on the replay client: the received request has `store` false, the settings' limits, no continuation; two calls carry their own input; the shape check of research R5 |
| US1-3, 4, 5 | `test_model_transport.py` with `httpx.MockTransport`: one address only, redirects refused, bearer and no key header, nothing sensitive in an error. `test_model_privacy.py`: seeded markers appear in no table, log line or error |
| US2-1 to 8 | `test_model_outcomes.py`: one recording per outcome through `classify`; the same function is called by both clients |
| US3-1 to 7 | `test_model_retries.py` with a fake sleeper: sequences of failures, `Retry-After`, the deadline, the cap during a retry, recorded errors never retried |
| US4-1 to 6, 9, 10 | `test_model_cost.py` (test-first, `Hypothesis` for the arithmetic): worked example, reasoning counted once, same currency, no rate, no price, unavailable usage |
| US4-7, 8 | `test_model_budget.py`: below, at warn, at cap; two months; the month boundary in `markets.timezone` |
| US5-1 to 8 | `tests/integration/test_model_calls_db.py` on the throwaway database: migration upgrade over earlier data, run open and close, totals, failed call recorded, call without a run refused, hashes |
| US6-1 to 5 | `test_model_replay.py`: client chosen by profile, missing recording fails with a fingerprint, an unlisted new field fails with names only, a listed one is ignored |
| US7-1 to 6 | `test_token_check.py` with fake credentials for each cause; `test_health.py` updated |
| US8-3, 4 | `test_live_model_check.py`: refuses in CI, prints no token, key or content (the live part is manual) |
| Settings | `test_settings.py` and `test_env_example.py` updated: version 15, the three settings accepted and rejected |

`tests/unit/test_hard_coded_values.py` scans `application/`, so the few technical constants carry `# not a setting:`. `tests/unit/test_clock_reads.py` stays green because the guard takes the time from the `Clock`.

### Order of work

1. Spike (research R1 to R5): capture the framework's bodies on the replay client, fix `FRAMEWORK_OWNED_FIELDS`, confirm the SDK settings. Nothing else starts before it.
2. Settings and their documentation.
3. `domain/model_calls.py` and `model_responses.py`, test-first.
4. The guard, retries and budget, test-first on the replay client.
5. Migration and `CallStore`.
6. `HttpModelTransport`, credentials and `TokenCheck`; `health`.
7. `FrameworkModelClient` and the composition.
8. The live check script and the guide.
9. The maintainer's live call and `health` run, recorded in the completion record. The only step that needs Azure.

## Project Structure

### Documentation (this feature)

```text
specs/023-model-client-call-records/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── model-client.md
│   ├── settings.md
│   ├── recording-match.md
│   ├── health.md
│   └── live-check.md
└── tasks.md             # /speckit-tasks, not created here
```

### Source Code (repository root)

```text
src/agentic_investment_research/
├── domain/model_calls.py
├── application/
│   ├── model_calls.py
│   ├── model_responses.py
│   ├── transport.py            # changed
│   ├── health.py               # changed
│   ├── settings_models.py      # changed
│   └── settings.py             # changed
├── infrastructure/
│   ├── models/
│   │   ├── __init__.py
│   │   ├── credentials.py
│   │   ├── transport.py
│   │   ├── framework.py
│   │   └── request_shape.py
│   ├── database/
│   │   ├── model_calls.py
│   │   ├── tables.py           # changed
│   │   └── migrations/versions/0007_model_calls.py
│   └── replay/recordings.py    # changed
└── interfaces/composition.py   # changed
scripts/live_model_check.py
config/models.yaml              # changed
tests/
├── unit/                       # test_model_*.py, test_token_check.py, test_live_model_check.py
├── integration/test_model_calls_db.py
└── fixtures/synthetic/recordings/models/   # one folder per scenario
```

**Structure Decision**: Single project. The framework, `azure` and `openai` stay in `infrastructure/models/` behind the existing import-linter contracts. Everything with behaviour worth a test is in `domain` or `application`, where mypy and the layering rules cover it.

## Complexity Tracking

None.
