# Implementation Plan: SkillSpector CI Security Check

**Branch**: `feat/spec-014-skillspector-ci` | **Date**: 2026-12-11 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/014-skillspector-ci/spec.md`

## Summary

Add a separate advisory CI job that statically scans tracked skills in `.claude/skills`. Pin SkillSpector to upstream commit `9af01233e8f77a83c230829787e243e56d5c24e7` in a dedicated `uv` dependency group and lock its transitive dependencies. A small report summarizer makes findings, coverage, and scanner errors visible in the GitHub Actions summary and preserves the JSON report as an artifact. Three individually reviewed PE3 findings are suppressed from active summary counts by exact skill/path/rule/fingerprint identity and shown with a reason; the raw report remains unchanged. Findings and scan failures never block the overall CI result.

## Technical Context

**Language/Version**: Python 3.13 for the report summarizer; SkillSpector v2.13.9 supports Python 3.12-3.15

**Primary Dependencies**: SkillSpector v2.13.9 pinned to commit `9af01233e8f77a83c230829787e243e56d5c24e7` in a development-only `uv` group; Python standard library for JSON report validation

**Storage**: N/A; JSON scan report is temporary CI output

**Testing**: pytest against synthetic scanner reports; `ruff`; named CI scan command

**Target Platform**: GitHub Actions on `ubuntu-24.04`; developer checks on Python 3.13

**Project Type**: Internal CI tooling for the Python CLI repository

**Performance Goals**: No product runtime target; the scan has a bounded skill count and runs in an isolated CI job

**Constraints**: No LLM or model credentials. Public OSV.dev may receive package coordinates only. CI tests, providers and models remain network-free. Pin the scanner source commit and lock dependencies in `uv.lock`.

**Scale/Scope**: One repository skill collection, one report summarizer, one CI job, and focused unit tests

## Constitution Check

*GATE: passed before research and re-checked after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Not touched |
| II. Tested behaviour | Pass. Unit tests cover the report summarizer with synthetic JSON; the scanner run is a named verification command. The only external query is the approved OSV advisory lookup in the separate security scan. |
| III. Private by default | Pass. No portfolio/database access or LLM; OSV receives dependency names and versions only. |
| IV. Configuration over constants | Not touched |
| V. Layered modular monolith | Pass. No application package changes; helper lives under `scripts/`. |
| VI. Evidence with provenance | Not touched |
| VII. Untrusted input, read-only tools | Pass. SkillSpector statically inspects skills and does not execute them or change source files. |
| VIII. Bounded and idempotent | Pass. The scanner is pinned, coverage is reported, and a job timeout bounds the advisory check. |
| IX. One slice at a time | Pass. Scope is limited to Phase 1 slice 8. |

ADR-0009 records the narrowly scoped OSV lookup and the advisory, non-blocking scan. CI tests and replay evaluations remain network-free.

## Design

### Dependency and scan

- Add SkillSpector as a separate optional development group at the approved upstream commit; do not add it to application runtime dependencies.
- Run `skillspector scan .claude/skills --recursive --no-llm --fail-on-incomplete --format json`, writing the report outside the scanned tree. The scanner's nonzero exit status is retained as report context, not a workflow gate.
- Use a separate job in the existing workflow with read-only permissions, no secrets, and a bounded timeout. Mark the job non-blocking and run its summary and artifact steps even after scan failure. The standard test job and network guard remain unchanged.

### Report summary

The report summarizer consumes the recursive JSON report and scanner exit code:

- Summarize discovered skills, per-skill findings by severity, and top-level/per-skill coverage.
- Report scanner execution errors, missing/malformed reports, incomplete coverage, and an empty skill collection explicitly.
- Include the scanner exit code and `metadata.llm_requested` status in the summary.
- Suppress only the three reviewed findings listed below, matching the skill name, source path, SkillSpector rule ID, and match fingerprint. Do not match the per-run `finding_id`, which changed between scans while the fingerprints remained stable. Show each suppression with its reason. New or changed findings remain active.
- Preserve the original scanner JSON artifact unchanged so the suppressed records remain auditable.
- Never convert findings or scan/report errors into a failing overall CI result; unexpected summarizer failures are contained by the job's non-blocking configuration.
- Write the concise summary to the GitHub Actions step summary and keep the JSON report as a downloadable artifact, including when the scan step fails.

The initial scan found three HIGH PE3 findings in documented ignore patterns and incomplete parser/reference analysis in several skills. The maintainer reviewed the PE3 hits as documentation-only examples and approved suppressing only these exact summary entries:

| Skill | Source path | Rule ID | Match fingerprint |
| --- | --- | --- | --- |
| `speckit-implement` | `SKILL.md` | `PE3` | `90db6f55d69f559161a2849fde8edffb507139938d60d5919717abb304e0abfe` |
| `speckit-implement` | `SKILL.md` | `PE3` | `22d1ad71ef0cfc49dc4aab6d5f47693a91a50cd3db8f3a518bfba0ba4df4d86b` |
| `speckit-implement` | `SKILL.md` | `PE3` | `14883fb854849dcb81ed03e7c9b31e64261a0d6165a5a776dbc43d7a344ad47d` |

Reason recorded for each: documented ignore-file patterns only; the skill does not read or expose credential files. The unchanged artifact retains the original findings.

### Tests

| File | Covers |
| --- | --- |
| `tests/unit/test_skillspector_report.py` | Synthetic reports verify narrow fingerprint-based suppression, visible reasons, unchanged raw reports, all other severities, incomplete/empty reports, malformed/missing reports, and scanner errors without failing the advisory result |

Tests use synthetic reports and make no network calls. Verify the real scanner command separately against the repository skills.

## Project Structure

### Documentation (this feature)

```text
specs/014-skillspector-ci/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── checklists/requirements.md
└── tasks.md
```

There is no `contracts/` directory: this internal CI tool does not expose a public application interface.

### Source Code (repository root)

```text
.github/workflows/ci.yml                 # Add isolated SkillSpector job
pyproject.toml, uv.lock                   # Add and lock development-only scanner group
scripts/summarize_skillspector_report.py # Summarize findings, coverage, and scan errors
tests/unit/test_skillspector_report.py   # Synthetic report summary tests
docs/decisions/ADR-0009-ci-without-cd.md  # Document OSV lookup and advisory scan
docs/brd/04-non-functional-requirements.md
docs/architecture/test-strategy.md
docs/phases/phase-01-foundation.md       # Track slice 8
```

**Structure Decision**: Keep the report summarization in a small standalone script under the existing `scripts/` convention. The application package and runtime dependencies remain unchanged.

## Complexity Tracking

No constitution violations.
