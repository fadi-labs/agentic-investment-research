# ADR-0021: Agents are our own bounded loops; the research run uses the framework's workflow engine, in one file

- Status: Accepted (2026-12-20). Amends ADR-0004 and ADR-0016. Merged 2026-12-21 with ADR-0022 (the research run's orchestration), which remains as a short pointer.
- Context: ADR-0016 chose Microsoft Agent Framework "for agents", and ADR-0004 describes a sequential Agent Framework workflow. Slice 2 (spec 023) built the model client on the framework's Responses client with function invocation turned off, so that each call is one counted, recorded request. The research agent (spec 027) needs a tool loop with a hard `max_tool_calls`, a deadline checked before every model and tool call, no retry, and no tool arguments or results in any log, record or trace. Research R1 of spec 027 found that letting the framework's agent run the loop would hide the individual calls from our counting, recording and privacy rules. Spec 029 then added the critic and the research run (research, critic, a bounded send-back), where the maintainer chose to use the framework's workflow engine for the graph.

## Decision

### Agents and the model client

- **The framework is our model transport, not our agent layer.** Agents live in `agents/` as plain classes that run a bounded loop over the `ModelClient` port. They do not import `agent_framework`. Only `infrastructure/models/framework.py` does.
- **Function invocation stays off.** Our code runs the tools, counts the calls, checks the deadline and decides when the loop stops.
- **The port carries the loop.** `ToolRequest`, `ToolCallItem` and `ToolResultItem` let a caller continue a stateless Responses call after a tool call. Arguments reach only the caller that executes them, never a log, record, trace, error or `repr`.

### Orchestration of the research run

- **The workflow engine runs the graph of one item.** `orchestration/research_run/framework.py` builds a `WorkflowBuilder` graph of four executors (research, critique, decide, finish) with conditional edges and one cycle for the send-back.
- **One file imports `agent_framework` in `orchestration/`.** The import-linter contract allows `orchestration.research_run.framework -> agent_framework` and nothing else outside `infrastructure/models/framework.py`.
- **The executors only call framework-free step functions** (`steps.py`). All behaviour, the next-step rule (`domain/critic_loop.next_step`) and the end states are plain Python, unit-tested without the engine.
- **The engine makes no model call of its own.** Every model call still goes through the `ModelClient` port, so counting, recording, replay, the budget and the privacy rules are unchanged.
- **Spans are ours.** The engine's own spans go to the global tracer, which is not ours, so nothing of them is exported. A test proves it.
- **Fallback.** If a spike test shows that the engine cannot run a conditional edge and a cycle, await our async code, surface an exception to the caller or stay free of model calls, the run is orchestrated by plain async code in `run.py` instead. That changes the spec's wording and needs the maintainer's approval.

## Consequences

- Every model call is counted, recorded, replayable and checked in one place, which the budget (ADR-0004), guardrail (ADR-0012) and privacy rules need.
- Agents depend on a port, so tests use recordings and the framework can be replaced or upgraded behind `infrastructure/`.
- The graph of the run is declared, and ADR-0004's workflow is what the code says. The workflow API is a dependency of one file, and its executors and edges must stay free of behaviour, which the step functions and their tests enforce.
- We do not get the framework's agent, middleware or hosting features, and we maintain the loop ourselves.
- ADR-0016 stays valid for language, tooling and the model client. Its wording "for agents" now means the client and the workflow engine, not the agent abstraction.

## History

- 2026-12-20, this ADR: agents and orchestration both ours, with a note to revisit orchestration for the slice that adds the critic.
- 2026-12-21, ADR-0022: orchestration moved to the framework's workflow engine, in one file, as above.
