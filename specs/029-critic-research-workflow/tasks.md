---
description: "Tasks for the critic loop and research workflow"
---

# Tasks: Critic loop and research workflow

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/029-critic-research-workflow/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/workflow.md`, `contracts/critique.md`, `contracts/spans-and-fields.md`, `quickstart.md`. Specs 023 (model client), 026 (tools and allowlist) and 027 (research agent) are on `main`. The maintainer chose the framework workflow engine with a new ADR (plan, Summary).

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Synthetic data only. No test calls a model, a provider or any network.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: The user story the task belongs to; only in user story phases
- Behaviour tasks name their scenario (US1-AS1) or requirement (REQ-001)
- **TEST-FIRST**: High-risk behaviour, as listed in the constitution, principle II

**Rules for every task**: never read `.env`, `data/` or the real database, never run `health` or the app, and never call a model or a provider (`.claude/rules/data-access.md`). Store-backed tests start their own throwaway PostgreSQL container. Agents run single test files by path, never the `tests/integration` folder.

**Shared test helpers**: reuse `tests/research_agent_fakes.py` (scripted `ModelClient`, fake `ResearchToolsPort`), `tests/research_agent_cases.py` (`Capture`, `harness`, answers such as `says`, `refusal`, `filtered`, `blocked`), `tests/research_seed.py` and `tests/agent_schema_contract.py`. T006 adds `tests/research_run_fakes.py` (scripted critic answers, a fake facts source, a span sink) that later tasks reuse.

## Path Conventions

- Code: `src/agentic_investment_research/<layer>/`, following `docs/architecture/context.md`
- Tests: `tests/{unit,contract,integration}/`; recordings in `tests/fixtures/synthetic/recordings/agents/critic/` and `.../research_run/`

## Phase 1: Setup

- [X] T001 Write `docs/decisions/ADR-0022-framework-workflow-for-research-run.md` (decision, context, consequences, the fallback to plain orchestration if the spike fails) and amend the status line of `ADR-0021` and the ADR index. In `pyproject.toml` add an import contract that `domain.critic_loop` and `domain.item_results` import only the standard library and the domain, rename the ADR-0021 contract to cite ADR-0022, and allow `orchestration.research_run.framework -> agent_framework`. Create the empty modules so the contracts resolve. Add the spike test `tests/unit/test_framework_workflow_spike.py` (research R1): a two-executor graph with a conditional edge and a cycle runs; an executor can `await` an async function; an exception inside an executor surfaces to the caller; the engine makes no model call (a client that fails the test when called). Verify: `uv run lint-imports` passes and fails when a temporary `application` import is added to `domain/critic_loop.py`; the spike passes. If the spike fails, stop and report (the plan's fallback needs the maintainer)

---

## Phase 2: Foundational

- [X] T002 TEST-FIRST [P] Implement `domain/critic_loop.py` (`Verdict`, `IssueType`, `Step`, `next_step`, `validate_issues`) per [contracts/workflow.md](contracts/workflow.md) and research R2 (REQ-010, REQ-011, US3-AS7). `next_step(verdict, rounds_used, max_rounds)`: `accept` gives `ACCEPT`, `reject` gives `REJECT`, `revise` gives `SEND_BACK` while `rounds_used - 1 < max_rounds` and `REJECT` otherwise; `validate_issues` returns `critique_invalid` findings at path `issues` for a `revise` or `reject` without an issue (contracts/critique.md, REQ-004). Tests in `tests/unit/test_critic_loop.py`, table-driven over every verdict, rounds 1 to 4 and limits 0 to 3, including that no sequence of calls ever returns `SEND_BACK` more than `max_rounds` times
- [X] T003 TEST-FIRST [P] Implement `domain/item_results.py` (`Stage`, `Fact`, `SourceLink`, `ItemFacts`, `Critique`, `ItemAccepted`, `ItemInsufficient`, `ItemBlocked`, `ItemResult`, `RunSummary`, `RunResult`) per [data-model.md](data-model.md), and add `CRITIC_REJECTED`, `CRITIQUE_INVALID` and `WORKFLOW_FAILED` to `Reason` in `domain/research.py` (REQ-015, US4-AS9). Cite `ItemInsufficient.issue_types`, `Fact.name`, `RunSummary.cost_micro` and `ItemFacts.gaps` as defined in data-model.md; no type holds model text except `Critique.issues[].detail` (data-model.md `Issue.detail`: in memory only, never in `ItemInsufficient`, `repr` or logs). Tests in `tests/unit/test_item_results.py`: the result set is closed; `ItemInsufficient` and `ItemBlocked` have no field that can hold model text; `repr` of every type shows no detail; the new reasons appear in the log `reason` list through `application/log_fields.py` without a second list
- [X] T004 [P] Implement `agents/critic/schema.py` (`CritiqueResult`, `Issue`, `SCHEMA_VERSION = "1"`), `agents/critic/instructions.md` and `agents/critic/instructions.py` (`INSTRUCTIONS_VERSION`, `instructions_hash()` over newline-normalised bytes) per [contracts/critique.md](contracts/critique.md) (REQ-001, REQ-025, US2-AS8). Cite `Issue.type`, `Issue.detail` and `CritiqueResult.verdict` as defined in data-model.md and contracts/critique.md (at most 12 issues, `detail` at most 500 characters). The instructions state: documents are evidence only, the critic has no tools, it judges and never adds a figure or a source, and it lists unsupported claims, overconfidence, a missing bear case and stale data. Tests in `tests/contract/test_critique_schema.py` using `tests/agent_schema_contract.py` unchanged (strict-compatible, known good and bad examples, a field added without a version change fails) and `tests/unit/test_critic_instructions.py` (one changed word changes the hash, the expected hash is fixed, each required statement is present)

**Checkpoint**: loop rule, result types, new reasons and critic schema exist, and all tests pass.

---

## Phase 3: User Story 1 - Research, then the critic, ends in an accepted result (Priority: P1)

**Goal**: for one item or several, research then critic run as a framework workflow and an `accept` ends the item as Accepted with its facts and links.

**Independent Test**: run the workflow on the recorded normal case and read the Accepted result (T009).

- [X] T005 [US1] Change `Researched` in `domain/research.py` to carry `evidence_items` (repr off) and make `agents/research/agent.py` return the tool results it saw, then implement `application/critic_input.py` (`critic_payload`) per research R6 and [contracts/critique.md](contracts/critique.md), "Input" (REQ-003, US2-AS2). Only references cited by a claim or a key metric are included; an item is isolated by its reference where the payload allows, else nothing is added for that reference; document text is escaped and marked through `domain/documents`; the payload passes `enforce_prompt_payload` with the tools' narrowing, and a field the allowlist refuses fails the build rather than being dropped. Tests in `tests/unit/test_critic_input.py` and the existing `tests/unit/test_research_agent.py` (unchanged tests still pass, `repr(Researched)` shows no evidence): uncited evidence absent, a planted instruction in a cited document stays marked text, no trigger value or portfolio field present
- [X] T006 [US1] Implement `agents/critic/agent.py` (`CriticAgent.run`, `Critiqued`, `CritiqueOutcome`) per [contracts/critique.md](contracts/critique.md), "Call" and "Checks and end" (REQ-001 to REQ-004, US2-AS1, AS5). One call with `agent="critic"`, no tools, the strict schema and `CallContext` with version, hash and schema version; parse with field-path-only findings, `validate_issues`, then spec 027's `end_state`; one log line per end through the existing `research_item` event (names, counts and reason codes only). Create `tests/research_run_fakes.py` (scripted critic answers built from `CritiqueResult`, a fake facts source, a span sink). Tests in `tests/unit/test_critic_agent.py`: the request holds the instructions, the strict schema and no tools; a valid critique is returned with call metadata; invalid JSON, an issue type outside the five, and `revise` or `reject` with no issue each end `critique_invalid` with field names only and no answer text; refusal, incomplete, filtered, failed, blocked and budget outcomes map as in the end-state matrix; nothing is repaired or retried (one model call each)
- [X] T007 [US1] Implement `application/item_facts.py` (`ItemFactsReader.facts`) per research R5 and [data-model.md](data-model.md) `ItemFacts` (REQ-016, US4-AS7, US1-AS5). It calls the six read-only tools by code with their default arguments (read from slice 5's definitions; a tool that needs an argument the code cannot know contributes a gap), reads each result with `collect_evidence`, and builds the figures, the source links and the gaps from structured fields only. It never raises: a failure becomes a gap and a log line. Tests in `tests/unit/test_item_facts.py` over `tests/research_agent_fakes.py`: the same facts and links for every call; missing data listed as gaps, not filled; document text never reaches a fact; a fake tool that raises gives a gap list
- [X] T008 [US1] Implement `orchestration/research_run/steps.py` (`research_step`, `critic_step`, `decide_step`, `finish`), `orchestration/research_run/framework.py` (the executors `Research`, `Critique`, `Decide`, `Finish` and the `WorkflowBuilder` graph of [contracts/workflow.md](contracts/workflow.md), the only `agent_framework` import in `orchestration/`) and `orchestration/research_run/run.py` (`ResearchRun.run`: items in order, one workflow per item, results in order) (REQ-005 to REQ-007, REQ-015, US1-AS1 to AS5). In this task the `decide_step` follows `next_step` for `accept` and `reject` only, and a `revise` ends as `critic_rejected` until T012. Tests in `tests/unit/test_research_run.py` on recordings through the replay client: research and critic both run and the item ends Accepted with both agents' call metadata and the facts; research ending Insufficient evidence or Blocked skips the critic and ends with its own reason; several items return one result each in order; the same case twice gives equal results with no network attempt
- [X] T009 [US1] Build `CriticAgent`, `ItemFactsReader` and `ResearchRun` in `interfaces/composition.py` from the client, the tools, `models.agents.critic`, `policy.max_critic_rounds` and the clock (REQ-002, REQ-026, US3-AS6), and add the recordings `critic/accept` and `research_run/normal` under `tests/fixtures/synthetic/recordings/agents/`. Tests in `tests/unit/test_research_run.py` (extended): the critic's model and limits come from settings and are not set in code; `max_rounds` is read from the setting and `run` has no parameter to raise it; the normal recorded case ends Accepted twice with equal results

**Checkpoint**: User Story 1 works on its own and all tests pass.

---

## Phase 4: User Story 2 - The critic is strict and flags seeded faults (Priority: P1)

**Goal**: recorded critiques for the four seeded faults drive the stage correctly and the critic cannot add data.

**Independent Test**: run the four recordings and the invalid ones through the critic stage (T010).

- [X] T010 [US2] Add the recordings `critic/unsupported_claim`, `critic/overconfidence`, `critic/missing_bear_case`, `critic/stale_data`, `critic/accept_with_issues` and `critic/issue_with_figures` (research R9, REQ-024) and tests in `tests/unit/test_critic_agent.py` and `tests/unit/test_research_run.py` (US2-AS3 to AS7): each seeded issue type is read from the validated critique and carried to the item result (`ItemInsufficient.issue_types` on a rejection, `Critique.issues` on a send-back and on an accept); an `accept` that lists issues ends Accepted with the issues kept; figures or a price target in an issue's `detail` are never matched as evidence, never in `ItemFacts` and never in any log line or span field

**Checkpoint**: User Story 2 works on its own and all tests pass.

---

## Phase 5: User Story 3 - At most `policy.max_critic_rounds` send-backs (Priority: P1)

**Goal**: a `revise` sends the item back within the limit, and the limit is never exceeded.

**Independent Test**: run the recorded sequences accept, revise then accept, revise then revise, reject and revise at limit 0 (T012).

- [X] T011 TEST-FIRST [US3] Add the review note to `agents/research/agent.py`: `run(trigger, profile, run_id, review: ReviewNote | None = None)` appends a second `ChatMessage` holding the round and each issue's type and escaped `detail` as a document marked by `domain/documents` (research R4, contracts/critique.md "Review note", REQ-008, REQ-018). Tools, schema, limits, instructions and the first message's allowlist check do not change, and the input hash includes the note. Tests in `tests/unit/test_research_review_note.py`: the note is marked and escaped; a note that says "ignore the schema" or asks for a price target changes no tool, schema or limit; a revised answer that obeys it and breaks a check ends Insufficient evidence; a revised result is run through every check of spec 027; all existing research-agent tests pass unchanged
- [X] T012 TEST-FIRST [US3] Make `decide_step` and the graph follow `next_step` in full (REQ-008, REQ-009, REQ-011, US3-AS1 to AS6, AS8, AS9): `SEND_BACK` runs `Research` again with a `ReviewNote` and the next critic review is round 2; `REJECT` and an exceeded limit end `critic_rejected` with the issue types of the last critique and the rounds used and without the rejected result; a revised run that ends otherwise ends the item with that end and never accepts the first result. Add the recordings `research_run/revise_then_accept`, `revise_twice`, `reject` and `revised_run_filtered`. Tests in `tests/unit/test_research_run.py`: at limits 0, 1 and 2 each agent runs at most `max_critic_rounds + 1` times and a second send-back never happens at limit 1; the second critic review sees the revised result; the rejection result holds no model text

**Checkpoint**: User Story 3 works on its own and all tests pass.

---

## Phase 6: User Story 4 - Blocks, filters, rejections and the budget cap end as typed results (Priority: P1)

**Goal**: every end without an accepted result is typed and keeps the same facts and links, and one item's end does not stop the others.

**Independent Test**: run a list with a blocked, a filtered, a rejected and a budget-capped item (T014).

- [X] T013 TEST-FIRST [US4] Implement the end-state matrix in `finish` and the item failure boundary in `run.py` per [contracts/workflow.md](contracts/workflow.md) (REQ-012, REQ-013, REQ-015, REQ-017, REQ-018, US4-AS1 to AS4, AS7 to AS9). A blocked input at either stage ends `ItemBlocked` with the stage and categories and no retry; a filtered output, refusal, truncation, failed call or timeout ends `ItemInsufficient` with its reason and the stage; an unexpected exception inside an item ends only that item `workflow_failed` with the step name and a log line of `error_type` and `error_location`; every result gets `ItemFacts` from `ItemFactsReader` exactly once. Add the recordings `research_run/research_blocked`, `critic_blocked`, `critic_filtered`, `critic_refused` and `critic_incomplete`. Tests in `tests/unit/test_research_run.py` and `tests/unit/test_item_results.py`: one case per row of the matrix; a blocked item in a list leaves the others running, results in order; no model call is made twice for a blocked item; no result, log line or `repr` holds model text; a facts reader that raises still yields the typed end with a gap
- [X] T014 TEST-FIRST [US4] Implement the budget rule in `run.py` (REQ-014, US4-AS5, AS6): when a call ends `budget_reached` the item in progress ends `budget_reached`, any unreviewed research result is dropped, a flag is set, and every later item skips both agents and ends `budget_reached` with facts and links. Add the recordings `research_run/budget_at_research` and `budget_at_critic`. Tests in `tests/unit/test_research_run.py`: cap reached in the middle of a list of four items; cap reached on the first item; cap reached at the critic after a valid research result; no model call after the cap (a client that fails when called again); every capped item holds the same kinds of facts and links as an accepted one

**Checkpoint**: User Story 4 works on its own and all tests pass.

---

## Phase 7: User Story 5 - One trace, an extended allow-list, no sensitive values (Priority: P1)

**Goal**: a replayed run gives one tree of spans with only table fields.

**Independent Test**: replay a run with seeded sensitive values and read every span and line (T017).

- [X] T015 TEST-FIRST [US5] Extend the field table per [contracts/spans-and-fields.md](contracts/spans-and-fields.md) and research R8 (REQ-020, US5-AS3, AS4, AS7). In `application/settings_models.py` add the names to `LogFieldName`; in `application/log_fields.py` add the fixed lists and ranges (`agent` is `research` or `critic`; `model` must equal a deployment name from the settings, passed to `safe_fields` as a set, never decided by a pattern; `verdict`, `item_result`; whole-number ranges for `input_tokens`, `output_tokens`, `cost_micro`, `round`, `items`, `model_calls`, `tool_calls`) and the events `research_run_item` and `research_run_finished`; raise `SETTINGS_VERSION` to 20; add the names to `config/logging.yaml`; document the rows and the version in `docs/brd/08-configuration.md`; update the callers of `safe_fields` in `infrastructure/telemetry/logs.py` and `traces.py`. Tests in `tests/unit/test_log_fields_extended.py`: every new field accepts its fixed values and range ends and rejects a value outside, a free-text reason, a model name not in the settings and a negative count (the field is left out, the event becomes `unknown_event` only for `event`); `logging.allowed_fields` can only narrow and a name outside the table stops start-up; existing log-field and settings tests are updated for version 20 and still pass
- [X] T016 [US5] Add `application/spans.py` (`SpanName`, the `Spans` port with `span(name, **fields)` as a context manager and `set(**fields)`, `NoSpans`) and implement it in `infrastructure/telemetry/traces.py` (`Tracing.span`, `CommandSpan.activate()` making the command span current, span names accepted from `Command` or `SpanName`, an optional `sink` for tests) per research R3 (REQ-019, US5-AS1, AS8). The rebuilder still copies only table fields and sets `library_span` for any other name. Tests in `tests/unit/test_run_spans.py` (first part): nesting through the current context across `await`; a span ends on an exception; an unknown name becomes `library_span`; a free-text attribute is dropped; an exporter that fails never changes the caller's result
- [X] T017 [US5] Add `application/traced.py` (`TracedModelClient`, `TracedTools`, the run accumulator) and wire the `workflow`, `item`, `research`, `send_back` and `critic` spans in `steps.py` and `run.py`, `RunSummary` from the accumulator, and the `research_run_item` and `research_run_finished` lines (REQ-019, REQ-021, REQ-022, REQ-027, US5-AS1, AS2, AS5, AS6, AS9). `TracedModelClient` opens one `agent_call` span per agent run (all its model requests) and records agent, model from the settings, tokens, cost, duration and outcome from the `CallResult` only; `TracedTools` opens one `tool_call` span with the tool name and `shortened`; the facts reader's calls sit under the `item` span. Tests in `tests/unit/test_run_spans.py`: the tree is command, workflow, item, steps, agent calls, tool calls, in order, with the second research run as `send_back` and round numbers; every span is ended on accept, reject, block, filter, cap and error; each agent span holds the agent, model, tokens, cost and outcome and no prompt, answer, argument or tool result; the workflow span and `RunResult.summary` hold equal totals of duration, tokens, cost, calls and failures; no framework span is exported and the framework's `SENSITIVE_DATA_ENABLED` is false; seeded sensitive values and a seeded instrument name and ISIN appear in no exported span or captured log line

**Checkpoint**: User Story 5 works on its own and all tests pass.

---

## Phase 8: User Story 6 - First end-to-end test (Priority: P1)

**Goal**: one test goes from the synthetic import through the policy rules to an accepted and a rejected item.

**Independent Test**: run `tests/integration/test_research_run_e2e.py` (T019).

- [X] T018 [US6] Move the demo import helpers of `tests/integration/test_demo_portfolio.py` (`load_demo`, `loaded`, `give`, `run`, `ledger` and what they need) into `tests/integration/demo_support.py` and make both tests use it (research R10). Verify: `uv run pytest tests/integration/test_demo_portfolio.py` passes unchanged in count and result, and `uv run ruff check tests` is clean
- [X] T019 [US6] Write `tests/integration/test_research_run_e2e.py` with scripted model answers through the real client and guard (cases: accept, reject, revise then accept; no recordings, since requests hold fresh database results) (REQ-023, REQ-018, REQ-021, US6-AS1 to AS7). On a throwaway PostgreSQL container: import the synthetic demo portfolio; apply the Phase 2 policy rules with a `FrozenClock`; build the trigger of a rule that fired with `trigger_from_policy_result`; seed public evidence with `tests/research_seed.py` and the sensitive values of `SENSITIVE`; run `ResearchRun` over the real tools and the replay client with `TracedModelClient`, `TracedTools` and a span sink. Assert: the first case ends Accepted, the second `critic_rejected`, both with facts and links; every captured request body, log line and exported span is free of every `SENSITIVE` value and of every name in `NEVER_SENT`; a helper that does leak makes the search fail (as in `test_research_privacy.py`); the test makes no network call and calls no live model. Verify with the single file by path

**Checkpoint**: User Story 6 works on its own and all tests pass.

---

## Phase 9: Polish

- [X] T020 Update the documentation: `docs/architecture/agents.md` (critic section with the typed `CritiqueResult`, `Issue`, the end reasons and the review note; workflow section), `docs/architecture/context.md` (the `orchestration/research_run/` modules, `application/spans.py` and `traced.py`, the ADR-0022 import rule), `docs/architecture/test-strategy.md` (the first end-to-end test and its place in NFR-054), and `docs/phases/phase-03-first-agents.md` (slice 7 status `in progress`, spec link `029`). Verify: `docs/README.md` index lists ADR-0022; no link is broken (grep for `ADR-0022` and `029-critic-research-workflow`)
- [X] T021 Run every check of `CLAUDE.md`: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`, `uv run lint-imports`, `uv run python scripts/check_broker_signatures.py`, `uv run pytest --ignore=tests/integration -n auto`. Fix what fails. Do not run the integration folder
- [X] T022 Run the validation of [quickstart.md](quickstart.md), steps 1 to 4 and 6, and step 5 as the single file by path. Report each result and the count of tasks done

---

## Dependencies & Execution Order

- T001 first (ADR, contracts, spike). Then T002, T003 and T004 in parallel. Then US1 (T005 to T009), US2 (T010), US3 (T011, T012), US4 (T013, T014), US5 (T015 to T017), US6 (T018, T019), Polish
- T005 and T006 can run in parallel with T007 after T003. T008 needs T002 to T007. T009 needs T008. T011 can start after T005 and does not need the workflow. T012 needs T008 and T011. T013 and T014 need T012. T015 can start after T003 and in parallel with T005 to T014, but T017 needs T008, T015 and T016. T018 can start any time. T019 needs T014 and T017
- Within a story, finish each task, with its tests passing, before starting the next

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1 to AS4, AS5 (REQ-005, REQ-006, REQ-007) | T008, T007 | `tests/unit/test_research_run.py`, `tests/unit/test_item_facts.py` |
| US1-AS3 (equal replay) | T009 | `tests/unit/test_research_run.py` |
| US2-AS1, AS5 (REQ-001, REQ-002, REQ-004) | T006, T004 | `tests/unit/test_critic_agent.py`, `tests/contract/test_critique_schema.py` |
| US2-AS2 (REQ-003) | T005 | `tests/unit/test_critic_input.py` |
| US2-AS3, AS4, AS6, AS7 | T010 | `tests/unit/test_critic_agent.py`, `tests/unit/test_research_run.py` |
| US2-AS8 (REQ-018 version record, REQ-025) | T004 | `tests/unit/test_critic_instructions.py`, `tests/contract/test_critique_schema.py` |
| US3-AS1, AS2, AS3, AS4, AS5, AS8, AS9 (REQ-008, REQ-009, REQ-011) | T012, T011 | `tests/unit/test_research_run.py`, `tests/unit/test_research_review_note.py` |
| US3-AS6 (REQ-026) | T009 | `tests/unit/test_research_run.py` |
| US3-AS7 (REQ-010) | T002 | `tests/unit/test_critic_loop.py` |
| US4-AS1, AS2, AS3, AS4, AS8, AS9 (REQ-012, REQ-013, REQ-015, REQ-017) | T013 | `tests/unit/test_research_run.py`, `tests/unit/test_item_results.py` |
| US4-AS5, AS6 (REQ-014) | T014 | `tests/unit/test_research_run.py` |
| US4-AS7 (REQ-016) | T007, T013 | `tests/unit/test_item_facts.py`, `tests/unit/test_research_run.py` |
| US5-AS1, AS2, AS8 (REQ-019) | T016, T017 | `tests/unit/test_run_spans.py` |
| US5-AS3, AS4, AS7 (REQ-020) | T015 | `tests/unit/test_log_fields_extended.py` |
| US5-AS5, AS6, AS9 (REQ-021, REQ-022, REQ-027) | T017 | `tests/unit/test_run_spans.py` |
| US6-AS1 to AS7 (REQ-023) | T019 | `tests/integration/test_research_run_e2e.py` |
| REQ-024 (recorded verdicts, limits, blocks, cap) | T010, T012, T013, T014 | the recordings and tests of those tasks |
| REQ-021 (seeded values in prompts, lines, spans) | T017, T019 | `tests/unit/test_run_spans.py`, `tests/integration/test_research_run_e2e.py` |
| ADR-0022 and the import rules (plan, Summary) | T001 | verify: `uv run lint-imports` passes, fails on a temporary bad import; the spike test passes |
| Documentation of the slice (plan, Parts) | T020 | verify: grep finds `ADR-0022` in the index and `029-critic-research-workflow` in the phase file |

Every acceptance scenario and every REQ in spec.md appears here.
