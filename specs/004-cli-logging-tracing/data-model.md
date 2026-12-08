# Data model: CLI stubs, logging and tracing

The accepted value of each field is in the [field table](spec.md#log-fields). This page adds how fields, events and settings are modelled.

## Where each field comes from

| Field | Source |
| --- | --- |
| `timestamp`, `level`, `logger` | The log record |
| `run_id`, `correlation_id` | Set once per command. 32 hexadecimal characters |
| `event` | The message, if the app logged it and it is in the list below |
| `error_type`, `error_location` | The exception on the log record. For a span, the exception that ended the command |
| `settings_hash`, `settings_version`, `duration_ms` | Set by the telemetry adapter |
| `command`, `profile`, `outcome` | `extra` or span attributes, from the app's own loggers and tracers only |

`safe_fields(values, allowed)` returns the fields that are allowed and fit. It is used for log lines and span attributes. A missing field is left out, never written as null.

## Events

| Event | Level | Extra fields |
| --- | --- | --- |
| `command_started` | INFO, always written | `command`, `profile`, `settings_hash`, `settings_version` |
| `command_finished` | INFO | `command`, `outcome`, `duration_ms` |
| `unexpected_error` | ERROR | `error_type`, `error_location` |
| `trace_export_failed` | WARNING | `error_type`, if there was an exception |
| `library_message` | From the library | `error_type` and `error_location`, if there was an exception |
| `unknown_event` | From the call | As for the call |

## Span

Tasks cite these as `Span.name`, `Span.status`, `Span.attributes` and `Span.resource`.

| Part | Value |
| --- | --- |
| Name | The command, or `library_span` |
| Status | `OK` for outcome `ok`, otherwise `ERROR`. No description |
| Attributes | Both ids, `command`, `profile`, `settings_hash`, `settings_version`, `outcome`, `error_type`, `error_location`. A library span has only the ids |
| Resource | `service.name` (`agentic-investment-research`), `telemetry.sdk.name`, `telemetry.sdk.language`, `telemetry.sdk.version` |

## Commands

`import`, `run`, `report`, `allocate`, `status`, `scorecard`, `health`, `config show`. A test compares this list with the parser.

## Settings

| Type | Meaning |
| --- | --- |
| `LogField` | One of the 14 field names |
| `LoggingSettings.allowed_fields` | As before, plus a check that the six required fields are there |
| `TracingSettings` | `exporter`, `otlp_endpoint`, `otlp_timeout_seconds` (`Positive`) |
| `OtlpEndpoint` | `http://` or `https://`, a host name, IPv4 address or IPv6 address in brackets, an optional port from 1 to 65535 and an optional path. No user name, password, query, fragment or blanks |

The required fields are `timestamp`, `event`, `run_id`, `correlation_id`, `settings_hash` and `settings_version`.
