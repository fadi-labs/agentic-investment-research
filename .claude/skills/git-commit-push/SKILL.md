---
name: git-commit-push
description: Commit current changes with conventional commits format and push to remote repository. Use when committing and pushing changes to the upstream remote. Only when the user explicitly asks.
allowed-tools:
  - Bash(git add:*)
  - Bash(git commit:*)
  - Bash(git push:*)
  - Bash(.claude/skills/git-commit-push/scripts/push.sh:*)
effort: medium  # branch rename logic and upstream tracking
---

# Git Commit and Push

Commit current changes using conventional commits format and push to remote repository.

## Workflow Steps

0. If the current branch is `main` and there is nothing to commit, STOP: never push `main`
1. Check if there are any changes to commit using `git status --porcelain`
2. If there are changes, invoke the **git-commit** skill in this session (not as a sub-agent, so it can ask the user):
   - If commit message provided, pass it to git-commit
   - If `--autonomous` was passed, forward it to git-commit
   - This handles change analysis, staging, and committing with conventional format
   - Respects logical units of work
3. If there are no changes to commit, skip to step 4
4. **If `--issue <number>` was passed** — derive a conforming branch name (see Branch Rename below), then push via `scripts/push.sh --rename <new-branch-name>`
5. Otherwise push via `scripts/push.sh` (handles upstream tracking and the nothing-to-push case)
6. If there's nothing to commit or push, report this to the user and continue gracefully (this is not an error)

**Note**: This command ONLY commits and pushes. For PR creation/updates, use **git-commit-push-pr** instead.

## Branch Rename (when `--issue <number>` is passed)

This step enforces the branch naming convention from `.claude/rules/git-policy.md`:

```
<type>/<issue>-short-description
```

Never pass a spec number as `--issue`: it must be a GitHub issue.

**How to derive the new branch name:**

1. **`<type>`** — take the type from the conventional commit just made (e.g. `feat`, `fix`, `chore`). If the branch already has a conforming name with the correct type, use that type.
2. **`<issue>`** — the number passed via `--issue`.
3. **`short-description`** — generate a concise, lowercase, hyphen-separated description (3–6 words) that summarises what was changed. Derive it from the commit message subject or the staged diff — do not reuse the current branch name verbatim.

**Execution:** `scripts/push.sh --rename <new-branch-name>` (renames the local branch and pushes with upstream tracking in one step).

**Constraints:**
- Only rename if the current branch name does NOT already conform to `<type>/<issue>-*` for the given issue number.
- If the current branch already matches (e.g. `feat/42-add-auth`), skip the rename and push normally.
- Tell the user the old and new branch names when a rename happens.

## Arguments

- Optional: pre-defined commit message (if not provided, will analyze changes and generate appropriate conventional commit message)
- `--issue <number>` — renames the local branch to `<type>/<number>-short-description` before pushing, ensuring branch naming consistency
- `--autonomous` — suppress all interactive questions; passed through to the **git-commit** sub-agent so it uses its best judgment without asking

## Usage Examples

```
/git-commit-push
/git-commit-push feat: add user authentication system
/git-commit-push --issue 42
/git-commit-push --issue 42 feat: add user authentication system
/git-commit-push --autonomous
/git-commit-push --autonomous --issue 42
```
