# ADR-0005: Deterministic financial logic, agents explain only

- Status: Accepted (2026-12-04)
- Decision: All money, weights, FX conversion, policy checks and scoring arithmetic live in the domain layer with Decimal and tests. Agents obtain numbers only through tools and may not produce new numbers.
- Consequences: Reproducible results; agent evaluations check that numbers in output match tool results.
