# Feature Specification: Foundry setup as code

**Feature Branch**: `feat/spec-022-foundry-setup-as-code`

**Created**: 2026-12-18

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 3, slice 1 in `docs/phases/phase-03-first-agents.md` | **BRD**: FR-099, FR-046, FR-098 (resource part), NFR-005, NFR-012, NFR-019, NFR-080 | **ADRs**: ADR-0009, ADR-0012, ADR-0015, ADR-0017, ADR-0019

**Input**: User description: "Phase 3, slice 1 "Foundry setup as code" from docs/phases/phase-03-first-agents.md. Add infra/foundry/ with a Bicep template and an az CLI wrapper that render their parameters from the settings and create the Foundry resource and project, one deployment per configured agent and judge model, the custom guardrail on every deployment, least-privilege roles for the maintainer's az login, the GitHub live-evaluation identity with its OpenID Connect federated credential (no container service principal, ADR-0019), key access off and the budget alert. It is idempotent, is run only by the maintainer, and has a check step that reads the result back. CI only builds and lints the template, without Azure sign-in. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-099, FR-046, FR-098, NFR-005, NFR-019, ADR-0009, ADR-0012, ADR-0015, ADR-0017, ADR-0019."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: rendering the parameters from the settings (every model has a deployment, duplicates and unpriced models), refusing to turn key access on, and keeping secrets and personal values out of git and output. Pure configuration with no behaviour of its own (the Bicep template itself) uses a named verification command: `bicep build` and the Bicep linter, with a pinned version and no Azure sign-in. Nothing in CI or in the tests signs in to Azure or calls it. Running the setup against a real subscription is the maintainer's manual step, recorded in the completion record.

## User Scenarios & Testing *(mandatory)*

The user is the maintainer, the only person who runs this. The setup is the Azure side that Phase 3 slices 2 and 9 need. Terms:

- The **setup** is the one command (the az CLI wrapper) that creates or updates everything below.
- The **resource** is the Foundry resource and the **project** is the Foundry project inside it. Both are in the resource group.
- A **model deployment** is one named, callable copy of a model on the resource.
- The **guardrail** is the custom content-filter policy from `config/guardrails.yaml` (ADR-0012).
- The **live-evaluation identity** is the Entra identity the GitHub `live-evals` workflow signs in as (ADR-0015, ADR-0019). It has a **federated credential**: GitHub proves who it is with an OpenID Connect token, so no secret or certificate exists.
- The **check step** reads the result back from Azure and reports it. It changes nothing.
- The **parameters** are the values handed to the template, rendered from the settings.

### User Story 1 - Parameters rendered from the settings (Priority: P1)

The maintainer changes a model, price, region, deployment type or guardrail severity in the settings. The setup renders template parameters that reflect it, with no value typed into the template or the wrapper.

**Why this priority**: Everything else reads these parameters, and it is the only part testable without Azure. A model without a deployment would fail only in a paid live run.

**Independent Test**: Render the parameters from synthetic settings and compare them with the expected values. No Azure sign-in.

**Acceptance Scenarios**:

1. **Given** the default settings, **When** the parameters are rendered, **Then** there is exactly one deployment for each distinct model among `models.agents.*.model` and `evaluation.judge.model` (today `gpt-5-nano`, `gpt-5-mini` and `gpt-4.1-mini`), each with the SKU that `models.deployment_type` maps to (`global_standard` to `GlobalStandard`, `eu_data_zone` to `DataZoneStandard`), the region from `models.resource_region` and the capacity from its setting.
2. **Given** two agents that use the same model, **When** rendered, **Then** that model has one deployment, not two.
3. **Given** the judge model is also an agent's model, **When** rendered, **Then** it still has one deployment.
4. **Given** a model without an entry in `models.prices_per_million_tokens`, **When** rendered, **Then** rendering stops with a message naming the model and the setting, and no parameters are produced.
5. **Given** `models.deployment_type` is changed to `eu_data_zone`, **When** rendered, **Then** every deployment uses `DataZoneStandard` and the resource region is unchanged.
6. **Given** guardrail severity `low` in `config/guardrails.yaml`, **When** rendered, **Then** the guardrail parameters carry `low` on input and output, with user prompt attack and document attack set to `block`.
7. **Given** `models.auth.disable_local_auth` is `false` or `models.auth.mode` is `api_key`, **When** rendered, **Then** rendering stops with a message that key access cannot be turned on by the setup (ADR-0015).
8. **Given** a required personal value is missing from the environment (subscription id, resource group name, resource or project name, alert recipient, GitHub repository), **When** rendered, **Then** rendering stops with a message naming the missing variable, and no value is guessed.
9. **Given** any rendering, **When** its output or messages are read, **Then** they hold no secret, token or key, and personal values appear only in the parameters that need them.

---

### User Story 2 - One command creates or updates the Azure side (Priority: P1)

After `az login`, the maintainer runs the setup once. The resource, project, deployments, guardrail, roles, GitHub identity, key-access setting and budget alert exist. The maintainer runs it again and nothing changes.

**Why this priority**: It is the slice's deliverable (FR-099) and the precondition for slices 2 and 9.

**Independent Test**: The maintainer runs the setup twice on an empty resource group, then the check step. The outcome, without ids or names, goes in the completion record. In CI, the template builds and lints cleanly.

**Acceptance Scenarios**:

1. **Given** an empty resource group and the maintainer signed in with `az login`, **When** the setup runs, **Then** the resource and project exist in `models.resource_region`, with one deployment per distinct model of the type in `models.deployment_type`.
2. **Given** the setup has run, **When** it runs again with the same settings, **Then** it succeeds and the check step reports the same result, with no resource, role assignment or credential duplicated.
3. **Given** a model is added to the settings, **When** the setup runs again, **Then** only its deployment is added.
4. **Given** the maintainer is not signed in, **When** the setup runs, **Then** it stops before changing anything and says to run `az login`.
5. **Given** the signed-in account lacks a permission the setup needs, **When** that step fails, **Then** the setup stops, names the step and the permission that step most likely lacks (inferred from the step, not read from `az`), and the guide's permissions section says how to grant it.
6. **Given** the setup is started in CI, **When** it starts, **Then** it refuses to run (it is for the maintainer's machine only, ADR-0009).
7. **Given** the maintainer asks for a dry run, **When** it runs, **Then** it shows what would be created or changed and changes nothing.

---

### User Story 3 - Guardrail on every deployment, read back (Priority: P1)

Every deployment has the custom guardrail: content filters at the configured severity on input and output, with user prompt attack and document attack detection set to block. The maintainer sees it for each deployment.

**Why this priority**: FR-046 and ADR-0012. A deployment on Microsoft's default policy leaves document attack detection off, so an injected filing could reach the model.

**Independent Test**: The check step reads each deployment back and reports its guardrail.

**Acceptance Scenarios**:

1. **Given** the setup has run, **When** the check step runs, **Then** it lists each deployment with the guardrail name from `guardrails.guardrail_name`, the filter severity on input and output, and `block` for user prompt attack and document attack.
2. **Given** a deployment was changed in the portal to Microsoft's default guardrail, **When** the check step runs, **Then** it reports that deployment as failed, with the expected and actual guardrail, and exits with an error.
3. **Given** a deployment is missing, **When** the check step runs, **Then** it reports the model as missing and exits with an error.
4. **Given** a deployment exists that no setting names, **When** the check step runs, **Then** it reports it as unexpected without deleting it.
5. **Given** spotlighting is `false` in the settings, **When** the guardrail is created, **Then** spotlighting is off. **Given** it is `true`, **When** rendered, **Then** rendering stops and says the setup cannot turn it on yet (preview, ADR-0012).

---

### User Story 4 - Key access off and least-privilege roles (Priority: P1)

The resource accepts only Entra ID sign-in. The maintainer's login and the GitHub identity have only the roles they need.

**Why this priority**: NFR-019, FR-098 and threats T4, T12 and T16. A key on the resource is a long-lived shared secret that works for every deployment.

**Independent Test**: The check step reads the resource's key setting and the role assignments.

**Acceptance Scenarios**:

1. **Given** the setup has run, **When** the check step runs, **Then** it reports `disableLocalAuth` as `true` and exits with an error if it is not.
2. **Given** the resource does not exist, **When** the setup creates it, **Then** it is created with key access on, because Azure refuses to create it with it off, and a second deployment in the same run turns it off.
3. **Given** the resource exists, whatever its key setting, **When** the setup runs, **Then** one deployment sets key access off, and no key is read, listed or regenerated.
4. **Given** the setup has run, **When** the check step runs, **Then** the maintainer's own sign-in has Cognitive Services User on the resource, and no broader role was assigned by the setup.
5. **Given** the setup has run, **When** the check step runs, **Then** the live-evaluation identity has Cognitive Services User on the resource and Azure AI User on the project, and nothing else.
6. **Given** the setup has run, **When** the check step lists identities the setup created, **Then** there is no container service principal, no client secret and no certificate (ADR-0019).

---

### User Story 5 - GitHub live-evaluation identity without a secret (Priority: P2)

The `live-evals` workflow (slice 9) can sign in to Azure with a GitHub-issued token and nothing stored. The setup creates the identity and prints the three ids to set as GitHub variables.

**Why this priority**: Slice 9 needs it, but nothing in this slice calls it, so it follows the core setup.

**Independent Test**: The check step reads the identity and its federated credential back.

**Acceptance Scenarios**:

1. **Given** the setup has run, **When** the check step runs, **Then** the live-evaluation identity has one federated credential whose subject is limited to the `live-evals` environment of the configured GitHub repository, with GitHub as the issuer, and it has no secret or certificate.
2. **Given** the setup runs again, **When** the identity and credential already exist, **Then** they are reused, not duplicated.
3. **Given** the credential's subject differs from the expected one, **When** the setup runs, **Then** it is corrected, and the check step reports a difference as a failure.
4. **Given** the setup has finished, **When** its summary is read, **Then** it names the three GitHub variables to set (client id, tenant id, subscription id), and says that no secret is needed.

---

### User Story 6 - Budget alert on the resource group (Priority: P2)

The maintainer is warned by e-mail when monthly Azure spend on the resource group nears the configured cap.

**Why this priority**: NFR-005. It covers the spend from the app and live evaluations together.

**Independent Test**: The check step reads the budget back and compares it with `budget.yaml`.

**Acceptance Scenarios**:

1. **Given** the default `budget.yaml` (40 warn, 50 cap, DKK), **When** the setup has run, **Then** the check step reports a monthly budget on the resource group with the cap as its amount, a notification at the warn level and one at the cap, and the configured recipient.
2. **Given** `model_monthly_cap` or `model_monthly_warn_at` is changed, **When** the setup runs again, **Then** the budget follows it.
3. **Given** the billing currency the maintainer confirms with `--billing-currency` differs from `budget.currency`, or is not given, **When** the setup applies, **Then** it stops before creating anything and says so (see Assumptions).

---

### User Story 7 - Setup guide and CI check (Priority: P2)

The maintainer can follow the guide one step at a time, with the az CLI or in the portal, and CI catches template mistakes without signing in.

**Why this priority**: ADR-0012 and ADR-0009. The portal steps are the fallback if the wrapper fails. CI is the only automatic check.

**Independent Test**: CI builds and lints the template. The guide is read against the acceptance criteria.

**Acceptance Scenarios**:

1. **Given** a change to the template, **When** CI runs, **Then** `bicep build` and the Bicep linter run with a pinned version and no Azure sign-in, and an error or warning fails the build.
2. **Given** a template with a hard-coded value that a setting should provide (a model name, region, severity or budget amount), **When** the parameter tests run, **Then** they fail.
3. **Given** the guide, **When** the maintainer reads it, **Then** it lists the permissions needed to run the setup, says role assignments can take up to 5 minutes to apply, names the GitHub variables to set (client, tenant and subscription ids), gives the same steps in the portal, and explains each step on its own.

---

### Edge Cases

- A resource group that does not exist yet: the setup creates it. A resource group that exists with other resources in it is left as it is, apart from what the setup manages.
- The model is not offered in `models.resource_region`, or the subscription has no quota for it in the deployment type: the deployment fails, and the setup names the model and the likely cause. Other deployments are not rolled back.
- A resource or project name already taken by someone else (names are global): the setup stops and says so.
- The setup is interrupted halfway: running it again finishes the rest without duplicates.
- The resource is still updating when the next deployment would start (Azure answers `RequestConflict`): the setup waits until it reports `Succeeded`, up to 10 minutes, and stops with a clear message if it ends `Failed` or `Canceled`.
- The first deployment of a new resource succeeds and the second fails: the resource is left with key access on until the next run, which finds it and turns key access off.
- The role assignment has not yet applied (up to 5 minutes): the check step says the role may still be applying, not that it is wrong, and can be re-run.
- Soft-deleted resource with the same name (Foundry resources are kept after deletion for a period): the setup stops and says to purge or choose another name.
- A deployment's capacity setting is zero or negative: rendering stops.
- Output and messages never print a token, key or the contents of `.env`.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (FR-099): `infra/foundry/` MUST hold a Bicep template and an az CLI wrapper. The wrapper MUST render the template parameters from the settings, run the deployment and create the GitHub live-evaluation identity.
- **REQ-002** (FR-099, NFR-012): The setup MUST create or update the Foundry resource and project in `models.resource_region`.
- **REQ-003** (FR-099, ADR-0017): The setup MUST create one deployment for each distinct model named in `models.agents.*.model` and `evaluation.judge.model`, of the type given by `models.deployment_type`, and none for a model no setting names.
- **REQ-004** (FR-099, NFR-080): Parameter rendering MUST stop, naming the model and the setting, for a model without a price in `models.prices_per_million_tokens`, and MUST de-duplicate models.
- **REQ-005** (FR-046, ADR-0012): The setup MUST create the custom guardrail named by `guardrails.guardrail_name`, based on Microsoft's default, with content filters at `guardrails.content_filters.severity` on input and output, user prompt attack and document attack detection set to `block`, and MUST assign it to every deployment. Spotlighting stays off: the template's API version has no property for it, so the setup MUST refuse `guardrails.prompt_shields.spotlighting: true` and say why.
- **REQ-006** (FR-046): The check step MUST read each deployment back and report its guardrail, severity and shield settings, and MUST fail when a deployment is missing or does not match.
- **REQ-007** (FR-098, NFR-019, ADR-0015): The setup MUST assign Cognitive Services User on the resource to the maintainer's own `az login` identity, and MUST NOT assign a broader role.
- **REQ-008** (FR-099, ADR-0015, ADR-0019): The setup MUST create the GitHub live-evaluation identity with one OpenID Connect federated credential limited to the `live-evals` environment of the configured repository, with no secret or certificate. It MUST give it Cognitive Services User on the resource and Azure AI User on the project.
- **REQ-009** (ADR-0019): The setup MUST NOT create a container service principal, a certificate or a client secret.
- **REQ-010** (NFR-019, FR-098): The setup MUST set `disableLocalAuth` to `true`, MUST create a new resource with key access on and turn it off in a second deployment, because Azure refuses to create it with key access off, and MUST NOT read, list or regenerate any key. It MUST refuse to render when settings ask for key access to stay on.
- **REQ-011** (NFR-019): The check step MUST confirm `disableLocalAuth` is `true` and MUST fail otherwise.
- **REQ-012** (NFR-005): The setup MUST create a monthly budget alert on the resource group that follows `budget.yaml` (the cap as the amount, notifications at the warn level and at the cap) for the configured recipient. The check step MUST read it back.
- **REQ-013** (NFR-080): Values without a setting today (resource group, resource and project names, deployment capacity, alert recipient, GitHub repository, subscription and tenant) MUST become documented settings. Personal values MUST be environment-only and listed in `.env.example` without real values. No business-relevant value MAY be hard-coded in the template or the wrapper.
- **REQ-014** (FR-099): Running the setup twice with unchanged settings MUST give the same result, with no duplicate resource, role assignment, credential or budget.
- **REQ-015** (FR-099, ADR-0009): The setup MUST be run only by the maintainer from their own machine after `az login`, MUST refuse to run in CI, MUST stop before changing anything when not signed in, and MUST offer a dry run that changes nothing.
- **REQ-016** (ADR-0009): CI MUST build and lint the template with a pinned Bicep version and without an Azure sign-in, and MUST NOT deploy.
- **REQ-017** (FR-099): Failure messages MUST name the step and the likely cause (missing permission, quota, region, name taken, role assignment still applying) and MUST NOT print a token, key or the contents of `.env`.
- **REQ-018** (FR-099, ADR-0012): The setup guide MUST cover the permissions the maintainer needs, the delay of up to 5 minutes for role assignments, the GitHub variables to set (client, tenant and subscription ids), and the same steps in the portal, one step at a time.
- **REQ-019** (FR-099): The maintainer MUST run the setup twice on an empty resource group and record the outcome, without ids or names, in the phase's completion record.

### Key Entities *(include if feature involves data)*

- **Rendered parameters**: the values for the template, produced from the settings and the environment. They hold the deployments (model, SKU, capacity), guardrail, budget and names, and are not stored in git.
- **Model deployment**: one per distinct model, with its type, capacity and assigned guardrail.
- **Guardrail**: name, filter severity, user prompt attack and document attack modes, spotlighting.
- **Live-evaluation identity**: client id and federated credential (issuer, subject, audience). It has no secret.
- **Check report**: for each item (resource, project, each deployment, key access, roles, credential, budget) the expected value, the actual value and pass or fail.

## Non-goals *(mandatory)*

- Deploying from CI or any automatic deployment (ADR-0009).
- Hosting the app, running it in Foundry Agent Service, or a container identity or certificate (ADR-0002, ADR-0019).
- The `live-evals` workflow itself (slice 9), and the model client, token acquisition and the `health` token check (slice 2).
- Calling a model, including a test call to check a deployment.
- Deleting resources or deployments: unexpected ones are reported only.
- Tool-call and tool-response guardrails, safety evaluators and red teaming (E7).
- Budgets on anything except the Foundry resource group, and hard spend limits (the budget only alerts; the app's own caps are Phase 3 slice 2).
- Reading or changing the real database or `data/`.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: Subscription, tenant and client ids, names, the GitHub repository and the alert e-mail are personal. They come from the environment and are never in git, fixtures or logs. No portfolio data is touched. Tests use synthetic settings and a fake environment. No secret exists: no key, secret or certificate is created.
- **Sent to models**: None. The setup calls no model.
- **Provenance**: None stored. The check report states the time it was read and the settings it compared with, and is not stored.
- **Settings**: Used: `models.deployment_type`, `models.resource_region`, `models.agents.*.model`, `models.prices_per_million_tokens`, `models.auth.*`, `evaluation.judge.model`, `guardrails.*`, `budget.*`. New and documented in `docs/brd/08-configuration.md`: resource group, resource and project names, deployment capacity, alert recipient, GitHub repository and the subscription and tenant ids. Personal ones are environment-only.
- **Running cost**: The setup itself is free. Standard deployments are billed per token only, so idle deployments cost nothing. The budget alert follows the existing caps (NFR-005). Creating the resources and the budget costs nothing; a live run is billed under slice 9.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Running the setup twice on an empty resource group gives the same result: the check step reports every item as passing both times, with 0 duplicates, and the maintainer records the outcome in the completion record.
- **SC-002**: For the default settings, the rendered parameters hold exactly 3 deployments (one per distinct model), each with the configured type, region and guardrail. For a changed setting, the rendered parameters change to match, with 0 values taken from outside the settings and the environment.
- **SC-003**: A model without a price, a duplicate model, a missing personal value and key access set to stay on are each refused before anything is changed, with a message naming the cause.
- **SC-004**: The check step reports the guardrail for 100% of the deployments, and exits with an error when any deployment is missing or on a different guardrail, or when key access is on. A deployment that no setting names is reported as unexpected and does not fail the check.
- **SC-005**: After the setup, key access is off, no key or secret exists for the resource or the live-evaluation identity, and no container service principal exists.
- **SC-006**: The live-evaluation identity has exactly the two roles named above, and its single federated credential is limited to the `live-evals` environment.
- **SC-007**: The budget on the resource group matches `budget.yaml` (amount and both notification levels) when read back.
- **SC-008**: CI builds and lints the template with a pinned Bicep version in a job with no Azure sign-in, and the build fails on a lint error.
- **SC-009**: The maintainer can finish the setup from the guide alone, by command line or in the portal, including the 5-minute role delay and the three GitHub variables.
- **SC-010**: No token, key, id or name from the maintainer's environment appears in the repository, the test output or the setup's own logs.

## Assumptions

- The maintainer's subscription allows creating a Foundry resource, role assignments, an Entra application and a budget. The guide lists what is needed (for example Owner or Contributor with User Access Administrator on the subscription or resource group, and permission to create applications in Entra ID).
- The new non-personal settings (deployment capacity, and which names to use for the resource and project when not personal) go in the existing `models` settings, and personal ones in `.env`. Their exact names are for the plan.
- Azure budgets are in the subscription's billing currency, and Azure offers no reliable way to read it before the first spend. The maintainer therefore confirms it with `--billing-currency` when applying, and the setup stops when it differs from `budget.currency` instead of converting, because the app never converts money without a stored rate.
- A resource that does not exist yet is created with key access on, because Azure refused to create one with it off, and a second deployment turns key access off. No key is regenerated: Azure creates two keys with the account, the setup never reads them, and they stop working once key access is off, so Entra ID is the only access. They would work again if key access were turned back on, which `check` reports as a failure.
- Spend alerts arrive with a delay of hours, so the alert is a warning and not a limit (the app's own cap is the limit).
- Foundry guardrails are managed as a named policy that deployments refer to. The plan decides how the template creates it and what the check step reads, and checks the current Azure API versions.
- The wrapper is a script for the maintainer's shell. The plan chooses its language, and the parameter-rendering logic is tested without Azure.
- The `evaluation.judge.model` is deployed even when live evaluations are not used yet, because it costs nothing while idle.
- Only the `live-evals` environment of one GitHub repository is trusted. The repository name is a personal setting.
- Nothing in this slice reads the database, `data/` or `.env` contents other than through the maintainer's own run of the wrapper.
