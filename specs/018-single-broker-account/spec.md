# Feature Specification: Enforce one broker and one account

**Feature Branch**: `feat/spec-018-single-broker-account`

**Created**: 2026-12-16

**Status**: Approved

**Source**: Maintainer request, package B in `.claude/plans/single-broker-single-account-mvp.md` | **BRD**: FR-007, NFR-081 | **ADRs**: ADR-0011

**Input**: User description: "Package B enforcement slice: make start-up fail unless the effective settings contain exactly one enabled broker and exactly one account for that broker. Keep the general data model, mapping files, and broker format tests. Make this a separate slice with its own spec."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. Fail-closed settings validation and value-free error messages are test-first. Pure configuration may use a named verification command instead.

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation. The MVP supports exactly one enabled broker and one account, and the account must belong to that broker. A second broker or account uses a separate app instance with its own database and settings.

### User Story 1 - Start with one matching broker and account (Priority: P1)

The investor configures one enabled broker and one account for that broker. Commands proceed only when the effective settings meet this limit.

**Why this priority**: This is the valid MVP configuration and must remain usable while invalid multi-broker or multi-account setups are refused.

**Independent Test**: Load effective settings with one enabled broker and one matching account, then verify settings validation succeeds and a command that needs no database can proceed.

**Acceptance Scenarios**:

1. **Given** effective settings with exactly one enabled broker and exactly one account whose `broker` matches it, **When** any command validates settings, **Then** validation succeeds.
2. **Given** a valid one-broker, one-account configuration, **When** `config show` runs, **Then** it displays the effective settings as usual.

---

### User Story 2 - Reject invalid broker or account counts (Priority: P1)

The investor gets a clear configuration error before a command runs if no broker, multiple brokers, no account, or multiple accounts are configured.

**Why this priority**: Refusing unsupported configurations at start-up prevents the MVP from silently operating on a setup it does not support.

**Independent Test**: Load settings with each invalid count and verify they fail before command-specific work or database access.

**Acceptance Scenarios**:

1. **Given** `brokers.enabled` is empty, **When** settings are validated, **Then** validation fails with an error naming `brokers.enabled` and stating `must have exactly one broker`.
2. **Given** `brokers.enabled` has two or more entries, **When** settings are validated, **Then** validation fails with an error naming `brokers.enabled` and stating `must have exactly one broker`.
3. **Given** `portfolio.accounts` is empty, **When** settings are validated, **Then** validation fails with an error naming `portfolio.accounts` and stating `must have exactly one account`.
4. **Given** `portfolio.accounts` has two or more entries, **When** settings are validated, **Then** validation fails with an error naming `portfolio.accounts` and stating `must have exactly one account`.
5. **Given** settings violate one or more count rules, **When** any command validates settings, **Then** it exits non-zero before command-specific work or database access and prints no normal command output.

---

### User Story 3 - Require the account to match the enabled broker (Priority: P1)

The investor is told to correct the settings if their single account is configured for a different broker than the one enabled.

**Why this priority**: A broker mismatch makes imports and portfolio views inconsistent even when each list contains exactly one entry.

**Independent Test**: Load settings with one enabled broker and one account for a different broker, then verify validation fails without revealing either configured value.

**Acceptance Scenarios**:

1. **Given** exactly one enabled broker and exactly one account with a different `broker`, **When** settings are validated, **Then** validation fails with an error naming `portfolio.accounts` and stating `must use the enabled broker`.
2. **Given** a broker-count, account-count, or broker-match validation error, **When** its output is captured, **Then** it names the relevant setting and rule but does not print configured broker identifiers, account ids or labels, account numbers, or account hashes.

---

### Edge Cases

- Duplicate broker entries still violate the exactly-one count rule.
- If both list counts are invalid, validation reports the applicable settings errors without including their values.
- A single account with a missing or malformed `broker` continues to fail the existing typed-settings validation; this slice does not weaken existing field validation.
- `--help` remains available even when effective settings are invalid, as specified by typed settings.
- A user changing brokers in a database that already contains portfolio data must use a fresh database; this slice does not add a broker-switch or migration tool.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (FR-007): Effective settings MUST contain exactly one entry in `brokers.enabled`. Zero or more than one entry MUST fail settings validation with an error naming `brokers.enabled` and the phrase `must have exactly one broker`.
- **REQ-002** (FR-007): Effective settings MUST contain exactly one entry in `portfolio.accounts`. Zero or more than one entry MUST fail settings validation with an error naming `portfolio.accounts` and the phrase `must have exactly one account`.
- **REQ-003** (FR-007): The single account's `broker` MUST equal the single enabled broker. A mismatch MUST fail settings validation with an error naming `portfolio.accounts` and the phrase `must use the enabled broker`.
- **REQ-004** (NFR-081): Every command that loads settings MUST validate these rules before command-specific work or database access. Invalid settings MUST stop the command with a non-zero exit code and no normal output. Help-only invocations that do not load settings remain available.
- **REQ-005** (NFR-081): Validation errors for these rules MUST NOT include configured broker identifiers, account ids or labels, account numbers, or account hashes.
- **REQ-006** (supporting): Broker mapping files MUST remain independently parseable and contract-testable. A synthetic mapping test MUST NOT require enabling that broker at the same time as Nordnet.
- **REQ-007** (supporting): The existing general account and broker data model MUST remain intact; this slice MUST NOT remove account references or identifiers or alter the database schema.

### Key Entities *(include if feature involves data)*

- **Settings**: the effective broker and portfolio configuration validated before commands run.
- **Account**: the configured account and its broker association; the entity and its stored identifiers remain unchanged.
- **Broker mapping**: the mapping used to parse one broker's exports; mapping files remain general and testable independently.

## Non-goals *(mandatory)*

- Supporting multiple brokers or accounts in one installation.
- Changing database schemas, stored account identifiers, `account_ref`, `account_id`, or transaction deduplication.
- Preventing or migrating a broker switch against an already-populated database; users must start with a fresh database when switching.
- Removing the synthetic `examplebroker` mapping or its parse and contract tests.
- Changing ADR-0011 or adding a broker adapter.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: Validation uses configuration values only. Errors must not reveal broker or account values; tests use synthetic values.
- **Sent to models**: None; no model is called.
- **Provenance**: None; no market or portfolio data is handled.
- **Settings**: Existing `brokers.enabled` and `portfolio.accounts` settings from `docs/brd/08-configuration.md`; no new settings.
- **Running cost**: 0 DKK.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A valid configuration with exactly one enabled broker and one matching account passes settings validation.
- **SC-002**: Each invalid broker or account count and a broker mismatch is rejected by every command that loads settings before command-specific work, with a non-zero exit code; help-only invocations remain available.
- **SC-003**: Validation errors identify the relevant setting and rule while exposing zero configured broker identifiers, account ids or labels, account numbers, or account hashes.
- **SC-004**: The synthetic second-broker mapping continues to pass its parser and contract checks without being enabled alongside Nordnet.
- **SC-005**: The data model and database schema have zero changes from this slice.

## Assumptions

- The existing typed-settings validation behavior remains authoritative for exit codes, output format, `--help`, and masking values.
- An installation must configure its one account before running a command that validates settings; an empty `portfolio.accounts` is intentionally invalid under this MVP rule.
- Separate installations use separate databases and settings when the user needs another broker or account.
