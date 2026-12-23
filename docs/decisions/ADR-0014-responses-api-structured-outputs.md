# ADR-0014: Responses API with strict structured outputs

- Status: Accepted (2026-12-07). [ADR-0024](ADR-0024-foundry-cloud-evaluation.md) replaces the Responses API rule for the evaluation judge.
- Context: Agents call Foundry models through Microsoft Agent Framework. Two model APIs are available: Chat Completions, which is stateless and returns free text unless asked for JSON, and the Responses API, which Microsoft and Agent Framework recommend for new applications. Agent outputs are already versioned Pydantic schemas validated before the next step (FR-044). The pipeline keeps all state in PostgreSQL, so it needs no conversation state from the model service. By default the Responses API stores responses on the service for 30 days. Facts checked 2026-12-07:
  - Agent Framework's Python Responses client (`OpenAIChatClient`) is its recommended primary client, and it works with Azure endpoints and an Entra credential ([Agent Framework Responses agent](https://learn.microsoft.com/agent-framework/user-guide/agents/agent-types/openai-responses-agent)).
  - Agent Framework accepts a Pydantic model or JSON schema as `response_format` and returns the parsed object ([structured output](https://learn.microsoft.com/agent-framework/agents/structured-output)).

## Decision

- **Responses API by default.** Every agent and the evaluation judge call the Responses API on the Foundry resource's v1 endpoint, through Agent Framework's Responses client. The setting is `models.api` (default `responses`). `chat_completions` is a fallback only for a model without Responses support, and is not used by the default models.
- **Stateless and not stored.** Each agent call sends its full input; no `previous_response_id` or conversation object is used. Responses are not stored on the service (setting `models.store_responses`, default `false`), so no prompt or completion is kept there beyond what Microsoft's data-privacy terms require (brd/09).
- **Strict structured outputs.** Each agent's output schema is passed as `response_format` in strict JSON-schema mode (setting `models.structured_output.strict`, default `true`). Schemas are written strict-compatible: every field is listed as required, optional fields are nullable, and no additional properties are allowed. Function tool definitions also use `strict: true`.
- **Still validated in code.** Strict mode constrains the shape, not the content. Pydantic validation (FR-044), the source and number checks (ADR-0010 layer 1) and the critic stay unchanged.
- **A refusal is not output.** A refusal or a response cut off by `max_output_tokens` (status `incomplete`) is handled like a filtered output: the item ends as "Insufficient evidence" and the reason is recorded on `AgentCall`.

## Alternatives considered

- **Chat Completions with JSON mode:** works with more models, but JSON mode does not guarantee the schema, so more outputs fail validation and need retries.
- **Responses API with server-side state (`previous_response_id`):** would cut resent tokens in the critic loop, but it stores prompts on the service and adds a second source of truth next to PostgreSQL.

## Consequences

- Fewer schema-validation failures and retries. Contract tests check that every agent schema is strict-compatible (architecture/test-strategy.md).
- Recorded responses for layer-1 replays and the end-to-end test use the Responses format.
