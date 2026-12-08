# Research: Developer tooling and CI

Results marked "tested" come from a throwaway prototype on 2026-12-08, using the versions in [plan.md](plan.md).

## 1. Layering contracts

**Decision**: one exhaustive `layers` contract and three `forbidden` contracts.

**Rationale**: `agents | infrastructure` makes those two independent. The layer order alone would let `orchestration` import `infrastructure`, so that needs its own contract. Tested: exactly the 17 pairs outside the spec's table are rejected. Relative, in-function and `TYPE_CHECKING` imports are caught, and so are forbidden packages that are not installed.

**Alternatives considered**: one `forbidden` contract per layer. It is longer and does not reject a stray `common.py`.

**Known limits**:

- A folder without `__init__.py`, and everything below it, is invisible to import-linter (tested). Ruff's `INP001` catches it in the lint check only if the folder itself contains a Python file. If it contains only subfolders, such as `domain/a/` above `domain/a/b/__init__.py`, ruff passes (tested). A test in `tests/unit/test_checks.py` therefore requires an `__init__.py` in every folder under the package that has Python code at any depth.
- If the root `__init__.py` imported a layer, the check would pass (tested), although every import of `domain` would then load that layer. The file holds only a docstring and should stay that way.

## 2. Proving that the checks fail

**Decision**: pytest runs the real tools on a temporary copy with one planted violation.

**Rationale**: it tests the actual `pyproject.toml`, so loosening a rule by accident fails a test. A layering run takes about half a second.

**Alternatives considered**: manual verification only. The constitution allows it for configuration, but it would not protect the rules in later slices.

## 3. Running gitleaks

**Decision**: the official Docker image, pinned by version and digest, with the same command locally and in CI.

**Rationale**: local and CI versions cannot drift, there is nothing to install beyond Docker, and slice 5 needs Docker anyway. The image trusts repositories owned by another user, which the CI runner needs (tested with a repository owned by uid 1001).

**Alternatives considered**: `gitleaks-action` adds a third-party wrapper around one command. A `winget` install lets the local version drift from CI.

## 4. What gitleaks scans

**Decision**: `--log-opts="-m HEAD"` with a read-only mount.

| Option | Tested result |
| --- | --- |
| Default | Misses a secret added in a merge commit. Also scans unrelated branches |
| `-m HEAD` | Finds it. Works read-only. May report a finding more than once |
| `--remerge-diff HEAD` | Finds it once, but reports a wrong path after a conflict. On a read-only mount it fails and still exits 0 |

**False positives**: add `file:rule:line` to `.gitleaksignore` (tested). Fingerprints that include a commit do not work well here, because `-m` can report the same line again under a merge commit, and GitHub creates a new merge commit for each pull request run.

**Known limit**: gitleaks exits 0 when git fails (tested outside a repository). The image and command are fixed, so one check of the commit count in the first CI run is enough. The README tells local users what a real pass looks like.

## 5. Line endings

**Decision**: `* text=auto eol=lf` in `.gitattributes`. It replaces the `*.sh` rule, which it covers.

**Rationale**: the maintainer's git uses `core.autocrlf=true`, so Windows has CRLF files and CI has LF. Every text file is already stored with LF, so this changes no committed content.

**Alternatives considered**: ruff `line-ending = "lf"`. It would fail on existing CRLF working copies.

## 6. Lint rules and types

**Decision**: ruff's classic default rules (`E4`, `E7`, `E9`, `F`) plus import order (`I`), likely bugs (`B`), modern syntax (`UP`), timezone-aware datetimes (`DTZ`) and missing `__init__.py` (`INP`). mypy `strict`.

**Rationale**: `DTZ` enforces an existing rule in `.claude/rules/conventions.md`. Strict typing is cheapest while there is almost no code. The existing code passes all of it (tested).

**Alternatives considered**: ruff `ALL`, which is noisy and changes with each ruff release.

## 7. Locked versions in CI

**Decision**: set `UV_LOCKED=1` for the whole workflow.

**Rationale**: it covers `uv sync` and every `uv run`. An outdated lock file fails with a clear message (tested).
