# Documentation stays current

IMPORTANT: a change is not finished until the documents it makes wrong are fixed. This applies to every change that goes into a pull request: slice work, fixes, chores, setting and dependency changes. It is not only for the end of a slice.

## When

- **Before the PR is opened or marked ready**, and again whenever later commits change behaviour, settings, providers, commands or decisions. `/git-commit-push-pr` does the check before it commits.
- **After a slice's reviewer `PASS`**, once more for the whole slice, before the slice is set to `done`.

## What to check

Search the repository for the old wording (`grep` the names, settings, commands and statuses the change touches), then go through the list. Fix what is wrong. If nothing needs changing, say so in the PR's Testing section.

- **Root `README.md`**: only what a user sees: the value and agentic design, guard layers, data providers table, what you get, quick start, limits. It never carries phase or slice status. Update the providers table, limits and quick start when a provider, key, command or free limit changes.
- **Diagrams** in `docs/assets/`: labels, providers and boxes must name what the system really does.
- **User guides** in `docs/guide/`: commands, output samples, settings, limits, what is built. Search for "planned", "not yet", "later" and "from Phase" and fix the ones the change makes false.
- **Design docs**: `docs/architecture/` (agents, context, domain model, test strategy, threat model, recordings) and the BRD (`docs/brd/`), including `05-data-sources.md` for providers and terms, `08-configuration.md` and `config/README.md` for settings, and `09-data-sent-to-models.md` for what models see.
- **Decisions**: add a row to `docs/brd/decision-log.md` for each product decision, written as today's rule with its history. Accepted ADRs are not edited except for a status line, a pointer or a plain correction; a changed or new decision needs a new ADR (`architecture.md`).
- **Phase and roadmap**: the slice's status and completion record in `docs/phases/`, `docs/roadmap.md` and the index in `docs/README.md`.
- **Specs**: `specs/<slice>/` tasks ticked and statuses set per `docs/development-workflow.md`. A fact the build changed (a name, a limit, a contract) is fixed in the spec's `research.md` or `contracts/`, and an approved `spec.md` or `plan.md` goes back to Draft when it changes.
- **Other Markdown**: `CONTRIBUTING.md`, `CLAUDE.md`, `.claude/` rules, agents and skills, and `.env.example`, whenever the change makes them wrong.

## How

- Write what is true today. Do not leave an old statement beside a new one; keep history in one short line or in the decision log.
- Check every changed link and anchor.
- Who does it: the `implementer` updates guides, design docs and settings docs for its tasks. It never edits `spec.md`, `plan.md` or ADRs. The `spec-reviewer` checks the docs as part of its review. Claude, in the main session, does the final sweep (README, diagrams, phase file, decision log, index) and asks the maintainer about ADRs.
