# ADR-0009: CI on GitHub Actions, no automatic deployment

- Status: Accepted (2026-12-04); amended by ADR-0018 (no SMTP sink in the end-to-end test)
- Decision: Every push and pull request runs ruff, mypy, pytest (unit, property, contract, integration against a PostgreSQL service container, end-to-end workflow with a fake SMTP sink), import-linter, gitleaks and layer-1 agent evaluations against recorded model responses, then builds the Docker image. See architecture/test-strategy.md and ADR-0010. No deploy step; I run the image locally. Live evaluations against Foundry run manually and count against the model budget.
- Consequences: Free, deterministic CI. Multi-environment release promotion is not needed.
