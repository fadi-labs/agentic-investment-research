# CLI contract: changes to slice 3

Extends the contracts of [slice 2](../../002-typed-settings/contracts/cli.md) and [slice 3](../../003-settings-catalogue/contracts/settings.md). Everything not listed here stays the same.

## Commands

| Command | Standard output | Exit code |
| --- | --- | --- |
| `import`, `run`, `report`, `allocate`, `status`, `scorecard`, with any arguments | Nothing | 1 |
| `health` | `ok` | 0 |
| `config show` | The settings, with `# settings version: 3` | 0 |

| Exit code | Meaning |
| --- | --- |
| 0 | Success |
| 1 | Invalid settings, unexpected error or not implemented yet |
| 2 | Wrong usage |
| 130 | Stopped with Ctrl+C |

## Standard error

Log lines, console spans and plain messages. Every line that starts with `{` is JSON. Ids and hashes are shortened here:

```text
{"timestamp": "2026-12-08T18:00:00.000000+00:00", "level": "INFO", "logger": "agentic_investment_research.interfaces.cli.main", "event": "command_started", "run_id": "3f2a...", "correlation_id": "3f2a...", "command": "allocate", "profile": "dev", "settings_hash": "9c1e...", "settings_version": 3}
allocate is not implemented yet
{"timestamp": "2026-12-08T18:00:00.002000+00:00", "level": "INFO", "logger": "agentic_investment_research.interfaces.cli.main", "event": "command_finished", "run_id": "3f2a...", "correlation_id": "3f2a...", "command": "allocate", "duration_ms": 1, "outcome": "not_implemented"}
```

Plain messages:

```text
<command> is not implemented yet
Unexpected error: ValueError (run id 3f2a...)
```

A console span is one line in OpenTelemetry's JSON form, written between the last two log lines. It has `name`, `context`, `attributes` and `resource` keys and no `event` key.

## Settings messages

```text
Invalid settings:
- config/local/logging.yaml: allowed_fields: must contain only timestamp, level, logger, event, run_id, correlation_id, command, profile, settings_hash, settings_version, duration_ms, outcome, error_type or error_location
- config/local/logging.yaml: allowed_fields: must contain run_id
- AIR_LOGGING__TRACING: otlp_endpoint: must be an http or https address without user name, password, query or fragment
```

The message for a single entry may also give its position in the list. If several required fields are missing, it names them all.

## OTLP

One `POST` to `otlp_endpoint`, exactly as written in the setting, with an `ExportTraceServiceRequest` as `application/x-protobuf`. No authentication, proxy, redirect or retry.
