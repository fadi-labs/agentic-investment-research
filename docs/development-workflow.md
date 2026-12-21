# Development workflow

How a roadmap phase becomes merged code. You run every step; ✋ marks where the maintainer approves before the next step.

```mermaid
flowchart LR
  P[Phase brief] --> S["/slice-phase ✋"]
  S --> SP["/speckit-specify ✋"]
  SP --> PL["/speckit-plan and /speckit-tasks ✋"]
  PL --> I[implementer]
  I --> R[spec-reviewer]
  R -->|changes needed| I
  R -->|pass| PR["/git-commit-push-pr"]
  PR -->|merge, next slice| SP
```

## Once per phase

1. `/slice-phase 1` writes the slices to `docs/phases/`. ✋ Approve the slices.
2. `/git-commit` on a branch. Merge it before the first slice, or keep it on the first slice's branch.

## For each slice

Start from an up-to-date `main`.

| Stage | Step | Result |
| --- | --- | --- |
| Specify | `/speckit-specify <prompt from the phase file>` | `specs/001-.../spec.md` |
| | `/speckit-clarify` (optional) | Answers added to the spec. ✋ Approve the spec |
| Plan | `/speckit-plan` | `plan.md` and design files |
| | `/speckit-tasks` | `tasks.md`, one task per behaviour with its tests |
| | `/speckit-analyze` (optional) | Report of gaps between spec, plan and tasks. ✋ Approve the plan and tasks |
| | `/git-commit` | Spec, plan and tasks saved on the slice's branch |
| Build | `@agent-implementer build specs/001-...` | Code and tests, written together. High-risk behaviour is test-first (constitution, principle II) |
| | `@agent-spec-reviewer review specs/001-...` | `PASS` or `CHANGES NEEDED`, with numbered findings |
| | `@agent-implementer fix findings 1 and 3` | Fixes, with a test for each bug |
| | `@agent-spec-reviewer review the fixes for findings 1 and 3` | Only the fixes are reviewed. Repeat until `PASS` |
| Docs | The implementer updates the guides, design docs and diagrams its tasks make wrong; the reviewer checks them | See `.claude/rules/docs-sync.md` |
| Ship | `/git-commit-push-pr` | First checks the documents for the whole branch, including the root README, then commits, pushes and opens a draft PR |
| | `/git-commit-push-pr --ready` | PR marked ready. ✋ Review and squash-merge |

## Example: one slice from start to PR

Phase 2, slice 5 (price history and technical indicators), as it ran. Each step names where it finds its input, so you know what survives a `/clear`.

| # | You type | It reads | It leaves behind |
| --- | --- | --- | --- |
| 0 | `git switch main`, `git pull`, then `git switch -c feat/spec-013-price-history-technicals` | — | The slice's branch. Take the next spec number not used on `main` or any other branch |
| 1 | `/speckit-specify` followed by the prompt in the slice's section of `docs/phases/phase-02-data-foundation.md` | The phase file | `specs/013-price-history-technicals/spec.md`, and `.specify/feature.json` pointing at that folder |
| 2 | `/speckit-clarify` (optional) | `feature.json` and the spec | Answers in the spec. ✋ Approve it; Claude sets the statuses |
| | **`/clear`** | | |
| 3 | `/speckit-plan for specs/013-price-history-technicals` | The spec | `plan.md` and design files |
| 4 | `/speckit-tasks`, then `/speckit-analyze` (optional) | `feature.json`, spec and plan | `tasks.md`. ✋ Approve plan and tasks; Claude sets the status |
| 5 | `/git-commit` | The git diff | Spec, plan and tasks committed on the branch |
| | **`/clear`** | | |
| 6 | `@agent-implementer build specs/013-price-history-technicals` | The folder named in the prompt | Code, tests, ticked tasks, and a report **in the chat**: tasks not done, check results, assumptions, deviations and blockers |
| 7 | Read the report. Settle any blocker or deviation; if the spec was wrong, fix the spec first | The report | Decisions, in the chat |
| 8 | `@agent-spec-reviewer review specs/013-price-history-technicals` | The folder and the code, in a fresh context of its own | `PASS`, or numbered findings **in the chat** |
| 9 | `@agent-implementer fix findings 1 and 3`, then `@agent-spec-reviewer review the fixes for findings 1 and 3`, until `PASS` | The findings in the chat | Fixes. On `PASS`, Claude sets the slice to `done` in the phase file |
| 10 | `/git-commit-push-pr`, later `/git-commit-push-pr --ready` | The branch and the diff | Draft PR, then ready. ✋ Review and squash-merge |
| | **`/clear`**, then the next slice from step 0 | | |

**Where `/clear` is safe.** Everything a step needs after a `/clear` is in a file: the phase file, the `specs/` folder, `.specify/feature.json` and git. Do not clear from step 6 to step 10: the implementer's report and the reviewer's findings exist only in the chat. Do not clear between specify and clarify, or between plan, tasks and analyze, either. They work without it, but the discussion that led to the answers is lost.

**In a new worktree, or when unsure,** name the spec folder in the prompt, as steps 3, 6 and 8 do. `.specify/feature.json` is git-ignored and belongs to one checkout, so another worktree does not have it.

**Keep the review unbiased.** The reviewer runs in its own context and never sees this conversation. Give it only the folder, and for fixes the finding numbers. Do not paste the implementer's report or its claims into the prompt. To have a point checked, ask it as a question, such as "also check how a split is handled".

`@agent-...` is Claude Code syntax. In Copilot CLI, pick the agent with `/agent`, or start with `copilot --agent implementer`, then give it the same prompt. The skills have the same names in both.

In opencode, pick `implementer` or `spec-reviewer` with `/agents`, or ask it to use that subagent, then give it the same prompt. Mention a skill as `@speckit-specify`, not `/speckit-specify`. `opencode.json` loads `.claude/rules/`, and `.opencode/agents/` points to the instructions in `.claude/agents/`.

## Statuses

Claude updates these as part of the loop. Only the maintainer's approval sets `Approved`.

| When | Update |
| --- | --- |
| Spec approved | `Status: Approved` in `spec.md`; slice `in progress` in the phase file, with a link to its spec folder in the Spec column |
| Plan and tasks approved | `Status: Approved` in `tasks.md` |
| An approved spec, plan or task list changes (other than ticking tasks) | Back to `Status: Draft` in the changed `spec.md`, and in `tasks.md`, until approved again |
| Reviewer gives `PASS` for the whole slice, or for the fixes to its last findings | Final documents sweep (root README, diagrams, decision log, phase file, index, completion record), then slice `done` in the phase file, included in the slice's PR |
| Any PR, slice or not, before it is opened or marked ready | Documents check of the whole branch (`.claude/rules/docs-sync.md`) |

The implementer does not start while `spec.md` or `tasks.md` is `Draft`.

## After the last slice

Check the phase's acceptance criteria and fill in the completion record in the phase file. Start the next phase only when the maintainer says so.

## Optional steps

| Step | Use it when | Skip it when |
| --- | --- | --- |
| `/speckit-clarify` | Rules are subtle or the spec makes many assumptions, such as cost basis | The slice is simple, such as tooling |
| `/speckit-analyze` | There are many requirements, or the spec changed after planning | There are few tasks and you have read them all |

## Git skills

| Skill | Does |
| --- | --- |
| `/git-commit` | Commits only, split into logical units |
| `/git-commit-push` | Commits and pushes |
| `/git-commit-push-pr` | Commits, pushes, and opens or updates a PR. Draft unless `--ready` |
| `/git-sync` | Merges `origin/main` into the branch and stops on conflicts or uncommitted changes. `--fix` resolves conflicts |

Nothing is committed or pushed without the maintainer's request or approval. That rule, and the branch, commit and PR formats, are in `.claude/rules/git-policy.md`. A slice uses the branch `feat/spec-002-typed-settings`, and its commits end with `Spec:` and `Refs:` lines, so `git log --grep "Spec: 002"` finds them.

One-time GitHub setting: allow squash merging only, with the default message "Pull request title and commit details".

`--autonomous` skips the skills' questions, so use it with care.

## Tips

- Run `/clear` when the next step needs only the files: after the slices are approved and committed, and at the points in the [example](#example-one-slice-from-start-to-pr). Update the statuses first.
- Review once, when the whole slice is built. Build large slices in parts, for example `tasks T001 to T010`, but review a part on its own only if it is high-risk.
- Fix findings directly. Add them to `tasks.md` only if they change the plan.
- If the spec turns out to be wrong, fix the spec before the code. The reviewer checks against the spec.
- `/speckit-implement`, `/speckit-converge`, `/speckit-checklist` and `/speckit-constitution` are installed but not part of this loop.
