# Research: Foundry setup as code

Facts about Azure were read from Microsoft Learn on 2026-12-18. Where a fact could not be confirmed, it is listed under "To confirm on the first run".

## Decisions

### 1. Template shape and API versions

- **Decision**: One Bicep file, `infra/foundry/main.bicep`, at resource group scope. It holds the account (`Microsoft.CognitiveServices/accounts`, kind `AIServices`, `allowProjectManagement: true`, and `disableLocalAuth` from a parameter: `false` only in the first deployment of a new account, `true` in every other, see section 5), the project (`accounts/projects`), the guardrail (`accounts/raiPolicies`), the deployments (`accounts/deployments`, a loop over a parameter array), the role assignments and the budget (`Microsoft.Consumption/budgets`). API versions: `2026-11-01` for the Cognitive Services types and `2026-06-01` for budgets, the newest stable versions listed.
- **Rationale**: One deployment unit makes the run idempotent by construction (Bicep is declarative). Stable versions avoid preview drift.
- **Alternatives**: One module per concern (more files for one 150-line template); the `az cognitiveservices` commands only (they cannot create a custom guardrail or assign it, per Microsoft's content filter guide).

### 2. Guardrail

- **Decision**: A `raiPolicies` resource named `guardrails.guardrail_name`, `basePolicyName: Microsoft.DefaultV2`, `format: ContentFilters`, with filters for Hate, Sexual, Violence and Selfharm at `severityThreshold` from `guardrails.content_filters.severity` (`Medium` or `Low`), `blocking: true`, once for source `Prompt` and once for `Completion`, plus `Jailbreak` (user prompt attack) and `Indirect Attack` (document attack) on source `Prompt` with `blocking: true`. Every deployment sets `raiPolicyName` to the policy's name, which also makes Bicep create the policy first.
- **Rationale**: ADR-0012 and FR-046. Referencing `raiPolicy.name` gives the ordering without `dependsOn`.
- **Alternatives**: Apply the guardrail in the portal only (not code); Microsoft.Default instead of DefaultV2 (ADR-0012 names DefaultV2).
- **Spotlighting**: The schema has no property for it, and it is in preview. The setup refuses `spotlighting: true` (spec REQ-005). It is revisited when the property exists.

### 3. Deployments

- **Decision**: Name = the model name from the settings, because the app passes that name as the deployment name. `model.format` is `OpenAI`, no `version` (the default version is used), `versionUpgradeOption: OnceCurrentVersionExpired`, `sku.name` from `models.deployment_type` (`global_standard` to `GlobalStandard`, `eu_data_zone` to `DataZoneStandard`), `sku.capacity` from the new setting `models.deployment_capacity`.
- **Rationale**: Avoids a silent move to a new default model version in the middle of an evaluation, which would change results. No per-model capacity: one value is enough for a single user.
- **Alternatives**: Per-model capacity and version settings (nobody needs them yet); `OnceNewDefaultVersionAvailable` (results could drift).
- **Limit**: `OpenAI` format covers the `gpt-*` models. A model from another publisher (the DeepSeek comparison in slice 9) needs its own format, which slice 9 adds with its own setting. Until then rendering refuses a model name that does not start with `gpt-`, naming the setting.

### 4. Where the logic lives

- **Decision**: Rendering and comparing are pure functions in `application/foundry_setup.py` (settings and environment in, parameters or a check report out). They use no Azure package, so the layering rules hold and mypy covers them. `infra/foundry/setup.py` is the az CLI wrapper: it calls `az` through `subprocess`, passes data to those functions and prints the result.
- **Rationale**: The acceptance criteria ask for tests of the rendering, without Azure. A Python wrapper runs the same on the maintainer's Windows machine and on Linux, where a shell script would need both PowerShell and bash.
- **Alternatives**: A Bash or PowerShell script (two dialects, not testable with pytest); the logic inside the script (the existing `scripts/` pattern, but then untyped and outside `mypy src`).

### 5. Order of the wrapper's steps (idempotent)

1. Refuse in CI. Check `az account show` is signed in and its subscription equals `models.subscription_id`.
2. Render and validate the parameters (stops here for `render` and `apply --dry-run`). A dry run also runs `az deployment group what-if`, which changes nothing.
3. Create the resource group if absent.
4. Create the GitHub identity (app registration, service principal, one federated credential) if absent, or correct them. The app is found by its display name, never created twice.
5. A new account is created with key access on (Azure rejected creation with it off, preflight error 715-123420, confirmed with `az deployment group validate`), passing the identity's object id and the maintainer's for the role assignments. The wrapper then waits until the account has finished updating.
6. Deploy `main.bicep` again with key access off. An existing account gets only this deployment. No key is read or regenerated.
7. Run the check step and print the three GitHub variables.

- **Rationale**: The identity must exist before the roles can name it, and a Bicep Microsoft Graph extension would add a preview dependency to CI.
- **Alternatives**: Create the identity in Bicep with the Graph extension (preview, needs Entra permissions in the template run).

### 6. Roles and identities

- **Decision**: Bicep role assignments with names from `guid(scope, principalId, roleDefinitionId)`, so a rerun updates the same assignment. Maintainer (principal type `User`, from `az ad signed-in-user show`): Cognitive Services User on the account. Live-evaluation identity (`ServicePrincipal`): Cognitive Services User on the account, Azure AI User on the project. Role definition ids are Azure's fixed ids, written as named constants with the role name beside them.
- **Federated credential**: issuer `https://token.actions.githubusercontent.com`, subject `repo:<owner>/<repo>:environment:live-evals`, audience `api://AzureADTokenExchange`. The environment name `live-evals` is fixed by ADR-0015 and is a named constant in the wrapper.
- **Rationale**: ADR-0015 and ADR-0019; least privilege. No container service principal, secret or certificate is created, and the check fails if the app registration has any password or key credential.
- **Alternatives**: Derive the maintainer from a setting (a personal value more to maintain); a user-assigned managed identity for GitHub (cannot hold a GitHub federated credential for a repository outside Azure compute in the same way, and adds a resource).

### 7. Budget

- **Decision**: A monthly `Cost` budget on the resource group. Amount `budget.model_monthly_cap`. Two actual-spend notifications to `budget.alert_recipient`: at `model_monthly_warn_at / model_monthly_cap` as a percentage (rounded down to a whole percent) and at 100%. Start date: the first day of the current month on the first run, and the existing start date on later runs.
- **Rationale**: NFR-005 says the alert covers the spend of the app and live evaluations on this resource group, which is model spend, so `data_monthly_cap` does not apply. Reusing the start date keeps a rerun in a later month from being refused for a start date in the past.
- **Currency**: The maintainer confirms the billing currency with `--billing-currency`, and it must equal `budget.currency` (spec Assumptions).
- **Alternatives**: Read the currency from Cost Management (empty before the first spend); forecasted-spend alerts (fewer false calm periods, but one more setting).

### 8. Settings

- **Decision**: One non-personal setting, `models.deployment_capacity` (default 50, in thousands of tokens per minute, which is only an upper bound and costs nothing idle). Six environment-only values, each optional until the setup needs it: `AIR_MODELS__SUBSCRIPTION_ID`, `AIR_MODELS__RESOURCE_GROUP`, `AIR_MODELS__RESOURCE_NAME`, `AIR_MODELS__PROJECT_NAME`, `AIR_BUDGET__ALERT_RECIPIENT`, `AIR_EVALUATION__GITHUB_REPOSITORY`. `SETTINGS_VERSION` goes from 13 to 14. The existing client, tenant and certificate variables stay, unused (ADR-0019). The resource name is the custom subdomain and so must match the endpoint pattern the settings already enforce.
- **Rationale**: Reuses the loader and its masking, with no new area. They sit with the setting they belong to.
- **Alternatives**: A new `foundry` area (a new file, catalogue and version change for six values); the wrapper's own `.env` reading (a second place that reads secrets).

### 9. CI

- **Decision**: A new job `bicep` in `.github/workflows/ci.yml`, no Azure sign-in, no secrets. It downloads the Bicep CLI release binary at a pinned version and verifies its SHA-256 (constitution II allows build dependencies pinned by version and digest), then runs `bicep build infra/foundry/main.bicep` and `bicep lint`. `bicepconfig.json` raises the rules to `error` so that a warning fails. The version and digest are chosen when implementing and recorded in the workflow.
- **Rationale**: ADR-0009. A separate job keeps the Python checks unchanged and cheap.
- **Alternatives**: `az bicep` (needs the Azure CLI and installs an unpinned Bicep); a Docker image (slower for one binary).

### 10. Tests without Azure

- Pure tests (`tests/unit/test_foundry_parameters.py`, `test_foundry_check.py`): rendering and comparing with synthetic settings.
- Wrapper tests (`tests/unit/test_foundry_setup.py`): a fake `az` records the commands. They prove the order, the refusal in CI, the stop when signed out or on another subscription, that a dry run makes no change, that a second run issues no create for what exists, and that no key or token reaches the output.
- Template tests (`tests/unit/test_foundry_template.py`): a scan that the template has no model name, region, severity, deployment type or amount as a literal, and, when a `bicep` binary is on the path, that the built template holds the expected resources. The same file skips the build without `bicep`, because CI has its own job.

## To confirm on the first run

These cannot be settled from the documentation. The maintainer's first run records the outcome, and the plan names what changes.

1. The filter names `Jailbreak` and `Indirect Attack` and their `Prompt` source. If a name differs, only the constants in the template change. The check step reads the policy back, so a wrong name shows as a failure. **Confirmed** on the first run.
2. That a monthly budget accepts the reused start date in a later month. **Not yet confirmed**: both runs were in December 2026.
3. That `GlobalStandard` quota for each configured model exists in `models.resource_region`. **Confirmed** on the first run. If not, the deployment fails with the model named, and `deployment_capacity` or the region is changed.
