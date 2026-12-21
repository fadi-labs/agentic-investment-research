# ADR-0022: The research run uses the framework's workflow engine, in one file

- Status: Accepted (2026-12-21). Amends ADR-0021 (its last bullet on orchestration) and refines ADR-0004.
- Context: ADR-0004 describes a sequential Agent Framework workflow with one bounded critic loop. ADR-0021 kept orchestration in our own code and asked to revisit that for the slice that adds the critic, if the workflow engine could keep the per-call counting, recording and privacy guarantees. Spec 029 adds the critic and the research run (research, critic, a bounded send-back). The maintainer chose the engine.

## Decision

- **The workflow engine runs the graph of one item.** `orchestration/research_run/framework.py` builds a `WorkflowBuilder` graph of four executors (research, critique, decide, finish) with conditional edges and one cycle for the send-back.
- **One file imports `agent_framework` in `orchestration/`.** The import-linter contract allows `orchestration.research_run.framework -> agent_framework` and nothing else outside `infrastructure/models/framework.py`.
- **The executors only call framework-free step functions** (`steps.py`). All behaviour, the next-step rule (`domain/critic_loop.next_step`) and the end states are plain Python, unit-tested without the engine.
- **Agents stay ours.** No framework agent, middleware or function invocation is used. Every model call still goes through the `ModelClient` port, so counting, recording, replay, the budget and the privacy rules of ADR-0021 are unchanged. The engine makes no model call of its own.
- **Spans are ours.** The engine's own spans go to the global tracer, which is not ours, so nothing of them is exported. A test proves it.
- **Fallback.** If a spike test shows that the engine cannot run a conditional edge and a cycle, await our async code, surface an exception to the caller or stay free of model calls, the run is orchestrated by plain async code in `run.py` instead. That changes the spec's wording and needs the maintainer's approval.

## Consequences

- The graph of the run is declared, and ADR-0004's workflow is what the code says.
- The framework's workflow API is a dependency of one file. A change in it touches that file only.
- We carry one more framework surface, and its executors and edges must stay free of behaviour, which the step functions and their tests enforce.
- ADR-0021 stays valid for the agents and the model client; only its sentence on orchestration is replaced by this decision.
