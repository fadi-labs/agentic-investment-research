# Contract: template parameters

`infra/foundry/main.bicep`, resource group scope. `render` writes these as an ARM parameters file. The template holds no default for any of them except where noted.

| Parameter | Type | From |
| --- | --- | --- |
| `disableLocalAuth` | bool | passed by the wrapper on the command line, not in the file: `false` for the first deployment of a new account (Azure refuses to create one with key access off), `true` for every other deployment |
| `location` | string | `SetupParameters.location` |
| `accountName` | string | `account_name` (also the custom subdomain) |
| `projectName` | string | `project_name` |
| `deployments` | array of `{name, model, sku, capacity}` | `DeploymentSpec` |
| `guardrailName` | string | `guardrail.name` |
| `filterSeverity` | `'Medium'` or `'Low'` | `guardrail.severity` |
| `budgetAmount` | int or string amount | `budget.amount` |
| `budgetWarnPercent` | int | `budget.warn_percent` |
| `budgetRecipient` | string | `budget.recipient` |
| `budgetStartDate` | string | the existing start date, or the first day of this month |
| `maintainerObjectId` | string | from `az ad signed-in-user show` |
| `evaluationObjectId` | string | from the identity step |

Fixed in the template, as named constants with a comment: kind `AIServices`, `allowProjectManagement: true`, base policy `Microsoft.DefaultV2`, filter names, `blocking: true`, model format `OpenAI`, `versionUpgradeOption`, role definition ids for Cognitive Services User and Azure AI User. None of these is a business value.

Outputs: none that hold a secret. The account endpoint is output for the maintainer's `.env`.
