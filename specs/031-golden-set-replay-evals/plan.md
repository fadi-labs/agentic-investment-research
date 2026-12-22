# Implementation Plan: Golden set and replay evaluations

**Branch**: `feat/spec-031-golden-set-replay-evals` | **Date**: 2026-12-22 | **Spec**: [spec.md](spec.md)

## Summary

26 cases as JSON under `evaluation_datasets/golden/`: each holds its origin note, its stored data, its expectation, the model's answers written by hand and the generated recordings. A runner in `tests/evaluations/` builds the real tools over in-memory stores from a case, runs the workflow of spec 029 through `make_research_run` with the replay transport, and applies eight checks. It reuses the fakes, answer builders and check functions that exist. No change to `src/` is planned.

## Technical Context

**Language/Version**: Python 3.13

**Primary Dependencies**: pytest, Pydantic (both present). No new dependency.

**Storage**: JSON files in git. No database.

**Testing**: pytest, part of the fast checks (`--ignore=tests/integration`), so CI runs it with no workflow change.

**Target Platform**: Windows and Linux (CI)

**Project Type**: CLI application; this slice is test code and data

**Performance Goals**: under 60 seconds added to the test run (SC-005)

**Constraints**: no network, model or database; identical results on every machine

**Scale/Scope**: 26 cases, about 80 recording files

## Constitution Check

| Principle | Result |
| --- | --- |
| I Deterministic finance | Pass. No new calculation. Prices and figures in cases are made up and stored as text for `Decimal`. |
| II Tested behaviour | Pass. Each check is written test-first with a planted violation. |
| III Private by default | Pass. Public events and made-up holdings only; `private_values` check. |
| IV Configuration | Pass. Uses `evaluation.*`, `policy.max_critic_rounds`, `research_tools.*`. |
| V Layering | Pass. Nothing in `src/` changes. |
| VI Provenance | Pass. Origin note and source links per case. |
| VII Untrusted input | Pass. Planted texts are data, marked `planted` in the case. |
| VIII Bounded | Pass. No external call. |
| IX One slice | Pass. No judge, score, baseline or live call. |

Re-checked after design: unchanged. ADR-0010's refresh sentence is replaced by a new ADR, decided by the maintainer on 2026-12-22 (spec REQ-016).

## Project Structure

### Documentation (this feature)

```text
specs/031-golden-set-replay-evals/
├── spec.md  plan.md  research.md  data-model.md  quickstart.md
├── contracts/case-format.md
├── contracts/checks.md
└── tasks.md          # /speckit-tasks
```

### Source Code (repository root)

```text
evaluation_datasets/golden/
├── manifest.json            # set version, per case: version and content hash
├── portfolio.json           # made-up holdings and the private values to look for
└── cases/<case-id>/
    ├── case.json            # written by hand
    ├── answers.json         # written by hand
    └── recordings/NN.json   # generated, recording format 1

tests/evaluations/
├── __init__.py
├── case_format.py           # Pydantic models, loader, manifest hash
├── stand_ins.py             # the real tools over in-memory stores built from a case
├── runner.py                # runs one case through make_research_run
├── checks.py                # the eight checks
├── record.py                # writes recordings, updates the manifest, prints refs and sizes
├── test_golden_set.py       # format, counts, origin, versions, smoke subset
├── test_golden_replay.py    # one test per case
└── test_layer1_checks.py    # one planted violation per check
```

**Docs**: new ADR-0023 (written in the main session, not by the implementer), pointer in ADR-0010, `docs/brd/decision-log.md`, `docs/architecture/recordings.md` (where golden recordings live; the conflict is settled), `docs/architecture/test-strategy.md` (how to add a case), phase file (open questions 1 and 5), `docs/README.md`, and the root README where it mentions evaluations.

**Structure Decision**: the case models and stand-ins live in `tests/`, where the fakes they build on are. Slice 9 needs them in the app and moves what it needs then; the JSON format is the stable contract.

## Order of work

1. Case format, loader and manifest.
2. Stand-ins and runner, with two cases (one normal, one blocked).
3. The eight checks, test-first.
4. The remaining cases.
5. Measure the tool limits, fill the table in the spec (it returns to Draft for approval).
6. Documents and ADR.

## Complexity Tracking

No violations.
