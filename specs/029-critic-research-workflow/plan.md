# Implementation Plan: Critic loop and research workflow

**Branch**: `feat/spec-029-critic-research-workflow` | **Date**: 2026-12-21 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/029-critic-research-workflow/spec.md`

## Summary

A critic agent (`agents/critic/`, one call, no tools, strict `CritiqueResult`) reviews a validated research result and the evidence it cited. A workflow in `orchestration/research_run/`, built on the Agent Framework's workflow engine, runs research then critic for each item and sends an item back at most `policy.max_critic_rounds` times. One pure function (`domain/critic_loop.next_step`) decides the next step from the verdict, the rounds used and the limit. Every way an item can end is one of three typed results (Accepted, Insufficient evidence, Blocked), each built with the same deterministic facts and source links. Nested spans (workflow, item, step, agent call, tool call) come from two thin wrappers around the model client and the tools, so the agents stay unchanged. The field table of brd/08 gains agent, model, token, cost, round, verdict and item-result fields. A first end-to-end test goes from the synthetic import through the policy rules to an accepted and a rejected item on recordings.

**Decisions that shaped the plan** (detail in [research.md](research.md)):

1. **Framework workflow, new ADR.** ADR-0021 kept orchestration in our own code and said to revisit it for this slice. The maintainer chose the framework's workflow engine. The plan adds **ADR-0022**, amends ADR-0021, and gives one file (`orchestration/research_run/framework.py`) the right to import `agent_framework`. The executors only call framework-free step functions, and every model call still goes through our client, so counting, recording and privacy are unchanged (R1).
2. **Spans are ours.** The framework's own spans go to the global tracer, which is a no-op here, because our `Tracing` provider is not global. A test proves no framework span reaches the export (R3).
3. **The send-back is a new research run with a marked review note**, a second message of the first request, never a repair (R4). It is the one change to spec 027's agent.
4. **Facts and links come from the same read-only tools, called by code** with no model, so every end state shows the same figures the model could have seen (R5).

## Technical Context

**Language/Version**: Python 3.13, `uv`

**Primary Dependencies**: no new package. Existing: `agent-framework-openai==1.19.1` (its `agent_framework` workflow module, `WorkflowBuilder`, `Executor`), `pydantic`, `opentelemetry-sdk`

**Storage**: none new. Call records stay in slice 2's `agent_calls`. An item result is returned, not stored. Run totals are kept in the result and the workflow span

**Testing**: pytest. Pure functions test-first. Workflow tests on slice 2's replay client with recordings and the fake tools of `tests/research_agent_fakes.py`. One integration test over a throwaway PostgreSQL container, with the real tools and the synthetic demo portfolio. No test reaches a model or the network

**Target Platform**: the maintainer's Windows 11 host; `ubuntu-24.04` in CI

**Project Type**: CLI application, single project

**Performance Goals**: none beyond NFR-054's limit for the integration suite

**Constraints**: no model text in a result's end, log, span or record; no retry of a block or a failure; one decision function for the loop; one function for facts and links; `agent_framework` imported in one file of `orchestration/`; spans and logs carry only table fields with fixed lists or numeric ranges

**Scale/Scope**: 3 domain modules, 2 application modules, 4 critic modules plus instructions, 5 orchestration modules, one infrastructure wrapper pair, a small change to spec 027's agent, about 9 test files and 10 recordings

**Unresolved facts**: the exact framework API for a conditional edge and a cycle is confirmed by a first task (R1). The default arguments of the six tools for the facts function are read from slice 5's definitions in the same task (R5). No `NEEDS CLARIFICATION` blocks design.

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. The critic judges words and produces no number the app uses. Its issue detail is never matched as evidence or shown as a fact. Facts and links are stored values |
| II. Tested behaviour | Pass. Every scenario has a test below. Test-first: `next_step` and the send-back limit, the end-state matrix, facts and links on every end, the field validators for the new log fields, the seeded-value search over prompts, lines and spans |
| III. Private by default | Pass. The critic input and the review note go through the allowlist or the document marker; spans take only table fields; seeded values are searched in every prompt, line and span |
| IV. Configuration over constants | Pass. `policy.max_critic_rounds` and `models.agents.critic` are the only sources. No new setting. New constants (fixed lists) are marked `# not a setting:` |
| V. Layered modular monolith | Pass. New domain modules import the standard library and the domain only (import contract extended). `application/` has no OpenTelemetry or framework import: spans go through a port, implemented in `infrastructure/telemetry`. One orchestration file imports the framework (ADR-0022) |
| VI. Evidence with provenance | Pass. The critic sees only cited evidence with its marks; facts and links keep as-of times and references; gaps are listed, never filled |
| VII. Untrusted input, read-only tools | Pass. The critic has no tools. The critic's text reaches research only as a marked document. Research's checks run in full on a revised result |
| VIII. Bounded and idempotent | Pass. At most `max_critic_rounds + 1` runs of each agent; no retry of a block; the budget cap ends the rest; replays give equal results |
| IX. One slice at a time | Pass. No triage, assessor, report, `run` command, persisted run record or golden set. The change to spec 027 is the review note and the evidence it hands back |

**ADRs.** ADR-0004 (pipeline, one bounded critic loop) and ADR-0012 (block never retried, never hidden) are followed. ADR-0021 is amended by the new ADR-0022 (workflow engine for orchestration). ADR-0010 layer 1 is followed. A change that is costly to reverse (engine choice) has its ADR, as `.claude/rules/architecture.md` asks.

## Design

### Parts

| File | Change |
| --- | --- |
| `domain/critic_loop.py` (new) | `Verdict`, `IssueType`, `Step` (`ACCEPT`, `SEND_BACK`, `REJECT`), `next_step(verdict, rounds_used, max_rounds) -> Step`, `validate_issues(verdict, issue_types) -> tuple[Finding, ...]`. Stdlib only |
| `domain/item_results.py` (new) | `Stage`, `Fact`, `SourceLink`, `ItemFacts`, `ItemAccepted[T]`, `ItemInsufficient`, `ItemBlocked`, `ItemResult`, `RunSummary`, `end_of_research`, `end_of_critic`. Stdlib only. [data-model.md](data-model.md) |
| `domain/research.py` | `Reason` gains `CRITIC_REJECTED`, `CRITIQUE_INVALID`, `WORKFLOW_FAILED`; the log `reason` list derives from it, so no second list. `Researched` gains `evidence_items` (repr off) for the critic's input |
| `agents/critic/schema.py` (new) | `CritiqueResult`, `Issue`, `SCHEMA_VERSION = "1"`. [contracts/critique.md](contracts/critique.md) |
| `agents/critic/instructions.md`, `instructions.py` (new) | Versioned text; `INSTRUCTIONS_VERSION`, `instructions_hash()` as the research agent does |
| `agents/critic/agent.py` (new) | `CriticAgent.run(result, evidence_items, run_id) -> CritiqueOutcome` (`Critiqued`, `InsufficientEvidence`, `Blocked`): one call, no tools, parse, `validate_issues`, `end_state` from spec 027 |
| `application/critic_input.py` (new) | `critic_payload(result, evidence_items) -> dict`: the result and the evidence items its claims cite, escaped and marked, then `enforce_prompt_payload` |
| `agents/research/agent.py` | `run(..., review: ReviewNote | None = None)`: a review note is a second `ChatMessage` holding the critic's issues as a marked document. Nothing else changes. `Researched` returns the evidence items it saw |
| `application/item_facts.py` (new) | `ItemFactsReader.facts(trigger, profile) -> ItemFacts`: calls the read-only tools by code, collects figures, links and gaps. The one function for every end state |
| `application/spans.py` (new) | `SpanName`, the `Spans` port (`span(name, **fields)` as a context manager with `set(**fields)`), `NoSpans` |
| `application/traced.py` (new) | `TracedModelClient` (decorator over `ModelClient`: one `agent_call` span, tokens, cost, outcome, and the run accumulator) and `TracedTools` (decorator over `ResearchToolsPort`: one `tool_call` span) |
| `application/log_fields.py`, `settings_models.py` | New fields and fixed lists; `LogFieldName` gains the names of [contracts/spans-and-fields.md](contracts/spans-and-fields.md); `SETTINGS_VERSION` 19 to 20 |
| `infrastructure/telemetry/traces.py` | `Tracing.span(name, parent)`, `CommandSpan.activate()` makes the command span current, span names accepted from `SpanName` as well as `Command`, an optional `sink` for tests. The rebuilder still copies only table fields |
| `orchestration/research_run/steps.py` (new) | Framework-free step functions: `research_step`, `critic_step`, `decide_step`, `finish`. They call `next_step` and build results |
| `orchestration/research_run/framework.py` (new) | The only importer of `agent_framework` in `orchestration/`: executors and the `WorkflowBuilder` graph that wrap the step functions ([contracts/workflow.md](contracts/workflow.md)) |
| `orchestration/research_run/run.py` (new) | `ResearchRun.run(items, run_id) -> RunResult`: items in order, one workflow per item, the budget rule, the failure boundary, the totals |
| `interfaces/composition.py` | Builds `CriticAgent`, `ResearchRun`, the traced wrappers and `ItemFactsReader`. Nothing else |
| `pyproject.toml` | Import contracts: new domain modules stdlib only; `orchestration.research_run.framework -> agent_framework` allowed; the ADR-0021 contract renamed to cite ADR-0022 |
| `config/logging.yaml` | Default `allowed_fields` gains the new names |
| `docs/decisions/ADR-0022-framework-workflow-for-research-run.md` (new), `ADR-0021` status line | The decision and the amendment |
| `docs/brd/08-configuration.md` | Field table rows, settings version 20 note |
| `docs/architecture/agents.md`, `context.md`, `docs/phases/phase-03-first-agents.md` | Critic and workflow sections state the typed shapes and end reasons; slice 7 status and spec link |
| `tests/fixtures/synthetic/recordings/agents/research_run/`, `.../critic/` | Recordings of R9 |

### Behaviour

- **Per item.** The workflow for one item has four executors: `Research`, `Critique`, `Decide` and `Finish`. `Research` runs `ResearchAgent` (with the review note on a round after the first). A `Researched` outcome goes to `Critique`; any other outcome goes to `Finish` with the stage `research`. `Critique` runs `CriticAgent` on the result and its cited evidence. `Decide` calls `next_step(verdict, rounds_used, max_rounds)`: `ACCEPT` goes to `Finish` as Accepted, `REJECT` to `Finish` as Insufficient evidence with `critic_rejected`, `SEND_BACK` back to `Research` with the issues. A revised result that ends otherwise goes to `Finish` with its own end; the first result is never used in its place.
- **Rounds.** `rounds_used` counts critic reviews. A `revise` sends back only while the send-backs done (`rounds_used - 1`) are fewer than `max_critic_rounds`. With the default of 1: review 1 `revise` sends back; review 2 `revise` counts as `reject`. With 0, the first `revise` is a `reject`.
- **Facts and links.** `Finish` asks `ItemFactsReader` once, whatever the end, and attaches the result. A failure of the facts reader is a gap list and a log line, never an exception that hides the end (REQ-016, REQ-017).
- **Several items.** `ResearchRun.run` takes the items in order, runs one workflow each and keeps the results in order. When an item ends `budget_reached`, a flag is set and every later item skips both agents and ends `budget_reached` with facts and links. An unexpected exception in one item ends only that item as `workflow_failed` with the step name.
- **Spans.** `run` opens the `workflow` span under the current (command) span, each item opens an `item` span, each executor a step span (`research`, `critic`, `send_back`), the traced client an `agent_call` span, and the traced tools a `tool_call` span. Spans end on every path (context managers).
- **Totals.** The traced client adds each call's tokens, cost, count and failure to a per-run accumulator. `run` puts it in `RunResult.summary` and on the `workflow` span.
- **Logging.** One `research_run_item` line per item (outcome, `item_result`, `reason` per reason, `round`) and one `research_run_finished` line, names and counts only.

### Tests

| Area | Test file | Notes |
| --- | --- | --- |
| `next_step` and `validate_issues` | `tests/unit/test_critic_loop.py` | Test-first. Every verdict, round and limit, including 0; revise without issue |
| Critic schema contract | `tests/contract/test_critique_schema.py` with `tests/agent_schema_contract.py` | Unchanged helper; field added without version bump fails |
| Critic instructions | `tests/unit/test_critic_instructions.py` | Hash changes with one word; statements the spec requires are present |
| Critic input | `tests/unit/test_critic_input.py` | Only cited evidence; document text marked and escaped; no portfolio field; a field outside the allowlist fails the test, not dropped |
| Critic agent | `tests/unit/test_critic_agent.py` | Recorded verdicts: unsupported claim, overconfidence, missing bear case, stale data, accept with issues, invalid answer, refusal, incomplete, filtered, blocked, budget |
| Review note | `tests/unit/test_research_review_note.py` | Marked as a document; cannot change tools, schema, limits; a revised result is fully checked |
| Facts and links | `tests/unit/test_item_facts.py` | Same facts on every end state; gaps listed; no model text |
| End-state matrix | `tests/unit/test_item_results.py` | One row per research end, critic end and stage |
| Workflow | `tests/unit/test_research_run.py` | accept; revise then accept; revise twice; reject; limit 0 and 2; revised run blocked; block of one item; filtered output; budget cap in a list; unexpected error; empty list; equal results on replay |
| Spans and fields | `tests/unit/test_run_spans.py`, `tests/unit/test_log_fields_extended.py` | Tree shape and order; every span ended; table fields only; bad values left out; no framework span; `logging.allowed_fields` narrows only |
| End to end | `tests/integration/test_research_run_e2e.py` | Demo import, policy rules, trigger, accepted and rejected items, seeded values searched in every prompt, line and span |

Recordings carry no real data and no credential.

## Complexity and risks

- **Framework engine.** The workflow engine adds an indirection and a second span source. The wrappers and tests in R1 and R3 hold the guarantees. If the engine cannot keep a counted, private, single-call path (it only calls our step functions), the first task fails and the plan falls back to plain orchestration through ADR-0022's own fallback clause.
- **Critic input size.** The critic sees whole cited evidence items. Slice 5's size limits already bound them; `models.agents.critic.max_output_tokens` bounds the answer.
- **Review note is model text sent to a model.** It is escaped and marked as a document, so the deployment's document attack detection covers it, but it cannot be proven free of a planted instruction. The checks of spec 027 hold even if the research agent obeys it (R4).
- **Wider evidence than "cited".** Trimming to the cited items depends on the payload shape of spec 026; where an item cannot be isolated, nothing is sent for that reference (R6), so the critic never sees uncited evidence.
