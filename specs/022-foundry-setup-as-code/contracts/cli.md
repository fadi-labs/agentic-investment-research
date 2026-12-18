# Contract: the setup command

Run only by the maintainer, from the repository root, after `az login`. It is not part of the `agentic-investment-research` command.

```text
uv run python infra/foundry/setup.py render  [--output FILE]
uv run python infra/foundry/setup.py apply   --billing-currency CODE [--dry-run]
uv run python infra/foundry/setup.py check
```

| Command | Does | Changes Azure |
| --- | --- | --- |
| `render` | Writes the template parameters to `FILE` (default: a new file in the system temp folder) and prints its path. Needs no sign-in. | No |
| `apply` | Steps 1 to 7 of research.md, section 5. `--dry-run` stops after the what-if and prints what would change. | Yes, except with `--dry-run` |
| `check` | Reads everything back and prints the report. | No |

## Refusals (exit code 2, before any change)

- `CI` or `GITHUB_ACTIONS` is set.
- Not signed in (`az account show` fails): says to run `az login`.
- The signed-in subscription is not `AIR_MODELS__SUBSCRIPTION_ID`.
- Invalid settings, a missing personal variable (named), a model without a price, a model that does not start with `gpt-`, `deployment_capacity` not positive, `auth.disable_local_auth` false, `auth.mode` `api_key`, spotlighting `true`.
- `apply` without `--billing-currency`, or one that differs from `budget.currency`.
- The resource name is held by a soft-deleted resource. A name taken by another subscription is found only when the deployment fails, and the setup then stops and says so.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Done, or every check item passed (`applying` and `unexpected` items allowed) |
| 1 | A check item failed |
| 2 | Refused or stopped on an error (nothing is left half-reported: the message names the step) |

## Output

Plain text. `apply` prints each step as it finishes, then the check report, then:

```text
Set these GitHub variables for the live-evals environment:
  AZURE_CLIENT_ID, AZURE_TENANT_ID, AZURE_SUBSCRIPTION_ID
No secret is needed.
```

with their values on the same lines. The values go to the terminal only. Nothing is written to a log file. Output never holds a token, key, certificate or the contents of `.env`.

## Check report

One line per `CheckItem`: `PASS|FAIL|APPLYING|UNEXPECTED  area  subject  expected -> actual`. For example:

```text
PASS    deployment  gpt-5-mini  guardrail research-guardrail, medium/medium, prompt attack block, document attack block
FAIL    key_access  resource    disableLocalAuth true -> false
```

Beside the guardrail and key access, the check compares:

- the resource's region with `models.resource_region` (`resource region`; Azure's `Sweden Central` and `swedencentral` are the same region);
- for each deployment, its type (`<name> type`), model (`<name> model`) and capacity (`<name> capacity`) with `DeploymentSpec`;
- the app registration and its service principal each have no password and no certificate (`credential` items `app secrets and certificates` and `service principal secrets and certificates`). They are read from `passwordCredentials` and `keyCredentials` of `az ad app show` and `az ad sp show`, because `az ad app credential list` shows passwords only.

When a step fails, the message names the step and the likely cause. For a quota or region failure of the deployment it names the models; for a permission failure it names the permission the step most likely needs (Contributor, User Access Administrator for the role assignments, Application Developer for the identity). It never prints the text of `az`.
