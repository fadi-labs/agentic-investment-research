# CLI contract: settings

## Exit codes

| Code | When |
| --- | --- |
| 0 | Success, or `--help` |
| 1 | Invalid settings |
| 2 | Wrong command or arguments (argparse) |

Arguments are parsed first, then settings load, then the command runs.

## `config show`

Prints to standard output:

```text
# profile: dev
# settings version: 1
# settings hash: <64 hexadecimal characters>
portfolio:
  currencies:
  - DKK
  - USD
  - EUR
  base_currency: DKK
  accounts: []
  ...
policy:
  max_single_stock_weight: 0.07
  max_broad_etf_weight: null
  ...
```

A secret that is set prints as `'********'`, whatever its length. One that is not set prints as `null`.

## `health`

Prints `ok` as before, once the settings are valid.

## Invalid settings

Nothing goes to standard output. Standard error gets one line per problem:

```text
Invalid settings:
- config/local/policy.yaml: max_single_stock_weight: must be a number from 0 to 1
- config/local/policy.yaml: max_single_stock_wieght: unknown setting
- config/policy.yaml: limit_scope: missing
- config/budget.yaml: model_monthly_warn_at: must not be above model_monthly_cap (config/local/budget.yaml)
- AIR_POLICY__LIMIT_SCOP: unknown setting
- config/local/polcy.yaml: unknown settings file
- .env: line 3: must be written as NAME=value
- config/local/policy.yaml: review_drop_basis: contains an unknown setting
- config/local/portfolio.yaml: sleeve_rules: each entry must be core, core_stock or opportunity
- config/profiles/dev.yaml: policy: must be a map with at least one entry
- config/local/policy.yaml: max_broad_etf_weight: must have a value
- AIR_POLICY__MAX_BROAD_ETF_WEIGHT: must have a value
- air_policy__max_single_stock_weight (.env): names must be in capitals
```

- File paths are relative to the repository root and use `/`.
- Keys in a profile file include the area, such as `policy.limit_scope`. Nested keys use dots, such as `review_drop_basis.core`.
- A value set by a variable is reported as the variable name, with `(.env)` after it if it came from there.
- A malformed file is reported as `config/policy.yaml: line 4: ` and the reason, without quoting the line.
- An unknown key with characters other than letters, digits and underscores is reported as "contains an unknown setting" on the closest setting or area above it, or on the file. An `AIR_` process variable with such a name is reported as `environment: contains an unknown AIR_ variable`.
- An empty area or map setting gets the "must be a map with at least one entry" line, not "must have a value".
- A variable name that is not all capitals gets "names must be in capitals" if it would be valid in capitals, and otherwise the line for an unknown variable.
- `sleeve_rules` entries are never named. Several entries from one source with the same problem give one line.

## Environment variables

| Variable | Meaning |
| --- | --- |
| `AIR_PROFILE` | `dev` (when unset), `test`, `demo` or `prod` |
| `AIR_<AREA>__<KEY>` | One setting, in capitals, with a value written as in YAML |

A variable that is empty or holds only a comment counts as not set. Only a written `null` or `~` sets null. A secret is plain text, so `#` has no special meaning in it beyond the `.env` format's own comments.
