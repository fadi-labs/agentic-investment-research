# Contract: settings added

| Setting or variable | Kind | Default | Rule |
| --- | --- | --- | --- |
| `models.deployment_capacity` | setting, `config/models.yaml` | `50` | positive whole number; thousands of tokens per minute, applied to every deployment |
| `AIR_MODELS__SUBSCRIPTION_ID` | environment only | not set | the subscription the setup may change |
| `AIR_MODELS__RESOURCE_GROUP` | environment only | not set | resource group name |
| `AIR_MODELS__RESOURCE_NAME` | environment only | not set | Foundry resource name and its endpoint host; letters, digits and hyphens |
| `AIR_MODELS__PROJECT_NAME` | environment only | not set | Foundry project name |
| `AIR_BUDGET__ALERT_RECIPIENT` | environment only | not set | e-mail address for the budget alert |
| `AIR_EVALUATION__GITHUB_REPOSITORY` | environment only | not set | `owner/name` of the repository that runs `live-evals` |

- The six environment-only values follow the existing pattern of `models.endpoint`: optional for every other command, masked wherever settings are shown, listed in `.env.example` without values. Only the setup requires them, and names the missing one.
- `SETTINGS_VERSION` becomes 14.
- Documented in `docs/brd/08-configuration.md`, `config/README.md` and `.env.example`.
- The existing `models.client_id`, `models.tenant_id` and `models.certificate_path` stay and are unused (ADR-0019).
