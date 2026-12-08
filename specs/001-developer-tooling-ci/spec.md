# Feature Specification: Developer tooling and CI

**Feature Branch**: `feat/spec-001-developer-tooling-ci`

**Created**: 2026-12-07

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 1, slice 1 in `docs/phases/phase-01-foundation.md` | **BRD**: FR-095, NFR-050, NFR-051 | **ADRs**: ADR-0001, ADR-0009, ADR-0016

**Input**: User description: "Phase 1, slice 1 "Developer tooling and CI" from docs/phases/phase-01-foundation.md. Set up ruff, mypy, pytest, import-linter and gitleaks so they run locally and in GitHub Actions on every push and pull request. Create the layer packages and test layout from docs/architecture/context.md and a first README. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-095, NFR-050, NFR-051, ADR-0001, ADR-0009."

**Testing**: TDD is explicitly requested. Every acceptance scenario gets an automated test, written first. Pure configuration may use a named verification command instead.

## User Scenarios & Testing *(mandatory)*

The user in this slice is the maintainer. "The checks" means lint, format, types, layering and tests. The secret scan is named separately because it needs a tool that `uv sync` does not install.

### User Story 1 - Check the code locally (Priority: P1)

The maintainer clones the repository, follows the README and runs each check with one command. A check passes on good code and fails on bad code.

**Why this priority**: Every later slice relies on these checks, and CI only repeats them.

**Independent Test**: Follow the README in a fresh clone, then plant one violation at a time and run the matching check.

**Acceptance Scenarios**:

1. **Given** a clean clone with `uv` installed, **When** the maintainer runs `uv sync` and then each check, **Then** every command exits 0.
2. **Given** an unused import in a source file, **When** the lint check runs, **Then** it exits non-zero and names the file.
3. **Given** a badly formatted source file, **When** the format check runs, **Then** it exits non-zero, names the file and does not change it.
4. **Given** a function in `src` without type hints, or one returning `str` where `int` is declared, **When** the type check runs, **Then** it exits non-zero and names the file.
5. **Given** a test with a false assertion, **When** the tests run, **Then** they exit non-zero and name the test.
6. **Given** the existing CLI, **When** its test runs `health`, **Then** the command prints `ok` and exits 0.

---

### User Story 2 - Keep the layers apart (Priority: P1)

The six layer packages exist, and an import that breaks the dependency rule fails the layering check.

**Why this priority**: The rule is cheap to enforce while the packages are empty and expensive to restore later (ADR-0001).

**Independent Test**: Plant one forbidden import at a time and run the layering check.

Allowed imports between layers:

| Layer | May import |
| --- | --- |
| `domain` | no other layer |
| `application` | `domain` |
| `agents` | `application`, `domain` |
| `infrastructure` | `application`, `domain` |
| `orchestration` | `agents`, `application`, `domain` |
| `interfaces` | every other layer |

Inside `interfaces`, only `composition.py` may import `infrastructure`. It creates the real objects and connects them. Slice 2 adds that file and its check.

The check counts every `import` statement inside the package, including relative imports, imports inside functions and `TYPE_CHECKING` imports. It cannot see dynamic imports such as `importlib`. `tests/` is outside the package, so it is not checked.

**Acceptance Scenarios**:

1. **Given** the delivered packages, **When** the layering check runs, **Then** it exits 0.
2. **Given** an import between layers that the table does not allow, such as `domain` importing `application` or `agents` importing `infrastructure`, **When** the check runs, **Then** it exits non-zero and names both modules.
3. **Given** a `domain` or `application` module that imports `agent_framework`, `azure`, `openai`, `sqlalchemy` or `httpx`, or a `domain` module that imports `pydantic`, **When** the check runs, **Then** it exits non-zero, even if that package is not installed.
4. **Given** a `domain` module that reaches a forbidden package through another module in this project, **When** the check runs, **Then** it exits non-zero and shows the import chain.
5. **Given** a module or package beside the six layers, such as `common.py`, **When** the check runs, **Then** it exits non-zero and names the module. A folder with Python code at any depth but no `__init__.py`, beside or inside the layers, is invisible to this check, so the lint check or the tests reject and name it instead.

---

### User Story 3 - Check every push and pull request (Priority: P2)

GitHub Actions runs the checks and the secret scan, so a mistake is visible even if the maintainer forgot to run them.

**Why this priority**: It repeats the first two stories automatically, so it depends on them.

**Independent Test**: Push a branch, open a pull request and read the workflow results.

**Acceptance Scenarios**:

1. **Given** a push to any branch, or a pull request that is opened or updated, **When** GitHub receives it, **Then** the workflow runs every check and the secret scan.
2. **Given** a commit that fails any check, **When** the workflow runs, **Then** the workflow fails and shows which check failed.
3. **Given** a repository with no configured secrets, **When** the workflow runs on good code, **Then** it passes, with read-only access to the repository and no deploy step.
4. **Given** a pull request from a fork, **When** the workflow runs, **Then** it runs the same checks, still with read-only access and no secrets.

---

### User Story 4 - Catch committed secrets (Priority: P2)

gitleaks scans the full git history, locally with one command and in CI.

**Why this priority**: It guards against threat T4. The repository is public, so a pushed secret is exposed at once. No credentials are in use yet, so it ranks below the code checks.

**Independent Test**: Scan this repository, then scan a throwaway repository with a fake secret in its history.

**Acceptance Scenarios**:

1. **Given** this repository, **When** the secret scan runs locally or in CI, **Then** it covers every commit reachable from the checked-out commit and passes.
2. **Given** a throwaway repository where one commit adds a fake secret and the next removes it, **When** the same scan runs there, **Then** it exits non-zero, names the commit and file, and does not print the secret.

### Edge Cases

- **Shallow checkout in CI**: the secret scan would miss older commits, so CI must fetch the full history.
- **Outdated lock file**: CI fails instead of resolving new versions.
- **No tests collected**: the test check fails. Empty test folders beside the first test are fine.
- **Windows and Linux**: the checks give the same result on the maintainer's Windows machine and on the Linux CI runner, including line endings.
- **Generated spec-kit files**: `.specify/` stays excluded from linting and formatting.
- **Secret found in CI**: it is already public, so the README says to revoke it first. Removing it from git is not enough.
- **False positive in the secret scan**: any exception names the specific finding. Whole folders are never excluded.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (NFR-050): Lint, format, type, layering and test checks MUST each run with one command after `uv sync`, and exit non-zero on a violation.
- **REQ-002** (NFR-050): The type check MUST reject functions in `src` that lack type hints.
- **REQ-003** (NFR-051): The packages `domain`, `application`, `agents`, `orchestration`, `infrastructure` and `interfaces` MUST exist. The layering check MUST enforce the table in User Story 2 and reject any other module or package beside them. The layering check cannot see into folders without `__init__.py`, so the lint check or the tests MUST reject every such folder that has Python code at any depth, beside or inside the layers.
- **REQ-004** (NFR-051): The layering check MUST keep Agent Framework, Foundry and model SDKs, database packages and HTTP clients out of `domain` and `application`, and Pydantic out of `domain`, for direct and indirect imports.
- **REQ-005** (NFR-050): `tests/` MUST contain `unit`, `contract`, `integration`, `evaluations` and `fixtures`. The first test MUST cover `health` as it works today.
- **REQ-006** (FR-095): A GitHub Actions workflow MUST run every check and the secret scan on every push and pull request.
- **REQ-007** (FR-095): The workflow MUST need no configured secrets, have read-only repository access and contain no deploy step. This includes pull requests from forks.
- **REQ-008** (FR-095): gitleaks MUST scan the full git history in CI and with one documented local command, with secrets redacted from its output.
- **REQ-009** (NFR-050): The checks MUST use the versions in `uv.lock`. CI MUST use a fixed gitleaks version. Tests MUST NOT use paid services or the external network.
- **REQ-010** (supporting): A README MUST give the steps from clone to green checks, including prerequisites, the secret scan, and what to do if it finds a secret.
- **REQ-011** (supporting): `CLAUDE.md` MUST list the layering check with the other checks.

## Non-goals *(mandatory)*

- PostgreSQL in CI (slice 5) and the Docker image build (slice 6).
- Evaluations (Phase 3) and coverage thresholds.
- Subpackages inside the layers, such as `agents/triage`. Each arrives with its first code.
- `interfaces/composition.py` and the check that only it imports `infrastructure` (slice 2).
- New `health` behaviour (slice 6) and other CLI commands (slice 4).
- The commit check for broker header signatures (T5, Phase 2), and pre-commit hooks in general.
- GitHub repository settings, such as branch protection and push protection for secrets. The maintainer manages these.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: None used. The secret scan redacts what it finds, so the public CI logs do not repeat it.
- **Sent to models**: None, no model is called.
- **Provenance**: None, no market or portfolio data is handled.
- **Settings**: None, the settings layer starts in slice 2.
- **Running cost**: 0 DKK. The repository is public, so standard GitHub-hosted runners are free.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: On a clean clone, following only the README, all five checks and the secret scan pass.
- **SC-002**: Each planted lint, format, type, test and layering violation fails its own check with a non-zero exit code.
- **SC-003**: All six layer packages exist, and every import the table does not allow and every module beside the layers is rejected.
- **SC-004**: The slice's pull request shows a passing run for both the push and the pull request, with no configured secrets and no deploy step.
- **SC-005**: The secret scan covers the full history, reports 0 findings here, and finds a fake secret that a later commit removed.
- **SC-006**: `CLAUDE.md` lists all five checks.

## Decisions

- `orchestration` may import `agents`, `application` and `domain`, and only `interfaces` may import it.
- `agents` and `infrastructure` may import `domain` directly, because the ports they use are expressed in domain types. They may not import each other.
- Pydantic is kept out of `domain` because `.claude/rules/conventions.md` asks for plain Python there. `application` may use it.
- Forbidden packages are a list of names, not an allow-list. A slice that adds a dependency also adds it to the list if it belongs there.
- gitleaks is not a Python package, so it is documented in the README and not added to the pre-commit checks in `CLAUDE.md`. CI always runs it, and GitHub push protection, enabled by the maintainer, blocks many known secret types before they are public.
- A push to a branch with an open pull request triggers two runs. This follows "every push and pull request" literally.
- CI runs on Linux only. The maintainer covers Windows by running the checks locally.
