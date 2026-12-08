# Tasks: Developer tooling and CI

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/001-developer-tooling-ci/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [quickstart.md](quickstart.md)

**Tests**: MANDATORY and test-first. The workflow, the secret scan and other pure configuration use a named verification command instead.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: The user story this task belongs to; only in user story phases
- `US1-AS2` means User Story 1, acceptance scenario 2

Settings, contracts, versions and the scan command are in `plan.md`, section "Design". Each tool is added in its GREEN task, not in Setup, so its test can fail first.

---

## Phase 1: Setup

- [X] T001 Add pytest as a dev dependency and its settings to `pyproject.toml` and `uv.lock` (verify: `uv run pytest --version` prints 9.2.0)
- [X] T002 [P] Create `tests/contract/.gitkeep`, `tests/integration/.gitkeep`, `tests/evaluations/.gitkeep` and `tests/fixtures/.gitkeep` (REQ-005; verify: all four files exist)
- [X] T003 [P] Replace the `*.sh` rule in `.gitattributes` with `* text=auto eol=lf` and a comment that says why (verify: `git check-attr eol README.md` prints `lf`, and `git status` lists no files this slice did not edit)

---

## Phase 2: Foundational

None. The shared test fixture is written with its first test, in T005.

---

## Phase 3: User Story 1 - Check the code locally (Priority: P1)

**Goal**: lint, format, type and test checks each run with one command and fail on bad code.

**Independent Test**: `uv run pytest tests/unit` passes, and the four commands exit 0 on the repository.

- [X] T004 [US1] Test that `health` prints `ok` and returns 0 (US1-AS6) in `tests/unit/test_cli.py`. The behaviour exists, so there is no RED (verify: it fails while the printed text in `src/agentic_investment_research/interfaces/cli/main.py` is temporarily changed, and passes once restored)
- [X] T005 [US1] RED: add the project-copy fixture and test that an unused import fails the lint check, and a badly formatted file fails the format check and stays unchanged (US1-AS2, US1-AS3) in `tests/unit/test_checks.py`. Fails because ruff is not installed
- [X] T006 [US1] GREEN: add ruff to `pyproject.toml` and `uv.lock`, with its default rules
- [X] T007 [US1] RED: test that the lint check rejects a folder without `__init__.py` beside the layers, and a `datetime.now()` without a timezone, in `tests/unit/test_checks.py`
- [X] T008 [US1] GREEN: select the planned lint rules in `pyproject.toml`, with `INP001` off for `tests/`
- [X] T009 [US1] RED: test that the type check rejects a function without type hints, and one that returns `str` where `int` is declared (US1-AS4) in `tests/unit/test_checks.py`. Fails because mypy is not installed
- [X] T010 [US1] GREEN: add mypy to `pyproject.toml` and `uv.lock`, with `strict = true`
- [X] T011 [US1] Test that the test check fails and names a test with a false assertion, and fails when no tests are collected (US1-AS5) in `tests/unit/test_checks.py`. T001 already provides this, so there is no RED (verify: it fails while the planted assertion is temporarily true, and passes once restored)
- [X] T012 [US1] Write `README.md`: what the project is, prerequisites, and the steps from clone to the four checks (REQ-010; verify: every command in it exits 0)

**Checkpoint**: the four checks and all tests pass

---

## Phase 4: User Story 2 - Keep the layers apart (Priority: P1)

**Goal**: the six layer packages exist, and a forbidden import fails the layering check.

**Independent Test**: `uv run lint-imports` exits 0, and the layering tests in `tests/unit/test_checks.py` pass.

- [X] T013 [US2] RED: test in `tests/unit/test_checks.py` that all six packages exist and an unmodified copy passes the layering check (US2-AS1), the 13 allowed pairs pass together, and each of the 17 forbidden pairs fails and names both modules (US2-AS2). Include a relative, an in-function and a `TYPE_CHECKING` import. Fails because the packages and import-linter are missing
- [X] T014 [US2] GREEN: create `src/agentic_investment_research/{domain,application,agents,orchestration,infrastructure}/__init__.py`, and add import-linter with the Layers contract (not yet `exhaustive`) and the Orchestration contract to `pyproject.toml` and `uv.lock`
- [X] T015 [US2] RED: test that `common.py` and a `shared/` package beside the layers each fail and are named (US2-AS5) in `tests/unit/test_checks.py`
- [X] T016 [US2] GREEN: set `exhaustive = true` on the Layers contract in `pyproject.toml`
- [X] T017 [US2] RED: test in `tests/unit/test_checks.py` that each of the five framework packages fails in `domain` and in `application`, and `pydantic` fails in `domain` but passes in `application` (US2-AS3). Also test that a `domain` module reaching `httpx` through another project module fails and shows the chain (US2-AS4); use the root `__init__.py` as the middle module, so that no other contract breaks
- [X] T018 [US2] GREEN: set `include_external_packages = true` and add the Frameworks and Pydantic contracts to `pyproject.toml`
- [X] T019 [US2] Add `uv run lint-imports` to the checks in `CLAUDE.md` and `README.md`, and `.import_linter_cache/` to `.gitignore` (REQ-010, REQ-011; verify: both files list all five checks, and `git status` shows no cache folder after a run)

**Checkpoint**: all five checks pass

---

## Phase 5: User Story 3 - Check every push and pull request (Priority: P2)

**Goal**: GitHub Actions runs the five checks with read-only access and no secrets.

**Independent Test**: step 5 of `quickstart.md`, once the pull request is open.

- [X] T020 [US3] Create `.github/workflows/ci.yml` with the triggers, permissions, `UV_LOCKED` and the `checks` job from `plan.md` (US3-AS1 to US3-AS4; verify by reading it: triggers are `push` and `pull_request` without filters, `permissions` is only `contents: read`, there is one step per check, and there is no `continue-on-error`, `secrets.` or deploy step)

**Checkpoint**: the workflow is ready to run on the first push

---

## Phase 6: User Story 4 - Catch committed secrets (Priority: P2)

**Goal**: gitleaks scans the full history, locally and in CI.

**Independent Test**: steps 3 and 4 of `quickstart.md`.

- [X] T021 [US4] Add the `secrets` job to `.github/workflows/ci.yml`, with `fetch-depth: 0` and the pinned scan command (US4-AS1; verify: the command matches `plan.md` exactly)
- [X] T022 [US4] Add the secret scan to `README.md`: the Docker prerequisite, the command (PowerShell, not Git Bash), what a real pass looks like, "revoke the secret first" if one is found, and how to allow a single false positive in `.gitleaksignore` (US4-AS1, US4-AS2, REQ-008, REQ-010; verify: run steps 3 and 4 of `quickstart.md` in PowerShell with the README's command and get the expected results)

**Checkpoint**: the scan passes here and finds the fake secret

---

## Phase 7: Polish

- [X] T023 Run every check listed in `CLAUDE.md`, then follow `README.md` in a temporary copy of the repository without `.venv` (verify: every command exits 0)

---

## After the pull request opens

Not a task, because it needs a push that only the maintainer can request. Run step 5 of `quickstart.md`. The first run proves US3 and SC-004, and its clean checkout confirms US1-AS1. Check the scan's commit count and that it logs no `ERR` line.

## Dependencies & Execution Order

- Phases run in order. US2 reuses the fixture from T005. US3 needs the five checks, and US4 extends the workflow from T020.
- Finish each RED and GREEN pair before starting the next.
- **Parallel**: only T002 and T003. Almost every other task edits `pyproject.toml`, `tests/unit/test_checks.py` or `README.md`.
- **Smallest useful part**: Phases 1 to 3 give working local checks. All phases ship in one pull request.

## Coverage

| Scenario or requirement | Test task or verification | Code task |
| --- | --- | --- |
| US1-AS1 (REQ-001) | verify: T023, then the first CI run | T001 to T019 |
| US1-AS2, US1-AS3 (REQ-001) | T005 | T006 |
| US1-AS4 (REQ-001, REQ-002) | T009 | T010 |
| US1-AS5 (REQ-001) | T011 | T001 |
| US1-AS6 (REQ-005) | T004 | existing code |
| US2-AS1, US2-AS2 (REQ-001, REQ-003) | T013 | T014 |
| US2-AS3, US2-AS4 (REQ-004) | T017 | T018 |
| US2-AS5 (REQ-003) | T015; T007 and `test_every_source_folder_has_init_file` for folders without `__init__.py` | T016; T008 |
| US3-AS1 to US3-AS4 (REQ-006, REQ-007) | verify: read `ci.yml` in T020, then `quickstart.md` step 5 | T020, T021 |
| US4-AS1, US4-AS2 (REQ-008) | verify: `quickstart.md` steps 3 and 4 | T021, T022 |
| REQ-005 (test folders) | verify: all four folders exist | T002 |
| REQ-009 | verify: `UV_LOCKED` and the gitleaks digest in `ci.yml`; tests run tools from the active environment | T005, T020, T021 |
| REQ-010 | verify: T023 | T012, T019, T022 |
| REQ-011 | verify: `CLAUDE.md` lists five checks | T019 |
| Edge case: line endings | verify: `git check-attr eol README.md` prints `lf` | T003 |
