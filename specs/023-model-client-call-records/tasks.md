---
description: "Tasks for Model client, cost and call records"
---

# Tasks: Model client, cost and call records

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/023-model-client-call-records/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/model-client.md`, `contracts/settings.md`, `contracts/recording-match.md`, `contracts/health.md`, `contracts/live-check.md`, `quickstart.md`

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Synthetic data only. No test signs in to Azure or opens a connection: the guard runs on the Phase 1 replay client and fake token sources, the HTTP transport on `httpx.MockTransport`, and the database on the throwaway test container.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: The user story the task belongs to; only in user story phases

**Rules for every task**: never read `.env`, `data/` or the real database, never run `health` or `scripts/live_model_check.py` against real services, and never call Azure (`.claude/rules/data-access.md`). The only task that touches Azure is T023, and the maintainer runs it. Settings in tests come from synthetic YAML through the existing loader fixtures. Prompts in tests are made-up text with a seeded marker. Fields of the tables are cited as `data-model.md` `table.column`.

**Shared test helpers** (T006 onward): `tests/unit/model_fakes.py` holds `FakeCallStore` (in-memory `CallStore` that keeps the rows it was given), `FakeRates`, `FakeTokenSource`, a recording `sleep`, and a builder for a `ModelGuard` over a `ReplayModelTransport`. Created in T006, extended by later tasks. Model recordings live in `tests/fixtures/synthetic/recordings/models/<scenario>/`, one folder per scenario because a replay client refuses two recordings of one request (`recordings.md`).

## Phase 1: Setup

- [ ] T001 Add `agent-framework-openai==1.19.1` and `azure-identity==1.27.1` to `dependencies` in `pyproject.toml` and refresh `uv.lock` (research R11). Verify: `uv sync` succeeds and `uv run lint-imports` still passes, with no import of either package yet.
- [ ] T002 Spike (research R1, R6; no code is kept): in a scratch script under the session scratchpad, build the framework's Responses client over an `AsyncOpenAI` whose `httpx.AsyncClient` uses an `httpx.MockTransport`, and capture the request bodies and headers for the five calls of `contracts/recording-match.md`. Also check that declaration-only tools return the model's tool-call request without running anything, that `max_retries=0` disables the SDK's retries, and the error texts of `AzureCliCredential` for not signed in, CLI missing and expired login. Write the results into a new section "Spike results" of `research.md`: the top-level field names of each body, which are framework-owned and why, where the instructions go (`instructions` or `input`), the option names that set `store`, `max_output_tokens` and `reasoning`, and the credential messages. Verify: the section exists and names each of the six items. If a result contradicts `plan.md` (for example the framework cannot be given `store=False`), stop and ask before going on.

---

## Phase 2: Foundational

**Purpose**: What every story reads or builds on: the settings, the pure types and functions, the ports, the credential chain and the recording match.

- [ ] T003 Add `models.max_retries`, `models.retry_backoff_seconds` and `models.token_check_timeout_seconds` to `ModelsSettings` in `src/agentic_investment_research/application/settings_models.py` with the rules of `contracts/settings.md`, set `SETTINGS_VERSION = 15` in `application/settings.py`, add the defaults with comments to `config/models.yaml`, and document them in `config/README.md`, `docs/brd/08-configuration.md` (table and the version sentence) and `docs/guide/configuration.md` and `reference.md` where they list settings (REQ-021). Test in `tests/unit/test_settings.py` and `test_settings_loader.py`: defaults load, `max_retries` of -1, 11 and 1.5 and non-positive seconds are refused naming the setting, the `AIR_MODELS__MAX_RETRIES` form works. Update the version in `test_health.py` and `test_cli.py` and the check in `test_hard_coded_values.py` if it needs the new names.
- [ ] T004 TEST-FIRST: create `src/agentic_investment_research/domain/model_calls.py` with `ModelOutcome`, `SafetyOutcome`, `FailureReason`, `TokenUsage`, `TokenPrice`, `FxQuote`, `CallCost` and `call_cost()` as in `data-model.md` (domain types; `agent_calls.outcome`, `agent_calls.safety_outcome` and `agent_calls.failure_reason` use their values). `call_cost` is `Decimal` arithmetic, takes the output total as is (reasoning is inside it), uses factor 1 when the currencies are equal, and raises `ValueError` when they differ and no rate is given, so a missing rate is never zero (REQ-013; US4-AS1 to US4-AS3). Test in `tests/unit/test_model_cost.py`: the worked example (12,000 input, 3,000 output, 7 DKK per USD), reasoning not added twice, equal currencies, no rate, a property test that the cost is never negative and grows with tokens, and no `float` in the module.
- [ ] T005 TEST-FIRST: create `src/agentic_investment_research/application/model_responses.py` with `classify(Response) -> Classified` and the sanitising of category names, following the outcome table of `contracts/model-client.md` (REQ-011, REQ-012; US2-AS1 to US2-AS6, US2-AS8): HTTP 400 with code `content_filter`, status `incomplete` with reason `content_filter`, a refusal part (wins over text), `incomplete` for the limit, `completed`, annotations without a block as `annotated`, the failure reasons for 401, 403, 429, 5xx, other 4xx and unreadable bodies, usage and tool-call names read from the body, categories cut to letters, digits and underscores else `unknown`. Add one recording folder per answer under `tests/fixtures/synthetic/recordings/models/` and test in `tests/unit/test_model_outcomes.py`, which also asserts no answer text or category value other than the sanitised name appears in `Classified`'s `repr`.
- [ ] T006 TEST-FIRST: create `src/agentic_investment_research/application/model_calls.py` with the ports (`ModelClient`, `CallStore`, `RateSource`, `TokenCheck`, `Sleep`), `CallContext`, `CallResult`, `RetryPolicy`, the hashing helper (SHA-256 of canonical JSON) and `month_window(now, timezone)` of `contracts/model-client.md` and `data-model.md` (REQ-022; US4-AS8). Create `tests/unit/model_fakes.py` with the shared helpers. Test `month_window` in `tests/unit/test_model_budget.py`: a month in `Europe/Copenhagen` that starts before the UTC month, the change of month at local midnight, a leap February, and a daylight-saving change.
- [ ] T007 [P] Create `src/agentic_investment_research/infrastructure/models/__init__.py` and `credentials.py`: `TokenSource` over a `ChainedTokenCredential` built from `models.auth.credential_chain` in order (`azure_cli` to `AzureCliCredential`; `environment` to `ClientCertificateCredential` from `models.client_id`, `models.tenant_id`, `models.certificate_path`, skipped when any is unset, ADR-0019), each wrapped so the answering credential is known, with the scope `models.auth.token_scope`, and a way to drop the cached token for the one retry after a 401 (REQ-004; research R6). Import `azure.identity` lazily. Test in `tests/unit/test_model_credentials.py` with fake credentials: the order, a skipped environment credential, the answering name, a refresh after a 401, and that no token appears in an exception message or `repr`.
- [ ] T008 Create `src/agentic_investment_research/infrastructure/models/request_shape.py` with `FRAMEWORK_OWNED_FIELDS` (each name commented, from the T002 results) and `without_framework_fields()`, and change `model_form` and the model-recording loader in `infrastructure/replay/recordings.py` to remove those fields on both sides, add the field-name-only detail to `NoRecording` for an unlisted field, and compute the fingerprint on the reduced form (REQ-008; US6-AS4, US6-AS5; SC-011). Test in `tests/unit/test_model_replay.py` and the existing replay tests: a listed field is ignored, an unlisted new field fails naming the field and never its value, a recording that still holds a listed field matches, and a test fails if `model`, `input`, `instructions`, `tools`, `text`, `store`, `reasoning` or `max_output_tokens` is added to the list. Update `docs/architecture/recordings.md` (Matching) and `docs/architecture/test-strategy.md` (replay clients) as `contracts/recording-match.md` says.

**Checkpoint**: All tests pass. Nothing sends a request yet.

---

## Phase 3: User Story 1 - One stateless, capped call to Foundry (Priority: P1)

**Goal**: A caller makes one call that is stateless, goes only to `models.endpoint` and carries a bearer token and no key.

**Independent Test**: `uv run pytest tests/unit/test_model_transport.py tests/unit/test_model_client.py`, on the replay client and `httpx.MockTransport`.

- [ ] T009 [P] [US1] Add `timeout_seconds: float | None = None` (excluded from comparison and from matching) to `ModelRequest` in `src/agentic_investment_research/application/transport.py`, and create `src/agentic_investment_research/infrastructure/models/transport.py` with `HttpModelTransport`: a sync `httpx.Client` without redirects, `POST {models.endpoint}responses` with `Authorization: Bearer` from the `TokenSource`, the request's timeout, `TransportTimeout` and `TransportFailed` with messages that hold no address, token or body, and `httpx` and `httpcore` loggers held at WARNING (US1-AS3, US1-AS4; REQ-003, REQ-004). Test in `tests/unit/test_model_transport.py` with `httpx.MockTransport`: only the endpoint host is called, a redirect to another host is not followed and is a failure, the bearer is sent, no `api-key` or other key header is ever sent, a made-up token is in no exception, log record or `repr`, and the recorded timeout maps to `TransportTimeout`.
- [ ] T010 [US1] Add `ModelGuard` to `src/agentic_investment_research/application/model_calls.py` with the call sequence for one attempt: refuse a call with no open run before anything is sent (US5-AS8), take `max_output_tokens`, `timeout_seconds` and the model from `models.agents.<agent>` and never from the caller (REQ-016; US4-AS10), send through `ModelTransport` in a worker thread, call `classify`, build the `CallResult`, and write one record through `CallStore.record_call` with the hashes (`agent_calls.input_hash` from the body's `input`, `agent_calls.instructions_hash` from the context), the requested tool names (`agent_calls.tool_calls`), the model, `agent_calls.attempts`, the latency from the `Clock`, and the start time (REQ-011, REQ-019; US5-AS3, US5-AS5, US2-AS8). One function decides the outcome for the real and the replay client. Test in `tests/unit/test_model_guard.py` over `ReplayModelTransport` and `FakeCallStore`: a completed call is recorded once, two inputs differing by one character give different hashes, equal inputs equal hashes, a caller cannot raise a limit, no run means no request in `received`.
- [ ] T011 [US1] Create `src/agentic_investment_research/infrastructure/models/framework.py` with `FrameworkModelClient`, the `ModelClient` implementation: the framework's Responses client over an `AsyncOpenAI(base_url=models.endpoint, api_key=<placeholder>, max_retries=0, http_client=<adapter>)`, an adapter transport that drops every header, takes the deployment from `body["model"]` and passes the body to the guard, options `store=False`, `max_output_tokens` and `reasoning` from the agent's settings, declaration-only tools, the caller's schema as strict `response_format`, no continuation field, and a result taken from the guard's `CallResult` even when the SDK raises for an HTTP error (REQ-001, REQ-002, REQ-007; US1-AS1, US1-AS2, US1-AS6). Import the framework lazily. Test in `tests/unit/test_model_client.py` on the replay client with the request shape check of `contracts/recording-match.md` (five representative bodies, the asserted fields and the expected top-level field names): `store` is false, no `previous_response_id`, `conversation` or `stream`, two calls carry their own full input, the placeholder key never reaches the transport, and the client returns the guard's result when the SDK would raise.

**Checkpoint**: A call on the replay client returns a result and one record, with the right request.

---

## Phase 4: User Story 2 - Every call ends in one typed outcome (Priority: P1)

**Goal**: Every service answer becomes one of the seven outcomes with its safety outcome and categories, and no content.

**Independent Test**: `uv run pytest tests/unit/test_model_outcomes.py tests/unit/test_model_guard.py`.

- [ ] T012 [US2] TEST-FIRST: carry every outcome of `classify` through `ModelGuard` and `FrameworkModelClient` into `CallResult` and the stored row: a block has its categories, no text and one request; a filtered output returns no partial text; a refusal text is neither returned nor stored; an incomplete answer returns its partial text flagged; `failed` carries a reason from the fixed list and no body; the safety outcome and `agent_calls.safety_categories` are set; an unknown category is stored as `unknown` (REQ-011, REQ-012; US2-AS1 to US2-AS6; SC-007). Test in `tests/unit/test_model_guard.py` and `test_model_client.py` with one recording folder per outcome, asserting through the same recordings that the real path and the replay path give identical results, and that `received` holds exactly one request for each non-transient outcome.

---

## Phase 5: User Story 3 - Bounded retries that never repeat a block (Priority: P1)

**Goal**: Transient failures are retried within bounds. Nothing else is.

**Independent Test**: `uv run pytest tests/unit/test_model_retries.py`, with a recording `sleep`.

- [ ] T013 [US3] TEST-FIRST: add the attempt loop to `ModelGuard` in `src/agentic_investment_research/application/model_calls.py` (REQ-009, REQ-010; US3-AS1 to US3-AS4, US3-AS6, US3-AS7; SC-006): retry only a timeout, a lost connection, 429 and 5xx, up to `models.max_retries`, wait `models.retry_backoff_seconds` doubling each time, wait the larger of that and `Retry-After`, never past the call's deadline, give each attempt the time left as its timeout, end `failed` with the last reason when the bound or deadline is reached, send a block, filtered output, refusal, incomplete answer and other HTTP errors once, never retry `NoRecording` or `RecordingUsedUp`, and give a 401 one more attempt after the credential's cache is dropped. Test in `tests/unit/test_model_retries.py`: the sequences of the scenarios, the request count never above `max_retries + 1` for any generated sequence of failures (Hypothesis), and that the waits are exactly those expected.

---

## Phase 6: User Story 4 - Cost in the budget currency, with the monthly and per-call caps (Priority: P1)

**Goal**: Each call has an exact cost in `budget.currency`; the month's spend stops calls at the cap and warns before it.

**Independent Test**: `uv run pytest tests/unit/test_model_cost.py tests/unit/test_model_budget.py tests/unit/test_model_guard.py`.

- [ ] T014 [US4] TEST-FIRST: in `ModelGuard`, before any request, refuse a model without a price (`failed`, `no_price`) and, when `models.price_currency` differs from `budget.currency`, fetch the latest stored rate on or before the call's local date through `RateSource` (the pair as stored, else its exact inverse), refusing with `failed`, `no_rate` when there is none; after the answer compute `call_cost`, and record tokens and cost as null, never zero, when no usage was reported (REQ-013, REQ-014; US4-AS1, US4-AS4 to US4-AS6, US4-AS9). Store the price currency, the rate, its date, its source and whether it was inverted on the record (`agent_calls.cost_budget`, `agent_calls.input_tokens`, `agent_calls.output_tokens` follow `data-model.md`). Test in `tests/unit/test_model_cost.py` and `test_model_guard.py` with `FakeRates`: a later-dated rate is never used, the rate's date is recorded, an inverse rate is exact, a missing rate and a missing price send nothing and give attempts of 0, and a block with no usage adds nothing to the spend.
- [ ] T015 [US4] TEST-FIRST: in `ModelGuard`, before every attempt (also a retry), read `CallStore.month_spend` over `month_window`, return `budget_reached` with nothing sent at or above `budget.model_monthly_cap`, and at or above `budget.model_monthly_warn_at` add a warning naming the spend and the cap to `CallResult.warning` and log one event with only fields already in `logging.allowed_fields` and no amount (REQ-015; US4-AS7, US2-AS7, US3-AS5; SC-010). Test in `tests/unit/test_model_budget.py`: below, exactly at and above the warn level; exactly at and above the cap; a retry that finds the cap reached sends nothing and ends `budget_reached`; calls of the previous month are not counted; one call may pass the cap by its own cost and the next is refused.

**Checkpoint**: The guard is complete and every test above passes.

---

## Phase 7: User Story 5 - Run and call records without content (Priority: P1)

**Goal**: Runs and calls are stored in PostgreSQL with no prompt or completion, and the monthly spend and rates are read from the database.

**Independent Test**: `uv run pytest tests/integration/test_model_calls_db.py tests/unit/test_model_privacy.py`.

- [ ] T016 [US5] Add `research_runs` and `agent_calls` to `src/agentic_investment_research/infrastructure/database/tables.py`, the migration `src/agentic_investment_research/infrastructure/database/migrations/versions/0007_model_calls.py` and `src/agentic_investment_research/infrastructure/database/model_calls.py` with the `CallStore` (`open_run`, `close_run`, `record_call`, `month_spend`) and `RateSource` implementations (REQ-017, REQ-018, REQ-019; US5-AS1 to US5-AS4, US5-AS7; SC-008). Columns and checks follow `data-model.md`: `research_runs.command`, `research_runs.status`, `research_runs.settings_hash`, `research_runs.settings_version`, `research_runs.cost`, `research_runs.tokens`, and `agent_calls.outcome`, `agent_calls.safety_outcome`, `agent_calls.failure_reason`, `agent_calls.safety_categories`, `agent_calls.tool_calls`, `agent_calls.input_tokens`, `agent_calls.output_tokens`, `agent_calls.reasoning_tokens`, `agent_calls.cost_budget`, `agent_calls.attempts`, `agent_calls.fx_rate`, `agent_calls.started_at`, with the indexes. `close_run` sets the totals by summing the run's calls in SQL, the status as in research R10, and refuses a second close. `RateSource` returns the latest stored rate on or before a date for a pair or its inverse. Test in `tests/integration/test_model_calls_db.py` on the throwaway container: the migration upgrades a database that already holds earlier slices' data and repeats safely, a run opens with its settings hash and version, a failed call is stored, totals equal the sum of the calls, a call outside a run is refused by the foreign key, each check constraint refuses a bad value, the month sum ignores null costs and other months, and the rate lookup picks the right date and direction. Also a test that lists every column of both tables and fails when one that can hold free text is not on the allowed list of names, hashes and currencies.
- [ ] T017 [US5] TEST-FIRST: make a call of every outcome with a prompt, an answer, a refusal text, a tool argument, a made-up token and a made-up key that all hold seeded markers (`tests/secrets.py` pattern), then search every column of both tables, every captured log record, every trace attribute and every exception message for the markers and assert none is found (REQ-005, REQ-018; US5-AS6, US1-AS5; SC-003). Fix any leak this finds in the guard, the adapter or the transports. Test in `tests/unit/test_model_privacy.py` over the replay client and `FakeCallStore`, and in `tests/integration/test_model_calls_db.py` over the real tables.

**Checkpoint**: A run of calls is stored and read back, with nothing but numbers, names and hashes.

---

## Phase 8: User Story 6 - Replay client stands in for the real one (Priority: P1)

**Goal**: The profile chooses the client, and later tests run on recordings with no network.

**Independent Test**: `uv run pytest tests/unit/test_model_replay.py`, with the network guard on.

- [ ] T018 [US6] In `src/agentic_investment_research/interfaces/composition.py` add the factory that builds the `ModelClient`: the replay transport in the `demo` and `test` profiles, `HttpModelTransport` with the credential chain otherwise, the same `ModelGuard` and `FrameworkModelClient` over either, the `CallStore` and `RateSource` of T016. Refuse at construction `models.api: chat_completions`, an endpoint that is not the settings' Foundry address, and a missing endpoint, naming the setting (REQ-001, REQ-003, REQ-007; US6-AS1 to US6-AS3, US1-AS3; SC-005). Test in `tests/unit/test_model_replay.py` and `tests/unit/test_composition.py`: each profile gets the right transport, a call on the replay client passes the same code path and returns the recorded answer unchanged, a request with no recording fails at once with a fingerprint and `received` shows no network, and the network guard reports no attempt for any model test.

---

## Phase 9: User Story 7 - `health` acquires a token (Priority: P2)

**Goal**: `health` says whether Entra sign-in works and why not, without printing anything secret.

**Independent Test**: `uv run pytest tests/unit/test_token_check.py tests/unit/test_health.py`.

- [ ] T019 [US7] Add `TokenCheck` to `src/agentic_investment_research/infrastructure/models/credentials.py` (runs the chain in a worker thread within `models.token_check_timeout_seconds`, maps the errors to the causes of `contracts/health.md` with the texts found in T002, `unknown` otherwise) and change `foundry_check` in `src/agentic_investment_research/application/health.py` to take it and the profile: `ok` naming the credential that answered, `failed` with the cause text, `not needed` in the `demo` profile, and the unchanged `not configured` lines. An exception in this step becomes `failed` on this line only. Wire it in `composition.py` (REQ-006, REQ-022; US7-AS1 to US7-AS6; SC-004). Test in `tests/unit/test_token_check.py` and `test_health.py` with fake credentials: each cause, the answering name, none answering, a slow credential ending at the limit, no token or account detail in the line, no model request made, and the other `health` lines unchanged when this one fails.

---

## Phase 10: User Story 8 - The maintainer's one live call (Priority: P3)

**Goal**: A script makes one real call and proves that a key is refused.

**Independent Test**: `uv run pytest tests/unit/test_live_model_check.py`. The live part is T023.

- [ ] T020 [US8] Create `scripts/live_model_check.py` as in `contracts/live-check.md`: it needs `--live`, refuses when `CI` or `GITHUB_ACTIONS` is set, never opens the database, sends one made-up call through the real client path with an in-memory store, then the same body with a made-up `api-key` header, prints outcome, tokens, cost in the price currency, latency and `key access refused: yes` or `NO`, and exits 0, 1 or 2 as specified (REQ-020; US8-AS3, US8-AS4). Test in `tests/unit/test_live_model_check.py` with `httpx.MockTransport` and fake credentials: it refuses in CI and without `--live`, the output holds no marker from the token, key or prompt, and it exits 1 when the fake service accepts the made-up key.

---

## Phase 11: Polish

- [ ] T021 Update the documentation: `docs/architecture/domain-model.md` (the extra `AgentCall` and `ResearchRun` fields of `data-model.md`), `docs/guide/` with a short section on the `health` foundry line, the live check and the USD rate fact of research R7, `docs/brd/08-configuration.md` if T003 left anything out, and `docs/phases/phase-03-first-agents.md` (slice 2 status and spec link, when approved). Verify: every setting, field and command named in `spec.md` appears in one of the documents.
- [ ] T022 Run every check listed in `CLAUDE.md` (`uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`, `uv run lint-imports`, `uv run python scripts/check_broker_signatures.py`, `uv run pytest -n auto`) and the steps 1 to 5 of `quickstart.md`. Verify: all pass.
- [ ] T023 MAINTAINER ONLY (REQ-020, SC-001): run step 6 of `quickstart.md`: `health` once signed in and once signed out, and `scripts/live_model_check.py --live`. Record the outcome, without ids or names, in the completion record of `docs/phases/phase-03-first-agents.md`. Verify: the record shows `completed`, tokens and cost, `key access refused: yes`, and the two `health` lines.

---

## Dependencies & Execution Order

- T001, then T002 (nothing else depends on the framework until T008), then Foundational, then the stories in order, then Polish. T023 follows everything and is the maintainer's
- T003, T004, T005 and T006 touch different files and can run in any order. T007 needs T001 and can run beside them. T008 needs T002 and T005's recordings folder layout
- T009 needs T007 and T006. T010 needs T005 and T006. T011 needs T002, T008, T009 and T010
- T012 needs T011. T013 needs T010. T014 and T015 need T010 and T013, in that order, and T006's `month_window`
- T016 needs T004 and T006 and can run beside T012 to T015, because it is a different layer. T017 needs T012 to T016
- T018 needs T007, T009, T011 and T016. T019 needs T007 and T018's composition. T020 needs T018
- Within a story, finish each task, with its tests passing, before starting the next

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1, US1-AS2, US1-AS6 (REQ-001, REQ-002, REQ-007) | T011 | tests/unit/test_model_client.py |
| US1-AS3 (REQ-003) | T009, T018 | tests/unit/test_model_transport.py, test_composition.py |
| US1-AS4 (REQ-004) | T007, T009 | tests/unit/test_model_credentials.py, test_model_transport.py |
| US1-AS5 (REQ-005) | T017 | tests/unit/test_model_privacy.py |
| US2-AS1 to US2-AS6 (REQ-011, REQ-012) | T005, T012 | tests/unit/test_model_outcomes.py, test_model_guard.py, test_model_client.py |
| US2-AS7 | T015 | tests/unit/test_model_budget.py |
| US2-AS8 | T005, T010 | tests/unit/test_model_outcomes.py, test_model_guard.py |
| US3-AS1 to US3-AS4, US3-AS6, US3-AS7 (REQ-009, REQ-010) | T013 | tests/unit/test_model_retries.py |
| US3-AS5 | T015 | tests/unit/test_model_budget.py |
| US4-AS1 to US4-AS3 (REQ-013) | T004 | tests/unit/test_model_cost.py |
| US4-AS4 to US4-AS6, US4-AS9 (REQ-013, REQ-014) | T014, T016 | tests/unit/test_model_cost.py, test_model_guard.py, tests/integration/test_model_calls_db.py |
| US4-AS7, US4-AS8 (REQ-015) | T006, T015 | tests/unit/test_model_budget.py |
| US4-AS10 (REQ-016) | T010, T011 | tests/unit/test_model_guard.py, test_model_client.py |
| US5-AS1, US5-AS2, US5-AS4, US5-AS7 (REQ-017, REQ-019) | T016 | tests/integration/test_model_calls_db.py |
| US5-AS3 (REQ-017) | T010, T016 | tests/unit/test_model_guard.py, tests/integration/test_model_calls_db.py |
| US5-AS5 | T010 | tests/unit/test_model_guard.py |
| US5-AS6 (REQ-018) | T016, T017 | tests/unit/test_model_privacy.py, tests/integration/test_model_calls_db.py |
| US5-AS8 (REQ-019) | T010, T016 | tests/unit/test_model_guard.py, tests/integration/test_model_calls_db.py |
| US6-AS1 to US6-AS3 | T018 | tests/unit/test_model_replay.py, test_composition.py |
| US6-AS4, US6-AS5 (REQ-008) | T008 | tests/unit/test_model_replay.py |
| US7-AS1 to US7-AS6 (REQ-006) | T019 | tests/unit/test_token_check.py, test_health.py |
| US8-AS1, US8-AS2 (REQ-020) | T023 | the completion record, written by the maintainer |
| US8-AS3, US8-AS4 (REQ-020) | T020 | tests/unit/test_live_model_check.py |
| REQ-021 | T003 | tests/unit/test_settings.py, test_settings_loader.py, test_env_example.py |
| REQ-022 | T006, T019 | tests/unit/test_model_budget.py, test_health.py; verify: `uv run lint-imports` passes |
| SC-001 | T023 | the completion record |
| SC-002 | T011 | tests/unit/test_model_client.py |
| SC-003 | T017 | tests/unit/test_model_privacy.py |
| SC-004 | T019 | tests/unit/test_token_check.py |
| SC-005 | T018 | tests/unit/test_model_replay.py with the network guard |
| SC-006 | T013 | tests/unit/test_model_retries.py |
| SC-007 | T012 | tests/unit/test_model_guard.py |
| SC-008 | T016 | tests/integration/test_model_calls_db.py |
| SC-009 | T004, T014 | tests/unit/test_model_cost.py |
| SC-010 | T015 | tests/unit/test_model_budget.py |
| SC-011 | T008 | tests/unit/test_model_replay.py |

Every acceptance scenario and every REQ in spec.md appears above.
