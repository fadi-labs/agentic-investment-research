# ADR-0002: Local runtime, Foundry for models only

- Status: Accepted (2026-12-04); amended by ADR-0017 (inference may run outside the EU), ADR-0018 (no scheduler) and ADR-0015 (the app runs on the host; Docker Compose runs PostgreSQL). The text below is the current decision.
- Context: Single-user, self-hosted product; small first release; low operating-cost target (default under 100 DKK/month total).
- Decision: The application and agents run on the user's own host, and PostgreSQL runs there in Docker Compose. Only model inference uses Microsoft Foundry deployments, in a resource in an EU region (inference may run outside the EU by default, ADR-0017). There is no scheduler (ADR-0018). Azure hosting of the app and Foundry Hosted Agents are out of scope; they are kept only as future options at the end of the roadmap (decision-log row 27).
- Consequences: Near-zero hosting cost. Nothing runs unless the user starts it, so there are no missed scheduled runs to catch up (ADR-0018).
