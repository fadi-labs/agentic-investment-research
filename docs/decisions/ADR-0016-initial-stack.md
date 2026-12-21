# ADR-0016: Python, uv and Microsoft Agent Framework

- Status: Accepted (2026-12-07). Amended by ADR-0021 (the framework is the model client and, for the research run, the workflow engine, not the agent layer).
- Context: Agents run locally (ADR-0002) and are evaluated with Foundry evaluators (ADR-0010), with red teaming planned in E7. Agent Framework supports Python and .NET. .NET can run Foundry evaluations and red teaming in the cloud, but the `azure-ai-evaluation` SDK and the local AI Red Teaming Agent (PyRIT, preview) are Python-only.
- Decision: Python 3.13 with `uv`, and Microsoft Agent Framework for agents.
- Consequences: Evaluations and red teaming can call the local pipeline directly, in the same language as the app. Python stays at 3.13 until PyRIT supports a newer version. Revisit if .NET gains equivalent local tooling.
