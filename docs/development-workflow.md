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
| Ship | `/git-commit-push-pr` | Commits, pushes and opens a draft PR |
| | `/git-commit-push-pr --ready` | PR marked ready. ✋ Review and squash-merge |

`@agent-...` is Claude Code syntax. In Copilot CLI, pick the agent with `/agent`, or start with `copilot --agent implementer`, then give it the same prompt. The skills have the same names in both.

In opencode, pick `implementer` or `spec-reviewer` with `/agents`, or ask it to use that subagent, then give it the same prompt. Mention a skill as `@speckit-specify`, not `/speckit-specify`. `opencode.json` loads `.claude/rules/`, and `.opencode/agents/` points to the instructions in `.claude/agents/`.

## Statuses

Claude updates these as part of the loop. Only the maintainer's approval sets `Approved`.

| When | Update |
| --- | --- |
| Spec approved | `Status: Approved` in `spec.md`; slice `in progress` in the phase file, with a link to its spec folder in the Spec column |
| Plan and tasks approved | `Status: Approved` in `tasks.md` |
| An approved spec, plan or task list changes (other than ticking tasks) | Back to `Status: Draft` in the changed `spec.md`, and in `tasks.md`, until approved again |
| Reviewer gives `PASS` for the whole slice, or for the fixes to its last findings | Slice `done` in the phase file, included in the slice's PR |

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

- Run `/clear` when the next step needs only the files: after the slices are approved and committed, after the spec is approved, after the plan and tasks are committed, and after the PR is merged. Update the statuses first. Do not clear between specify and clarify, between plan, tasks and analyze, or between a review and its fixes.
- Review once, when the whole slice is built. Build large slices in parts, for example `tasks T001 to T010`, but review a part on its own only if it is high-risk.
- Fix findings directly. Add them to `tasks.md` only if they change the plan.
- If the spec turns out to be wrong, fix the spec before the code. The reviewer checks against the spec.
- `/speckit-implement`, `/speckit-converge`, `/speckit-checklist` and `/speckit-constitution` are installed but not part of this loop.
