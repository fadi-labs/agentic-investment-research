# Feature Specification: SkillSpector CI Security Check

**Feature Branch**: `feat/spec-014-skillspector-ci`

**Created**: 2026-12-11

**Status**: Approved

**Source**: Phase 1, slice 8 in `docs/phases/phase-01-foundation.md` | **BRD**: FR-095, NFR-050 | **ADRs**: ADR-0009

**Input**: User description: "Add NVIDIA SkillSpector to this repository as a free, non-blocking CI security scanner for the repository's agent skills."

**Testing**: Pure CI configuration. Verify the workflow and run the scanner against the repository's tracked skills; no application behavior is introduced.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Check repository skills in CI (Priority: P1)

As the maintainer, I want every repository change to scan the agent skills maintained here, so security findings and scan limitations are visible for review without blocking CI.

**Why this priority**: Skills contain instructions and executable helpers that can affect agent behavior. An advisory scan gives maintainers timely security feedback while preserving the existing CI merge policy.

**Independent Test**: Run the CI skill scan against the repository's tracked skills and verify that findings, scan coverage, and scanner errors are visible while none changes the overall CI result.

**Acceptance Scenarios**:

1. **Given** a push or pull request, **When** CI runs, **Then** it scans all tracked skills with static analysis and makes findings visible in the check output.
2. **Given** a scan reports a finding of any severity, **When** the CI check completes, **Then** the finding is visible and does not fail the overall CI run.
3. **Given** a scan is incomplete, has invalid scope, or encounters a scanner error, **When** the CI check completes, **Then** the limitation is visible and does not fail the overall CI run.
4. **Given** no language-model credentials or paid service are configured, **When** CI runs the scan, **Then** it completes without invoking a language model.
5. **Given** a finding has been individually reviewed and approved for suppression, **When** CI summarizes the scan, **Then** it is listed with its reason as suppressed, is excluded from active finding counts, and remains in the unchanged JSON report artifact.

### Edge Cases

- If no tracked skills are discovered or the configured scan scope is invalid, CI must report the problem rather than imply that skills were scanned.
- If an individual skill cannot be analyzed or the scanner reaches a coverage limit, CI must report incomplete coverage.
- A known finding may be suppressed only after review, with a specific, auditable reason; broad blanket suppression is not allowed.
- A suppression applies only to the exact reviewed finding identity; a changed or new finding remains visible as active.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (FR-095): CI MUST scan every tracked repository skill on pushes and pull requests.
- **REQ-002** (NFR-050): Tests and provider/model calls MUST remain network-free. The separate SkillSpector scan MAY query public OSV.dev with dependency names and versions only; it MUST use static analysis and MUST NOT invoke an LLM or require model credentials.
- **REQ-003** (FR-095): The SkillSpector job MUST NOT fail the overall CI run because of findings, incomplete coverage, scan-scope errors, or scanner execution errors.
- **REQ-004** (FR-095): Findings of every severity, coverage status, and scanner errors MUST be visible in the CI run; the scan MUST NOT modify tracked skill files.
- **REQ-005** (FR-095): The scanner version MUST be pinned so that scanner updates are intentional and reviewable.
- **REQ-006** (FR-095): The summary MUST list each approved suppression and its reason, exclude only the exact approved finding from active summary counts, and leave the original JSON report unchanged.

## Non-goals *(mandatory)*

- LLM-based semantic analysis or use of paid model services.
- Scanning skills installed outside this repository.
- Scanning MCP servers, hooks, agents, or other plugin components that are not repository skills.
- Suppressing existing findings before they have been reviewed.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: No portfolio, account, or database data is accessed. Repository skill files are scanned locally by the CI job and are not sent to an LLM. The scanner may query the public OSV.dev service with dependency names and versions for vulnerability checks.
- **Sent to models**: None; LLM analysis is disabled.
- **Provenance**: Findings identify the scanned skill and source location; no portfolio or market data is involved.
- **Settings**: None.
- **Running cost**: No model/API charges. The scanner is Apache-2.0 licensed; CI uses the repository's GitHub Actions capacity, and dependency/advisory checks require network access.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Every push and pull request runs a scan that covers all tracked repository skills.
- **SC-002**: Findings of any severity, incomplete coverage, and scanner errors are reported without changing the overall CI result.
- **SC-003**: CI exposes the scan result and coverage status to maintainers for every run.
- **SC-004**: The scan completes without model credentials, LLM invocation, or model-service charges.
- **SC-005**: The CI result exposes findings and scan coverage without changing scanned skill files.
- **SC-006**: Approved suppressions are identified with reasons in the summary, while the original report preserves them and unmatched findings remain active.

## Assumptions

- The scan scope is the repository's maintained skill collection under `.claude/skills`; user-specific skills outside the checkout are not part of this feature.
- Existing findings are not automatically accepted. Any baseline or suppression must be reviewed and narrowly justified.
- SkillSpector is advisory: its findings and operational failures do not gate merges or otherwise change the result of the existing CI checks.
- The maintainer reviewed and approved summary-only suppression of the three exact PE3 findings documented in `specs/014-skillspector-ci/plan.md`; the downloadable scanner report remains unchanged.
- Public vulnerability metadata lookups to OSV.dev are acceptable; SkillSpector's static scan does not submit full skill content to that service.
