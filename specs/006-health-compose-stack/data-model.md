# Data model: Health and one-command stack

Nothing is stored. These are the in-memory values `health` builds, in `application/health.py`. Plain dataclasses, frozen.

## HealthReport

| Field | Type | Meaning |
| --- | --- | --- |
| `checks` | tuple of `Check` | In this order: configuration, database, Twelve Data key, EODHD key, Finnhub key, Foundry |
| `passed` | bool | False only if the database check failed. Settings that do not load stop before a report exists (User Story 2) |

## Check

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | `CheckName` | `configuration`, `database`, `twelvedata key`, `eodhd key`, `finnhub key`, `foundry` |
| `status` | `CheckStatus` | See below |
| `detail` | str | Fixed text built only from the values listed under Allowed detail |

## Status per check

| Check | Status | Allowed detail | Fails `health` |
| --- | --- | --- | --- |
| configuration | `ok` | profile, settings version, settings hash | never; invalid settings stop earlier |
| database | `ok` | database name | no |
| database | `failed` | the fixed text of the `DatabaseError` (slice 5) | yes |
| each provider key | `set` | none | no |
| each provider key | `missing` | the variable name, such as `AIR_PROVIDERS__EODHD_API_KEY` | no |
| each price provider key | `not needed` | `no market is routed to <provider>` (amended by spec 012, REQ-024a) | no |
| foundry | `configured, not checked` | none | no |
| foundry | `not configured` | the names of the missing variables | no |

No detail ever contains a setting value other than the profile, the settings version, the hash and the database name. None of these is environment-only.

## Foundry rule

Inputs: `models.endpoint`, `models.client_id`, `models.tenant_id`, `models.certificate_path` (set or not) and `models.auth.credential_chain`.

1. No endpoint: `not configured`; missing: `AIR_MODELS__ENDPOINT`.
2. `azure_cli` in the chain: `configured, not checked`.
3. Otherwise (the chain is only `environment`): `configured, not checked` if all three identity variables are set. If not, `not configured`, listing the missing ones in the order client id, tenant id, certificate path.

"Set" means not null. The settings layer already turns empty and comment-only values into null (brd/08).

## Database step

`health` receives the start-up step as a callable taking the loaded settings (`LoadedSettings[Settings]`, the same signature as `composition.prepare_database` from slice 5) and returning nothing. The step reads the database settings from them. It raises `DatabaseError` (slice 5) on failure. Any other exception is not caught by `health` and reaches the CLI's existing unexpected-error handling.
