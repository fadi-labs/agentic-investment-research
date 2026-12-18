# Feature Specification: Model client, cost and call records

**Feature Branch**: `feat/spec-023-model-client-call-records`

**Created**: 2026-12-18

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 3, slice 2 in `docs/phases/phase-03-first-agents.md` | **BRD**: FR-049, FR-098 (app part), FR-048 (detecting a block), FR-093 (token check), NFR-001, NFR-004, NFR-016, NFR-018, NFR-019, NFR-020, NFR-041, NFR-082 | **ADRs**: ADR-0014, ADR-0015, ADR-0019

**Input**: User description: "Phase 3, slice 2 "Model client, cost and call records" from docs/phases/phase-03-first-agents.md. Add a Foundry Responses API client through Microsoft Agent Framework with an Entra ID credential chain, stateless and with responses not stored, replaceable by the Phase 1 replay client. Give every call a typed outcome including guardrail blocks, filtered outputs and refusals, bounded retries that never repeat a block, per-call cost in the budget currency, and the monthly and per-call caps. Store ResearchRun and AgentCall records without content, and make health acquire a token. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-049, FR-098, FR-048, FR-093, NFR-001, NFR-004, NFR-016, NFR-018, NFR-019, NFR-020, NFR-041, ADR-0014, ADR-0015."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: cost arithmetic and currency conversion, the monthly cap check, the outcome classification (blocks, filtered outputs, refusals), the retry rules, and keeping prompts, completions, tokens and keys out of storage, logs and errors. Every test runs on the Phase 1 replay client and a throwaway database, with no network and no Azure sign-in. The only live steps are the maintainer's: one hand-made call and the real token check (US 7), recorded in the completion record.

## User Scenarios & Testing *(mandatory)*

The user is the maintainer. No new user command exists in this slice (phase file, Roadmap notes): later slices call the client from agents, and the maintainer sees it through `health`, tests and one hand-run script. Terms:

- A **call** is one request to a model deployment and the answer to it, including its retries.
- The **client** is the code that makes calls. The **real client** talks to Foundry. The **replay client** (Phase 1) answers from recordings. A caller cannot tell them apart.
- A call ends in exactly one **outcome**: `completed`, `blocked_input`, `filtered_output`, `refused`, `incomplete`, `failed` or `budget_reached`.
- The **guardrail** is the deployment's content filter and prompt-attack policy (ADR-0012). Its answer is the **safety outcome**: `passed`, `annotated`, `blocked_input` or `filtered_output`, with the **categories** it names.
- **Spend** is the sum of the recorded cost of the month's calls, in `budget.currency`.
- A **run** (`ResearchRun`) is a group of calls made for one command. A call record (`AgentCall`) belongs to one run.

### User Story 1 - One stateless, capped call to Foundry (Priority: P1)

A caller gives the client an agent name, a deployment, the full input, optional tools and an optional output schema. The client calls the Responses API on the configured endpoint and returns the answer with its typed outcome, tokens and cost.

**Why this priority**: It is the slice's deliverable (FR-049). Slices 6 and 7 build the agents on it.

**Independent Test**: Run calls on the replay client with recorded answers and inspect the requests it received.

**Acceptance Scenarios**:

1. **Given** a call with input, tools and a strict schema, **When** it is made, **Then** the request holds the whole input every time, the tools and schema as given, `store` set to false, the model, `max_output_tokens` and `reasoning_effort` from `models.agents.<agent>`, and no `previous_response_id` and no conversation.
2. **Given** two calls in a row for the same agent, **When** the second is made, **Then** it carries its own full input and nothing from the first answer unless the caller put it in the input.
3. **Given** `models.endpoint` is not the Foundry resource address form allowed by the settings, or a response redirects to another host, **When** a call is made, **Then** no request is sent to any other address.
4. **Given** the real client, **When** a request is built, **Then** it carries a bearer token and no API key, and the key header is never sent.
5. **Given** a call, **When** its logs, traces, errors and records are read, **Then** they hold no prompt, completion, token, key or tool argument.
6. **Given** the replay client, **When** a call is made with it, **Then** the recording is matched on the request exactly as Foundry would receive it, including tools and schema (see Recording match, below).

---

### User Story 2 - Every call ends in one typed outcome (Priority: P1)

Whatever the service does, the caller gets one of the seven outcomes and, for a block, the guardrail categories, never the content.

**Why this priority**: FR-048 needs the block detected and never hidden. Slice 7 turns outcomes into item results.

**Independent Test**: One recording per outcome, including a recorded guardrail block (HTTP 400 `content_filter`) and a filtered output (HTTP 200, status `incomplete`, reason `content_filter`, recordings.md).

**Acceptance Scenarios**:

1. **Given** a normal answer, **When** the call ends, **Then** the outcome is `completed`, the safety outcome is `passed` (or `annotated` when the guardrail returned annotations without blocking), and the output text is returned.
2. **Given** HTTP 400 with code `content_filter`, **When** the call ends, **Then** the outcome is `blocked_input`, the safety outcome is `blocked_input`, the categories are those the answer names (such as `jailbreak` or `indirect_attack`), no retry happened, and no content comes back.
3. **Given** a 200 answer cut by the guardrail, **When** the call ends, **Then** the outcome is `filtered_output`, with its categories, no retry and no partial text returned.
4. **Given** an answer holding a refusal, **When** the call ends, **Then** the outcome is `refused`. The refusal text is not stored or logged.
5. **Given** an answer with status `incomplete` and reason `max_output_tokens`, **When** the call ends, **Then** the outcome is `incomplete` and any partial text is returned flagged as incomplete, never as completed.
6. **Given** a timeout, HTTP 429 or 5xx that outlasts the retries, an HTTP error that is not a block, a sign-in or permission refusal, or an answer that cannot be read, **When** the call ends, **Then** the outcome is `failed` with a reason from a fixed list (`timeout`, `rate_limit`, `service_error`, `sign_in`, `permission`, `bad_request`, `unreadable_answer`, `no_rate`, `no_price`, `unreachable`, `redirected`), and no content.
7. **Given** the month's spend is at or above the cap, **When** a call is requested, **Then** the outcome is `budget_reached` and no request is sent.
8. **Given** any recorded answer in this list, **When** the outcome is decided, **Then** it is decided by one function that the real client and the replay client both use.

---

### User Story 3 - Bounded retries that never repeat a block (Priority: P1)

A transient failure is retried a limited number of times. A block, refusal or incomplete answer is never retried.

**Why this priority**: NFR-020, T6 (runaway cost) and FR-048.

**Independent Test**: Recorded sequences of failures followed by a success, and recorded blocks, with the replay client's `received` list showing how many requests were sent.

**Acceptance Scenarios**:

1. **Given** a timeout, then HTTP 429, then a good answer, **When** the call is made with at least two retries allowed, **Then** it ends `completed` after three requests.
2. **Given** HTTP 429 with a `Retry-After` shorter than the call's remaining time, **When** the client waits, **Then** it waits that long (never less than the backoff), and never past the call's timeout.
3. **Given** `models.max_retries` of 2 and four failures in a row, **When** the call is made, **Then** exactly three requests are sent and the outcome is `failed` with the last reason.
4. **Given** a recorded block, filtered output, refusal, incomplete answer, HTTP 400, 401 or 403, **When** the call is made, **Then** exactly one request is sent.
5. **Given** a retry is due and the monthly spend now reaches the cap, **When** the client prepares the retry, **Then** it sends nothing and the outcome is `budget_reached`.
6. **Given** a call with `timeout_seconds` of 60, **When** attempts and waits add up, **Then** the call as a whole ends within that time, with outcome `failed`, reason `timeout`.
7. **Given** a recording is missing or used up, **When** the replay client raises its error, **Then** the client does not retry it (it is not a transient failure, recordings.md).

---

### User Story 4 - Cost in the budget currency, with the monthly and per-call caps (Priority: P1)

Each call has a cost computed in code from the reported tokens and the configured prices, converted to the budget currency with a stored rate. Before each call the month's spend is checked against the cap.

**Why this priority**: NFR-001 and NFR-004. Models produce no numbers; money is deterministic code (CLAUDE.md rule 2).

**Independent Test**: Seeded calls and rates in a throwaway database, and recorded usage figures with known results.

**Acceptance Scenarios**:

1. **Given** a recorded answer with 12,000 input and 3,000 output tokens, `gpt-5-mini` at 0.25 and 2.00 USD per million, and a stored rate of 7 DKK per USD, **When** the call ends, **Then** the cost is `(12,000 × 0.25 + 3,000 × 2.00) / 1,000,000 × 7` DKK, computed with `Decimal`, and stored with the rate and its date.
2. **Given** an answer that reports reasoning tokens, **When** the cost is computed, **Then** they are counted as output tokens once (the reported output total already includes them), and never twice.
3. **Given** `price_currency` equals `budget.currency`, **When** the cost is computed, **Then** no rate is needed and the factor is exactly 1.
4. **Given** the currencies differ, **When** a call is requested, **Then** the client uses the latest stored daily rate on or before the call's date, and records which date that was.
5. **Given** the currencies differ and no rate is stored at all, **When** a call is requested, **Then** no request is sent, the outcome is `failed` with reason `no_rate`, and the cost is never recorded as zero. Giving a rate later allows the call.
6. **Given** a model without a price in `models.prices_per_million_tokens`, **When** a call is requested, **Then** no request is sent and the outcome is `failed` with reason `no_price`.
7. **Given** the month's spend is below `budget.model_monthly_warn_at`, **When** a call is made, **Then** no warning is given. **Given** it is at or above the warn level and below the cap, **Then** the call is made and a warning is logged and returned with the result. The result names the spend and the cap; the log line carries only fields already on `logging.allowed_fields`, because the cost fields come with slice 7. **Given** it is at or above `model_monthly_cap`, **Then** no call is made (US 2, scenario 7).
8. **Given** calls in two different months, **When** the spend is read, **Then** only the current month's calls count, with the month taken in `markets.timezone`.
9. **Given** a call that reports no usage (a timeout, a block, an HTTP error), **When** it is recorded, **Then** its tokens and cost are stored as unavailable, not as zero, and it adds nothing to the spend.
10. **Given** a call's `max_output_tokens`, **When** the request is built, **Then** it is the value of `models.agents.<agent>`, and no call can ask for more. The call's `timeout_seconds` is also that agent's. `max_tool_calls` is stored with the agent's settings but enforced by the agent loop (slice 6), because only it can count tool calls.

---

### User Story 5 - Run and call records without content (Priority: P1)

Each call is stored in `AgentCall` and belongs to a `ResearchRun`. The run stores the settings hash and version. Nothing stored holds a prompt or a completion.

**Why this priority**: NFR-041 (tokens, cost, failures persisted per run), NFR-082 and the monthly spend check.

**Independent Test**: Make calls whose prompts and answers hold a seeded marker text, then search every table and log line for it.

**Acceptance Scenarios**:

1. **Given** a new database, **When** the migration runs, **Then** the tables for `ResearchRun` and `AgentCall` exist, and the migration can be applied to a database that already holds the earlier slices' data.
2. **Given** a run is opened for the command `run`, `allocate` or `sell-check`, **When** it is opened, **Then** it stores the command, the start time, the status `running`, the effective settings hash and the settings version.
3. **Given** a call ends, **When** it is stored, **Then** the `AgentCall` holds the run, agent, agent version, instructions hash, model, schema version, input hash, tool calls the model asked for (names and count only, with no arguments or results; whether a tool succeeded is known only to the agent loop, slice 6), input, output and reasoning tokens, cost in the budget currency, the price currency, the rate and its date, the attempts made, latency, the outcome, the failure reason, the safety outcome, the categories and the time.
4. **Given** the run ends, **When** it is closed, **Then** it stores the finish time, its status (`completed`, `failed`, or `budget_reached` when any call ended that way), the total tokens and the total cost, each equal to the sum of its calls.
5. **Given** the same instructions and the same input, **When** hashes are computed, **Then** they are equal, and a one-character change makes them differ. The hashes are one-way: the content cannot be read from them.
6. **Given** a call whose prompt and answer hold a seeded marker, **When** every table, log line, trace attribute and error message is searched, **Then** the marker is nowhere.
7. **Given** a call fails, **When** the record is written, **Then** it still stores the outcome, reason and attempts, so a failure is never missing from the run.
8. **Given** a call is made with no open run, **When** it is requested, **Then** the client refuses it, because every call must belong to a run.

---

### User Story 6 - Replay client stands in for the real one (Priority: P1)

Every later test runs without a network. The replay client can replace the real client, and the request it receives is the request Foundry would receive.

**Why this priority**: NFR-050 and ADR-0010. Layers 1 and the end-to-end test depend on it.

**Independent Test**: Run each story above on the replay client, and run the network guard.

**Acceptance Scenarios**:

1. **Given** the demo or test profile, **When** a client is built, **Then** it is the replay client, with no sign-in and no network.
2. **Given** a recording for the request, **When** a call is made, **Then** the recorded answer is returned unchanged and the same outcome, safety and cost code runs as for the real client.
3. **Given** no recording matches, **When** a call is made, **Then** it fails at once with the fingerprint and never reaches the network (recordings.md).
4. **Given** a framework update changes the request body (Recording match, below), **When** the tests run, **Then** only the shape check and, at most, one list in code change; no recording file has to be rewritten unless the app's own request changed.
5. **Given** a request holds a field that the app does not set and the framework-owned list does not name, **When** it is sent to the replay client, **Then** the call fails as "no recording" and the failure lists the field names that differ, never their values.

---

### User Story 7 - `health` acquires a token (Priority: P2)

`health` shows whether sign-in to Foundry works, without printing the token and without calling a model.

**Why this priority**: FR-093 and ADR-0015. It tells the maintainer to run `az login` before a call fails.

**Independent Test**: Unit tests with a fake credential chain for each outcome. The maintainer runs the real `health` (it uses the database, so only the maintainer runs it) and records the result.

**Acceptance Scenarios**:

1. **Given** a chain that returns a token, **When** `health` runs, **Then** the `foundry` line says `ok`, names which credential in the chain answered (`environment` or `azure_cli`), and prints no token, expiry or claim.
2. **Given** no credential in `models.auth.credential_chain` can give a token, **When** `health` runs, **Then** the line says `failed` and names the likely cause: not signed in (run `az login`), the Azure CLI is not installed, the login has expired, or the tenant has no access to the scope.
3. **Given** the endpoint or the chain is not configured, **When** `health` runs, **Then** the line says `not configured` and names the missing setting or variable, as it does today.
4. **Given** the demo or test profile with recorded responses, **When** `health` runs, **Then** no token is requested and the line says so.
5. **Given** `health` runs, **When** it acquires a token, **Then** it sends no request to a model and the other lines still show their results if the Foundry step fails (each section has its own failure boundary).
6. **Given** the token step takes longer than a short limit, **When** `health` waits, **Then** it ends with `failed`, cause `timeout`, within that limit.

---

### User Story 8 - The maintainer's one live call (Priority: P3)

The maintainer makes one call by hand to the real deployment, and sees that the request is accepted and that a key is refused.

**Why this priority**: It is the only proof against the real service (acceptance criterion 10). It needs slice 1's setup and costs a fraction of a cent.

**Independent Test**: The maintainer runs the script and writes the outcome, without ids or names, in the completion record.

**Acceptance Scenarios**:

1. **Given** the setup of slice 1 has run and `az login` is done, **When** the maintainer runs the live check script, **Then** one call with a made-up, content-free prompt returns outcome `completed` with tokens and cost shown, and the response is not stored on the service.
2. **Given** the same request with a made-up API key in the key header, **When** the script sends it, **Then** the service refuses it, and the script says key access is off.
3. **Given** the script runs in CI or in a test, **When** it starts, **Then** it refuses to run (maintainer only, as for the setup and `scripts/smoke_providers.py`).
4. **Given** the script prints its result, **When** it is read, **Then** it holds no token, key, prompt or completion.

---

### Recording match

Recordings match on the whole request body (`recordings.md`), and the framework builds that body. This spec decides how a framework update can change the body without every recording being rewritten:

- The framework version is pinned in `uv.lock`. An update is a deliberate change, never silent.
- Every recording keeps the full body, so what the replay client receives is what Foundry would receive.
- The match ignores a short, named list of **framework-owned fields** in code: fields the framework adds that the app does not control and that carry no meaning for the answer. Everything else must be equal. A new field that is not on the list changes the fingerprint and fails the replay, listing the field names (never values).
- A **request shape check** builds the body for a fixed set of representative calls (plain text, tools, strict schema, reasoning effort) and asserts what the app must control: model, input, tools, schema, `store: false`, `max_output_tokens`, no `previous_response_id`, no conversation. A framework update that changes the body shows up here first, in one place.
- After an update, the maintainer reads the shape check's difference, adds a harmless new field to the list, or fixes the app. Recordings change only when the app's own request changes. The format file `recordings.md` documents the list.

### Edge Cases

- The month changes between the spend check and the end of a long call: the call is counted in the month of its start.
- Spend is checked before each call, so one call may pass the cap by at most its own cost, because the input size is not known before sending. The cap then blocks every later call. Azure's budget alert (slice 1, NFR-005) is the second line.
- A timed-out call may have been billed without a usage report. Its cost is unknown and is not counted; this is a stated limit (Assumptions).
- A cached-input discount, a batch price or a priority tier is not in the settings: all input tokens are priced at the input price.
- The rate is old (a weekend, a provider outage): the latest stored one is used and its date is recorded, so the age can be read. A rate for a later date than the call is never used.
- Two calls end at once and both pass the cap check: calls in one run are sequential, so this does not arise within a run; two runs at once may overshoot by one call each, and later calls are refused.
- An answer with both a refusal and output text: the refusal wins (`refused`).
- A guardrail names a category the app does not know: it is kept as the service's name, with only letters, digits and underscores allowed, and anything else is stored as `unknown`.
- A 400 that is not a content-filter error, such as a bad schema, is `failed` with `bad_request`, never a block, and is not retried.
- A token expires during a call: the chain returns a fresh token on the next attempt; a 401 is `failed` with `sign_in` after one new token attempt, not a loop.
- An answer with no usage: tokens and cost are unavailable, and the record says so.
- `models.api` set to `chat_completions`: out of scope for this slice; the client refuses it at start-up and says so (ADR-0014 keeps it as a fallback only).
- Output that is not valid JSON, or does not match the schema, is not the client's concern: the client returns the text and slice 6 validates it.
- Several `ResearchRun`s may exist in a day (domain model); a run never ended (the app stopped) stays `running` and its calls still count in the spend.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (FR-049, ADR-0014): The client MUST call the Responses API on `models.endpoint` through Microsoft Agent Framework's Responses client, send the full input on every call, use no `previous_response_id` and no conversation object, and set `store` to false. `models.api` set to anything else MUST be refused at start-up.
- **REQ-002** (FR-049): The client MUST pass tools and an output schema as given by the caller, in strict mode, and MUST NOT validate the model's output content (slice 6 does).
- **REQ-003** (NFR-016): No request MAY go to any address other than `models.endpoint`, including by redirect. A different endpoint MUST be refused at start-up.
- **REQ-004** (FR-098, ADR-0015, ADR-0019): Tokens MUST come from a credential chain built from `models.auth.credential_chain`, in that order, for the scope `models.auth.token_scope`. The client MUST NOT send or accept an API key, and `models.auth.mode: api_key` MUST stay refused.
- **REQ-005** (FR-098, NFR-019): No token, key, prompt, completion or tool argument MAY appear in a log, a trace, an error message, a record or a test output.
- **REQ-006** (FR-093, ADR-0015): `health` MUST acquire a token through the same chain, report whether it worked and name the likely cause of a failure, MUST NOT print the token or its details, MUST NOT call a model, and MUST NOT request a token in a profile that uses recordings.
- **REQ-007** (NFR-050 supporting, ADR-0010): The Phase 1 replay client MUST be able to replace the real client with no change in the caller, and MUST receive the request that Foundry would receive, including tools and schema.
- **REQ-008** (supporting, `recordings.md`): Recording match MUST follow the Recording match decision above: whole body, a named list of framework-owned fields ignored, the framework version pinned, a request shape check, and a field-name-only message on a difference.
- **REQ-009** (NFR-020): Every call MUST have a timeout from `models.agents.<agent>.timeout_seconds` for the call as a whole, and retries bounded by `models.max_retries` with backoff of `models.retry_backoff_seconds`, doubling each time. A wait that would end past the timeout is not made, and the call ends `failed` with reason `timeout`.
- **REQ-010** (NFR-020, FR-048): Only a timeout, a lost connection, HTTP 429 and HTTP 5xx MAY be retried. A block, filtered output, refusal, incomplete answer and any other HTTP error MUST NOT be retried, and `guardrails.retry_on_block` stays false.
- **REQ-011** (FR-048, FR-049): Every call MUST end in exactly one outcome of `completed`, `blocked_input`, `filtered_output`, `refused`, `incomplete`, `failed` or `budget_reached`, decided by one function used by the real and the replay client.
- **REQ-012** (FR-048, ADR-0012): A block or a filtered output MUST carry the guardrail's categories (and no content), and MUST set the safety outcome. An annotation without a block MUST set `annotated`.
- **REQ-013** (NFR-001, ADR-0005): The cost of a call MUST be computed in code with `Decimal` from the reported input and output tokens (reasoning tokens inside the output total, never twice) and `models.prices_per_million_tokens`, then converted to `budget.currency` with a stored daily rate when `models.price_currency` differs.
- **REQ-014** (NFR-001): With no stored rate or no price, no call MAY be made and the cost MUST NOT be recorded as zero. The outcome MUST be `failed` with reason `no_rate` or `no_price`.
- **REQ-015** (NFR-001, NFR-004): Before every attempt, the client MUST compare the current month's recorded spend with `budget.model_monthly_cap` and, at or above it, send nothing and end with `budget_reached`. At or above `budget.model_monthly_warn_at` it MUST log a warning and return one that names the spend and the cap.
- **REQ-016** (NFR-004): Per-call limits (`max_output_tokens`, `timeout_seconds`) MUST come from `models.agents.<agent>`; no caller MAY raise them.
- **REQ-017** (NFR-041, NFR-082): A migration MUST add `ResearchRun` and `AgentCall` as in `docs/architecture/domain-model.md`, plus the fields of User Story 5. A run MUST store its command, status, times, totals, effective settings hash and settings version.
- **REQ-018** (NFR-041, NFR-018): `AgentCall` MUST store hashes, counts, names and numbers only; a prompt, completion, refusal text, tool argument or tool result MUST NOT be stored anywhere.
- **REQ-019** (NFR-041): A call that fails MUST still be recorded with its outcome, reason and attempts. A call outside a run MUST be refused.
- **REQ-020** (FR-098, ADR-0015): A live check script MUST make one call by hand, confirm the request is accepted and that a made-up key is refused, and MUST refuse to run in CI.
- **REQ-021** (supporting, CLAUDE.md rule 4): The settings this slice adds (`models.max_retries`, `models.retry_backoff_seconds`, the token-check time limit) MUST be documented in `docs/brd/08-configuration.md`, validated at start-up, and carry no hard-coded business value.
- **REQ-022** (supporting): The client MUST sit behind a port in `application` so that agents depend on the port and not on the framework, and each section of its work (token, request, outcome, cost, record) MUST report its own failure without hiding another's.

### Key Entities *(include if feature involves data)*

- **ResearchRun**: id, command (`run`, `allocate`, `sell-check`), status, period from and to, gaps, started and finished times, total cost, total tokens, settings hash and settings version. Period and gaps are filled by later phases; this slice stores them empty.
- **AgentCall**: run, agent, agent version, instructions hash, model, schema version, input hash, tool calls the model asked for (names, count), input, output and reasoning tokens, cost in the budget currency, price currency, rate and rate date, attempts, latency, outcome, failure reason, safety outcome, safety categories, started time.
- **ModelOutcome**: the seven outcomes, with the failure reasons and the safety outcome.
- **Call cost**: the exact `Decimal` cost, its currencies, the rate and the rate's date.
- **Monthly spend**: the sum of recorded call costs for the current month in `markets.timezone`, compared with the cap and the warn level.

## Non-goals *(mandatory)*

- Agents, instructions and output schemas (slices 6 and 7), and checking the model's output content.
- Tools themselves (slice 5), and the agent loop that counts tool calls against `max_tool_calls` (slice 6).
- Spans for agent calls and the extended log fields (slice 7).
- The rules-only report at the cap (Phase 5). This slice only returns `budget_reached`.
- Prompt caching, response caching and batch or priority pricing (E1).
- Streaming answers, Chat Completions, any model endpoint other than Foundry, and any API-key sign-in.
- A container identity or certificate (ADR-0019).
- The live evaluation judge and `evals live` (slice 9), and the monthly live-run count.
- A new user command for research (`run`, `allocate` and `sell-check` stay stubs).
- Counting the maintainer's hand-made live call in the monthly spend.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: The client sees whatever the caller sends, so it stores and logs none of it: only hashes, counts, names and numbers. Tokens and keys never appear in a record, log, trace or error. Tests use synthetic prompts with a seeded marker. No recording holds a credential (`recordings.md`).
- **Sent to models**: This slice sends no data of its own. What a caller sends is limited by the allowlist of `docs/brd/09-data-sent-to-models.md`, which slice 5 puts in front of every prompt. The live check script sends a made-up sentence.
- **Provenance**: Each call stores its start time, the price currency, the rate and the rate's date, and the settings hash and version of its run. Prices come from the settings of that run.
- **Settings**: Used: `models.endpoint`, `models.api`, `models.store_responses`, `models.auth.*`, `models.agents.*`, `models.prices_per_million_tokens`, `models.price_currency`, `budget.currency`, `budget.model_monthly_cap`, `budget.model_monthly_warn_at`, `budget.on_cap_reached`, `guardrails.retry_on_block`, `markets.timezone`. Added: `models.max_retries` (whole number 0 to 10, default 2), `models.retry_backoff_seconds` (default 2) and `models.token_check_timeout_seconds` (default 10), with the settings version raised from 14 to 15 and `brd/08` updated.
- **Running cost**: The slice itself costs nothing in CI. The live check costs a fraction of a cent. Later calls are capped at `budget.model_monthly_cap` (default 50 DKK) and the Azure budget alert of slice 1.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: The maintainer's one live call is accepted and ends `completed`, with tokens and cost shown, and a request with a made-up key is refused. The result is in the completion record. (AC 10)
- **SC-002**: Every recorded request built by the client has `store` false, no `previous_response_id` and no conversation, and none reaches an address other than `models.endpoint`: 100% of captured requests in the tests. (AC 1)
- **SC-003**: No token, key, prompt or completion marker is found in any table, log line, trace attribute or error after calls of every outcome. (AC 2, 7)
- **SC-004**: `health` reports `ok` when a token can be acquired and `failed` with a named cause when not, and prints no token, in all of the test cases. (AC 3)
- **SC-005**: Every later test can run on the replay client without a network; the network guard reports no attempt. (AC 4)
- **SC-006**: After any sequence of failures, the number of requests sent never exceeds `models.max_retries + 1`, and a block, filtered output, refusal or incomplete answer is sent exactly once. (AC 5)
- **SC-007**: Each recorded answer in the test set maps to exactly one of the seven outcomes, and every block carries its categories and no content. (AC 6)
- **SC-008**: After the migration, each call and each run is stored with the fields above; a run's totals equal the sum of its calls. (AC 7)
- **SC-009**: A worked example (12,000 input, 3,000 output tokens, 7 DKK per USD) gives the exact cost in the stored record; a missing rate or price records no cost and makes no call. (AC 8)
- **SC-010**: At or above the cap, zero requests are sent; at or above the warn level, a warning is logged and returned; below it, none. (AC 9)
- **SC-011**: A framework update changes at most the shape check and one list in code, with no recording rewritten, and an unknown new field fails with names only. (Settled in "To settle in the spec")

## Assumptions

- The framework's Responses client can use a custom HTTP transport, so the replay client can sit below it and receive the real body. If it cannot, the plan states how the same guarantee is kept; the guarantee itself does not change.
- The Responses API's output token total already includes reasoning tokens (shown in a separate detail). If a recorded answer reports them separately, the same rule applies: counted once, as output.
- FX rates for the price currency and the budget currency (USD to DKK) are already stored daily by Phase 2 (spec 012). This slice only reads them; it never fetches a rate.
- A call with no usage report is not counted, because the service bills reported usage. A timed-out request that was billed without a report is a known gap, limited by the Azure budget alert.
- All input tokens are priced at the input price; discounts for cached input are not modelled (E1).
- The month is the calendar month in `markets.timezone`, and a call counts in the month of its start.
- The maintainer's live check records no row in the database (no run command fits it), so its cost is not in the spend. It is a fraction of a cent.
- Warning at the warn level is a log line and a field in the result. Nothing is sent by e-mail or shown by a new command; later slices show it.
- `models.max_retries` of 2, backoff of 2 seconds and a token-check limit of 10 seconds are defaults to confirm in review. The values are settings, so they can change without code.
- Slice 1 (Foundry setup, spec 022) is merged and was run by the maintainer on 2026-12-18. It is needed only for the live check. Everything else runs on recordings.
- Key access is off after the setup's second deployment (ADR-0020), so the live check's made-up key is expected to be refused. A refusal is the pass; an accepted key is a failure the script reports.
