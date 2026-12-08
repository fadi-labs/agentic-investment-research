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
```

- File paths are relative to the repository root and use `/`.
- Keys in a profile file include the area, such as `policy.limit_scope`. Nested keys use dots, such as `review_drop_basis.core`.
- A value set by a variable is reported as the variable name, with `(.env)` after it if it came from there.
- A malformed file is reported as `config/policy.yaml: line 4: ` and the reason, without quoting the line.

## Environment variables

| Variable | Meaning |
| --- | --- |
| `AIR_PROFILE` | `dev` (when unset), `test`, `demo` or `prod` |
| `AIR_<AREA>__<KEY>` | One setting, in capitals, with a value written as in YAML |

An empty variable counts as not set.
