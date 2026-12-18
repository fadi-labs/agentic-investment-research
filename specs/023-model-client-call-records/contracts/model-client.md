# Contract: the model client port

In `application/model_calls.py`. Agents depend on this, never on the framework.

```python
class ModelClient(Protocol):
    async def call(
        self, context: CallContext, request: ModelCallRequest
    ) -> CallResult: ...
```

`ModelCallRequest` holds what the framework needs and nothing else: `agent` (a key of `models.agents`), the input messages, optional tool declarations, optional output schema. The client takes the model, limits and reasoning effort from the settings, never from the caller.

## Guarantees

1. Never raises for a service problem. Every service answer, timeout, block and budget stop is a `CallResult`. It raises only for a programming error (no open run, an unknown agent) and, on purpose, `ModelCallError` when the call store or the rate source fails (REQ-022): a paid call that is not recorded would escape the monthly cap, so the failure is not hidden in a result. The error has a fixed message with no prompt, answer, token or detail of the failure, and its `step` is `store` or `rate`. When the call had completed and only its record failed, `error.result` keeps the result.
2. Exactly one `agent_calls` row is written per call, before `call` returns, including `failed` and `budget_reached`.
3. At most `models.max_retries + 1` requests are sent, within `timeout_seconds` in total: the limit is a wall-clock bound on the whole attempt (token acquisition included), and no attempt starts, after a 401 or a wait, when no time is left. A block, filtered output, refusal, incomplete answer and any HTTP error other than 429 and 5xx are sent once.
4. `store` is false and no continuation field is sent.
5. Nothing is sent to an address other than `models.endpoint`.
6. No prompt, completion, token or key is in the result's logs, errors or the stored row. `CallResult.text` is the only place the answer appears, and it is returned, not stored.

## Outcome table

| Raw answer | Outcome | Safety | Retried |
| --- | --- | --- | --- |
| 200, `status: completed`, no refusal | `completed` | `passed`, or `annotated` with annotations | no |
| 400, code `content_filter` | `blocked_input` | `blocked_input` + categories | no |
| 200, `status: incomplete`, reason `content_filter` | `filtered_output` | `filtered_output` + categories | no |
| 200 with a `refusal` part | `refused` | as the guardrail said | no |
| 200, `status: incomplete`, reason `max_output_tokens` | `incomplete` | as said | no |
| timeout, lost connection | `failed` / `timeout` or `unreachable` | `passed` | yes |
| 429 | `failed` / `rate_limit` | `passed` | yes |
| 5xx | `failed` / `service_error` | `passed` | yes |
| 3xx | `failed` / `redirected` | `passed` | no (never followed, the token is not sent again) |
| 401 | `failed` / `sign_in` | `passed` | no (after one fresh token, see below) |
| 403 | `failed` / `permission` | `passed` | no |
| other 4xx, including 400 without `content_filter` | `failed` / `bad_request` | `passed` | no |
| unreadable or unknown body | `failed` / `unreadable_answer` | `passed` | no |
| month spend at or above the cap | `budget_reached` | `passed` | n/a, nothing sent |
| no price, no rate | `failed` / `no_price`, `no_rate` | `passed` | n/a, nothing sent |

A 401 gets exactly one more attempt with a fresh token (the cached one may have expired), counted as an attempt and bounded by the same limits.

## Ports used by the guard

| Port | Methods |
| --- | --- |
| `ModelTransport` (Phase 1) | `send(ModelRequest) -> Response`. Raises `TransportTimeout`, `TransportRedirected` (a 3xx) or `TransportFailed` |
| `CallStore` | `open_run`, `close_run`, `record_call`, `month_spend(start, end) -> Decimal` |
| `RateSource` | `rate(base, quote, on_or_before) -> FxQuote or None` |
| `Clock` | Existing |
| `Sleep` | `async (seconds) -> None`, so tests do not wait |
