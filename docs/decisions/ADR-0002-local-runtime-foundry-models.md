# ADR-0002: Local runtime, Foundry for models only

- Status: Accepted (2026-12-04); amended by ADR-0017 (inference may run outside the EU) and ADR-0018 (no scheduler)
- Context: Single-user, self-hosted product; small first release; low operating-cost target (default under 100 DKK/month total).
- Decision: Application, agents, scheduler and PostgreSQL run on the user's own host in Docker Compose. Only model inference uses Microsoft Foundry deployments in an EU region. Azure hosting of the app and Foundry Hosted Agents are out of scope; they are kept only as future options at the end of the roadmap (decision-log row 27).
- Consequences: Near-zero hosting cost. Scheduled runs depend on the host being on; mitigated by catch-up runs (ADR-0007).
