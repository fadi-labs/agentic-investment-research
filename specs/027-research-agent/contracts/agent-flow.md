# Contract: the agent

```python
class ResearchTools(Protocol):          # slice 5; named here as the agent uses it
    def definitions(self) -> Sequence[Mapping[str, JsonValue]]: ...
    def call(self, name: str, arguments: str) -> Mapping[str, JsonValue]: ...   # an envelope or {"error": ...}; never raises

class ResearchAgent:
    def __init__(self, client: ModelClient, tools: ResearchTools, settings: AgentSettings,
                 narrowing: Narrowing, clock: Clock) -> None: ...
    async def run(self, trigger: Trigger, profile: InstrumentProfile, run_id: int) -> ResearchOutcome: ...
```

## Flow

1. Validate the trigger. Invalid → `InsufficientEvidence(invalid_trigger)`, no call.
2. Build the first input: one user message, the JSON of `{trigger, instrument}`, after `enforce(payload, allowed_for(narrowing))`. A `DisallowedField` is a bug: the item ends `check_failed` and the path is logged.
3. `deadline = clock.now + timeout_seconds`; `tool_calls = 0`; `evidence = ToolEvidence from the trigger values`.
4. Loop:
   - If `clock.now >= deadline` → end `timeout`.
   - `CallResult = await client.call(context, request)`; `outcome != completed` → `end_state`.
   - If `result.requests`: for each request in order:
     - `tool_calls == max_tool_calls` → end `tool_limit` (not executed).
     - `clock.now >= deadline` → end `timeout`.
     - `envelope = tools.call(name, arguments)`; `tool_calls += 1`; add `collect_evidence(envelope)`; append `ToolCallItem` and `ToolResultItem` (output = the JSON text of the envelope).
     - Continue the loop.
   - Else parse `result.text` into `ResearchResult` (`schema_invalid` on failure, paths only), run the checks, call `end_state`.
5. The request holds `tools=definitions()`, `schema=OutputSchema("ResearchResult", strict_schema(ResearchResult))` and `instructions` on every call. The tool results sent back are the envelopes as the tools returned them, already allowlisted by the tools.

## Rules

- A tool call whose arguments are not valid JSON goes to `tools.call` as given; the tool answers with its own error, which the model sees.
- A request for a tool not among the six goes the same way (`unknown_tool` from the tool).
- A model answer with text **and** requests: requests first; the text is dropped, never read (edge case of the spec).
- No retry, no re-ask, no edit of text. A second call after a failed check does not exist.
- The agent never logs or stores text. One `research_item` log line at the end.
