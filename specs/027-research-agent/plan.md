# Implementation Plan: Research agent

**Branch**: `feat/spec-027-research-agent` | **Date**: 2026-12-20 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/027-research-agent/spec.md`

## Summary

A research agent in `agents/research/` takes one `Trigger` and an instrument profile, runs a bounded tool loop against slice 5's `ResearchTools` through slice 2's `ModelClient` port, and ends in one `ResearchOutcome`: a validated `ResearchResult`, an "Insufficient evidence" end with reason codes, or a blocked end. All judging is deterministic code in `domain/research_checks.py` (pure functions, `Decimal`, no model): schema, claim sources, figure matching under the rounding rule, technical-only basis, forward-looking wording. One function, `end_state`, decides the outcome from the model outcome and the checks. Nothing is repaired or retried.

**Two findings that shaped the plan.**

1. Slice 2's client cannot run a tool loop yet. `CallResult.tool_calls` holds tool **names** only, never arguments or call ids ([research.md](research.md) R1), and `ChatMessage` has no tool-call or tool-result item. The agent cannot answer a tool request without both. The plan makes one small, additive change to slice 2's port ([contracts/client-extension.md](contracts/client-extension.md)): the request carries arguments and call ids in the returned result only (never stored, never logged, out of `repr`), and the input accepts tool-call and tool-result items. Records, outcomes and cost are unchanged.
2. Slice 5 is on `main` (spec 026). The plan uses its real interfaces, checked against the code: `ResearchTools.definitions()` (objects with `as_json()`), `ResearchTools.call(name, arguments) -> ToolResult | ToolError` (sync, never raises, arguments already parsed), `ResearchTools.narrowing`, and `enforce_prompt_payload(payload, narrowing)`. The payload shape the evidence walker reads is in [contracts/tool-evidence.md](contracts/tool-evidence.md). The module is named `research_tool_evidence.py` because `application/research_evidence.py` is slice 5's document builder.

## Technical Context

**Language/Version**: Python 3.13, `uv`

**Primary Dependencies**: none new. Existing: `pydantic` (schema, strict JSON schema), `decimal`, `re`, `hashlib`, `json`, `unicodedata`

**Storage**: none new. The call's hashes, counts and names go into slice 2's `agent_calls`. The outcome of an item is returned to the caller, not stored here (the workflow stores it, slice 7)

**Testing**: pytest. Checks are pure and test-first. Agent tests run on slice 2's replay client with recordings and a fake `ResearchTools` at its port; one test class seeds a throwaway PostgreSQL container for the sensitive-value search through the real tools. No test reaches a model or the network (network guard on)

**Target Platform**: the maintainer's Windows 11 host; `ubuntu-24.04` in CI

**Project Type**: CLI application, single project

**Performance Goals**: none. Bounded by `max_tool_calls`, `timeout_seconds` and `max_output_tokens`

**Constraints**: no model-produced number, label or zone passes unmatched; no repair, no retry; no prompt, output, tool result or document text stored or logged; agent depends on the `ModelClient` port, not the framework; one input path through the allowlist

**Scale/Scope**: 3 domain modules, 2 application modules, 4 agent modules plus the instructions file, a small additive change to slice 2's port and adapter, about 8 test files and 14 recordings

**Unresolved facts**: slice 5's exact envelope field names (confirmed when it is on `main`; R2). The wording list of `price_prediction` is a backstop, not a proof (R7). No `NEEDS CLARIFICATION` blocks design.

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. The model produces words; every figure it writes is matched to a tool value with `Decimal` by code, and an unmatched one fails the item. The trigger's percentages are computed in code |
| II. Tested behaviour | Pass. Every scenario has a test below. Test-first: the matching rule (rounding, unit, format), the claim check, the figure check for labels and zones, `end_state`, the limits, the seeded-value search, planted instructions |
| III. Private by default | Pass. The prompt, the trigger and every tool result go through slice 5's allowlist (`enforce_prompt_payload`) as the last step. Trigger values are percentages and names only. Logs and records hold names, hashes, counts, reason codes and field paths |
| IV. Configuration over constants | Pass. Model and limits come from `models.agents.research`. No new setting. Constants left are format rules of the matching rule and the wording list, each marked `# not a setting:` (R6, R7) |
| V. Layered modular monolith | Pass. `domain/research.py`, `domain/research_checks.py` and `domain/written_figures.py` import only the standard library. `agents/research/` imports `application` and `domain` only; `interfaces/composition.py` builds the agent. Import-linter contracts are added for the new domain modules |
| VI. Evidence with provenance | Pass. A claim is accepted only with a source reference and as-of that a tool returned in this call; stale and missing values stay visible; the outcome carries the tool-reported gaps |
| VII. Untrusted input, read-only tools | Pass. Only the six read-only tools. Evidence is read only from a tool result's structured fields, never from inside a document. Instructions say documents are evidence only; the checks hold when the model obeys a plant anyway |
| VIII. Bounded and idempotent | Pass. Tool calls, time and output tokens are bounded and stop cleanly. A block is never retried. The agent keeps no state |
| IX. One slice at a time | Pass. No critic, workflow, spans, golden set, prediction or category. The change to slice 2's port is the minimum this slice cannot work without (R1) |

ADR-0004 (pipeline), ADR-0010 (layer 1 on recordings) and ADR-0014 (Responses API, stateless, strict) are followed; ADR-0014's "full input on every call" is what the tool loop does. ADR-0005 and ADR-0012 are followed. ADR-0004 and ADR-0016 say "Agent Framework" for agents; the loop here is our own over the framework client, which ADR-0021 records and which amends both.

## Design

### Parts

| File | Change |
| --- | --- |
| `domain/research.py` (new) | `Trigger`, `HoldingKind`, `InstrumentProfile`, `ResearchOutcome` (`Researched`, `InsufficientEvidence`, `Blocked`), `Reason` codes, `Finding` (reason, field path, position; never a value). Stdlib only |
| `domain/written_figures.py` (new) | The matching rule: `parse_figures(text) -> tuple[Figure, ...]`, `Figure(kind, value, decimals, unit)`, `matches(figure, evidence_value)`; rounding half away from zero with `Decimal`. [contracts/checks.md](contracts/checks.md) |
| `domain/research_checks.py` (new) | `ToolEvidence`, `ResultShape` (the checked view of a result), `check_claims`, `check_figures`, `check_technical_only`, `check_forward_looking`, `check_stale_missing`, `run_checks`, `end_state` |
| `application/research_tool_evidence.py` (new) | `collect_evidence(payload) -> ToolEvidence`: walks the structured fields of a tool result by a fixed table of field names; skips `text` and `title` of documents; assigns a unit to each number by tool and field. [contracts/tool-evidence.md](contracts/tool-evidence.md) |
| `application/research_trigger.py` (new) | `trigger_from_policy_result(result, holding_kind, detected_at, id) -> Trigger`: rule name, `value` and `limit` as percentages in code, no amount |
| `application/model_calls.py`, `application/transport.py`-side input types | Additive: `ToolRequest`, `CallResult.requests`, input items for tool call and tool result ([contracts/client-extension.md](contracts/client-extension.md)) |
| `application/model_responses.py` | `classify` also returns the requests (call id, name, argument text); `_tool_calls` names stay as they are for the record |
| `infrastructure/models/framework.py`, `request_shape.py` | Build the input items; the shape check knows the two new item types |
| `agents/schema_contract.py` (new) | `strict_schema(model) -> dict`, `check_strict_compatible(schema)`; used by the agent and by the contract test |
| `agents/research/schema.py` (new) | `ResearchResult` (pydantic), `SCHEMA_VERSION = "1"`, `Claim`, `Point`, `KeyMetric` ([contracts/schema.md](contracts/schema.md)) |
| `agents/research/instructions.md` (new), `agents/research/instructions.py` | The versioned text; `INSTRUCTIONS_VERSION`, `instructions_hash()` over the file bytes after newline normalisation |
| `agents/research/agent.py` (new) | `ResearchAgent.run(trigger, profile, run_id) -> ResearchOutcome`: the tool loop ([contracts/agent-flow.md](contracts/agent-flow.md)) |
| `interfaces/composition.py` | Builds `ResearchAgent` from the client, `ResearchTools` (which holds the narrowing), the research agent settings and the clock. Nothing else |
| `application/log_fields.py` | Event `research_item` on existing fields only (`outcome` incl. `blocked`, `reason`, `gaps`, and `refused_path` for a refused prompt field); the extended fields are slice 7. `config/logging.yaml` needs no change: it already allows those fields |
| `.importlinter` / `pyproject.toml` | A contract: the three domain modules import only the standard library |
| `docs/architecture/agents.md` | Research section states the typed `claims`, `Point` and `KeyMetric` shapes, the `schema_version` and "Insufficient evidence" reasons. No rule changes |
| `docs/architecture/context.md`, `domain-model.md` | New files; the minimal `Trigger` |
| `docs/phases/phase-03-first-agents.md` | Slice 6 status (already `in progress`; `done` after review) |
| `tests/fixtures/synthetic/recordings/agents/research/` | Recordings of R9 |
| `tests/agent_schema_contract.py` (new helper), `tests/contract/test_research_schema.py` | The reusable contract test (US 7) |

### Behaviour

- **One item, one run.** `run` validates the trigger first (`invalid_trigger`, no model call). It builds the input: a user message holding the trigger and the profile as JSON, passed through `enforce_prompt_payload(payload, tools.narrowing)`; the instructions go in `instructions`; the six tool declarations are `definition.as_json()` of `ResearchTools.definitions()`; the output schema is `ResearchResult` in strict mode.
- **Loop.** Call the client. If the outcome is not `completed`, stop through `end_state`. If the answer holds tool requests, handle each in order: over `max_tool_calls` → end `tool_limit` without executing; otherwise `ResearchTools.call(name, arguments)` and append the call and its result as input items, then call again. If the answer holds text and no request, validate it. The elapsed time is checked before every model call and every tool call (`timeout`).
- **Tool evidence.** After each tool call `collect_evidence` adds that result to the `ToolEvidence` of the item. A tool error adds nothing and counts as a call. Evidence also holds the trigger's own values (reference `trigger:<id>`).
- **Validation.** Parse the text as JSON and into `ResearchResult` (`schema_invalid` with field paths only). Then `run_checks` runs every check and collects all findings; one check failing never stops another (REQ-022). A check that raises is turned into the finding `check_failed`.
- **End.** `end_state(model_outcome, findings, evidence_gaps)` is the one function: `completed` with no findings → `Researched`; `blocked_input` → `Blocked`; `budget_reached`, `refused`, `incomplete`, `filtered_output`, `failed` or any finding → `InsufficientEvidence` with codes. Nothing is edited on the way.
- **Gaps.** The outcome of an "Insufficient evidence" end lists the tool-reported gaps (`unavailable`, `stale`, `missing`, `shortened`) as names and paths, so the report can say what was missing.
- **Records.** Each call uses `CallContext(run_id, "research", INSTRUCTIONS_VERSION, instructions_hash(), SCHEMA_VERSION)`. The input hash is slice 2's `canonical_hash` of the first request's input. The agent adds no table.
- **Logging.** One `research_item` line per reason (one `ok` line when researched) with names, counts and codes. Findings carry a path such as `claims[3].source_ref`, never the value.

### Tests

| Area | Test file | Notes |
| --- | --- | --- |
| Matching rule: rounding, units, formats, dates, labels excluded | `tests/unit/test_figures.py` | Test-first. Table-driven; a changed last digit fails |
| Claims, figures, technical-only, forward-looking, stale or missing | `tests/unit/test_research_checks.py` | Test-first. One case per spec scenario; several findings at once |
| `end_state` for every outcome | `tests/unit/test_research_end_state.py` | One row for each of the seven outcomes and for findings |
| Evidence collection | `tests/unit/test_research_tool_evidence.py` | Only structured fields count; text inside a document with a fake reference or figure adds nothing |
| Trigger | `tests/unit/test_research_trigger.py` | No amount, quantity or account; percentages |
| Schema contract | `tests/contract/test_research_schema.py` using `tests/agent_schema_contract.py` | Strict-compatible, known good and bad examples, version bump rule; runs unchanged on a second schema |
| Instructions | `tests/unit/test_research_instructions.py` | Hash changes with one word; expected hash fixed; the statements REQ-015 requires are present |
| Agent on recordings | `tests/unit/test_research_agent.py` | Normal, missing data, conflicting sources, unsourced claim, invented number, invented zone, planted instruction (resisted and obeyed), refusal, incomplete, filtered, blocked, budget, tool limit, timeout, schema invalid |
| Prompt privacy | `tests/integration/test_research_privacy.py` | Throwaway PostgreSQL; seeded values searched in every captured request |
| Client extension | `tests/unit/test_model_calls.py` (extended) | Arguments returned, never in `repr`, record or log; existing tests unchanged |

Recordings carry no real data and no credential (`recordings.md`).

## Complexity and risks

- **Figure parsing is the hard part.** Prose has dates, quarter labels, identifiers and counts. R6 fixes which tokens are figures, and instructions tell the model to write units and ISO dates. A strict rule may fail good answers; that is the safe side, and recordings show the cost.
- **`price_prediction` is a wording backstop** (R7). A prediction written as a bare number fails the figure check anyway; one in words only is caught by the list or later by the critic and live evaluators.
- **Slice 5 dependency.** Merged; the contracts follow its code. A shape change in its payload fails `tests/unit/test_research_tool_evidence.py`, which builds payloads with slice 5's own tools.
