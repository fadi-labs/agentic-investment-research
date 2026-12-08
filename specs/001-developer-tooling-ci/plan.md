# Implementation Plan: Developer tooling and CI

**Branch**: `feat/spec-001-developer-tooling-ci` | **Date**: 2026-12-08 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/001-developer-tooling-ci/spec.md`

## Summary

Add ruff, mypy, pytest and import-linter as locked dev dependencies, configured in `pyproject.toml`. Create the missing layer packages and enforce the import table with four import-linter contracts. One GitHub Actions workflow runs the same commands plus a gitleaks scan from a pinned Docker image. Tests plant violations in a temporary copy of the project and run the real checks on it.

The reasons and prototype results are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv` 0.13.10

**Primary Dependencies**: dev only: ruff 0.17.6, mypy 2.4.1, pytest 9.2.0, import-linter 2.17. No runtime dependencies. gitleaks 8.30.1 runs in Docker.

**Storage**: N/A

**Testing**: pytest; named verification commands for the workflow and the secret scan

**Target Platform**: Windows 11 locally, `ubuntu-24.04` in CI

**Project Type**: CLI application, single package

**Performance Goals**: none in the spec. The violation tests should take roughly 20 seconds.

**Constraints**: no configured secrets, no paid services, read-only workflow token, no network in tests

**Scale/Scope**: five new empty packages, two test files, one workflow, one README

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Not touched |
| II. Test first | Pass. Checks and layering get tests first. The workflow and secret scan are pure configuration and use the commands in [quickstart.md](quickstart.md). `health` already exists, see "Test design" |
| III. Private by default | Pass. Output is redacted, and fake secrets are generated at run time, never committed |
| IV. Configuration over constants | Pass. No business values |
| V. Layered modular monolith | Pass. This slice enforces it |
| VI. Evidence with provenance | Not touched |
| VII. Untrusted input, read-only tools | Pass. Fork code runs under `pull_request`, with a read-only token and no secrets |
| VIII. Bounded and idempotent | Pass. Both CI jobs have a timeout |
| IX. One slice at a time | Pass. Non-goals stay out |

No ADR is contradicted or needed: ADR-0001 and ADR-0009 already name these tools.

## Design

### Checks

| Check | Command | Main settings |
| --- | --- | --- |
| Lint | `uv run ruff check .` | rules `E4`, `E7`, `E9`, `F`, `I`, `B`, `UP`, `DTZ`, `INP`; `INP001` off in `tests/` |
| Format | `uv run ruff format --check .` | defaults |
| Types | `uv run mypy src` | `strict = true` |
| Layering | `uv run lint-imports` | contracts below |
| Tests | `uv run pytest` | `testpaths = ["tests"]`, `--import-mode=importlib`, strict config and markers |

`.specify` stays excluded from ruff.

### Layering contracts

`include_external_packages = true`, and `TYPE_CHECKING` imports are counted (the default).

| Contract | Type | Rule |
| --- | --- | --- |
| Layers | `layers`, `exhaustive` | `interfaces` > `orchestration` > `agents \| infrastructure` > `application` > `domain`, with the root package as container |
| Orchestration | `forbidden` | `orchestration` must not import `infrastructure` |
| Frameworks | `forbidden` | `domain` and `application` must not import `agent_framework`, `azure`, `openai`, `sqlalchemy` or `httpx` |
| Pydantic | `forbidden` | `domain` must not import `pydantic` |

A folder without `__init__.py`, and everything below it, is invisible to import-linter. Ruff's `INP001` rejects it in the lint check if it directly contains a Python file. A test in `tests/unit/test_checks.py` rejects every such folder with Python code at any depth.

### Secret scan

The same command runs locally (PowerShell) and in CI (bash):

```text
docker run --rm -v "${PWD}:/repo:ro" ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f git /repo --redact --verbose --no-banner --log-opts="-m HEAD"
```

`HEAD` limits the scan to commits reachable from the checkout. `-m` includes changes made in merge commits, which gitleaks skips by default.

gitleaks exits 0 if git itself fails, so the README says a pass needs `no leaks found`, a non-zero commit count and no `ERR` line.

### Workflow

`.github/workflows/ci.yml`:

- `on: [push, pull_request]`, without branch or path filters. Never `pull_request_target`.
- `permissions: contents: read`, and `persist-credentials: false` on checkout.
- `UV_LOCKED=1`, so an outdated `uv.lock` fails the run.
- Job `checks`: `uv sync`, then one named step per check. Each step uses `if: ${{ !cancelled() }}`, so one failure does not hide the others.
- Job `secrets`: checkout with `fetch-depth: 0`, then the scan.
- Actions pinned by commit, with the version in a comment:
  - `actions/checkout` v7.0.1: `3d3c42e5aac5ba805825da76410c181273ba90b1`
  - `astral-sh/setup-uv` v10.4.2: `36300bab3f61b84e19f32b6bd26b7897f3c7e951`, installing `uv` 0.13.10

### Test design

| File | Covers |
| --- | --- |
| `tests/unit/test_cli.py` | US1.6 |
| `tests/unit/test_checks.py` | US1.2 to US1.5, US2.1 to US2.5 |

- A fixture copies `pyproject.toml` and `src` to `tmp_path`. Each test plants one violation, runs the real tool there, and asserts a non-zero exit code and the expected name in the output. An unmodified copy must pass, so a broken setup cannot look like a caught violation. The pytest check has no tests in the copy, so its baseline is a planted passing test.
- Tools run from the active environment, not through `uv run`, so tests never use the network. `PYTHONPATH` points at the copied `src`; otherwise import-linter would check the real package.
- Layering tests run all 17 forbidden layer pairs one at a time, and all 13 allowed pairs together. They also cover relative, in-function and `TYPE_CHECKING` imports, an indirect import, and each forbidden package.
- import-linter wraps its output, so assertions collapse whitespace first. `PYTHONIOENCODING=utf8` is set for its banner.
- `health` already works, so its test cannot fail first. Show that it can fail by temporarily changing the printed text, then restore it.

Verified by command instead: US1.1, US3 and US4.

## Project Structure

### Documentation (this feature)

```text
specs/001-developer-tooling-ci/
├── spec.md
├── plan.md
├── research.md
├── quickstart.md
├── checklists/requirements.md
└── tasks.md             # from /speckit-tasks
```

There is no `data-model.md` or `contracts/`: the slice has no data and adds no application interface. The check commands are in the table above.

### Source Code (repository root)

```text
.gitattributes                       # change: LF line endings everywhere
.github/workflows/ci.yml             # new
.gitignore                           # change: .import_linter_cache/
CLAUDE.md                            # change: add uv run lint-imports
README.md                            # new
pyproject.toml, uv.lock              # change: dev dependencies and tool settings
src/agentic_investment_research/
├── domain/__init__.py               # new
├── application/__init__.py          # new
├── agents/__init__.py               # new
├── orchestration/__init__.py        # new
├── infrastructure/__init__.py       # new
└── interfaces/                      # exists
tests/
├── unit/test_cli.py                 # new
├── unit/test_checks.py              # new
└── {contract,integration,evaluations,fixtures}/.gitkeep
```

**Structure Decision**: the layout in `docs/architecture/context.md`, without layer subpackages. Those arrive with their first code.

## Complexity Tracking

No violations.
