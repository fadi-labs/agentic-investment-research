---
description: "Tasks for Foundry setup as code"
---

# Tasks: Foundry setup as code

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/022-foundry-setup-as-code/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/cli.md`, `contracts/settings.md`, `contracts/template.md`, `quickstart.md`

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Synthetic data only. No test signs in to Azure: the wrapper is tested with a fake `az` that records its commands, and the template with a text scan, plus a build when a `bicep` binary is on the path (research section 10). The template itself is configuration and uses the named verification `bicep build` and `bicep lint`.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: The user story the task belongs to; only in user story phases

**Rules for every task**: never read `.env`, `data/` or the database, never run `infra/foundry/setup.py` against Azure, and never call `az` for real (`.claude/rules/data-access.md`). The only task that touches Azure is T019, and the maintainer runs it. Tests build their settings from synthetic YAML through the existing loader fixtures. No id, name, e-mail or subscription of a real person appears in any file.

**Fake az** (T005 onward): `tests/unit/foundry_fakes.py` holds a `FakeAz` that records each command as a list of arguments and answers from a dictionary of Azure state, so a second run can be asserted to issue no create. Created in T005, extended by later tasks.

## Phase 1: Setup

- [X] T001 Add `"infra/**" = ["INP001"]` to the ruff per-file ignores in `pyproject.toml`, like `scripts/**` (verify: `uv run ruff check .` and `uv run ruff format --check .` pass with a placeholder `infra/foundry/setup.py` that holds only a docstring, which T005 replaces)

---

## Phase 2: Foundational

**Purpose**: The settings every story reads (REQ-013).

- [X] T002 Add the setting `models.deployment_capacity` and the six environment-only values of `contracts/settings.md` to `ModelsSettings`, `BudgetSettings` and `EvaluationSettings` in `src/agentic_investment_research/application/settings_models.py`, and set `SETTINGS_VERSION = 14` in `application/settings.py`. Add `deployment_capacity: 50` to `config/models.yaml` with a comment, and document all seven in `config/README.md`, `docs/brd/08-configuration.md` and `.env.example`, without values. `models.deployment_capacity` must be positive. Test in `tests/unit/test_settings.py`, `test_env_example.py` and `test_settings_loader.py`: the default passes, 0 and a negative number fail naming the setting and no value, the six variables are optional and masked, the secrets count in `test_env_example.py` becomes 16, and the tests that assert version 13 assert 14

**Checkpoint**: Settings load with the new values and every existing settings test passes.

---

## Phase 3: User Story 1 - Parameters rendered from the settings (Priority: P1)

**Goal**: The template parameters come from the settings and nothing else, and a bad setup is refused before anything is changed.

**Independent Test**: `uv run pytest tests/unit/test_foundry_parameters.py`, with no Azure.

- [X] T003 [US1] TEST-FIRST: create `src/agentic_investment_research/application/foundry_setup.py` with the frozen values `SetupParameters`, `DeploymentSpec` and `SetupError` of `data-model.md`, and `render_parameters(settings)` for the deployments and the names: one `DeploymentSpec` per distinct model of `models.agents.*.model` and `evaluation.judge.model`, sorted by name, with `DeploymentSpec.sku` from `models.deployment_type`, `DeploymentSpec.capacity` from `models.deployment_capacity`, `DeploymentSpec.model` refused without a price or without the `gpt-` prefix, and the personal values `SetupParameters.account_name` (letters, digits and hyphens, as the endpoint pattern in `settings_models.py`), `SetupParameters.github_repository` (`owner/name`) and the others, each refusal naming the setting or the variable and no value (REQ-003, REQ-004, REQ-013; US1-AS1 to US1-AS5, US1-AS8). Keep the technical constants (SKU names, the prefix) as named constants marked `# not a setting:`, with no model, region or currency name in the file, so `tests/unit/test_hard_coded_values.py` passes. Test in `tests/unit/test_foundry_parameters.py` with synthetic settings: the default settings give 3 deployments, a shared model and a judge that is also an agent's model give one, `eu_data_zone`, an unpriced model named, a model without the prefix, each missing variable named in turn, a resource name with an underscore, capacity from the setting
- [X] T004 [US1] TEST-FIRST: extend `render_parameters` in `foundry_setup.py` with `GuardrailSpec` (name, `GuardrailSpec.severity` from `guardrails.content_filters.severity`, both shields `block`) and `BudgetSpec` (amount `budget.model_monthly_cap`, `BudgetSpec.warn_percent` as whole percent rounded down by `Decimal` arithmetic, 100 for the cap, recipient, currency), refuse `models.auth.disable_local_auth` false, `models.auth.mode` `api_key` and `guardrails.prompt_shields.spotlighting` true with the reasons of spec REQ-005 and REQ-010, and add `to_arm_parameters(parameters)` that returns the ARM parameters file of `contracts/template.md` (REQ-005, REQ-010, REQ-012, REQ-013; US1-AS6, US1-AS7, US1-AS9, US3-AS5, US6-AS2). Test in `tests/unit/test_foundry_parameters.py`: severity `low`, the default 80% and a cap of 50 with a warning of 33 giving 66, a warning equal to the cap giving 100, each refusal, and that no refusal message or rendered file holds a value from the environment other than what the template needs (a synthetic marker value is set for every personal variable and asserted absent from all messages)

**Checkpoint**: Rendering is correct for every settings case and refuses the rest.

---

## Phase 4: User Story 2 - One command creates or updates the Azure side (Priority: P1)

**Goal**: The wrapper runs the steps safely and idempotently, and the template creates the resource and project.

**Independent Test**: `uv run pytest tests/unit/test_foundry_setup.py`, with the fake `az`; the Bicep build for the template.

- [X] T005 [US2] TEST-FIRST: replace the placeholder `infra/foundry/setup.py` with the wrapper skeleton of `contracts/cli.md`: argument parsing for `render`, `apply` and `check`, the `Az` class that runs `az` through `subprocess` with a timeout and never through a shell, the refusals (CI, signed out, other subscription, invalid settings) with exit code 2 before any change, the mapping of `az` failures to a `SetupError` that names the step, the likely cause and what to do (permission, quota, region, name taken, soft-deleted name, role still applying), and the `render` command that writes the file to a temporary path (REQ-001, REQ-015, REQ-017; US2-AS4 to US2-AS6). Create `tests/unit/foundry_fakes.py` with `FakeAz`. Test in `tests/unit/test_foundry_setup.py`: `CI` and `GITHUB_ACTIONS` refuse and run no `az` command, signed out says to run `az login`, another subscription stops, a permission error names the step and not the value, the rendered file is outside the repository, and no output holds a token, a key or a synthetic `.env` marker
- [X] T006 [US2] Implement `apply` in `infra/foundry/setup.py` for the steps of research section 5 that exist so far: the refusals, render, create the resource group, deploy `main.bicep` with the rendered parameters, then print the report of `check` (REQ-014, REQ-015; US2-AS1 to US2-AS3, US2-AS7). `--dry-run` runs `az deployment group what-if` and stops. The `--billing-currency` option is parsed here and used in T013. Test in `tests/unit/test_foundry_setup.py` with `FakeAz`: the order of commands, a second run issues no create for what exists, a new model adds one deployment to the parameters and nothing else, `--dry-run` issues no command that changes Azure, an interrupted run finishes on rerun
- [X] T007 [P] [US2] Create `infra/foundry/main.bicep` with the account (kind `AIServices`, `allowProjectManagement`, `disableLocalAuth: true`, custom subdomain from `accountName`) and the project, with the parameters of `contracts/template.md` and the constants named and commented, and `infra/foundry/bicepconfig.json` with the linter rules raised to `error` (REQ-002; US2-AS1). Verify: `bicep build infra/foundry/main.bicep` and `bicep lint infra/foundry/main.bicep` pass with no diagnostic. If no `bicep` binary is installed, say so in the task report, because T014 runs them in CI

**Checkpoint**: `apply --dry-run` and `render` work against the fake, and the template builds.

---

## Phase 5: User Story 3 - Guardrail on every deployment, read back (Priority: P1)

**Goal**: Every deployment has the custom guardrail, and the check step proves it.

**Independent Test**: `uv run pytest tests/unit/test_foundry_check.py tests/unit/test_foundry_template.py`.

- [X] T008 [US3] Add to `infra/foundry/main.bicep` the guardrail (`raiPolicies`: base `Microsoft.DefaultV2`, Hate, Sexual, Violence and Selfharm at `filterSeverity` on `Prompt` and `Completion`, plus the user prompt attack and document attack filters on `Prompt`, all blocking) and the deployments loop (name and model from the parameter, SKU and capacity from the parameter, `raiPolicyName` from the policy's `name`, version upgrade option from research section 3) (REQ-003, REQ-005; US3-AS5). Create `tests/unit/test_foundry_template.py`: the template text holds no model name, region, severity, deployment type or amount as a literal, every `param` without a default is in `contracts/template.md`, and, when a `bicep` binary is on the path (skip otherwise), the built template holds one deployments loop whose every deployment names the policy (US7-AS2). Verify: `bicep build` and `bicep lint` pass
- [X] T009 [US3] TEST-FIRST: add `CheckItem`, `CheckReport` and `build_check_report(expected, actual, now)` to `foundry_setup.py` for the resource, project, deployments and guardrail, with `CheckItem.status` `pass`, `fail`, `unexpected` (reported, never deleted) and the exit status of `contracts/cli.md`, and implement the `check` command in `infra/foundry/setup.py` with read-only `az` commands (`az cognitiveservices account show`, `deployment list`, and `az rest` for the policy), printing one line per item as in `contracts/cli.md` (REQ-006; US3-AS1 to US3-AS4). Test in `tests/unit/test_foundry_check.py` and `test_foundry_setup.py`: each deployment reported with its guardrail, severity and shields; a deployment on Microsoft's default policy, a missing deployment and a changed severity fail; an unrequested deployment is `unexpected` and nothing is deleted; `check` runs only read commands

**Checkpoint**: The check step reports the guardrail of every deployment from the fake state.

---

## Phase 6: User Story 4 - Key access off and least-privilege roles (Priority: P1)

**Goal**: Only Entra ID sign-in works, and the roles are the least needed.

**Independent Test**: The same test files, with the fake state for key access and roles.

- [X] T010 [US4] Make `apply` create a new account with key access on and turn it off in a second deployment (Azure refuses to create it with key access off), and deploy once with key access off for an existing account, running no key command; and add the key-access item to the check (expected `true`) (REQ-010, REQ-011; US4-AS1 to US4-AS3). Test in `tests/unit/test_foundry_setup.py` and `test_foundry_check.py`: a new resource gets two deployments (on, then off), an existing one gets one with key access off, no key command runs, and a key value in the fake's answers never reaches the output; the check fails when `disableLocalAuth` is false
- [X] T011 [US4] Add the role assignments to `infra/foundry/main.bicep` (names from `guid(scope, principalId, roleDefinitionId)`; Cognitive Services User on the account for the maintainer and the evaluation identity, Azure AI User on the project for the evaluation identity, principal types `User` and `ServicePrincipal`, role ids as named constants), pass `maintainerObjectId` from `az ad signed-in-user show` in `apply`, and add the role items to the check, with `applying` for a missing assignment less than 5 minutes after the deployment (REQ-007; US4-AS4, US4-AS5). Test in `tests/unit/test_foundry_check.py` and `test_foundry_template.py`: exactly the three assignments, no other role in the template, a broader role found by the check fails, a young missing assignment is `applying` and does not fail. Verify: `bicep build` and `bicep lint`

**Checkpoint**: Key access and roles are applied and read back.

---

## Phase 7: User Story 5 - GitHub live-evaluation identity without a secret (Priority: P2)

**Goal**: The `live-evals` workflow can sign in later, with nothing stored.

**Independent Test**: `uv run pytest tests/unit/test_foundry_setup.py tests/unit/test_foundry_check.py -k identity`.

- [X] T012 [US5] Add the identity step to `apply` before the deployment: find the app registration by its display name and create it, its service principal and the one federated credential (issuer, subject `repo:<owner>/<repo>:environment:live-evals`, audience, as in research section 6) only when absent, correct a credential whose subject differs, pass `evaluationObjectId` to the template, and print the three GitHub variables of `contracts/cli.md` once at the end. Add to the check the credential items and a failure when the app registration has any password or key credential, and the proof that no container service principal exists (REQ-008, REQ-009; US4-AS6, US5-AS1 to US5-AS4). Test in `tests/unit/test_foundry_setup.py` and `test_foundry_check.py` with `FakeAz`: the second run creates nothing, a wrong subject is corrected and reported by the check, a secret or certificate fails the check, no command creates a password or certificate, and the variable values appear only in the final summary

**Checkpoint**: The identity, its credential and its roles are created once and read back.

---

## Phase 8: User Story 6 - Budget alert on the resource group (Priority: P2)

**Goal**: The maintainer gets an e-mail when spend nears the cap.

**Independent Test**: `uv run pytest tests/unit/test_foundry_check.py tests/unit/test_foundry_setup.py -k budget`.

- [X] T013 [US6] Add the budget to `infra/foundry/main.bicep` (monthly `Cost` budget, two actual-spend notifications at `budgetWarnPercent` and 100 to `budgetRecipient`, `budgetStartDate` from the parameter), make `apply` stop before any change unless `--billing-currency` equals `budget.currency`, pass the start date (the existing budget's, else the first day of the current month, from the clock the wrapper reads once), and add the budget items to the check (amount, both thresholds, recipient) (REQ-012; US6-AS1 to US6-AS3). Test in `tests/unit/test_foundry_setup.py` and `test_foundry_check.py`: a missing or different `--billing-currency` stops before any `az` change, the start date is reused on a rerun in a later month, the check fails on another amount or threshold, a changed `budget.model_monthly_cap` changes the next run's parameters. Verify: `bicep build` and `bicep lint`

**Checkpoint**: The budget follows `budget.yaml` when read back.

---

## Phase 9: User Story 7 - Setup guide and CI check (Priority: P2)

**Goal**: The maintainer can follow the guide, and CI catches template mistakes.

**Independent Test**: The CI job, and `uv run pytest tests/unit/test_foundry_template.py`.

- [X] T014 [P] [US7] Add the job `bicep` to `.github/workflows/ci.yml`: no Azure sign-in, no secrets, `permissions: contents: read`; download the Bicep CLI release binary at a pinned version, verify its SHA-256 against a digest written in the workflow (take both from the release's published checksum, and say in the task report where), then run `bicep build infra/foundry/main.bicep` and `bicep lint infra/foundry/main.bicep`; actions pinned by commit like the existing ones (REQ-016; US7-AS1). Verify: the workflow parses (`uv run python -c "import yaml; yaml.safe_load(open('.github/workflows/ci.yml'))"`), the job runs no deploy or login command (a check in `tests/unit/test_foundry_template.py` that the job text holds none of `az login`, `azure/login`, `deployment group create`), and the same two `bicep` commands pass locally if the binary is installed
- [X] T015 [US7] Write `docs/guide/foundry-setup.md`, explaining one step at a time (REQ-018; US7-AS3): the permissions the maintainer needs, the six variables of `contracts/settings.md`, `render`, `apply --dry-run`, `apply`, `check`, the delay of up to 5 minutes for role assignments, the three GitHub variables (client, tenant and subscription ids), the billing currency option, and the same steps in the portal (resource, project, deployments, the guardrail with its filters and shields, roles, key access off, the budget, the app registration and federated credential). Link it from `docs/guide/getting-started.md` and `README.md` (overview only, per the README structure). Test in `tests/unit/test_foundry_template.py`: the guide names the three GitHub variables, the 5-minute delay, every variable of `contracts/settings.md` and `--billing-currency`

**Checkpoint**: The guide and the CI job exist.

---

## Phase 10: Polish

- [X] T016 [P] Update `docs/architecture/context.md` and `docs/brd/08-configuration.md` where they describe `infra/foundry/` or the models settings, and mark the slice's row in `docs/phases/phase-03-first-agents.md` as in progress with its spec, as the workflow says
- [X] T017 Run every check listed in `CLAUDE.md` (ruff check, ruff format check, mypy, lint-imports, the broker signature script, pytest) and fix what fails. Leave out `tests/integration/test_stack.py`, `test_image.py` and `test_compose.py`, because this slice touches no Dockerfile, Compose or packaging
- [X] T018 Run the Azure-free part of `quickstart.md`: the four test files, the checks, and `bicep build` and `bicep lint` if the binary is installed

**Not for the implementer**:

- [X] T019 MAINTAINER ONLY (REQ-019, SC-001): run the Azure part of `quickstart.md` once, twice for the idempotence check, record the outcome without ids or names in the completion record of `docs/phases/phase-03-first-agents.md` together with the three items "To confirm on the first run" of `research.md`, and set the three GitHub variables. If any of the three items differs, report it so the plan and template are corrected

---

## Dependencies & Execution Order

- T001, then T002, then the user stories in order, then Polish. T019 follows everything and is the maintainer's
- T003 and T004 build one module and run in order. T005 needs T003 and T004. T006 needs T005. T007 can run beside T005 and T006, because it is a different file
- T008, T011 and T013 each add to `main.bicep` and run in order after T007. T009, T010, T012 and T013 each add to `setup.py` and the check, and run in order after T006
- T014 needs only T007 and can run beside any later task. T015 follows T013 so that it describes the final steps
- Within a story, finish each task, with its tests passing, before starting the next

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1 to US1-AS5, US1-AS8 | T003 | tests/unit/test_foundry_parameters.py |
| US1-AS6, US1-AS7, US1-AS9 | T004 | tests/unit/test_foundry_parameters.py |
| US2-AS1 to US2-AS3, US2-AS7 (REQ-014) | T006 | tests/unit/test_foundry_setup.py |
| US2-AS4 to US2-AS6 (REQ-015, REQ-017) | T005 | tests/unit/test_foundry_setup.py |
| US3-AS1 to US3-AS4 (REQ-006) | T009 | tests/unit/test_foundry_check.py |
| US3-AS5 | T004, T008 | tests/unit/test_foundry_parameters.py, test_foundry_template.py |
| US4-AS1 to US4-AS3 (REQ-010, REQ-011) | T010 | tests/unit/test_foundry_setup.py, test_foundry_check.py |
| US4-AS4, US4-AS5 (REQ-007) | T011 | tests/unit/test_foundry_check.py, test_foundry_template.py |
| US4-AS6, US5-AS1 to US5-AS4 (REQ-008, REQ-009) | T012 | tests/unit/test_foundry_setup.py, test_foundry_check.py |
| US6-AS1, US6-AS3 (REQ-012) | T013 | tests/unit/test_foundry_setup.py, test_foundry_check.py |
| US6-AS2 | T004, T013 | tests/unit/test_foundry_parameters.py, test_foundry_setup.py |
| US7-AS1 (REQ-016) | T014 | verify: the workflow parses, the job holds no login or deploy command, and CI runs `bicep build` and `bicep lint` |
| US7-AS2 | T008 | tests/unit/test_foundry_template.py |
| US7-AS3 (REQ-018) | T015 | tests/unit/test_foundry_template.py |
| REQ-001 | T005, T006 | tests/unit/test_foundry_setup.py |
| REQ-002 | T007 | verify: `bicep build` and `bicep lint` on `infra/foundry/main.bicep` give no diagnostic |
| REQ-003, REQ-004 | T003 (template in T008) | tests/unit/test_foundry_parameters.py, test_foundry_template.py |
| REQ-005 | T004, T008 | tests/unit/test_foundry_parameters.py, test_foundry_template.py |
| REQ-013 | T002, T003 | tests/unit/test_settings.py, test_env_example.py, test_foundry_parameters.py |
| REQ-019 | T019 | the completion record, written by the maintainer |
| SC-001 to SC-010 | T003 to T015, T019 | the tests above; SC-001, SC-005 to SC-007 and SC-009 are confirmed by T019 |

Every acceptance scenario and every REQ in spec.md appears above.
