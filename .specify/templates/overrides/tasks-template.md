---

description: "Test-first task list template"
---

# Tasks: [FEATURE NAME]

**Status**: Draft <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `/specs/[###-feature-name]/`

**Prerequisites**: plan.md, spec.md; research.md, data-model.md and contracts/ where they exist

**Tests**: MANDATORY and test-first. This project always requests TDD, so every acceptance scenario needs a test task before the code task that makes it pass. Pure configuration with no behaviour of its own may use a named verification command instead.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: The user story this task belongs to (US1, US2...); only in user story phases
- Include exact file paths. Test tasks name their scenario (US1-AS1) or requirement (REQ-001)

## Path Conventions

- Code: `src/agentic_investment_research/<layer>/`, following `docs/architecture/context.md`
- Tests: `tests/{unit,contract,integration,evaluations}/`; synthetic data only in `tests/fixtures/`

<!--
  The tasks below are samples. /speckit-tasks MUST replace them with real tasks.
  - Pair tasks: one RED task (failing test), then the GREEN task that makes it pass.
  - Foundational tasks with behaviour are paired too. Pure configuration needs no test, but must say how it is verified.
  - Aim for 25 tasks or fewer. If there are more, suggest splitting the slice.
  - Do not add commit tasks: the maintainer commits with /git-commit.
-->

## Phase 1: Setup

**Purpose**: Dependencies and configuration this slice needs

- [ ] T001 Add [dependency] to pyproject.toml (verify: `uv sync` succeeds)

---

## Phase 2: Foundational

**Purpose**: Shared code that every story in this slice needs. Leave empty if there is none.

- [ ] T002 RED: test [behaviour] (REQ-001) in tests/unit/test_[name].py
- [ ] T003 GREEN: implement [behaviour] in src/agentic_investment_research/[layer]/[file].py

**Checkpoint**: All tests pass

---

## Phase 3: User Story 1 - [Title] (Priority: P1)

**Goal**: [What this story delivers]

**Independent Test**: [How to verify this story on its own]

- [ ] T004 [US1] RED: test [scenario] (US1-AS1) in tests/unit/test_[name].py
- [ ] T005 [US1] GREEN: implement [behaviour] in src/agentic_investment_research/[layer]/[file].py
- [ ] T006 [US1] RED: test [scenario] (US1-AS2) in tests/integration/test_[name].py
- [ ] T007 [US1] GREEN: implement [behaviour] in src/agentic_investment_research/[layer]/[file].py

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
- Within a story, finish each RED and GREEN pair before starting the next

## Coverage

| Scenario or requirement | Test task | Code task |
| --- | --- | --- |
| US1-AS1 (REQ-001) | T004 | T005 |
| [configuration scenario] | verify: `[command]` gives [expected result] | T001 |

Every acceptance scenario and every REQ in spec.md MUST appear here.
