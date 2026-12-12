# Contract: settings for cost allocations (settings version 10)

## `cost_allocations.yaml`

```yaml
# config/cost_allocations.yaml (shipped)
# Defaults. Put your own entries in config/local/cost_allocations.yaml.
# One entry per split with redemption: the fraction of the original line's cost
# that goes to the redemption shares, for example from the issuer's notice.
# status lists each event that needs one, with the entry to copy.
# Example:
#   - isin: DK0000000035          # the redemption shares
#     original_isin: DK0000000019 # the line whose cost is split
#     date: 2026-04-20            # the trade date the redemption shares came in
#     cost_fraction: 0.10         # above 0 and below 1
entries: []
```

- **Where entries go**:
  - Under `dev` and `prod`: `config/local/cost_allocations.yaml`, which is not in git.
  - Under `demo`: `config/profiles/demo.yaml` (area `cost_allocations`), if it sets the area. The demo portfolio has no redemption, so it does not set it, and the shipped file applies.
  - Under `test`: the shipped file.

  `status` names the file that applies under the profile (`area_file`), as for instrument overrides.
- **Keys of an entry**, all required. Unknown keys are refused.

  | Key | Accepted |
  | --- | --- |
  | `isin` | An ISIN with a valid check digit |
  | `original_isin` | An ISIN with a valid check digit, not equal to `isin` |
  | `date` | An ISO date `YYYY-MM-DD`. The YAML loader keeps dates as text, and the model parses it |
  | `cost_fraction` | A plain decimal above 0 and below 1, such as `0.10` |

- **Across entries**: no two entries with the same `isin`, `original_isin` and `date`.
- **Errors** stop start-up through the usual `SettingsError` path, with exit code 1 and the loader's format. They name the file and the key path, never a value (NFR-081):

  ```text
  Invalid settings:
  - cost_allocations.entries.2.cost_fraction: must be a number above 0 and below 1 (config/local/cost_allocations.yaml)
  - cost_allocations.entries.3.original_isin: must differ from isin (config/local/cost_allocations.yaml)
  - cost_allocations.entries: must not repeat an event (config/local/cost_allocations.yaml)
  ```

- **Unknown names** inside the area are not shown, because the area holds instruments (`_AREAS_WITH_INSTRUMENTS`).
- **Unused entries**: an entry that matches no event is not an error. `status` reports it by its position ("entry 2"), never by its values.
- **Settings hash**: the area is part of the hash and of `config show`, like every area. Adding or changing an entry changes the hash.

## `logging.allowed_fields`

The default list gains `accounts`, `transactions`, `not_applied`, `flagged` and `matched`, the counts of the `positions_reconciled` event (research R18). `LogFieldName` accepts them. A user list that leaves them out drops them, as for any field.

## Unchanged and used

- `analytics.cost_basis_method`: `average` (default) or `fifo`. It is read into `RebuildConfig.method`.
- `analytics.reconcile_tolerance.quantity` (0 or more) and `.value_pct` (a percentage: 0.5 is 0.5%). They are read into `PositionsConfig.tolerance`.
- `markets.timezone`: "today", the last date the rebuild applies.

## Version

`SETTINGS_VERSION` goes from 9 to 10. brd/08 gets:

- a `cost_allocations.yaml` section;
- the new log fields;
- the line "Spec 015 added `cost_allocations.yaml` and the reconciliation log fields (settings version 10)".
