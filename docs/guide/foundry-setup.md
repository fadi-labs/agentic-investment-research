# Foundry setup

How to create the Azure side of the app: a Microsoft Foundry resource and project, one model deployment for each model in your settings, a guardrail on every deployment, least-privilege roles, key access turned off, a budget alert and the identity that the `live-evals` workflow signs in as. Back to the [README](../../README.md). Settings are in [configuration](configuration.md).

You do this once, on your own machine. Nothing here runs in CI, and no model is called. The setup is one script, `infra/foundry/setup.py`, that you run after `az login`. It reads your [settings](../../config/README.md), so a model or a guardrail severity is never typed into it. Running it again changes nothing that is already right.

## What you need

- The [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli), signed in with `az login` as yourself (a person, not a service principal).
- An Azure subscription, and these permissions on it, or on the resource group once it exists:
  - Create the resource group, the Foundry resource, the project and the model deployments: Contributor.
  - Create role assignments: User Access Administrator, or Owner, which has it.
  - Create a budget: Contributor on the resource group.
  - Create an app registration and a federated credential in Microsoft Entra ID: the Application Developer role, or permission to register applications.
- Quota for each model in your region and deployment type. A new subscription may need to ask for it in the Foundry portal.
- Six values in your `.env`, which you choose. They are personal, so they are never in a YAML file (see `.env.example`):

| Variable | What to put |
| --- | --- |
| `AIR_MODELS__SUBSCRIPTION_ID` | The id of the subscription the setup may change. It stops if you are signed in to another |
| `AIR_MODELS__RESOURCE_GROUP` | A name for the resource group. It is created if it does not exist |
| `AIR_MODELS__RESOURCE_NAME` | A name for the Foundry resource: letters, digits and hyphens. It is also the start of the endpoint, and names are global, so choose one nobody else has |
| `AIR_MODELS__PROJECT_NAME` | A name for the project |
| `AIR_BUDGET__ALERT_RECIPIENT` | The e-mail address for the budget alert |
| `AIR_EVALUATION__GITHUB_REPOSITORY` | `owner/name` of the GitHub repository that runs the `live-evals` workflow |

The other values come from your settings: `models.resource_region`, `models.deployment_type`, `models.deployment_capacity`, the models of `models.agents.*.model` and `evaluation.judge.model` (each needs a price in `models.prices_per_million_tokens`, and the setup deploys only `gpt-` models for now), `guardrails.*` and `budget.*`.

The setup refuses to start, and changes nothing, when one of these is wrong: it runs in CI, you are not signed in, you are signed in to another subscription, a variable above is missing or malformed, `models.auth.disable_local_auth` is `false` or `models.auth.mode` is `api_key` (key access cannot stay on), `guardrails.prompt_shields.spotlighting` is `true` (the API version has no property for it yet), a model has no price in `models.prices_per_million_tokens` or does not start with `gpt-`, `models.deployment_capacity` is not a positive number, or `--billing-currency` is missing or differs from `budget.currency`. It also stops when the resource name is held by a soft-deleted resource. Every message names the setting or variable, never its value.

## Run it, one step at a time

All commands run from the repository root.

1. **Render the parameters.** `uv run python infra/foundry/setup.py render` writes the template parameters to a file outside the repository and prints its path. Read it. It needs no sign-in and changes nothing. Delete it afterwards: it holds your resource names.
2. **Dry run.** `uv run python infra/foundry/setup.py apply --billing-currency DKK --dry-run` shows what would be created or changed, and changes nothing.
3. **Apply.** `uv run python infra/foundry/setup.py apply --billing-currency DKK` runs the steps in this order and prints each one: the resource group, the GitHub identity, a deployment of the template that creates a new resource with key access on (resource, project, guardrail, model deployments, role assignments and budget), a second deployment that turns key access off, and last the check. An existing resource gets only the second deployment.
4. **Check.** `uv run python infra/foundry/setup.py check` reads everything back and prints one line for each item. It exits with 0 when every item passes, and with 1 when an item failed. It changes nothing, so you can run it whenever you like.

`--billing-currency` is the currency your subscription is billed in. Azure budgets are in that currency and Azure cannot report it before the first spend, so you confirm it. It must equal `budget.currency`. The setup stops, before it changes anything, when it differs or is missing, because the app never converts money without a stored rate. Change `budget.currency` in your settings, not the option, if your billing currency is another one.

### What the steps do

- **Key access.** Azure refuses to create a new resource with key access off (error 715-123420), so a new resource is created with key access on and a second deployment turns it off straight away. No key is read in between. The setup waits until the resource has finished its first update before the second deployment, because Azure refuses a second operation while one is running. Every deployment sets key access off, so an existing resource is switched off too. Only Entra ID sign-in works.
- **Guardrail.** One custom guardrail, named by `guardrails.guardrail_name`, based on Microsoft's default policy version 2. It blocks hate, sexual, violence and self-harm content at `guardrails.content_filters.severity` on input and output, and blocks user prompt attacks and document attacks on input. Every deployment uses it. `check` shows the guardrail, the severity and both shields for each deployment, and fails a deployment that is on another guardrail.
- **Roles.** You, the signed-in user, get Cognitive Services User on the resource. The live-evaluation identity gets Cognitive Services User on the resource and Azure AI User on the project (the portal now shows this role as Foundry User; the role is the same, and `check` matches it by its id). Nothing broader is assigned.
- **Identity.** An app registration named after the resource, its service principal, and one federated credential that trusts only the `live-evals` environment of your repository. No password or certificate is created. If the app registration or the service principal has a password or a certificate, `check` fails and tells you; the setup never deletes it.
- **Budget.** A monthly budget on the resource group, with the amount `budget.model_monthly_cap`, one alert at `budget.model_monthly_warn_at` and one at the cap, to your address. It is a warning that arrives hours late, not a limit: the app's own cap is the limit. When you change a cap, run `apply` again.
- **Unexpected items.** A deployment or a role that no setting asks for is reported as `UNEXPECTED` and never deleted. Remove it yourself if it should not be there.

### Role assignments take time

A role assignment can take up to 5 minutes to apply. A role that is missing less than 5 minutes after the deployment is shown as `APPLYING`, not as a failure. Wait, and run `check` again.

### When a step fails

The message names the step and the likely cause: a missing permission, no quota for a model, a model that the region does not offer, a name that is taken or held by a soft-deleted resource, or a role that is still applying. It never prints the text of `az`, because that can hold ids. Fix the cause and run `apply` again: it finishes what is left and creates nothing twice. Deployments that succeeded stay. If a name is held by a soft-deleted resource, purge it in the portal (Foundry resources are kept for a while after deletion), or choose another `AIR_MODELS__RESOURCE_NAME`.

### Set the GitHub variables

When `apply` is done it prints three values once, to your terminal only:

```text
Set these GitHub variables for the live-evals environment:
  AZURE_CLIENT_ID = ...
  AZURE_TENANT_ID = ...
  AZURE_SUBSCRIPTION_ID = ...
No secret is needed.
```

In your GitHub repository, open Settings, Environments, create or open the environment `live-evals`, and add those three as environment variables (not secrets). The workflow signs in with a token that GitHub issues for that environment, so nothing is stored. Finally, put the endpoint in your `.env` as `AIR_MODELS__ENDPOINT`, in the form `https://<resource>.openai.azure.com/openai/v1/`.

## The same steps in the portal

Use these if the script fails, or if you prefer to click. The setup script is the reference: `check` works on what you create here, as long as the names and settings match.

1. **Resource group.** Azure portal, Resource groups, Create, with the name and region you chose.
2. **Resource and project.** In the Foundry portal, create a Foundry resource (kind AI Services) with your name, in `models.resource_region`, with a custom subdomain equal to the name, then a project in it. Leave project management on.
3. **Keys.** Turn local authentication off, which stops every key from working: in the resource's properties, set `disableLocalAuth` to `true` (Azure CLI: `az resource update --ids <resource id> --set properties.disableLocalAuth=true`).
4. **Guardrail.** In the Foundry portal, Guardrails and controls, create a content filter with the name from `guardrails.guardrail_name`, based on the default policy version 2. For Hate, Sexual, Violence and Self-harm, set the severity from `guardrails.content_filters.severity` on input and on output, with the action Block. Turn on User prompt attacks and Indirect attacks (document attacks) on input with the action Block. Leave spotlighting off.
5. **Deployments.** For each distinct model of your settings, create a deployment with the model's own name as the deployment name, the deployment type from `models.deployment_type`, the capacity from `models.deployment_capacity`, and the guardrail of the previous step. Keep the version on the default, with upgrades only when the version expires.
6. **Roles.** On the resource, Access control (IAM), add the role assignment Cognitive Services User for yourself. For the identity of the next step, add Cognitive Services User on the resource and Azure AI User on the project. Assign nothing broader.
7. **Identity.** Microsoft Entra ID, App registrations, New registration, one tenant, with the name `<resource name>-live-evals`. Open it, then Certificates and secrets, Federated credentials, Add credential, scenario GitHub Actions deploying Azure resources: your organisation or user and repository, entity type Environment, environment name `live-evals`, and name the credential `live-evals` (the check looks for that name). Do not add a client secret or a certificate. Create its service principal (Enterprise applications lists it once it exists) and use it in the role assignments above.
8. **Budget.** Cost Management, Budgets, scope the resource group, Add: name it `foundry-monthly` (the check looks for that name), reset period Monthly, the amount `budget.model_monthly_cap`, two alerts on actual cost, at the percentage that `budget.model_monthly_warn_at` is of the cap and at 100 percent, sent to your address.

Then run `uv run python infra/foundry/setup.py check`.
