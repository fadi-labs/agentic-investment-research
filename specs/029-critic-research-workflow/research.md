# Research: Critic loop and research workflow

Each entry: decision, rationale, alternatives. Facts were read from the code on `main` (specs 023 to 028) and from the installed framework (`agent-framework-openai==1.19.1`).

## R1. Orchestration engine

**Decision.** Use the Agent Framework's workflow engine (`WorkflowBuilder`, `Executor`, conditional edges, a cycle for the send-back), in one file, `orchestration/research_run/framework.py`. Write **ADR-0022** that amends ADR-0021's last bullet, and allow that one import in the import-linter contract. The executors do nothing but call framework-free step functions in `steps.py`, which hold all behaviour and are unit-tested without the engine.

**Rationale.** The maintainer chose it (ADR-0004 and the phase file say "Agent Framework workflow"; ADR-0021 asked for a revisit at this slice). ADR-0021's concern was counting, recording and privacy of each call. Those stay in `ModelClient`, because the agents are ours and call the client port; the engine only moves a message between executors. No framework agent, middleware or `function_invocation` is used.

**First task.** A small spike test confirms the API for a conditional edge and a cycle, that an executor can await our async agents, that an exception inside an executor surfaces for the item boundary, and that no model call is made by the engine. If it cannot, ADR-0022 records the fallback to plain orchestration and the spec's wording changes by approval.

**Alternatives.** Plain async orchestration (rejected by the maintainer; simplest, keeps ADR-0021 as is). Framework `Agent` objects inside the workflow (rejected: hides calls from our counting, ADR-0021's finding).

## R2. The next-step rule

**Decision.** `next_step(verdict, rounds_used, max_rounds)` in `domain/critic_loop.py`, pure, with `rounds_used` counting critic reviews: `accept` → `ACCEPT`; `reject` → `REJECT`; `revise` → `SEND_BACK` when `rounds_used - 1 < max_rounds`, else `REJECT`.

**Rationale.** REQ-010: one function, called by the workflow and by any later replay or simulation. A verdict not in the closed set cannot reach it (the schema rejects it first).

**Alternatives.** Keep the rule in the executor (rejected: the architecture rule says decide a business rule in one function, and a replay needs it too).

## R3. Spans

**Decision.** `application/spans.py` defines a port; `infrastructure/telemetry/traces.py` implements it. `TracedModelClient` and `TracedTools` wrap the client and the tools, so agents are unchanged and spans nest through the current OpenTelemetry context (a context variable, correct across `await`). `CommandSpan.activate()` makes the command span current while the use case runs. The rebuilder accepts a span name from the fixed `SpanName` list as well as a `Command`, and still copies only table fields.

**Framework spans.** The workflow engine starts its own OpenTelemetry spans through the global tracer. `Tracing` builds its own `TracerProvider` and never registers it as global, so the engine's spans are no-ops and nothing reaches the export. A test (`test_run_spans.py`) runs the engine and asserts that every exported span is ours. A second assertion checks that the framework's `SENSITIVE_DATA_ENABLED` is false, so even a changed setup could not add model content to a library span.

**Why wrappers.** `application/` may not import OpenTelemetry; the wrappers depend on the `Spans` port, and `infrastructure/` supplies it. Both wrappers keep arguments, prompts and answers out: they read only the agent name, the model name from the settings, the counts and the outcome from `CallResult`.

**Alternatives.** Spans inside each agent (rejected: touches slice 6 and slice 2 code and repeats the logic). The framework's own tracing (rejected: free-text attributes, against NFR-010).

## R4. The send-back message

**Decision.** A revision is a new `ResearchAgent.run` with a `ReviewNote`: the round number and the critic's issues (type, detail). The note is a second `ChatMessage` after the first, built with `domain/documents` (escaped, wrapped as a marked document), so the deployment's document attack detection scans it like any retrieved text. The first message, its allowlist check and the tools are unchanged. The note is not an allowlist field because it holds no data about the portfolio or the instrument; it holds what a model wrote about allowlisted input.

**Rationale.** The research agent keeps no state, never repairs a result and runs every check on every result, so a note cannot make a result pass. A planted instruction in the note (a critic that was misled) cannot change the tools, the schema or the limits, which are set in code.

**Risk.** Model text goes to a model without a content check of ours. Covered by the marking, the guardrail and the full checks; recorded in the spec's edge cases.

**Alternatives.** Put the issues into the trigger payload (rejected: the allowlist would need a new field, a non-goal of this slice). A fresh critic-written revision of the result (rejected: the critic would produce content).

## R5. Facts and links

**Decision.** `application/item_facts.py` calls the read-only research tools by code with their default arguments for the item's instrument, reads each result with `collect_evidence`, and builds `ItemFacts` (the trigger values, the profile, figures with as-of, and gaps) and the `SourceLink` list (the source references of filings, announcements and news in the window). One function, used on every end, including budget-capped items that never reach a model. It logs one `research_tool_call` line per call like the agent's calls, and its calls get `tool_call` spans under the item span.

**Rationale.** The same tools and allowlist the model sees give the same facts; the figures need no new reader or SQL. Nothing a model wrote is in them.

**Open detail.** The default arguments of each tool come from slice 5's definitions; the first task lists them. If a tool needs an argument the code cannot know, that tool contributes a gap, not a guess.

**Alternatives.** A dedicated reader over the stores (rejected: duplicates the allowlist logic and risks showing a field the tools would refuse).

## R6. What the critic sees

**Decision.** The critic input is the `ResearchResult` as JSON plus the evidence items whose references the claims cite, as `(reference, as-of, marks, values)` and, for a document, its text escaped and marked. Items come from the tool results the research agent saw in that run: `Researched` carries them in memory (`evidence_items`, never in a `repr`, record or log). Where the payload lets one item be isolated by its reference, only that item is sent; where it cannot be isolated, nothing is sent for that reference (never a whole tool result). The result and the items pass through `enforce_prompt_payload` before the request.

**Alternatives.** Re-fetch the evidence for the critic (rejected: it could differ from what research saw). Send all tool results (rejected: breaks "only cited").

## R7. Verdict checks

**Decision.** The critic's answer is parsed by its schema; then `validate_issues` requires at least one issue for `revise` and `reject`. The result of those checks and the model's outcome go through spec 027's `end_state`, which already maps `refused`, `incomplete`, `filtered_output`, `failed`, `budget_reached` and `blocked_input` to the typed ends. New reasons: `critique_invalid`, `critic_rejected`, `workflow_failed`.

**Rationale.** One end-state function, so the critic cannot end an item in a way research cannot.

## R8. New log and span fields

**Decision.** Fixed lists and ranges, all in [contracts/spans-and-fields.md](contracts/spans-and-fields.md). `agent` is the two agent names; `model` must equal a deployment name from the settings (the validators get the set of names, no regular expression decides); counts and cost use whole numbers with their own caps; `verdict` and `item_result` are closed lists; `reason` reuses the existing list, which derives from `Reason`. `logging.allowed_fields` can only narrow, as before. The settings version becomes 20, and `config/logging.yaml` lists the names.

**Alternatives.** One free `detail` field (rejected: free text). A `model` regular expression (rejected: the form of a value cannot prove what it means, `log_fields.py`).

## R9. Recordings

**Decision.** Recordings of both agents, made by hand like spec 027's, in `tests/fixtures/synthetic/recordings/agents/`: accept; revise then accept; revise then revise; reject; each of the four seeded issue types; invalid critique; critic refusal; critic filtered output; critic blocked input; research blocked input; budget reached at the critic; revised run blocked. The end-to-end test uses two: accepted and rejected.

## R10. End-to-end test shape

**Decision.** `tests/integration/test_research_run_e2e.py` reuses the demo import helpers of `test_demo_portfolio.py`, which move to a shared `tests/integration/demo_support.py` so both tests call them. It then reads the stored positions, applies the Phase 2 policy rules with a `FrozenClock`, builds a trigger with `trigger_from_policy_result` for a rule that fired (a review drop in the demo profile, or the nearest rule the demo data trips), seeds public evidence with `tests/research_seed.py`, and runs `ResearchRun` over the real tools and scripted models. It collects every request body from the capturing transport, every log line through the real formatter and every exported span through the test sink, and searches them for `SENSITIVE`. It sits in `tests/integration` (CI runs it; agents do not run the folder).
