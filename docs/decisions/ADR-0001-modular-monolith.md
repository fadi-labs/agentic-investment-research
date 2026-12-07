# ADR-0001: Modular monolith with clean architecture

- Status: Accepted (2026-12-04)
- Context: Single-user, self-hosted product; small first release; low operating-cost target. Distributing components early would add cost and complexity without benefit at this scale.
- Decision: One Python repository and one deployable application, organised as domain / application / agents / orchestration / infrastructure / interfaces with enforced dependency rules.
- Consequences: Simple to run and test. Agents are logical components that can be split out later (ADR-0002). Dependency rules are checked in CI (import-linter).
