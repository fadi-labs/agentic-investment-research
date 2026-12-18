# Research: Model client, cost and call records

Facts about Agent Framework were read from the source of the published packages on 2026-12-18 (`agent-framework-openai` 1.19.1, `agent-framework-core` 1.29.0). What the source does not settle is a spike task (R1), not a guess.

## R1. Where the replay client sits, and what Agent Framework builds

**Decision.** The seam is the Phase 1 `ModelTransport` port, which takes a deployment and the Responses request body and returns the raw status, headers and body. Agent Framework's Responses client (`OpenAIChatClient` in `agent_framework_openai`) is given a pre-built `AsyncOpenAI` through its `async_client` argument. That client's `httpx.AsyncClient` uses a small adapter transport. The adapter hands the body the framework built to the guard, which sends it through `ModelTransport`. So the replay client receives the body Foundry would receive, and the real client sends the same body.

**Why.** The constructor accepts `async_client` (checked in `_chat_client.py`), and the SDK builds the whole request below that point. The port is the one Phase 1 already made, with no place for headers or credentials (`application/transport.py`), which fits: the real transport adds the bearer token.

**Alternatives.** Build the body ourselves and skip the framework: smaller, but then replay would not receive what the framework sends, and ADR-0014 names the framework's client. Capture the body and abort before the network, then send it ourselves: simple, but slice 6 could not use the framework's tool loop on the same guard.

**Spike (first task).** On the replay client, capture the body for five representative calls (plain text, declaration-only tools, strict schema, reasoning effort, tools and schema together) and write down every field. This fixes `FRAMEWORK_OWNED_FIELDS` (R5), shows whether the instructions go in `instructions` or in `input`, and confirms that declaration-only tools return the model's tool-call request without running anything.

## R2. Async port, sync transport

**Decision.** `ModelClient.call` is `async`. The Phase 1 `ModelTransport.send` stays sync and is run with `asyncio.to_thread`. Sleeping between retries uses an injected `sleep` so tests do not wait.

**Why.** The framework and the slice 7 workflow are async. A sync port would have to call `asyncio.run`, which fails inside a running loop. The existing providers and replay clients are sync, and changing them would touch Phase 2 for nothing.

**Alternative.** A sync port with `asyncio.run` inside: breaks in slice 7.

## R3. Stateless and not stored: the framework stores by default

**Decision.** Every call sets `store=False`, passes no `previous_response_id`, `conversation` or continuation token, and sets `max_output_tokens` and `reasoning` from the agent's settings. `models.store_responses` is not read at call time (it can only be false, ADR-0014). A test on the received request pins all of it.

**Why.** `RawOpenAIChatClient.STORES_BY_DEFAULT = True` and it lists `previous_response_id`, `conversation` and `continuation_token` as service continuation options. Without an explicit `store=False` the service would keep every prompt for 30 days, against NFR-018.

## R4. One guard for every HTTP attempt

**Decision.** Budget check, retries, classification, cost and the record live in `ModelGuard` in `application`, below the framework. The OpenAI SDK's own retries are turned off (`max_retries=0`) and its timeout is set above the call's limit, so only the guard decides.

**Why.** Two retry layers would double the attempts and break the bound (T6). Below the framework, a later tool loop that makes three requests produces three calls, each capped and recorded.

**Alternative.** Wrap the framework's `get_response`: one record per framework call, but a tool loop would hide several requests behind one record and one cap check.

**One record per call.** A call is one request with its retries, so one `agent_calls` row. Attempts are counted on the row.

## R5. Recording match after a framework update

**Decision** (the point the phase file leaves to this spec): see [contracts/recording-match.md](contracts/recording-match.md). In short: whole body matched; a named list of framework-owned fields is removed on both sides; the framework version is pinned; a shape check on five representative bodies asserts what the app controls; an unlisted new field fails the replay with names only.

**Why.** It keeps what Foundry would receive intact (acceptance criterion 4), keeps recordings stable across framework updates that only add framework-owned fields, and fails loudly on anything else.

**Alternatives.** Match only on model, input, tools and schema: a new field that matters, such as `store`, would go unseen. Regenerate every recording from scenarios after each update: recordings are hand-written (`recordings.md`), so a generator would be new tooling for a rare event.

## R6. Credentials and the token check

**Decision.** `models.auth.credential_chain` entries map to `azure-identity` credentials: `azure_cli` to `AzureCliCredential`, `environment` to a `ClientCertificateCredential` built from `models.client_id`, `models.tenant_id` and `models.certificate_path`, skipped when any is unset (ADR-0019). They are joined in the configured order in a `ChainedTokenCredential`, each wrapped so the code knows which one answered. The scope is `models.auth.token_scope`. `health` runs `get_token` in a worker thread with `models.token_check_timeout_seconds`.

**Causes.** A fixed list: `not_signed_in` (run `az login`), `cli_missing`, `login_expired`, `no_access` (the scope was refused for this tenant or account), `timeout`, `not_configured`. The mapping reads the credential's error text only to choose a cause, and the text is never printed. Text that matches none gives `unknown`, with the advice to run `az login`. The spike checks the messages of `AzureCliCredential` for the first three.

**Why not `DefaultAzureCredential`.** ADR-0015.

## R7. Cost and the rate

**Decision.** `call_cost` in `domain`: `(input × input_price + output × output_price) / 1,000,000 × rate`, all `Decimal`. The Responses answer's output total already includes reasoning tokens (the SDK reports them as a detail of the output), so only the total is used. Rate: the latest stored `fx_rates` row with `base` the price currency, `quote` the budget currency and `as_of` on or before the call's local date; if only the opposite pair is stored, its inverse as an exact `Decimal` quotient; otherwise `no_rate`. The rate's `as_of` and source are stored on the call.

**Fact to watch.** Phase 2 stores rates only for the currencies it tracks, against the base currency (`fetch_rates`). USD to DKK exists only while USD is tracked. A portfolio or watchlist with no USD item would give `no_rate`. The setup guide section says so, and the live check reports which of the two it found.

**Stored precision.** `Numeric` without scale, like the existing tables, so nothing is rounded on write. Display rounds.

## R8. The month

**Decision.** `month_window(now, timezone)` returns the UTC start and end of the current calendar month in `markets.timezone`. The spend is the sum of `cost_budget` over calls with `started_at` in it. Calls with no cost add nothing.

**Why.** It matches the spec, and `Clock` gives the time, so tests freeze it (`test_clock_reads.py`).

## R9. What is logged

**Decision.** Only fields already allowed: `event`, `run_id`, `outcome`, `reason`, `attempt`, `duration_ms`. The warning at the warn level is a log event with no amount; the amounts are in the returned `CallResult.warning`. Slice 7 adds the agent, model, token and cost fields (phase file, slice 7 criterion 5).

**Why.** Adding fields to the allow-list is slice 7's documented work; doing it here would split one change across two specs.

## R10. Run lifecycle without a command

**Decision.** `ResearchRun` rows are opened and closed by `open_run` and `close_run` on the same store. No command calls them yet. They are tested directly, and slice 7's workflow and Phase 5's `run` will call them. The status on close is `failed` when the caller says the run failed, else `budget_reached` when any call ended that way, else `completed`.

## R11. Dependencies

**Decision.** Add `agent-framework-openai==1.19.1` and `azure-identity==1.27.1` to `pyproject.toml`, pinned like the others; `uv.lock` pins the rest by hash. They are imported only under `infrastructure/models/`, and lazily, because importing the framework is slow and `health` and the other commands should not pay for it.

**Check.** `lint-imports` already forbids `agent_framework`, `azure`, `openai` and `httpx` in `domain` and `application`, and allows `infrastructure` only through `interfaces/composition.py`.
