# ADR-0022: The research run uses the framework's workflow engine, in one file

- Status: Accepted (2026-12-21). Amends ADR-0021 and refines ADR-0004. Merged into [ADR-0021](ADR-0021-agents-are-own-loops-over-framework-client.md) on 2026-12-21; read that page for the current decision.
- Summary: `orchestration/research_run/framework.py` builds the graph of one item (research, critique, decide, finish, with one cycle for the send-back) with the framework's workflow engine. It is the only file that imports `agent_framework` in `orchestration/`, and its executors only call framework-free step functions. Agents stay ours, every model call goes through the `ModelClient` port, spans are ours, and a fallback to plain async code needs the maintainer's approval.
