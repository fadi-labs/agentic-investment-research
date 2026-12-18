# Data model: Foundry setup as code

Nothing is stored in the database. These are the in-memory values passed between the pure functions and the wrapper, in `application/foundry_setup.py`. All are frozen dataclasses. They hold no secret: no key, token or certificate exists in this slice.

## SetupParameters

What `render` produces from the loaded settings. It is serialised as an ARM parameters file in a temporary location, never in the repository.

| Field | Source | Rule |
| --- | --- | --- |
| `location` | `models.resource_region` | |
| `resource_group` | `AIR_MODELS__RESOURCE_GROUP` | required |
| `account_name` | `AIR_MODELS__RESOURCE_NAME` | required, matches the endpoint's host pattern (letters, digits, hyphens) |
| `project_name` | `AIR_MODELS__PROJECT_NAME` | required |
| `subscription_id` | `AIR_MODELS__SUBSCRIPTION_ID` | required |
| `deployments` | `DeploymentSpec` list | one per distinct model, sorted by name |
| `guardrail` | `GuardrailSpec` | |
| `budget` | `BudgetSpec` | |
| `github_repository` | `AIR_EVALUATION__GITHUB_REPOSITORY` | required, `owner/name` |

`maintainer_object_id` and `evaluation_object_id` are added by the wrapper at deploy time, because Azure supplies them.

## DeploymentSpec

| Field | Source | Rule |
| --- | --- | --- |
| `name` | model name | the deployment name; unique |
| `model` | model name | must start with `gpt-` (research.md, 3) and have a price in `models.prices_per_million_tokens` |
| `sku` | `models.deployment_type` | `GlobalStandard` or `DataZoneStandard` |
| `capacity` | `models.deployment_capacity` | positive |
| `guardrail` | `guardrails.guardrail_name` | the same for all |

Models come from `models.agents.*.model` and `evaluation.judge.model`. A model used twice gives one spec.

## GuardrailSpec

`name`, `severity` (`Medium` or `Low`), `user_prompt_attack` and `document_attack` (both `block`). Rendering stops when spotlighting is `true`.

## BudgetSpec

`amount` (`budget.model_monthly_cap`), `warn_percent` (whole percent, rounded down, from `model_monthly_warn_at` over the cap), `cap_percent` (100), `recipient`, `currency` (`budget.currency`, which must equal `--billing-currency`).

## CheckItem and CheckReport

One `CheckItem` per fact read back.

| Field | Meaning |
| --- | --- |
| `area` | `resource`, `project`, `deployment`, `guardrail`, `key_access`, `role`, `identity`, `credential`, `budget` |
| `subject` | what it is about, such as a model name or a role name; never an id |
| `expected` | the value from the settings |
| `actual` | the value read from Azure, or `missing` |
| `status` | `pass`, `fail`, `applying` (a role that may not have propagated), or `unexpected` (reported, never deleted) |

Per deployment the items are the guardrail, `type`, `model` and `capacity`. The resource has an item for its `region`, and the identity has one item each for the app registration's and the service principal's passwords and certificates (both must be 0).

`CheckReport` holds the items and the time it was read. Its exit status is 1 when any item is `fail`. `applying` and `unexpected` do not fail it, and are shown.

## Errors

`SetupError(step, cause, hint)`: the step that failed, the likely cause (missing permission, quota, region, name taken, soft-deleted name, role still applying, not signed in, wrong subscription) and what to do. Its text never contains a value from the environment other than the names of the missing variables.
