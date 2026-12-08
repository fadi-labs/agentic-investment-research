# Implementation Plan: CLI stubs, logging and tracing

**Branch**: `feat/spec-004-cli-logging-tracing` | **Date**: 2026-12-08 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/004-cli-logging-tracing/spec.md`

## Summary

Add six stub commands, and a telemetry adapter around every command. The adapter writes JSON log lines through Python's standard `logging`, and one OpenTelemetry span per command. Both build their output from one fixed field table instead of filtering text.

The reasons and tested library behaviour are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv` 0.13.10

**Primary Dependencies**: as in slice 3, plus `opentelemetry-sdk==1.46.1` and `opentelemetry-exporter-otlp-proto-common==1.46.1` (encoding only)

**Storage**: none. Logs and console spans go to standard error

**Testing**: pytest, with an OTLP receiver on `127.0.0.1` inside the test

**Target Platform**: Windows 11 locally, `ubuntu-24.04` in CI

**Project Type**: CLI application, single package

**Performance Goals**: none in the spec

**Constraints**: no free text in logs or spans; a trace export delays a command by at most `otlp_timeout_seconds` plus one second; no external network in tests

**Scale/Scope**: six stubs, eight commands in total, 14 log fields, three new settings

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Not touched |
| II. Test first | Pass. Every scenario gets a test that is seen failing first |
| III. Private by default | Pass. This slice enforces it for logs and traces. Tests use fake values |
| IV. Configuration over constants | Pass. Level, fields, exporter, endpoint and timeout are settings. The field table is a security control in code, like the allowlist in brd/09 |
| V. Layered modular monolith | Pass. `domain` is untouched, and only `infrastructure` imports OpenTelemetry |
| VI. Evidence with provenance | Not touched |
| VII. Untrusted input, read-only tools | Pass. Library text is never written |
| VIII. Bounded and idempotent | Pass. One export attempt with a time limit, no retries |
| IX. One slice at a time | Pass. No command behaviour, agent traces or run metrics |

No ADR is contradicted or needed. `docs/architecture/context.md` already names OpenTelemetry.

## Design

### Parts

| File | Responsibility |
| --- | --- |
| `application/settings_models.py` | `LogField` becomes a fixed list of names. Required fields, and the `tracing` settings |
| `application/settings.py` | `SETTINGS_VERSION = 3` |
| `application/log_fields.py` (new) | The lists of events, commands and outcomes, and `safe_fields()`, which keeps only allowed fields with fitting values. Callers can pass only `command`, `profile` and `outcome`, which have fixed lists of values |
| `infrastructure/telemetry/logs.py` (new) | JSON formatter, handler, and hooks for warnings and uncaught errors |
| `infrastructure/telemetry/traces.py` (new) | Tracer provider, rebuilding of spans, console and OTLP exporters |
| `interfaces/composition.py` | Connects both to the CLI |
| `interfaces/cli/main.py` | Stubs, and the steps below |

Fields, events and settings are in [data-model.md](data-model.md). Output formats are in [contracts/cli.md](contracts/cli.md).

### Steps of a command

1. Parse the arguments. Extra arguments are ignored for a stub and a usage error for any other command.
2. Create the run id. Silence logging and warnings, install the hooks for uncaught errors, and remove `OTEL_*` variables from the process environment.
3. Load the settings. A settings error is printed as before and ends here.
4. Start logging, write `command_started` straight to the handler, so the level does not matter, and open the span.
5. Run the command, and flush standard output, so that output that cannot be written counts as an error of the command. After a failed flush, standard output is pointed at `os.devnull`, because Python flushes again at exit. An unexpected error is logged as `unexpected_error`, and one plain line is printed.
6. End the span, which exports it. A failed export is logged as `trace_export_failed`.
7. Write `command_finished`. `duration_ms` covers step 5 only, and is measured by the telemetry adapter.

Steps 2 to 7 are inside one guard, so an unexpected error while settings load also gives one plain line, and Ctrl+C always gives 130.

### Logging

- App code uses `logging.getLogger(__name__)`, an event from the list as the message, and fields in `extra`.
- The formatter never formats the message. Only loggers in the app's own package can supply an event and fields. Every other line becomes `library_message`, and its extra fields are ignored. The adapter itself adds the ids, settings hash and version, duration and error fields, so no caller can supply them.
- The ids belong to the formatter, not the thread, so background threads get them too.
- The handler replaces all handlers on the root logger, in one step. The root logger is never without a handler, because Python would then print the raw text.
- The error hooks still work, or stay silent, when Python has already cleared the module's globals at shutdown. If writing fails, it does nothing, because Python's default prints the message and its values.
- `error_location` is the last frame in the traceback whose module is in the app's package.
- Nothing is undone at the end of `main()`, so messages during shutdown follow the rules too. Tests restore the previous state with a fixture.

### Tracing

- OpenTelemetry is imported inside functions, after step 2, because it reads some `OTEL_*` variables when it is imported. The shell's own variables are not affected.
- The provider gets a fixed sampler and resource. It is not registered as the global provider yet.
- Before export, each span is rebuilt from scratch: ids, times, kind, status code, and fields from `safe_fields()`. The error fields come from the exception object that ended the command, never from span attributes or events. Events, links, status description, trace state and library scope are not copied. A span keeps its name only if it comes from the app and is a command.
- With `none`, the span is opened but there is no exporter.
- `otlp` encodes the span with OpenTelemetry's encoder and posts it with Python's `http.client`, once. It uses no proxy and follows no redirect. Any status outside 200 to 299 is a failure.
- The post runs in a background thread. The command waits at most the timeout plus half a second, also if name lookup or a slow receiver hangs. A timeout too large for the platform's wait function is capped at its limit (`threading.TIMEOUT_MAX`).

### Test design

| File | Covers |
| --- | --- |
| `tests/unit/test_log_fields.py` (new) | `safe_fields()`, with fitting and unfitting values, and fields a caller may not supply |
| `tests/unit/test_logs.py` (new) | US1.1 to US1.4, US1.6 (first half), US2.5, hooks, warnings, failing log calls, line breaks |
| `tests/unit/test_traces.py` (new) | US4.1 to US4.6 |
| `tests/unit/test_settings.py`, `test_settings_loader.py` | US1.5, US1.6 (second half), accepted values of the tracing settings |
| `tests/unit/test_cli.py` | US2.1 to US2.4, US2.6, US3, unexpected error, Ctrl+C, settings error, wrong usage |
| `tests/unit/test_checks.py` | `opentelemetry` is refused in `domain` and `application` |

- One set of distinctive fake values (account number, quantity, amount, token) is seeded everywhere, and the whole of standard output and standard error is searched for each.
- A fixture restores the root logger, warnings, hooks and environment after each test that starts telemetry.
- One test runs a command in a real subprocess, to check the output up to the end of the process.
- The time limit is tested with a receiver that accepts and never answers, and a one-second timeout.
- These slice 3 tests change: `documented` gains `tracing` and `error_location`, the version becomes 3, and the `logging.allowed_fields` cases in `test_settings.py` use real field names.

## Project Structure

### Documentation (this feature)

```text
specs/004-cli-logging-tracing/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── contracts/cli.md
├── quickstart.md
├── checklists/requirements.md
└── tasks.md             # from /speckit-tasks
```

### Source Code (repository root)

```text
config/logging.yaml                                    # change: tracing, error_location
src/agentic_investment_research/
├── application/log_fields.py                          # new
├── application/settings_models.py, settings.py        # change
├── infrastructure/telemetry/__init__.py, logs.py, traces.py   # new
├── interfaces/composition.py                          # change
└── interfaces/cli/main.py                             # change
tests/unit/
├── test_log_fields.py, test_logs.py, test_traces.py   # new
└── conftest.py, test_cli.py, test_settings.py, test_settings_loader.py, test_checks.py   # change
pyproject.toml, uv.lock                                # change: dependencies, import-linter
README.md                                              # change: logs and tracing
config/README.md                                       # change: logging section
docs/brd/08-configuration.md                           # change: settings and field table
docs/architecture/context.md                           # change: telemetry folder
docs/phases/phase-01-foundation.md                     # change: open question 2
```

**Structure Decision**: the layout in `docs/architecture/context.md`, with a new `infrastructure/telemetry/`. The field lists are in `application`, because agents and use cases log too and may not import `infrastructure`.

## Notes for later slices

- **Slice 5**: SQLAlchemy and Alembic log through standard `logging`, so their text is left out. Alembic's default `fileConfig` call replaces the log handlers and must be removed.
- **Slice 7**: the guard against external connections must allow `127.0.0.1`, which the OTLP tests use.
- **Phase 3**: register the provider globally so that Agent Framework spans are exported, and add the span names and fields agent calls need. First check the start and end times and parent ids of library spans, which a library can choose itself and which are copied.
- **Phase 5**: a long-running scheduler needs a run id per run instead of per process, and an export that does not wait after each span.

## Complexity Tracking

No violations.
