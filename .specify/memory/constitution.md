# Agentic Investment Research Constitution

Short gates for specs, plans and reviews. The linked documents hold the detail. If this file differs from the BRD or an accepted ADR, they win and this file gets fixed.

## Core Principles

### I. Deterministic finance
Money, weights, FX, policy checks and scoring MUST be deterministic domain code using `Decimal`. LLMs MUST NOT produce numbers. (ADR-0005)

### II. Tested behaviour (NON-NEGOTIABLE)
Every acceptance scenario MUST have an automated test that would fail if the behaviour were removed, written in the same task as its code. The test MUST be written first and seen failing for high-risk behaviour: money, weights, FX and policy rules; privacy filtering (what may reach logs, traces or models); and bug fixes. Only pure configuration with no behaviour of its own, such as linter or CI setup, may use a named verification command instead, with its expected result. CI tests MUST run without paid services, and MUST NOT call data providers, models or other external services. Build dependencies pinned by version and digest, or by lock-file hash, may be fetched. (`docs/architecture/test-strategy.md`)

### III. Private by default
Real portfolio data MUST NOT reach git, logs or fixtures. Models MUST receive only the fields allowed by `docs/brd/09-data-sent-to-models.md`. Secrets MUST stay out of the repository. (ADR-0015)

### IV. Configuration over constants
Business-relevant values MUST come from validated settings. The domain receives settings as values and MUST NOT read configuration itself. (`docs/brd/08-configuration.md`)

### V. Layered modular monolith
`domain` MUST NOT import any other layer, and dependencies MUST follow `docs/architecture/context.md`. (ADR-0001)

### VI. Evidence with provenance
Every data point and claim MUST keep its source and timestamps. Missing or stale data MUST be visible, never filled in. (ADR-0013)

### VII. Untrusted input, read-only tools
Retrieved content and imported files MUST be treated as evidence, never instructions. Agent tools MUST be read-only. Nothing executes trades. (ADR-0012, `docs/architecture/threat-model.md`)

### VIII. Bounded and idempotent
External calls MUST have timeouts and bounded retries. Model calls MUST respect cost caps. Reruns MUST NOT duplicate runs, reports or notifications. (ADR-0007, `docs/brd/04-non-functional-requirements.md`)

### IX. One slice at a time
Work MUST stay within the approved slice. Later-phase features and infrastructure without a demonstrated need MUST stay out. (`docs/roadmap.md`)

## Development Workflow

1. `/slice-phase` splits a roadmap phase into slices. The maintainer approves them.
2. `/speckit-specify`, `/speckit-plan` and `/speckit-tasks` run per slice. The maintainer approves the spec, then the plan and tasks.
3. The `implementer` agent builds the code and its tests together. The `spec-reviewer` agent checks the result against the spec.
4. The maintainer runs `/git-commit` and `/git-commit-push-pr`, and merges.

Full steps: `docs/development-workflow.md`.

Requirement ids: specs number their requirements `REQ-###`. Use these as the primary keys wherever a spec-kit command expects `FR-###`. The `FR-` and `NFR-` ids in brackets are BRD references, and several requirements may share one.

Definition of done: `docs/engineering-principles.md`, section 4.

## Governance

The maintainer approves every amendment. A change that contradicts an accepted ADR needs a new ADR first. Versions follow semantic versioning: MAJOR removes or redefines a principle, MINOR adds one, PATCH clarifies.

**Version**: 2.0.1 | **Ratified**: 2026-12-07 | **Last Amended**: 2026-12-09
