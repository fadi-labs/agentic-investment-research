---

description: "Task list template"
---

# Tasks: [FEATURE NAME]

**Status**: Draft <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `/specs/[###-feature-name]/`

**Prerequisites**: plan.md, spec.md; research.md, data-model.md and contracts/ where they exist

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Pure configuration with no behaviour of its own may use a named verification command instead.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: The user story this task belongs to (US1, US2...); only in user story phases
- Include exact file paths. Behaviour tasks name their scenario (US1-AS1) or requirement (REQ-001)
- **TEST-FIRST**: High-risk behaviour, as listed in the constitution, principle II

## Path Conventions

- Code: `src/agentic_investment_research/<layer>/`, following `docs/architecture/context.md`
- Tests: `tests/{unit,contract,integration,evaluations}/`; synthetic data only in `tests/fixtures/`

<!--
  The tasks below are samples. /speckit-tasks MUST replace them with real tasks.
  - One task per behaviour, covering code and tests. Do not split them into separate tasks.
  - Mark a task TEST-FIRST only if it is on the list in the constitution, principle II.
  - Foundational tasks with behaviour need tests too. Pure configuration needs no test, but must say how it is verified.
  - Aim for 25 tasks or fewer. If there are more, suggest splitting the slice.
  - Do not add commit tasks: the maintainer commits with /git-commit.
-->

## Phase 1: Setup

**Purpose**: Dependencies and configuration this slice needs

- [ ] T001 Add [dependency] to pyproject.toml (verify: `uv sync` succeeds)

---

## Phase 2: Foundational

**Purpose**: Shared code that every story in this slice needs. Leave empty if there is none.

- [ ] T002 Implement [behaviour] (REQ-001) in src/agentic_investment_research/[layer]/[file].py. Test [cases] in tests/unit/test_[name].py

**Checkpoint**: All tests pass

---

## Phase 3: User Story 1 - [Title] (Priority: P1)

**Goal**: [What this story delivers]

**Independent Test**: [How to verify this story on its own]

- [ ] T003 [US1] TEST-FIRST: implement [high-risk behaviour] (US1-AS1) in src/agentic_investment_research/[layer]/[file].py. Test [cases] in tests/unit/test_[name].py
- [ ] T004 [US1] Implement [behaviour] (US1-AS2) in src/agentic_investment_research/[layer]/[file].py. Test [cases] in tests/integration/test_[name].py

**Checkpoint**: User Story 1 works on its own and all tests pass

---

[Add one phase per user story, following the same pattern]

---

## Phase N: Polish

- [ ] TXXX Update affected documentation in docs/
- [ ] TXXX Run every check listed in CLAUDE.md
- [ ] TXXX Run the quickstart.md validation, if the file exists

---

## Dependencies & Execution Order

- Setup, then Foundational, then user stories in priority order, then Polish
- Within a story, finish each task, with its tests passing, before starting the next

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1 (REQ-001) | T003 | tests/unit/test_[name].py |
| [configuration scenario] | T001 | verify: `[command]` gives [expected result] |

Every acceptance scenario and every REQ in spec.md MUST appear here.
