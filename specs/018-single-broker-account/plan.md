# Implementation Plan: Enforce one broker and one account

**Branch**: `feat/spec-018-single-broker-account` | **Date**: 2026-12-16 | **Spec**: [spec.md](spec.md)

**Input**: Approved feature specification at `specs/018-single-broker-account/spec.md`

## Summary

Validate the MVP portfolio boundary in the existing typed settings layer: exactly one enabled broker, exactly one configured account, and the account's broker must match. Use the existing settings error pipeline so failures stop commands before command-specific work, name the affected setting and rule, and do not expose configured values. Keep mapping files, account entities, storage, and the database schema general.

## Technical Context

**Language/Version**: Python 3.13

**Primary Dependencies**: Existing Pydantic models and settings loader; no new dependencies

**Storage**: Existing PostgreSQL database; no schema or migration changes

**Testing**: pytest with synthetic settings and fixtures; test-first for validation and safe errors; full repository checks per `CLAUDE.md`

**Target Platform**: Self-hosted CLI on the supported developer and Docker environments

**Project Type**: Layered Python CLI / modular monolith

**Performance Goals**: No measurable regression; validation is a small in-memory check during settings loading

**Constraints**: Check effective merged settings; exactly one broker and one account; matching broker identifiers; fail before database access; errors contain no configured values; no real portfolio data; no schema or settings-shape change.

**Scale/Scope**: One investor, one broker, one account per installation. Tests may keep lower-level entities and parsing general, but application settings used to start the app must meet the MVP limit.

## Constitution Check

*GATE: passed before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. No financial calculations or model-generated numbers are involved. |
| II. Tested behaviour | Pass. Each accepted and rejected configuration scenario has an automated test; test fail-closed validation and value-free errors first. |
| III. Private by default | Pass. Use synthetic values only; settings errors must not reveal broker or account values. |
| IV. Configuration over constants | Pass with rationale. The cardinality of one is the approved MVP product boundary, not a configurable threshold; making it configurable would allow the unsupported setup this slice must reject. The broker and account identities remain settings. |
| V. Layered modular monolith | Pass. Keep validation in the existing application settings models and use the existing settings loader; no layer changes. |
| VI. Evidence with provenance | Not touched. |
| VII. Untrusted input, read-only tools | Pass. Mapping samples remain data and are parsed by existing code; no executable imported content. |
| VIII. Bounded and idempotent | Pass. No external calls or persistent writes are added. |
| IX. One slice at a time | Pass. Only the approved configuration boundary and its direct tests, fixtures, and documentation are in scope. |

No ADR is contradicted or required. ADR-0011 remains in force: mappings are still the generic way to describe broker formats.

### Compatibility note

The approved boundary means a clean installation with the shipped empty `portfolio.accounts` list cannot run settings-loading commands until the user configures one account. This intentionally supersedes the older clean-clone `config show` expectation in spec 002; setup guidance must state the account prerequisite. `--help`, which does not load settings, remains available.

## Phase 0: Research

See [research.md](research.md). Repository inspection found no new technology choices or unresolved technical questions, so no external research or research agents were needed.

## Phase 1: Design

### Validation design

- Enforce the enabled-broker cardinality where `BrokersSettings.enabled` is validated.
- Enforce the account cardinality where `PortfolioSettings.accounts` is validated.
- Compare the sole account's `broker` with the sole enabled broker in the existing aggregate `Settings` model validator.
- Emit fixed, value-free reasons using the current Pydantic custom-error and settings-loader source/path reporting patterns.
- Keep other existing account validation (including distinct IDs) and broker mapping validation intact.
- Do not add a setting, database check, migration, persisted marker, or settings-version change.

### Test design

- Model tests cover one valid broker/account pair; zero and multiple enabled brokers; zero and multiple accounts; mismatch; duplicate broker entries; and errors that contain no seeded configuration values.
- Settings-loader tests verify the correct source/key is reported after defaults, profile, local and environment overrides are merged, including multiple violations together.
- CLI tests verify invalid settings stop settings-loading commands before output or database access, with the existing non-zero exit behavior; help-only invocation still works.
- Update test helpers that currently start the app with two brokers/accounts to create one valid effective installation at a time.
- Keep lower-level importer, account, ledger and mapping abstractions general. Continue parsing and contract-testing `examplebroker` independently; never enable it alongside Nordnet.
- Change the synthetic demo end-to-end fixture to Nordnet-only. Exercise the synthetic `examplebroker` import separately with its own single-broker settings and empty test database where integration coverage is needed.
- Update configuration and onboarding guidance to remove the temporary `spec NNN` marker and explain that one account must be configured before running commands.

### Expected files

```text
specs/018-single-broker-account/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── contracts/
│   └── cli.md
├── quickstart.md
├── checklists/
│   └── requirements.md
└── tasks.md                 # generated by the separate tasks step

src/agentic_investment_research/application/settings_models.py
tests/unit/test_settings.py
tests/unit/test_settings_loader.py
tests/unit/test_cli.py
tests/contract/test_broker_mappings.py
tests/integration/                    # broker/demo fixtures and affected setup helpers
config/README.md
config/portfolio.yaml
docs/brd/08-configuration.md
docs/guide/getting-started.md
docs/guide/importing.md
docs/guide/reference.md
docs/phases/phase-02-data-foundation.md
```

### Project Structure

```text
src/agentic_investment_research/
├── application/
│   └── settings_models.py       # count and cross-setting validation
├── infrastructure/
│   └── settings/loader.py       # existing safe error/source formatting
└── interfaces/
    ├── composition.py           # existing settings-load boundary
    └── cli/main.py              # existing command behavior; regression tests

tests/
├── unit/
│   ├── test_settings.py
│   ├── test_settings_loader.py
│   └── test_cli.py
├── contract/
│   └── test_broker_mappings.py
└── integration/
    ├── test_demo_portfolio.py
    ├── test_import.py
    └── test_reconciliation.py

config/
├── brokers.yaml
└── portfolio.yaml
```

**Structure Decision**: Keep the current single-project layout. Validation belongs to the existing settings models; error translation remains in the infrastructure settings loader. Tests follow the current unit, contract and throwaway-database integration layers.

## Complexity Tracking

No unjustified constitution violations or new architectural components.

## Gate After Design

| Gate | Result |
| --- | --- |
| Requirements trace to the approved spec | Pass: REQ-001 through REQ-007 |
| Privacy and error-value handling | Pass: synthetic tests and fixed error reasons |
| ADR compatibility | Pass: mapping-file decision unchanged |
| Schema and settings structure | Pass: no schema, field, or settings-version changes |
| Prior clean-clone expectation | Intentional behavior change documented above and in setup guidance |
