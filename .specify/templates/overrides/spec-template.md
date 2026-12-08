# Feature Specification: [FEATURE NAME]

**Feature Branch**: `feat/spec-[###-feature-name]`

**Created**: [DATE]

**Status**: Draft <!-- set to Approved only when the maintainer approves -->

**Source**: Phase [N], slice [N] in `docs/phases/[phase-file].md` | **BRD**: [FR and NFR ids] | **ADRs**: [ADR ids]

**Input**: User description: "$ARGUMENTS"

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first. Pure configuration may use a named verification command instead.

<!--
  Read the slice, its BRD requirements and its ADRs before filling this in.
  Describe WHAT and WHY. Technology already fixed by an ADR or the BRD may be named as a constraint;
  do not make new technology choices here.
  Keep it small: a slice should fit in one reviewable pull request.
-->

## User Scenarios & Testing *(mandatory)*

<!--
  Order stories by priority (P1 first). Each story must be independently testable.
  The user is the investor or, for infrastructure slices, the maintainer.
  Write scenarios concretely enough to become a test: real inputs, exact expected outcomes.
-->

### User Story 1 - [Brief Title] (Priority: P1)

[Describe this journey in plain language]

**Why this priority**: [Value, and why it has this priority]

**Independent Test**: [How this story can be tested on its own]

**Acceptance Scenarios**:

1. **Given** [initial state], **When** [action], **Then** [expected outcome]
2. **Given** [initial state], **When** [action], **Then** [expected outcome]

---

[Add more user stories as needed, each with a priority]

### Edge Cases

<!-- Consider missing, stale, duplicate and malformed data, reruns, and provider or model failures. -->

- What happens when [boundary condition]?
- How does the system handle [error scenario]?

## Requirements *(mandatory)*

### Functional Requirements

<!--
  FR and NFR ids belong to the BRD. Never invent or renumber them.
  Number this spec's requirements REQ-001, REQ-002... and cite the BRD id each one refines.
  Use (supporting) only when no BRD id applies.
  Every BRD id listed under Source must be covered by at least one REQ.
-->

- **REQ-001** (FR-[id]): System MUST [specific, testable capability]
- **REQ-002** (FR-[id]): System MUST [NEEDS CLARIFICATION: specific question]

### Key Entities *(include if feature involves data)*

- **[Entity]**: [What it represents; use the names in docs/architecture/domain-model.md]

## Non-goals *(mandatory)*

- [What this slice leaves out, and which slice or phase covers it]

## Data, Privacy and Cost *(mandatory)*

<!-- Write "None" with a short reason where a line does not apply. -->

- **Sensitive data**: [What is touched, and how it stays out of git and logs]
- **Sent to models**: [Fields, all allowed by docs/brd/09-data-sent-to-models.md]
- **Provenance**: [Source and timestamps kept]
- **Settings**: [Settings added or used, from docs/brd/08-configuration.md]
- **Running cost**: [Model or provider cost, and its cap]

## Success Criteria *(mandatory)*

<!-- Include the slice's acceptance criteria from the phase file. Keep them measurable. -->

### Measurable Outcomes

- **SC-001**: [Measurable outcome]

## Assumptions

- [Reasonable default chosen where the BRD and ADRs are silent]
