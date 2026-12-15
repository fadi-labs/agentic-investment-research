---

description: "Task list for enforcing one broker and one account"

---

# Tasks: Enforce one broker and one account

**Status**: Approved

**Input**: Design documents from `/specs/018-single-broker-account/`

**Prerequisites**: plan.md, spec.md; research.md, data-model.md and contracts/ where they exist

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Pure configuration with no behaviour of its own may use a named verification command instead.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: The user story this task belongs to (US1, US2...); only in user story phases
- Include exact file paths. Behaviour tasks name their scenario (US1-AS1) or requirement (REQ-001)
- **TEST-FIRST**: High-risk behaviour, as listed in the constitution, principle II

## Path Conventions

- Code: `src/agentic_investment_research/<layer>/`, following `docs/architecture/context.md`
- Tests: `tests/{unit,contract,integration,evaluations}/`; synthetic data only in `tests/fixtures/`

## Phase 1: Setup

**Purpose**: Dependencies and configuration this slice needs

No setup task is required. The existing Python, Pydantic, pytest, and settings-loader dependencies are sufficient; no package or database changes are planned.

---

## Phase 2: Foundational

**Purpose**: Shared test support required by all user stories

- [ ] T001 Add reusable synthetic valid-settings values and a helper that writes a one-account portfolio override to `tests/unit/conftest.py`; adapt valid model/loader test baselines in `tests/unit/test_settings.py` and `tests/unit/test_settings_loader.py` to use them while keeping raw shipped defaults available for the empty-account rejection test.

**Checkpoint**: Unit-test helpers can represent both a valid effective setup and the unconfigured shipped defaults without using real account values.

---

## Phase 3: User Story 1 - Start with one matching broker and account (Priority: P1)

**Goal**: A correctly configured single-broker, single-account installation continues to load settings and run commands.

**Independent Test**: Load effective settings with one broker and its matching account, then verify `config show` displays the settings normally.

- [ ] T002 [US1] Test the valid configuration path (US1-AS1, US1-AS2): verify the single matching broker/account loads and `config show` succeeds in `tests/unit/test_settings.py`, `tests/unit/test_settings_loader.py`, and `tests/unit/test_cli.py`, using the synthetic fixture from `tests/unit/conftest.py`.
- [ ] T003 [US1] Update the clean-project `health` startup tests to provide a synthetic one-account override before testing valid startup in `tests/integration/test_stack.py` and `tests/integration/test_image.py`; update `docs/guide/getting-started.md` to tell users to configure their one account before running settings-loading commands.

**Checkpoint**: A valid one-broker, one-account configuration passes model, loader, CLI, and startup coverage.

---

## Phase 4: User Story 2 - Reject invalid broker or account counts (Priority: P1)

**Goal**: Empty or multi-entry broker/account settings fail closed with the documented safe messages.

**Independent Test**: Exercise zero and multiple entries for each list through settings validation and verify command-level failure happens before command work.

- [ ] T004 [US2] TEST-FIRST: cover empty, multiple, and duplicate `brokers.enabled` values and then enforce exactly one entry in `BrokersSettings.enabled` (`data-model.md`, `BrokersSettings.enabled`) in `src/agentic_investment_research/application/settings_models.py`; assert the fixed message and loader source/key in `tests/unit/test_settings.py` and `tests/unit/test_settings_loader.py` (REQ-001, US2-AS1, US2-AS2).
- [ ] T005 [US2] TEST-FIRST: cover empty and multiple `portfolio.accounts` values, including the shipped empty default, and then enforce exactly one account in `PortfolioSettings.accounts` (`data-model.md`, `PortfolioSettings.accounts`) in `src/agentic_investment_research/application/settings_models.py`; assert the fixed message and source/key in `tests/unit/test_settings.py` and `tests/unit/test_settings_loader.py` (REQ-002, US2-AS3, US2-AS4).
- [ ] T006 [US2] Use a valid synthetic account in CLI test baselines, then verify invalid broker/account counts stop every registered settings-loading command before normal output or database access and leave help-only invocation available; parameterize command tests in `tests/unit/test_cli.py` (including `health`, `config show`, `import`, and `status`) and retain the `--help` case (REQ-004, US2-AS5).

**Checkpoint**: All invalid counts fail settings validation; valid configurations remain available.

---

## Phase 5: User Story 3 - Require the account to match the enabled broker (Priority: P1)

**Goal**: A single account configured for a different broker is rejected with a clear, value-free error.

**Independent Test**: Load one enabled broker and one account for a different broker; verify the fixed mismatch error and ensure neither configured value appears.

- [ ] T007 [US3] TEST-FIRST: cover a one-account broker mismatch, then compare `AccountSettings.broker` with `BrokersSettings.enabled` (`data-model.md`, `AccountSettings.broker`) in the aggregate `Settings` validation in `src/agentic_investment_research/application/settings_models.py`; assert the cross-setting source/key message in `tests/unit/test_settings.py` and `tests/unit/test_settings_loader.py` (REQ-003, US3-AS1).
- [ ] T008 [US3] TEST-FIRST: seed unique synthetic broker IDs, account IDs/labels, account numbers, and hashes; assert captured validation and CLI diagnostics contain none of those values while still naming the relevant setting and rule in `tests/unit/test_settings_loader.py` and `tests/unit/test_cli.py` (REQ-005, US3-AS2).

**Checkpoint**: Broker mismatch errors are safe and identify the setting that needs correction.

---

## Phase 6: Polish & cross-cutting compatibility

- [ ] T009 [P] Convert the demo end-to-end fixture to Nordnet-only and run any `examplebroker` demo-import scenario with its own single-broker settings and empty throwaway database; update `tests/integration/test_demo_portfolio.py`, `tests/integration/test_reconciliation.py`, and `tests/fixtures/synthetic/demo/README.md` (REQ-006, REQ-007).
- [ ] T010 [P] Refactor integration scenarios so each effective configuration enables only its own broker and has one matching account; update `with_examplebroker` and affected account/import cases in `tests/integration/test_import.py` and `tests/integration/test_isin_gaps.py` (REQ-001 to REQ-003, REQ-006).
- [ ] T011 [P] Adapt application-level valuation and positions tests that currently construct settings for two accounts/brokers to use valid single-account effective settings, while retaining lower-level general account/data behavior; update `tests/unit/test_valuation_use_case.py` and `tests/unit/test_positions_use_case.py` (REQ-007).
- [ ] T012 [P] Add or retain explicit regression coverage that `examplebroker` parses independently of Nordnet in `tests/contract/test_broker_mappings.py`, and keep existing general account persistence coverage in `tests/integration/test_ledger.py`; do not change account fields or migrations (REQ-006, REQ-007).
- [ ] T013 [P] Replace the temporary `spec NNN` wording with the final cardinality and error messages, document the required first-run account configuration, and keep the shipped empty account list as a template in `docs/brd/08-configuration.md`, `config/README.md`, `config/portfolio.yaml`, `docs/guide/importing.md`, and `docs/guide/reference.md`.
- [ ] T014 Run the full repository checks listed in `CLAUDE.md` and the feature validations in `specs/018-single-broker-account/quickstart.md`; confirm no database migration or schema files changed.

---

## Dependencies & Execution Order

```text
T001
└── T002
    └── T003
        └── T004
            └── T005
                └── T006
                    └── T007
                        └── T008
                            ├── T009 ─┐
                            ├── T010 ─┤
                            ├── T011 ─┼── T014
                            ├── T012 ─┤
                            └── T013 ─┘
```

Complete stories in order: US1 → US2 → US3. T009–T013 are independent compatibility/documentation tasks and may run in parallel once the validation rules and their tests are stable. T014 runs after all implementation and documentation tasks.

## Parallel Execution Examples

After T008:

- **Integration compatibility**: T009 (demo/reconciliation) and T010 (import/ISIN gaps) touch separate files.
- **Unit compatibility**: T011 can run alongside T009 and T010; it touches separate unit-test files.
- **Contracts and docs**: T012 and T013 can run alongside the test updates; their files do not overlap.

## Implementation Strategy

1. Establish reusable synthetic valid settings while preserving raw defaults for invalid-configuration tests.
2. Keep the valid single-account path passing, then add broker and account cardinality checks test-first.
3. Add the account-to-enabled-broker match and value-free error coverage.
4. Update tests and fixtures that previously started with multiple brokers/accounts; keep parser, domain, and persistence models general.
5. Update setup/configuration guidance and run the complete repository checks.

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1: valid matching broker/account validates | T001, T002 | `tests/unit/test_settings.py`, `tests/unit/test_settings_loader.py` |
| US1-AS2: valid `config show` output | T002 | `tests/unit/test_cli.py` |
| US2-AS1: zero enabled brokers rejected | T004 | `tests/unit/test_settings.py`, `tests/unit/test_settings_loader.py` |
| US2-AS2: multiple/duplicate enabled brokers rejected | T004 | `tests/unit/test_settings.py`, `tests/unit/test_settings_loader.py` |
| US2-AS3: zero accounts rejected | T005 | `tests/unit/test_settings.py`, `tests/unit/test_settings_loader.py` |
| US2-AS4: multiple accounts rejected | T005 | `tests/unit/test_settings.py`, `tests/unit/test_settings_loader.py` |
| US2-AS5: invalid settings stop command work; help remains available | T006 | `tests/unit/test_cli.py` |
| US3-AS1: mismatched account broker rejected | T007 | `tests/unit/test_settings.py`, `tests/unit/test_settings_loader.py` |
| US3-AS2: errors omit configured values | T008 | `tests/unit/test_settings_loader.py`, `tests/unit/test_cli.py` |
| REQ-001 | T004 | Model and loader tests |
| REQ-002 | T005 | Model and loader tests |
| REQ-003 | T007 | Aggregate settings tests |
| REQ-004 | T003, T006 | Startup and CLI tests |
| REQ-005 | T008 | Captured-error privacy tests |
| REQ-006 | T009, T010, T012 | Independent mapping/import tests |
| REQ-007 | T009, T011, T012 | General model and persistence regression tests; no migration changes |
