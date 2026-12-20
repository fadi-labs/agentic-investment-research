# Contract: the agent

Slice 5's real interfaces (`application/research_tools.py` on `main`), as the agent uses them:

```python
class ResearchTools:  # slice 5, used as is
    narrowing: Narrowing  # property

    def definitions(self) -> tuple[ToolDefinition, ...]: ...  # each has .as_json()
    def call(
        self, name: object, arguments: object
    ) -> ToolResult | ToolError: ...  # sync; never raises


# ToolResult.payload: Json, .json() -> str      ToolError.payload / .json()
def enforce_prompt_payload(
    payload: object, narrowing: Narrowing
) -> None: ...  # raises DisallowedField(path)
```

The agent depends on a small port in `application` that `ResearchTools` satisfies by shape (`definitions`, `call`, `narrowing`), so tests use a fake.

```python
class ResearchAgent:
    def __init__(
        self,
        client: ModelClient,
        tools: ResearchToolsPort,
        settings: AgentSettings,
        clock: Clock,
    ) -> None: ...
    async def run(
        self, trigger: Trigger, profile: InstrumentProfile, run_id: int
    ) -> ResearchOutcome: ...
```

The narrowing comes from `tools.narrowing`, so the prompt and the tool results are narrowed the same way and no second value exists.

## Flow

1. Validate the trigger. Invalid → `InsufficientEvidence(invalid_trigger)`, no call.
2. Build the first input: one user message, the JSON of `{trigger, instrument}`. Call `enforce_prompt_payload(payload, tools.narrowing)` on the payload before it is sent. A `DisallowedField` is a bug: the item ends `check_failed` with the path `prompt.<path>`, and the path is logged as the `refused_path` field of the `research_item` line (field names only, never a value).
3. `deadline = clock.now + timeout_seconds`; `tool_calls = 0`; evidence starts from the trigger values.
4. Loop:
   - `clock.now >= deadline` → end `timeout`.
   - `CallResult = await client.call(context, request)`; `outcome != completed` → `end_state`.
   - If `result.requests`: for each request in order:
     - `tool_calls == max_tool_calls` → end `tool_limit` (not executed).
     - `clock.now >= deadline` → end `timeout`.
     - Parse `request.arguments` as JSON. If it is not valid JSON, use `ToolError("invalid_arguments", "The arguments must be a JSON object.")` as the result and do not call the tool; otherwise `answer = tools.call(request.name, parsed)`.
     - `tool_calls += 1`. If `answer` is a `ToolResult` about the item's own instrument (its `instrument.isin` equals `trigger.instrument`), add `collect_evidence(answer.payload)`; a result about any other instrument is not evidence, whatever references it holds, and is still sent back to the model. If the walker raises (a conflict of two times for one reference, or a shape it cannot read), the item ends `check_failed` with the path `evidence`, and the error class is logged with no message and no model content, as for a check that raises. Append `ToolCallItem(call_id, name, arguments)` and `ToolResultItem(call_id, answer.json())`.
   - Else parse `result.text` into `ResearchResult` (`schema_invalid` on failure, paths only), run the checks, call `end_state`.
5. Every request holds `tools=[d.as_json() for d in tools.definitions()]`, `schema=OutputSchema("ResearchResult", strict_schema(ResearchResult))` and `instructions`.

## Rules

- `tools.call` takes the unchanged name; an unknown tool gets slice 5's `unknown_tool` error, which the model sees and which counts as a call.
- A model answer with text **and** requests: requests first; the text is dropped, never read.
- A tool error sent back holds codes and names only (slice 5), so it is safe to send.
- No retry, no re-ask, no edit of text. A second call after a failed check does not exist.
- The agent never logs or stores text. One `research_item` log line per reason at the end (one `ok` line when researched).
