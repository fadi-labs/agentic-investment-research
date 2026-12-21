# ADR-0021: Agents are our own bounded loops over the Agent Framework model client

- Status: Accepted (2026-12-20). Amends ADR-0004 and ADR-0016. Its last bullet (orchestration) is replaced by ADR-0022.
- Context: ADR-0016 chose Microsoft Agent Framework "for agents", and ADR-0004 describes a sequential Agent Framework workflow. Slice 2 (spec 023) built the model client on the framework's Responses client with function invocation turned off, so that each call is one counted, recorded request. The research agent (spec 027) needs a tool loop with a hard `max_tool_calls`, a deadline checked before every model and tool call, no retry, and no tool arguments or results in any log, record or trace. Research R1 of spec 027 found that letting the framework's agent run the loop would hide the individual calls from our counting, recording and privacy rules.

## Decision

- **The framework is our model transport, not our agent layer.** Agents live in `agents/` as plain classes that run a bounded loop over the `ModelClient` port. They do not import `agent_framework`. Only `infrastructure/models/framework.py` does.
- **Function invocation stays off.** Our code runs the tools, counts the calls, checks the deadline and decides when the loop stops.
- **The port carries the loop.** `ToolRequest`, `ToolCallItem` and `ToolResultItem` let a caller continue a stateless Responses call after a tool call. Arguments reach only the caller that executes them, never a log, record, trace, error or `repr`.
- **Orchestration between agents is ours too until a decision says otherwise.** ADR-0004's four agents, handoffs and one bounded critic loop remain; they are run by application code, not by the framework's workflow engine. Revisit this for slice 7 if the workflow engine can keep the same per-call counting, recording and privacy guarantees.

## Consequences

- Every model call is counted, recorded, replayable and checked in one place, which the budget (ADR-0004), guardrail (ADR-0012) and privacy rules need.
- Agents depend on a port, so tests use recordings and the framework can be replaced or upgraded behind `infrastructure/`.
- We do not get the framework's agent, middleware, workflow or hosting features, and we maintain the loop ourselves.
- ADR-0016 stays valid for language, tooling and the model client. Its wording "for agents" now means the client, not the agent abstraction.
