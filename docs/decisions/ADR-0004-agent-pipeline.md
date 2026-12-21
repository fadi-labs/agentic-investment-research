# ADR-0004: 4-agent sequential pipeline in the first release

- Status: Accepted (2026-12-04). Amended by ADR-0021 (agents are our own loops, not the framework's agent) and ADR-0022 (the research run uses the framework's workflow engine).
- Context: Separating research from critique improves reliability and makes reasoning reviewable; the default model budget is 50 DKK/month.
- Decision: Triage, research, critic and portfolio assessor in a sequential Agent Framework workflow with one bounded critic loop. Agents run only for rule-triggered items. Parallel specialists are deferred to extension E1.
- Consequences: Real orchestration (handoffs, contracts, review loop) at low cost. Quiet days cost almost nothing.
