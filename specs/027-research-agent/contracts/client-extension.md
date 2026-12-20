# Contract: the additive change to slice 2's client

Goal: let a caller run a tool loop without breaking any rule of spec 023.

## Types (`application/model_calls.py`)

```python
@dataclass(frozen=True)
class ToolRequest:  # returned to the caller only
    call_id: str
    name: str  # same sanitised form as today
    arguments: str = field(repr=False)


@dataclass(frozen=True)
class ToolCallItem:
    call_id: str
    name: str
    arguments: str = field(repr=False)


@dataclass(frozen=True)
class ToolResultItem:
    call_id: str
    output: str = field(repr=False)


InputItem = ChatMessage | ToolCallItem | ToolResultItem
ModelCallRequest.input: Sequence[InputItem]
CallResult.requests: tuple[ToolRequest, ...] = ()
```

## Rules that stay

- `CallResult.tool_calls` (names) and the record's tool-call names and count are unchanged. `requests` is never written to a record, a log, a trace or an error, and is out of `repr`.
- A request with no `call_id` or a name or call id outside the sanitised form is returned with name `unknown` and a generated id; the caller answers it with the tool's `unknown_tool` error.
- `store` is false, no `previous_response_id`, full input on every call (REQ-001 of spec 023). The adapter maps `ToolCallItem` to a function call content and `ToolResultItem` to a function result content with the same `call_id`; the request shape check accepts exactly these two items besides messages.
- The replay client receives the body Foundry would receive, including the two items, so recordings of a loop match whole bodies.

## Tests

`tests/unit/test_model_calls.py` (extended): arguments are returned and absent from `repr`, the record and every log line; a request with an odd name is `unknown`; all existing tests pass unchanged. `tests/unit/test_model_responses.py`: `classify` returns the requests from a recorded `function_call` item.

## Checked

The framework (1.29.0) serialises `Content.from_function_call` and `Content.from_function_result` as `function_call` and `function_call_output` items with the same `call_id` (research R1). The generated `id` field on the call item is a risk with `store` false (research R12).
