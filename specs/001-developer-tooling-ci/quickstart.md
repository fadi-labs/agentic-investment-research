# Quickstart: verify developer tooling and CI

Run from the repository root in PowerShell. Needs git, `uv` and a running Docker.

## 1. Checks pass on a clean clone (US1.1, SC-001)

In a fresh clone of the slice's branch, following only the README:

```powershell
uv sync
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run lint-imports
uv run pytest
```

Expected: every command exits 0 (`$LASTEXITCODE`).

## 2. Violations fail (US1.2 to US1.6, US2)

```powershell
uv run pytest tests/unit -v
```

Expected: all pass, including one test for each planted violation.

## 3. Secret scan passes here (US4.1)

Run the scan command from [plan.md](plan.md#secret-scan).

Expected: exit code 0, `no leaks found`, no `ERR` line, and a commit count close to `git rev-list --count HEAD`. gitleaks does not count commits that add no lines.

## 4. Secret scan finds a removed secret (US4.2, SC-005)

The fake token is random and exists only in a temporary folder.

```powershell
$repo = Join-Path $env:TEMP "leak-$(New-Guid)"
git init -q $repo
Push-Location $repo
git config user.name test
git config user.email test@example.com
$token = "ghp_" + (New-Guid).ToString("N") + "a1B2"
"token = '$token'" | Out-File -Encoding ascii leak.txt
git add leak.txt
git commit -qm "add"
git rm -q leak.txt
git commit -qm "remove"
# run the scan command from plan.md here
Pop-Location
```

Expected: exit code 1. The output names `leak.txt` and the first commit, and shows `REDACTED` instead of the token.

## 5. CI runs on push and pull request (US3, SC-004)

Needs a pushed branch and an open pull request, which the maintainer requests.

```powershell
gh run list --branch feat/spec-001-developer-tooling-ci
gh run view <run-id> --log
gh secret list
```

Expected:

- One passing `push` run and one passing `pull_request` run for the latest commit.
- The log shows every check, read-only `Contents` permission, and a secret scan that meets the expectations in step 3.
- `gh secret list` is empty.

US3.2 and US3.4 are checked by reading `ci.yml`: each check is its own step without `continue-on-error`, the trigger is `pull_request`, and `permissions` is `contents: read`.
