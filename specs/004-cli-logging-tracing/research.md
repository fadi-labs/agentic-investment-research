# Research: CLI stubs, logging and tracing

Results marked "tested" come from throwaway scripts on Windows on 2026-12-08, using the versions in [plan.md](plan.md). They contacted only the local machine, apart from a name lookup for a host that does not exist.

## 1. Logging library

**Decision**: Python's standard `logging`, with our own formatter and handler.

**Rationale**: third-party libraries already log through it, so one handler covers them and the app. The formatter is small, because it builds each line from known fields.

**Alternatives considered**: `structlog`. It still needs a bridge for library lines, and its own processors would have to be limited to the field table.

## 2. Keeping free text out

**Decision**: build the output from known fields. Never format or search message text.

**Rationale**: patterns for amounts or account numbers miss some and remove harmless text. Python's default handler also prints the message and its values when a log call fails, so the handler overrides that.

## 3. Cleaning spans

**Decision**: rebuild each span just before export.

**Rationale**: OpenTelemetry records an exception's message and stack trace as a span event, and its message again in the status (tested). Turning that off for our own span would not cover library spans. Rebuilding covers both, and the result can be written as JSON and encoded for OTLP (tested).

**Alternatives considered**: changing spans in a span processor. A span is read-only once it has ended.

## 4. Sending OTLP

**Decision**: `opentelemetry-exporter-otlp-proto-common` to encode, and `http.client` to send.

**Rationale**:

| Official HTTP exporter | Tested |
| --- | --- |
| Adds headers from `OTEL_EXPORTER_OTLP_HEADERS`, even with `headers={}` | Yes |
| Takes 4.1 seconds with a 3-second timeout, when the port is closed | Yes |
| Retries, and logs several lines of its own | Yes |
| Brings in `requests` and its four dependencies | Yes |

The encoder has none of these problems, and a local receiver could decode the result (tested). `http.client` alone also takes 4.1 seconds for a closed port, because `localhost` has two addresses on Windows. The background thread sets the real limit.

## 5. `OTEL_*` variables

**Decision**: remove them from the process environment at start-up.

**Rationale**: an explicit sampler and resource override `OTEL_TRACES_SAMPLER` and `OTEL_RESOURCE_ATTRIBUTES` (tested). `OTEL_SDK_DISABLED=true` cannot be overridden that way and stops all spans (tested). An invalid `OTEL_PYTHON_CONTEXT` prints a stack trace as soon as OpenTelemetry is imported (tested), so the variables are removed before the import. Removing them also covers libraries added later.

**Alternatives considered**: refusing to start. Such variables are often set for other programs.

## 6. Arguments of stubs

**Decision**: `parse_known_args()`, with stub parsers that have no options of their own. `main()` shows a stub's help only for an exact `-h` or `--help`.

**Rationale**: `allocate 20000`, `allocate -5 --x=1 y` and `allocate -- z` all parse, with the rest returned separately (tested). For other commands, the rest goes to `parser.error()`, as before.

**Alternatives considered**: argparse's own help option with abbreviations turned off. `allocate --help=20000` then prints the amount in a usage error (found while building T017).
