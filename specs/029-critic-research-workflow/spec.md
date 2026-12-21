# Feature Specification: Critic loop and research workflow

**Feature Branch**: `feat/spec-029-critic-research-workflow`

**Created**: 2026-12-21

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 3, slice 7 in `docs/phases/phase-03-first-agents.md` | **BRD**: FR-042, FR-044, FR-048 (item outcome), NFR-010, NFR-040, NFR-041, NFR-054 (skeleton), threats T1 and T14 | **ADRs**: ADR-0004, ADR-0012; also ADR-0010 (layer-1 tests) and ADR-0021 (agents are own loops over the framework client)

**Input**: User description: "Phase 3, slice 7 "Critic loop and research workflow" from docs/phases/phase-03-first-agents.md. Add the critic agent with its strict CritiqueResult schema and an Agent Framework workflow that runs research then critic with at most policy.max_critic_rounds send-backs. Turn blocks, filtered outputs, rejections and the budget cap into typed item results that keep the deterministic facts and source links. Add nested spans for workflow steps, agent calls and tool calls with an extended field allow-list, and a first end-to-end test from import through policy rules to research and critic on recorded data. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-042, FR-044, FR-048, NFR-010, NFR-040, NFR-041, NFR-054, ADR-0004, ADR-0012."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: the rule that decides what follows a verdict (accept, send back, end), the limit of send-backs, the end states for a block, a filtered output, a rejection and the budget cap, the facts and links kept on every end state, the extended field allow-list, and the seeded sensitive values in every captured prompt, log line and span. Unit tests run on recorded responses and slice 2's replay client, with no network and no live model. The end-to-end test needs a throwaway PostgreSQL container (NFR-055) and runs in `tests/integration`, which CI runs on every push.

## User Scenarios & Testing *(mandatory)*

The user is the maintainer, who also runs the installation. No new user command exists in this slice (phase file, Non-goals): the research and critic workflow is shown by tests and, later, by `evals live` (ADR-0010) and the `run` command (Phase 5). Terms from specs 004, 012, 013, 021, 023, 024, 025, 026 and 027 keep their meaning: **instrument**, **evidence item**, **as-of**, **tool**, **tool result**, **document**, **allowlist**, **source reference**, **outcome** (`completed`, `blocked_input`, `filtered_output`, `refused`, `incomplete`, `failed`, `budget_reached`), **trigger**, **research result**, **claim**, **tool evidence**, **Insufficient evidence**, **Blocked**. New here:

- A **critique** is the critic agent's output as `CritiqueResult` in `docs/architecture/agents.md`: a `verdict` of `accept`, `revise` or `reject`, and `issues[]`, each with a `type` (`unsupported_claim`, `overconfidence`, `missing_bear_case`, `stale_data` or `other`) and a `detail`, with a `schema_version`.
- A **round** is one critic review of one research result. A **send-back** is a `revise` verdict that makes the research agent run again on the same item with the critic's issues. The first review is round 1; the first send-back leads to round 2.
- An **item** is one trigger and its instrument, taken through research and critic as one unit. A **workflow run** is one pass over a list of items, in the order given.
- An **item result** is the typed end of an item. It is exactly one of: **Accepted** (a research result that passed all checks and the critic, with the critique), **Insufficient evidence** (with a reason) or **Blocked** ("Blocked by safety filter").
- **Item facts** are the deterministic values the app can show for an item without a model: the trigger's rule and values, the instrument's public identity and the stored figures for it, each with its as-of. **Source links** are the source references of the stored filings, announcements and news for the instrument. Both come from stored data and code, never from a model.
- A **step** is one named part of a workflow run: an item, then within it the research step, the critic step or a send-back.

### User Story 1 - Research, then the critic, ends in an accepted result (Priority: P1)

For one item, the workflow runs the research agent. If research ends with a valid result, the critic reviews it. A verdict of `accept` ends the item as Accepted, with the research result, the critique and the facts and links.

**Why this priority**: This is the slice's deliverable (FR-042). Every other story protects or measures it.

**Independent Test**: Run the workflow on a recorded normal case where research returns a valid result and the critic returns `accept`, and read the item result.

**Acceptance Scenarios**:

1. **Given** one item and recorded answers for both agents, **When** the workflow runs, **Then** the research agent runs first, the critic runs only on a research result that passed every check of spec 027, and the item ends Accepted with the research result, the critique, the number of rounds and the call metadata of both agents.
2. **Given** research ends as Insufficient evidence or Blocked, **When** the workflow moves on, **Then** the critic is not called, and the item ends with research's own end and reason.
3. **Given** the same recorded case run twice, **When** the item results are compared, **Then** they are equal and no live model is called.
4. **Given** several items, **When** the workflow runs, **Then** the items are handled in the order given, each with no state from another, and one result per item is returned, in the same order.
5. **Given** an Accepted item, **When** its result is read, **Then** it holds the item facts and source links, so a reader sees what the model did not produce next to what it did.

---

### User Story 2 - The critic is strict, sees only the result and its cited evidence, and flags seeded faults (Priority: P1)

The critic has its own versioned instructions and a strict `CritiqueResult` schema. It sees the research result and the evidence that result cited, and nothing else. It has no tools.

**Why this priority**: FR-042 and FR-044. A critic that can browse, or that sees the portfolio, widens the attack and privacy surface for no gain.

**Independent Test**: Run recorded critic answers for a seeded unsupported claim, overconfidence, a missing bear case and stale data, plus an invalid answer, and assert the stage's reaction to each.

**Acceptance Scenarios**:

1. **Given** a research result, **When** the critic is called, **Then** the call goes through slice 2's client with the critic's versioned instructions, the strict `CritiqueResult` schema as the output format, no tools, and the limits of `models.agents.critic`.
2. **Given** a research result with claims, **When** the critic's input is built, **Then** it holds the result and, for each source the claims cite, the evidence that tools returned for it in the research call (reference, as-of, marks such as stale or missing, and values), with any document text only as a marked, escaped document. It holds no uncited evidence, no portfolio data and no account data.
3. **Given** a recorded critique that flags an unsupported claim, **When** the stage acts on it, **Then** the verdict and the issue type `unsupported_claim` are read from the validated critique and drive the next step by the rules of User Story 3.
4. **Given** recorded critiques for overconfidence, a missing bear case and stale data, **When** the stage acts on each, **Then** the issue types `overconfidence`, `missing_bear_case` and `stale_data` are carried to the item result and, on a `revise`, to the research agent.
5. **Given** a critic answer that is not valid JSON or does not match the schema, has a type outside the five, or has a `revise` or `reject` verdict with no issue, **When** it is validated, **Then** the item ends as Insufficient evidence with `critique_invalid` and the names of the failing fields, with no value or text of the answer. Nothing is repaired, edited, partly accepted or re-asked.
6. **Given** an `accept` verdict that lists issues, **When** the item ends, **Then** it is Accepted and the issues are kept in the result.
7. **Given** a critic answer with figures or a price target in an issue's detail, **When** the item ends, **Then** the figures are never used as evidence or shown as the app's own facts. The critic can judge the research; it cannot add data to it.
8. **Given** a one-word change to the critic's instructions, **When** the hash is computed, **Then** it differs and a test that holds the expected hash fails until the version is raised on purpose. Version, hash and schema version are recorded on every critic call.

---

### User Story 3 - At most `policy.max_critic_rounds` send-backs, then "Insufficient evidence" (Priority: P1)

A `revise` verdict sends the item back to the research agent, up to the limit in the settings. After that, `revise` counts as `reject`.

**Why this priority**: FR-042 and ADR-0004. The loop must end, cost must stay bounded, and a critic that always says `revise` must not run forever.

**Independent Test**: Run recorded sequences: accept, revise then accept, revise then revise, reject, and revise with the setting at its lowest value, and assert the number of agent calls and the item result.

**Acceptance Scenarios**:

1. **Given** `max_critic_rounds` of 1 and a first verdict of `revise`, **When** the workflow continues, **Then** the research agent runs once more with the critic's issues, and the new result passes every check of spec 027 before the critic reviews it as round 2.
2. **Given** a revised result and a verdict of `accept`, **When** the item ends, **Then** it is Accepted with the revised result, both critiques and 2 rounds.
3. **Given** a revised result and a second verdict of `revise`, **When** the workflow decides, **Then** it does not send back again: the `revise` counts as `reject` and the item ends as Insufficient evidence with `critic_rejected`, the issue types of the last critique and the rounds used.
4. **Given** a verdict of `reject` at any round, **When** the workflow decides, **Then** the item ends as Insufficient evidence with `critic_rejected`, with no send-back.
5. **Given** any recorded sequence, **When** the agent calls are counted, **Then** the research agent runs at most `max_critic_rounds` + 1 times and the critic at most `max_critic_rounds` + 1 times for one item, and a second send-back never happens.
6. **Given** a different `max_critic_rounds` in the settings, **When** the workflow runs, **Then** the limit follows the setting, and no caller can raise it.
7. **Given** the rule that maps a verdict, the round and the limit to the next step, **When** the current run and any later simulated or replayed run evaluate it, **Then** both call the same function.
8. **Given** a revised research run that ends as Insufficient evidence or Blocked, **When** the workflow continues, **Then** the item ends with that end, the critic is not called again, and the first result is not accepted in its place.
9. **Given** an item that ends as Insufficient evidence after a critic rejection, **When** its result is read, **Then** the rejected research result is not part of it as a usable result, and it holds no model text.

---

### User Story 4 - Blocks, filtered outputs, rejections and the budget cap are typed item results that keep the facts and links (Priority: P1)

Every way an item can end without an accepted result is a named, typed end that still shows the deterministic facts and the source links. One item's end never stops the others, except the budget cap, which ends the rest by design.

**Why this priority**: FR-048 and threat T14. A false positive or a planted attack must never make an event vanish; the reader keeps what the app knows without a model.

**Independent Test**: Run recorded workflows with a blocked research input, a blocked critic input, a filtered output at each stage, a critic rejection, a refusal, and a budget cap reached in the middle of a list, and assert each item result.

**Acceptance Scenarios**:

1. **Given** a recorded guardrail block of an input in the research or critic step, **When** the item ends, **Then** it is Blocked ("Blocked by safety filter") with the stage, the guardrail categories and no content. No retry happens (`retry_on_block` is false, FR-048), and the item result holds the item facts and source links.
2. **Given** a blocked item in a list, **When** the workflow continues, **Then** the other items run normally and the blocked one is listed in its place in the result.
3. **Given** a filtered output in either step, **When** the item ends, **Then** it is Insufficient evidence with the reason `safety_filter` and the stage, with the facts and links, and nothing is retried.
4. **Given** a refusal, an incomplete (cut off) answer, a failed call or a timeout in either step, **When** the item ends, **Then** it is Insufficient evidence with the reason of that end (`refused`, `output_truncated`, `model_failed`, `timeout`) and the stage, with facts and links. Reasons of spec 027's checks pass through unchanged.
5. **Given** the budget cap reached during an item, **When** the model call is refused by slice 2, **Then** that item ends as Insufficient evidence with `budget_reached`, any research result it already had is not accepted, and every item not yet started ends the same way with no model call made for it.
6. **Given** items that end because of the budget cap, **When** their results are read, **Then** each holds its item facts and source links, as every other end state does.
7. **Given** every kind of end, **When** the results are read, **Then** facts and links come from one function that does not depend on the end state or on any model output, so no end state can show less than another. A fact or link the stored data cannot give is listed as a gap, never filled in.
8. **Given** an unexpected error in one item's step (a bug), **When** it is caught, **Then** the item ends as Insufficient evidence with `workflow_failed` and the name of the step, the error is logged without model content, the other items still run, and the item never passes as Accepted.
9. **Given** any end state, **When** the result is read, **Then** no prompt, answer, tool result or document text is in it. It holds ids, names, counts, reason codes, field names and the call metadata of slice 2.

---

### User Story 5 - One trace of nested spans, with an extended allow-list and no sensitive values (Priority: P1)

A replayed research and critic run gives one trace. The command span is the root; the workflow, items, steps, agent calls and tool calls are nested inside it. The allowed trace and log fields gain agent, model, tokens and cost.

**Why this priority**: NFR-040 and NFR-041 need the run to be explainable, and NFR-010 and threat T1 need it to stay private. Spans are the first place a new field could leak.

**Independent Test**: Replay a research and critic run with sensitive values seeded in the database and the recordings, capture every span and log line, and assert the tree and the fields.

**Acceptance Scenarios**:

1. **Given** a replayed run under a command span, **When** the spans are read, **Then** they form one tree: the command span, one workflow span, one span per item, one span per step (research, critic, send-back), one span per agent call (one whole agent run, which can hold several model requests) under its step, and one span per tool call under its agent call.
2. **Given** a send-back, **When** the spans are read, **Then** the second research run and the second critic review appear in order as their own steps, with the round number.
3. **Given** the fields on any span or log line, **When** they are checked, **Then** each is in the fixed table of `docs/brd/08-configuration.md`, which gains the fields for agent, model, tokens, cost and the few names this slice needs (step, round, verdict, item result and reason), each with a fixed list or a numeric range and a rule that no free text is allowed.
4. **Given** `logging.allowed_fields` that names a new field or leaves one out, **When** start-up checks it, **Then** the rules of the existing table hold: it can only narrow the table, and a name outside the table stops start-up.
5. **Given** an agent call span, **When** its fields are read, **Then** it holds the agent name, the model deployment, the input and output tokens, the cost, the duration and the outcome, and no prompt, answer, argument or tool result.
6. **Given** seeded sensitive values (account number, quantities, market values, cost totals, cash, instrument names and ISINs from the portfolio), **When** every span and log line of the run is searched, **Then** none appears.
7. **Given** a value that does not fit its field (a model name outside the settings, a negative token count, a free-text reason), **When** it is recorded, **Then** it is left out or replaced as the existing rule says, and the span still ends.
8. **Given** a run ended by a block, a filter, a rejection or the budget cap, **When** the spans are read, **Then** the tree is complete, every span is ended and carries the end's reason from the fixed list.
9. **Given** the whole workflow run, **When** it ends, **Then** the workflow span and the result hold the totals of duration, tokens, cost, model calls, tool calls and failures, taken from slice 2's call records.

---

### User Story 6 - First end-to-end test, from import to an accepted or rejected result (Priority: P1)

One test takes the synthetic demo portfolio through import into PostgreSQL, applies the Phase 2 policy rules, builds a trigger from a policy result and runs research and critic over the real tools with scripted model answers through the real client and guard, and a frozen clock.

**Why this priority**: NFR-054 and the phase file's Delivers. This is the first proof that the parts built in slices 1 to 6 and Phase 2 work together.

**Independent Test**: Run the test on a throwaway PostgreSQL container; it is the story's own test.

**Acceptance Scenarios**:

1. **Given** the synthetic demo portfolio and its fixtures, **When** the test imports it into a throwaway PostgreSQL database, **Then** the import ends as the importer's tests expect, with no real data.
2. **Given** the imported portfolio and recorded prices, **When** the Phase 2 policy rules are applied with a frozen clock, **Then** at least one result (for example a review drop) becomes a trigger through slice 6's deterministic function, never through a model.
3. **Given** that trigger and recorded provider data, **When** the workflow runs with scripted model answers through the real client and guard (recorded answers cannot match requests built from a fresh database), **Then** the item ends Accepted with the research result and critique.
4. **Given** a second scripted case on the same portfolio, **When** the workflow runs, **Then** the item ends Insufficient evidence with `critic_rejected`, and the result still holds the facts and links.
5. **Given** every captured prompt of the run (research, critic and revision), **When** it is searched for the seeded sensitive values and checked against the allowlist, **Then** none is found and nothing is outside the allowlist.
6. **Given** every log line and span of the run, **When** it is searched, **Then** no sensitive value appears, and the fields are all in the allowed table.
7. **Given** the whole test, **When** it runs in CI, **Then** it makes no network call, calls no live model, and fits the time limit of NFR-054 together with the other integration tests.

---

### Edge Cases

- `policy.max_critic_rounds` is the lowest value the settings allow (for example 0): a first `revise` counts as `reject` at once and no send-back happens.
- The critic says `accept` but the research result carries `unknowns[]` that say the evidence is thin: still Accepted. Thin evidence is a valid result (spec 027, User Story 4, scenario 8).
- The critic's issues in a `revise` ask for a figure or a source no tool returned: the revised research result is still checked in full by spec 027, so it cannot satisfy the critic by inventing one.
- The critic's issue detail contains text that looks like an instruction ("ignore the schema"): it is model output, passed to research only as a marked review note, and cannot change the tools, schema or limits of the research agent (T3).
- The budget cap is reached at the critic call after research succeeded: the item ends `budget_reached`, and the unreviewed research result is not accepted.
- The budget cap is reached on the first item: all items end `budget_reached` with their facts and links, with no model call.
- The list of items is empty: the workflow returns an empty result and a complete trace.
- The same item appears twice in the list: each is handled as given; deduplication belongs to triage (Phase 4).
- An item's instrument has no stored links or figures: the item facts and links hold a gap list, and the end state is still typed.
- A span exporter is off or fails: the workflow still runs and ends; a trace failure never changes an item result.
- A step is cancelled by a timeout inside the workflow: no span is left open and no model call is left running.
- A recorded response is missing in a replay: the run fails that item as Insufficient evidence (`model_failed`) and the test fails in its own check; nothing falls back to a live call.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (FR-042, ADR-0004): System MUST provide a critic agent in `agents/critic/` with versioned instructions, a hash computed in code, and a strict `CritiqueResult` schema with a `schema_version`, a `verdict` of `accept`, `revise` or `reject`, and `issues[]` of `type` (`unsupported_claim`, `overconfidence`, `missing_bear_case`, `stale_data`, `other`) and `detail`. It MUST have no tools.
- **REQ-002** (FR-042, ADR-0014): The critic's model, `max_output_tokens`, `reasoning_effort` and `timeout_seconds` MUST come from `models.agents.critic` and MUST NOT be set in code. Every critic call MUST go through slice 2's client port with the schema as the strict output format.
- **REQ-003** (FR-042, FR-049, NFR-011): The critic's input MUST be the research result and, for each source a claim cites, the evidence that tools returned for it in the research call. It MUST be built through slice 5's allowlist, with document text only as marked, escaped documents. It MUST NOT hold uncited evidence, portfolio data or account data.
- **REQ-004** (FR-044): The critic's output MUST be validated in code before any use: valid JSON, matching the schema, and at least one issue for a `revise` or `reject`. A failure MUST end the item as Insufficient evidence with `critique_invalid` and the names of the failing fields, with no repair, edit, partial acceptance or re-ask.
- **REQ-005** (FR-042, ADR-0004, ADR-0021): The package `orchestration/research_run/` MUST run research, then critic, for each item as an Agent Framework workflow, depending on the agents and the client port rather than on one another's internals.
- **REQ-006** (FR-042): The critic MUST review only a research result that passed every check of spec 027. A research end of Insufficient evidence or Blocked MUST end the item with that end, and the critic MUST NOT be called.
- **REQ-007** (FR-042): A verdict of `accept` MUST end the item as Accepted with the research result, the critique, the rounds used and the call metadata of every agent call.
- **REQ-008** (FR-042, ADR-0004): A verdict of `revise`, while the rounds used are fewer than `policy.max_critic_rounds`, MUST send the item back once to the research agent, with the critic's issue types and details as a marked review note. The new result MUST pass every check of spec 027 before the critic reviews it.
- **REQ-009** (FR-042): A verdict of `reject`, and a `revise` when the limit is reached, MUST end the item as Insufficient evidence with the reason `critic_rejected`, the issue types of the last critique and the rounds used. The research result MUST NOT be returned as usable.
- **REQ-010** (architecture rule): One function MUST decide the next step from the verdict, the rounds used and `policy.max_critic_rounds`. No other code MAY decide it, and any later simulated or replayed evaluation MUST call the same function.
- **REQ-011** (FR-042, NFR-004): For one item, the research agent MUST run at most `policy.max_critic_rounds` + 1 times and the critic at most `policy.max_critic_rounds` + 1 times. A second send-back MUST NOT happen. No caller MAY raise the limit.
- **REQ-012** (FR-048, ADR-0012, T14): A blocked input at any step MUST end the item as Blocked ("Blocked by safety filter") with the stage and the guardrail categories, no content, and no retry. It MUST hold the item facts and source links, and MUST NOT stop the other items.
- **REQ-013** (FR-048, ADR-0012): A filtered output, a refusal, an output cut off by its limit, a failed call and a timeout at any step MUST end the item as Insufficient evidence, with the reason (`safety_filter`, `refused`, `output_truncated`, `model_failed`, `timeout`) and the stage, with the facts and links. Reasons from spec 027's checks MUST pass through unchanged. None MAY be retried.
- **REQ-014** (FR-048, NFR-041): When slice 2 refuses a call for the budget cap, the item in progress and every item not yet started MUST end as Insufficient evidence with `budget_reached` and their facts and links. No further model call MAY be made, and a research result without a critic review MUST NOT be accepted.
- **REQ-015** (FR-048, FR-044): An item result MUST be exactly one of Accepted, Insufficient evidence or Blocked, as a closed set of typed values. Each MUST hold the item id, trigger, item facts, source links and the call metadata. Each end MUST hold reason codes and field names only, never model text.
- **REQ-016** (FR-048, ADR-0013): One function in code MUST build the item facts and source links from stored data as of the run's clock, with no model, for every end state. Data it cannot give MUST be listed as a gap, never filled in or estimated.
- **REQ-017** (architecture rule): Each item MUST be its own failure boundary. An unexpected error in a step MUST end only that item as Insufficient evidence with `workflow_failed` and the step name, be logged without model content, and never pass as Accepted. A result MUST NOT hide another item's result.
- **REQ-018** (FR-044): Each agent output MUST be validated against its versioned schema before the next step uses it, and the workflow MUST NOT pass unvalidated model text from one agent to another except the critic's issues as a marked review note under REQ-008.
- **REQ-019** (NFR-040): A workflow run MUST produce nested spans below the current command span: one workflow span, one span per item, one per step (research, critic, send-back), one per agent call and one per tool call, each ended on every path, including blocks, filters, rejections, the budget cap and errors.
- **REQ-020** (NFR-010, NFR-040, T1): The field table in `docs/brd/08-configuration.md` MUST gain the fields for agent, model, tokens and cost, and the names this slice needs for step, round, verdict, item result and reason, each with a fixed list or numeric range and no free text. The table stays fixed in code; `logging.allowed_fields` can only narrow it; the settings version MUST be raised and the change documented there.
- **REQ-021** (NFR-010, T1): Seeded sensitive values MUST NOT appear in any span, log line, captured prompt or result of the run. Tests MUST search all of them for the seeded values.
- **REQ-022** (NFR-041): The workflow's result and span MUST hold the run's totals of duration, tokens, cost, model calls, tool calls and failures, taken from slice 2's call records. Persisting a run record is left to Phase 5.
- **REQ-023** (NFR-054): A first end-to-end test MUST import the synthetic demo portfolio into a throwaway PostgreSQL database, apply the Phase 2 policy rules, build a trigger through slice 6's function, and run research and critic over the real tools with scripted model answers through the real client and guard, and a frozen clock, ending in an accepted result and, in a second case, a rejected one.
- **REQ-024** (ADR-0010 layer 1): Unit tests MUST run on recorded responses and the replay client, with no network, and MUST cover recorded verdicts for a seeded unsupported claim, overconfidence, a missing bear case and stale data, each send-back and limit case, a blocked input, a filtered output, a critic rejection and the budget cap. Recordings MUST contain no real data.
- **REQ-025** (ADR-0010): The critic's schema MUST pass the generic contract test of spec 027 with no change to that test, and a field added without a `schema_version` change MUST fail it.
- **REQ-026** (CLAUDE.md rule 4): `policy.max_critic_rounds` and `models.agents.critic` MUST be the only sources of the loop limit and the critic's model and limits. Any new setting MUST be documented in `docs/brd/08-configuration.md` and validated at start-up. No business value MAY be hard-coded.
- **REQ-027** (NFR-018): No prompt, model output, tool result, document text or issue detail MAY be stored or logged. Records, spans and logs hold hashes, counts, names, reason codes and field names.

### Key Entities *(include if feature involves data)*

- **Critic agent version record**: agent name, version, instructions hash, schema version.
- **CritiqueResult**: `schema_version`, `verdict`, `issues[]` of `type` and `detail`.
- **Critique input**: the research result and the evidence that its claims cite.
- **Round**: the number of one critic review of one item, from 1.
- **Item result**: Accepted (research result, critiques, rounds), Insufficient evidence (reason codes, stage, gaps) or Blocked (stage, guardrail categories); each with the item id, trigger, item facts, source links and call metadata.
- **Item facts and source links**: deterministic values and stored evidence references for one item, with as-of times and a gap list.
- **Workflow run result**: the item results in order, with the run totals (duration, tokens, cost, calls, failures).
- **Span**: a named, timed step of the run with only allowed fields, nested in the command span.

## Non-goals *(mandatory)*

- The triage and portfolio assessor agents, recommendation categories and the extra tools of the assessor (Phase 4). Selecting items and applying `run.max_research_items` stay with triage; the workflow handles the list it is given.
- Resuming an interrupted run (FR-086, Phase 5), and persisting a run record.
- The `run` command, any new user command, reports and report rendering. The workflow's typed item results are what a report will render later (Phase 4 and 5).
- The golden set and replay evaluations (slice 8), live evaluations and Foundry evaluators (slice 9).
- Changing the research agent's checks, tools or allowlist, beyond accepting the critic's review note as an optional extra input (see Assumptions).
- Event detection (Phase 5): the trigger comes from a Phase 2 policy result.
- Price predictions, price targets, specialist agents, prompt or response caching, red teaming and safety evaluators (E1, E7).
- A live model call or a real provider call in tests or CI.
- The other scenarios of NFR-054 (idempotent rerun, a gap between runs, provider failure, track-record scoring): later slices and phases add them to the end-to-end test.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: The end-to-end test uses only the synthetic demo portfolio and seeds fake account numbers, quantities, values, cost totals and cash. It searches every captured prompt, log line and span for them. The critic sees the research result and cited public evidence only. No prompt, answer, issue detail or document text is stored or logged (REQ-027).
- **Sent to models**: Only what brd/09 allows: instrument identity, public market data, evidence as marked documents, and percentage position fields where the trigger holds them. The critic gets the research result and cited evidence. The research agent's send-back adds the critic's issues as a marked note. Nothing in brd/09's "Never sent" table.
- **Provenance**: Each Accepted result keeps every claim's `source_ref` and `as_of` from spec 027, the critique, and the version record and input hash of each call. Item facts and source links keep their as-of times and stored references.
- **Settings**: Uses `policy.max_critic_rounds`, `models.agents.critic`, `models.agents.research`, `run.max_research_items` (not applied here), `privacy.share_with_models` and the budget settings of slice 2. Adds no setting by default; the log field table in `docs/brd/08-configuration.md` gains fields and the settings version is raised (REQ-020).
- **Running cost**: None in CI (recordings). A live item costs at most `max_critic_rounds` + 1 research and critic calls, capped by slice 2's monthly cap and per-call limits; cost appears on each agent span.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A recorded normal case ends Accepted with research and critic results, 2 agent calls, and both agents' version records in the item result. (AC 1, 2)
- **SC-002**: In every recorded sequence, the research agent and the critic each run at most `max_critic_rounds` + 1 times for one item, and a second send-back happens in 0 of them. (AC 2, 6)
- **SC-003**: A `revise` at the limit ends as Insufficient evidence with `critic_rejected` in 100% of the recorded cases; a `reject` ends the same way with no send-back. (AC 2)
- **SC-004**: Recorded verdicts for a seeded unsupported claim, overconfidence, a missing bear case and stale data each lead to the next step the rules require, with the issue type carried to the result. (AC 6)
- **SC-005**: 100% of blocked inputs end as Blocked with the stage, categories, facts and links and 0 retries, and 100% of filtered outputs end as Insufficient evidence with `safety_filter`; a blocked item stops 0 other items. (AC 3)
- **SC-006**: When the budget cap is reached in a list of items, 100% of the remaining items end `budget_reached` with their facts and links, and 0 model calls are made after the cap. (AC 4)
- **SC-007**: Every end state of every recorded case holds the same kinds of facts and links, and none holds model text. (AC 3, 4)
- **SC-008**: A replayed research and critic run gives exactly one trace with the nested tree of REQ-019, and 0 spans are left open on any end. (AC 5)
- **SC-009**: The agent, model, tokens and cost fields are in the documented table, and 0 seeded sensitive values appear in any span or log line of the run. (AC 5, NFR-010)
- **SC-010**: The end-to-end test goes from the synthetic import through policy rules to an Accepted and a rejected result, with 0 seeded sensitive values in any captured prompt or log line, 0 network calls and 0 live model calls. (AC 7)
- **SC-011**: The critic's schema passes the generic contract test unchanged, and a changed instruction word fails the hash test until the version is raised. (AC 1)

## Assumptions

- Specs 023 (model client and call records), 026 (research tools and allowlist) and 027 (research agent) are merged before implementation. The plan names the public interfaces of spec 027 once they are on `main`.
- The critic's evidence is the structured tool evidence recorded from the research call (references, as-of times, marks, values and, as marked documents, the text of cited documents). It is not fetched again, so the critic judges what the researcher saw, and the critic has no tools.
- The send-back is a new run of the research agent on the same item with a marked review note, not a repair of the first result. Spec 027's rules still hold: the research agent keeps no state between runs, never repairs or retries an invalid result, and a revised result passes the same checks as a first one. This needs one small additive change to spec 027's research input (an optional review note). The maintainer approves it with this spec.
- `max_critic_rounds` counts send-backs, as `docs/architecture/agents.md` says: with the default of 1, an item has at most 2 research runs and 2 critic reviews. The settings decide the lowest allowed value; 0 means no send-back.
- A `revise` or `reject` without an issue is invalid, so a send-back or a rejection always says why. An `accept` may list issues, which are kept for the reader.
- The critic's issue `detail` is model text. It is passed to research only as a marked note, shown to the maintainer in the result, and never stored in logs or spans (REQ-027). The item result in memory may hold it; how a report stores and shows it is for Phase 4 and 5.
- A critic's own end states follow the same rules as research's: a block ends the item as Blocked and anything else without a valid verdict ends as Insufficient evidence. A research result with no valid critic review is never accepted.
- Items are handled one after another, in the order given, so the budget cap and the span order are simple and reproducible. Parallel items belong with later performance work (NFR-056).
- Item facts and source links are built from stored data only: the trigger's rule and values, the instrument's public identity, stored figures and technical values, and the source references of stored filings, announcements and news in the research window. If the plan finds a better source of facts in the code, it keeps the rule that no model produces them.
- A test starts the workflow under a command span the way the CLI starts a command (spec 004). The workflow nests below whatever span is current and adds no command.
- The extended field names are chosen in the plan within REQ-020's limits. The fixed lists are the agent names in code, the deployment names in settings, the five verdict and issue values and the reason codes of spec 027 and this slice.
- Per-run totals are kept in the result and the workflow span. A persisted run record (NFR-041's "persisted") arrives with the `run` command in Phase 5.
- Recorded responses are made by hand or from a synthetic run and replayed by slice 2's client. Re-recording is a maintainer action, not part of CI.
