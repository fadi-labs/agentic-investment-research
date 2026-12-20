# Research: Research agent

Decisions that the plan rests on. Each has a decision, a reason and the alternatives.

## R1. Slice 2's port cannot run a tool loop

**Finding**: `application/model_responses.py::_tool_calls` returns tool names only ("never an argument"); `CallResult.tool_calls` is `tuple[str, ...]`; `ChatMessage.role` is `system | user | assistant`. The framework adapter turns each message into one text `Message`. A stateless Responses call that continues after a tool call needs the model's `function_call` item (call id, name, arguments) and a `function_call_output` item with the same call id.

**Decision**: add, without changing existing behaviour: `ToolRequest(call_id, name, arguments)` returned in `CallResult.requests` (excluded from `repr`, never stored or logged; the record keeps names and a count as now), and input items `ToolCallItem` and `ToolResultItem` beside `ChatMessage`. The adapter maps them to the framework's function call and result content. The request shape check accepts them.

**Why**: ADR-0014 asks for full input on every call; the loop needs these two items. The no-argument rule (REQ-005 of spec 023) is about logs and records; returning arguments to the caller that must execute them does not break it.

**Alternatives**: let the framework run the loop (`function_invocation_configuration` on) — rejected: slice 2 turned it off so each call is one counted, recorded request, and `max_tool_calls` must be ours. Pack tool results into a user message as text — rejected: the model would see them as user text, not tool output, and document-attack detection treats them differently (ADR-0012).

## R2. Slice 5 interfaces are assumed from its plan

Used names: `ResearchTools.definitions()`, `ResearchTools.call(name, arguments) -> envelope or error`, `allowed_for(narrowing)`, `enforce(payload, allowed)`, `Narrowing`, the envelope `{tool, instrument, generated_at, data, notes, shortened}` and the error `{error: {code, message, argument}}`. The contract [tool-evidence.md](contracts/tool-evidence.md) lists the fields the evidence walker reads. If a name differs when slice 5 merges, change the contract and one module (`application/research_evidence.py`).

## R3. Where each piece lives

**Decision**: pure checks in `domain` (stdlib only, so they are testable and import-linted), the evidence walker and trigger builder in `application` (they know tool result shapes), the loop in `agents/research/`, the strict-schema helper in `agents/schema_contract.py` so later agents reuse it.

**Why**: Layers contract: `agents | infrastructure` sit above `application`, which sits above `domain`. The loop depends on the `ModelClient` and a tools port only.

**Alternative**: all checks in `agents/research/` — rejected: the critic (slice 7) and later agents reuse the claim and figure checks, and agents must not import each other.

## R4. The result shape is typed beyond agents.md

`agents.md` lists `bull_points[]`, `claims[] {text, source_ref, as_of, basis}` and `key_metrics[]` without element shapes. Spec scenarios need a point to name its claims (US 2 AC 6) and a metric to carry a value, unit and source. **Decision**: `Point {text, claim_indexes[]}`; `what_happened` and `why_it_matters` are `Point`s; `KeyMetric {name, value (decimal string), unit, source_ref, as_of}`; `Claim {text, source_ref | null, as_of | null, basis | null}` with exactly one of `(source_ref, as_of)` together or `basis`. Money and quantities are decimal strings, never floats. `schema_version` is `"1"`. `agents.md` gets the shapes.

**Why strict-compatible**: strict mode needs every field required, optionals nullable, no unions beyond null. "Exactly one of" is a check in code, not in the schema.

## R5. Evidence comes only from structured fields

A tool result holds numbers and references in two places: structured fields and the text of documents. A model can be steered by the latter. **Decision**: `collect_evidence` walks a fixed table of field names per tool (reference, as-of or published time, values, labels, zone bounds, notes and marks) and never reads `text` or `title` of a document. A document's own `source_ref` field is a structured field and counts; a URL inside its text does not.

## R6. The matching rule and what counts as a figure

**Decision** (REQ-008): a figure token is a number not touching a letter, a hyphen or a digit group other than its own separators, with an optional unit: `%`, an ISO currency code, or a symbol from a small table (`$`, `€`, `kr`, `£`). ISO dates (`YYYY-MM-DD`) are read first and compared with as-of and published times. `Q3`, `FY2025`, `10-K`, `H1` and ISINs are labels, not figures, because they touch letters or hyphens. Written decimals count digits after the one decimal separator; thousands separators are removed; a comma that is not followed by exactly three digits is a decimal comma. Evidence carries a unit tag by tool and field (`price:<currency>`, `percent`, `count`, `plain`); a written figure matches only a value with the same tag, so a bare number matches only `plain` values. Rounding is `Decimal.quantize` with `ROUND_HALF_UP`, which is half away from zero.

**Why**: shortened is allowed, sharpened is not; units cannot be mixed up; constants are format rules, each `# not a setting:`.

**Alternatives**: a relative tolerance (e.g. 0.5%) — rejected: needs a setting and review (REQ-021) and lets a wrong number pass. Compare as strings — rejected: `12.3` vs `12.30`.

**Cost**: a good answer that writes a price without its currency fails. The instructions require the unit; recordings keep this honest.

## R7. Forward-looking wording

**Decision**: a short list of case-insensitive patterns (price target, target price, will reach, will rise, will fall, forecast, expected to rise or fall, predict) checked on the text of the result's prose fields. It is a backstop, not a proof; a prediction written as a number already fails the figure check. The list is a constant with `# not a setting:`; extending it needs review.

**Alternative**: ask a model to judge — rejected: no model in the checks (REQ-022, principle I).

## R8. Technical-only basis

A point is technical-only when it names at least one claim and every sourced claim it names comes from `get_technicals` evidence. A claim marked `inference` or `unknown` does not make a point non-technical. The source of a reference is known because the evidence maps each `source_ref` to its tool.

## R9. Recorded cases

Fourteen recordings under `tests/fixtures/synthetic/recordings/agents/research/`, each a folder of requests and responses in the format of spec 023: normal, missing data (no technicals), conflicting sources, unsourced claim, invented number, derived number, invented price zone, invented label, planted instruction resisted, planted instruction obeyed, refusal, output cut off, filtered output, blocked input. Budget, tool limit, timeout and schema-invalid cases are built in the test from small stubs of the client. All data is made up.

## R10. The item time limit

Slice 2 applies `timeout_seconds` to one call. **Decision**: the agent adds an item deadline of the same setting, read from the clock before each model call and each tool call. A call that has started may overrun by its own timeout, which is bounded by slice 2. The item ends `timeout` when the deadline passes between steps or when a call ends `failed` with `timeout`.

**Alternative**: pass a shrinking timeout to each call — rejected: slice 2 forbids callers changing limits (REQ-016).

## R11. Trigger from a policy result

`PolicyResult` (`domain/investment_policy.py`) has `rule`, `instrument`, `value`, `limit`, `status`, `reason`. **Decision**: `Trigger.rule` is `rule.value`; `Trigger.values` is `{value_pct, limit_pct}` as `Decimal` percentages (value times 100 in code) and `status`; `reason` text and `provenance` are left out because they are not on the allowlist. The caller supplies the id, detection time and holding kind. A result with no instrument or no value gives no trigger.
