# Contract: `health`

```text
agentic-investment-research health
```

No options. Logs go to standard error as before (slice 4). The report goes to standard output.

## Output

Six lines, always in this order, when the settings load:

```text
configuration: ok (profile prod, settings version 5, settings hash <64 hex characters>)
database: ok (research is at the latest migration)
twelvedata key: set
eodhd key: missing, set AIR_PROVIDERS__EODHD_API_KEY
finnhub key: set
foundry: configured, not checked
```

| Line | Possible texts |
| --- | --- |
| `configuration` | `ok (profile <profile>, settings version <n>, settings hash <hash>)`, the same values as `config show` |
| `database` | `ok (<database name> is at the latest migration)`, or `failed. <DatabaseError text>` (slice 5 contract) |
| `<provider> key` | `set`, or `missing, set <variable>`; for a price provider no market is routed to, `not needed (no market is routed to <provider>)` (amended by spec 012, REQ-024a) |
| `foundry` | `configured, not checked`, `not configured, set AIR_MODELS__ENDPOINT`, or `not configured, set <variables>`, with the variables separated by `, ` in the order client id, tenant id, certificate path |

The Foundry rule is in [data-model.md](../data-model.md#foundry-rule).

## Exit codes

| Situation | Code | Output |
| --- | --- | --- |
| Settings load and the database is ready | 0 | The six lines |
| Settings load, the database step fails | 1 | The six lines, with `database: failed. ...` |
| Settings do not load | 1 | Only the settings message on standard error, as for every command. No database connection is tried |
| Ctrl+C, unexpected error | 130, 1 | As for every command (slice 4) |

Missing provider keys and both Foundry states never change the code.

## Guarantees

- No token is requested, and no address other than the database is contacted.
- No environment-only value, or part of one, appears in the output, the logs or the trace. Missing values are named only by their variable.
- The log lines and the span are the same as before, with `command: health` and outcome `ok` or `failed`. No new log event or field.

## Changed in slice 5's contract

The "Unreachable" text now says `docker compose up --wait postgres`. Without the service name, `--wait` also waits for the app container, which exits after `health`, and Compose then reports a failure (research R1).
