---

description: "Task list for SkillSpector CI security check"
---

# Tasks: SkillSpector CI Security Check

**Status**: Approved

**Input**: Design documents from `/specs/014-skillspector-ci/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, quickstart.md

**Tests**: The report summarizer has synthetic unit tests in the same task as its implementation. The workflow and scanner invocation are pure configuration and use named verification commands.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: The user story this task belongs to (US1); only in user story phases
- Include exact file paths. Behaviour tasks name their scenario (US1-AS1) or requirement (REQ-001)
- **TEST-FIRST**: High-risk behaviour, as listed in the constitution, principle II

## Path Conventions

- CI: `.github/workflows/ci.yml`
- Tooling: `pyproject.toml`, `uv.lock`, `scripts/`
- Tests: `tests/unit/`; synthetic reports are inline test data

## Phase 1: Setup

**Purpose**: Add the pinned scanner as optional development tooling

- [x] T001 [P] Add SkillSpector v2.13.9 pinned to upstream commit `9af01233e8f77a83c230829787e243e56d5c24e7` in `pyproject.toml` and lock its dependency graph in `uv.lock`; verify with `uv sync --locked --group skillspector --no-default-groups`.

---

## Phase 2: Foundational

**Purpose**: No shared application code is required; the setup dependency is the only prerequisite.

---

## Phase 3: User Story 1 - Check repository skills in CI (Priority: P1)

**Goal**: Scan every tracked repository skill without LLM analysis and report findings, coverage, and scanner errors without blocking CI.

**Independent Test**: Run the report-summary unit tests using synthetic JSON and verify that exact approved suppressions are labeled, changed findings remain visible, incomplete reports and scanner errors are non-blocking, and input JSON remains unchanged.

- [x] T002 [US1] Update `scripts/summarize_skillspector_report.py` and focused cases in `tests/unit/test_skillspector_report.py` for US1-AS2, US1-AS3, US1-AS5, and REQ-002 through REQ-004 and REQ-006. Suppress only the three exact skill/path/rule-ID/fingerprint identities in `plan.md`, show each reason and suppression count, assert input JSON remains unchanged, and keep all changed/new findings visible; retain coverage for empty, invalid-scope, missing, malformed, incomplete, and scanner-error results.
- [x] T003 [US1] Add a separate read-only `skillspector` job to `.github/workflows/ci.yml` for US1-AS1, US1-AS4, and REQ-001, REQ-004, REQ-005. Install the locked `skillspector` group, scan `.claude/skills` recursively with `--no-llm --fail-on-incomplete --format json`, and write the report under the runner temporary directory. Make the job non-blocking, write the report summary and upload the JSON artifact even after scanner failure, and verify that pushes and pull requests run it without secrets or changes to scanned files.

**Checkpoint**: Synthetic summary tests pass; CI displays scan findings, coverage, and errors without gating the existing CI result.

---

## Phase 4: Polish

- [x] T004 Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`, `uv run lint-imports`, `uv run pytest tests/unit/test_skillspector_report.py`, and the scan/summary commands in `quickstart.md`; fix any failures caused by this slice.

## Dependencies & Execution Order

- T001 and T002 are independent because the report summarizer uses only Python's standard library and synthetic reports.
- T003 depends on T001 and T002 because the workflow needs the locked scanner and report summarizer.
- ADR-0009, NFR-050, and the test strategy record the approved OSV exception and the advisory scan policy. T004 runs after all implementation tasks.
- No sub-slices are needed; the MVP is the complete advisory US1 CI scan.

## Parallel Examples

```text
T001 and T002 can be completed in parallel.
T003 waits for both T001 and T002.
```

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1, REQ-001, REQ-005, SC-001: scan tracked skills on pushes and pull requests with a pinned scanner | T001, T003 | Workflow review and CI scan |
| US1-AS2, REQ-003, SC-002: findings of every severity are visible and non-blocking | T002, T003 | Synthetic summary tests and CI step summary |
| US1-AS3, REQ-003, REQ-004, SC-003: incomplete coverage, invalid scope, or scanner errors are visible and non-blocking | T002, T003 | Synthetic summary tests and CI step summary |
| US1-AS4, REQ-002, SC-004: static-only scan and no model credentials | T003 | `--no-llm` scan and workflow review |
| REQ-004, SC-005: report visible and scanned files unchanged | T002, T003 | CI summary, artifact, and scan using a temporary report path |
| US1-AS5, REQ-006, SC-006: only exact approved findings are suppressed, with reason and intact artifact | T002, T003 | Synthetic suppression tests and preserved JSON artifact |
| Empty skill collection, malformed/missing report, or coverage limit | T002 | Synthetic report-summary unit tests |
