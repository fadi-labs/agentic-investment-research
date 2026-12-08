# Feature Specification: CLI stubs, logging and tracing

**Feature Branch**: `feat/spec-004-cli-logging-tracing`

**Created**: 2026-12-08

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 1, slice 4 in `docs/phases/phase-01-foundation.md` | **BRD**: FR-081, FR-094, FR-097, NFR-010, NFR-040, NFR-082 | **ADRs**: ADR-0001, ADR-0009

**Input**: User description: "Phase 1, slice 4 "CLI stubs, logging and tracing" from docs/phases/phase-01-foundation.md. Add stub commands for import, run, report, allocate, status and scorecard, structured logging with run and correlation ids and a sensitive-field allow-list, and an OpenTelemetry setup that follows the same field rules. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-081, FR-094, FR-097, NFR-010, NFR-040, NFR-082."

**Testing**: TDD is explicitly requested. Every acceptance scenario gets an automated test, written first. Pure configuration may use a named verification command instead.

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation, unless a story says otherwise. "Every command" means the six stubs, `health` and `config show`.

### User Story 1 - Keep private data out of the logs (Priority: P1)

The investor can share a log without revealing what they own, whatever the log level and whatever went wrong.

**Why this priority**: From Phase 2 on, the app handles real holdings. The protection must exist first (threat T1).

**Independent Test**: Log fake account numbers, quantities, amounts and tokens in every way listed below, and search the output for them.

**Acceptance Scenarios**:

1. **Given** a log call with the extra fields `account_number`, `quantity`, `amount` and `token`, **When** the line is written, **Then** it contains neither those fields nor their values. The line's other fields are still written. Extra fields from a third-party library are never written, not even allowed ones.
2. **Given** a fake amount as the value of an allowed field, such as `outcome: "20000 DKK"`, or in the message text of a log call, **When** the line is written, **Then** the amount is not in it.
3. **Given** an exception whose message, notes and cause contain the fake values, **When** it is logged, or ends a command, **Then** the log has only its `error_type` and `error_location`. No stack trace appears anywhere.
4. **Given** scenarios 1 to 3 with `logging.level: DEBUG`, also from a third-party library, **When** the lines are written, **Then** none of the fake values appears.
5. **Given** `quantity`, `account_number`, `api_key` or any other name outside the [field table](#log-fields) in `logging.allowed_fields`, **When** a command runs, **Then** it exits non-zero, and the message names the source and the setting but not the added name.
6. **Given** `duration_ms` removed from `logging.allowed_fields`, **When** a command runs, **Then** no line contains it. **Given** a required field removed, **Then** the command exits non-zero and the message names the setting and the missing field.

---

### User Story 2 - Follow one command through its logs (Priority: P1)

The investor can find every line that belongs to one command, and see which settings it used.

**Why this priority**: FR-094 and NFR-082 apply to every later feature.

**Independent Test**: Run a command twice and read both sets of log lines.

**Acceptance Scenarios**:

1. **Given** any command, **When** it runs, **Then** every log line is one JSON object on one line of standard error, with a `run_id`, a `correlation_id` and a UTC `timestamp` that includes its offset.
2. **Given** the same command run twice, **When** the lines are compared, **Then** each run has one `run_id` on all its lines, and the two differ.
3. **Given** any command, **When** it runs, **Then** its first line has the event `command_started`, with the command, the profile, and the same settings hash and version as `config show`. This line is written at every `logging.level`.
4. **Given** the default settings, **When** a command ends, **Then** its last line has the event `command_finished`, with `duration_ms` and an `outcome` of `ok`, `failed` or `not_implemented`.
5. **Given** a third-party library that logs a warning, also from a background thread, **When** the line is written, **Then** it has the same form and ids. Its event is `library_message`, and the library's own text is left out.
6. **Given** `config show`, **When** it runs, **Then** standard output holds only the settings, as before.

---

### User Story 3 - See every planned command (Priority: P2)

The investor sees the full set of commands in `--help`, and a command that is not built yet says so.

**Why this priority**: The stubs do little themselves, but later phases fill them in without changing the command line.

**Independent Test**: Run each stub and compare the working folder before and after.

**Acceptance Scenarios**:

1. **Given** `--help`, **When** it runs, **Then** it lists `import`, `run`, `report`, `allocate`, `status` and `scorecard`, each with a short description, next to `health` and `config`.
2. **Given** any of the six stubs, **When** it runs, **Then** it prints `<command> is not implemented yet` to standard error, nothing to standard output, and exits with code 1. No file is created or changed.
3. **Given** `allocate 20000`, or a stub with any other argument except `--help`, **When** it runs, **Then** the result is the same, and no argument appears in the output or the trace.
4. **Given** an invalid setting, **When** a stub runs, **Then** the settings error from slice 2 is shown instead.

---

### User Story 4 - Trace a command (Priority: P2)

For the maintainer: each command opens an OpenTelemetry span that can be matched with its logs and is just as safe to share.

**Why this priority**: Agent calls need tracing from Phase 3. This slice prepares it and settles the privacy rules.

**Independent Test**: Run a command with the `console` exporter, and with `otlp` and a receiver on the same machine.

**Acceptance Scenarios**:

1. **Given** `exporter: console`, **When** a command runs, **Then** one span, named after the command, is written to standard error as one line of JSON. Its `run_id` is the one in the logs.
2. **Given** the default `exporter: none`, **When** a command runs, **Then** no span is written or sent.
3. **Given** `exporter: otlp`, **When** a command runs, **Then** the span reaches the receiver at `otlp_endpoint`.
4. **Given** the fake values from User Story 1 in span attributes, span events, links, a status description or a recorded exception, **When** the span is exported with `console` or `otlp`, **Then** none of them appears. A span from a library is named `library_span`.
5. **Given** `exporter: otlp` and nothing listening, or a receiver that never answers, **When** a command runs, **Then** its result and exit code do not change, it ends at most `otlp_timeout_seconds` plus one second later than without tracing, and a warning has the event `trace_export_failed`.
6. **Given** `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_TRACES_EXPORTER` or `OTEL_RESOURCE_ATTRIBUTES` in the environment, **When** a command runs, **Then** they change neither where spans go nor what they contain.

### Edge Cases

- **Settings that do not load**: the error is shown as plain text, as in slice 2. There are no log lines or spans, because the level and fields are not known. Library messages from before that point are not shown either.
- **Wrong usage**, such as an unknown command: the usage message and exit code 2, as before, with no log lines or spans.
- **Unexpected error**: the investor sees one plain line with the error type and run id, and exit code 1. The outcome is `failed`. The same holds for code that ends the program with a text, such as `sys.exit("text")`.
- **Output that cannot be written**, such as a closed pipe (`config show | true`) or a full disk: an unexpected error like any other. `command_finished` is still the last line.
- **Ctrl+C**: exit code 130, no stack trace, and the outcome is `failed`.
- **Errors outside the normal flow**, such as in a background thread, and Python warnings: logged under the same rules, never printed as a stack trace.
- **A log call that itself fails**, for example because its text and values do not match: the command continues, and neither the text nor the values are printed. One exception: an extra field with a name Python reserves, such as `message`, is a programming mistake that Python refuses before the log code runs. It counts as an unexpected error.
- **A name or text with a line break**: the log entry still takes one line.

## Log fields

This table is fixed in code. `logging.allowed_fields` chooses from it and can only narrow it, as `privacy.yaml` does for models. A value that does not fit the table is left out. If it is the event, it becomes `unknown_event`.

| Field | Value | Required |
| --- | --- | --- |
| `timestamp` | UTC time with offset | yes |
| `level` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` | |
| `logger` | The app's module name, or the first part of a library's logger name if that is an imported module, `root` or `py` (Python warnings). Otherwise left out | |
| `event` | A name from a fixed list in code. Never free text | yes |
| `run_id` | Random id, new for each command | yes |
| `correlation_id` | Random id of one piece of work. Here it equals `run_id` | yes |
| `command` | One of the app's commands, without arguments | |
| `profile` | `dev`, `test`, `demo` or `prod` | |
| `settings_hash`, `settings_version` | As in `config show` | yes |
| `duration_ms` | Whole number, 0 or more. Measured by the app's logging code, never passed in | |
| `outcome` | `ok`, `failed` or `not_implemented` | |
| `error_type` | Class name of the exception. Taken only from a real exception, never from text | |
| `error_location` † | Module and line number of the last step in the app's own code. Taken only from a real exception | |

**†** is new. "Required" means that the field must be in `logging.allowed_fields`. The settings hash and version are written on the first line only.

Spans follow the same table and the same setting. Besides these fields, a span has only its name, ids, start and end time, kind and status, a fixed service name, and the name, language and version of the tracing library.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (FR-081): The CLI MUST have the stubs `import`, `run`, `report`, `allocate`, `status` and `scorecard`. Each ignores its arguments, says it is not implemented yet, exits with code 1 and changes nothing.
- **REQ-002** (FR-094, NFR-040): Every log line MUST be one JSON object on one line of standard error, with a run id, a correlation id and a timezone-aware timestamp. This includes lines from third-party libraries.
- **REQ-003** (FR-094, NFR-010): Log lines MUST contain only fields that are both in the field table and in `logging.allowed_fields`, with values that fit the table, at every level.
- **REQ-004** (NFR-010): Log lines MUST NOT contain free text: no message text, exception message, stack trace or command argument.
- **REQ-005** (NFR-010): A name outside the field table in `logging.allowed_fields`, or a missing required field, MUST stop start-up with an error. The error never shows a name outside the table.
- **REQ-006** (FR-097, NFR-082): The first log line of every command MUST carry the settings hash and version, whatever the level.
- **REQ-007** (NFR-010): An unexpected error MUST NOT print its message or a stack trace.
- **REQ-008** (NFR-040): Every command MUST open one OpenTelemetry span with the same run id as its log lines.
- **REQ-009** (NFR-010): REQ-003 and REQ-004 MUST also hold for exported spans, including span events, links, status descriptions and recorded exceptions.
- **REQ-010** (NFR-040): The trace exporter MUST be chosen by settings only. A failed export MUST NOT change a command's result, and waiting for it is limited by `otlp_timeout_seconds`.
- **REQ-011** (supporting, ADR-0009): Tests and CI MUST NOT send traces over the network. Tests of `otlp` use a receiver on the same machine.
- **REQ-012** (supporting): brd/08 MUST record the new settings, the field table and the changed rule for `logging.allowed_fields`. The README MUST explain where logs go and how to turn on tracing. Open question 2 in the phase file MUST be marked resolved for the trace exporter.

### Key Entities

- **Run id**: identifies one execution of a command. It is not yet the `ResearchRun` record (Phase 5).
- **Correlation id**: identifies one piece of work inside a run, such as one researched item. Later phases give such work its own id.

## Non-goals *(mandatory)*

- What the six commands do, and their arguments (Phases 2, 4 and 5).
- Traces of agent calls (Phase 3) and run metrics (NFR-041, Phase 5).
- A collector container.
- Storing the settings hash and version with a run (once run records exist).
- Log files, rotation and retention.
- New checks in `health` (slice 6).

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: None is handled yet. Tests use fake account numbers, quantities, amounts and tokens.
- **Sent to models**: None, no model is called.
- **Provenance**: None, no market or portfolio data is handled.
- **Settings**: Uses `logging.level` and `logging.allowed_fields`, which gains `error_location`. Adds the three below to `logging.yaml`. The settings version goes from 2 to 3.
- **Running cost**: 0 DKK.

| New setting | Default | Accepted |
| --- | --- | --- |
| `logging.tracing.exporter` | none | `none`, `console`, `otlp` |
| `logging.tracing.otlp_endpoint` | `http://localhost:4318/v1/traces` | `http` or `https` address, without user name, password, query or fragment |
| `logging.tracing.otlp_timeout_seconds` | 5 | Whole number, 1 or more |

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: All six stubs appear in `--help`, say they are not implemented yet, exit with code 1 and change 0 files.
- **SC-002**: 100% of log lines from every command, including planted library lines, are valid JSON with a run id, a correlation id and a timezone-aware timestamp.
- **SC-003**: The fake account numbers, quantities, amounts and tokens appear 0 times in logs and exported spans, whether they were seeded as fields, values, text or in exceptions, also at DEBUG level.
- **SC-004**: Every sensitive name added to `logging.allowed_fields` stops the app with a non-zero exit code.
- **SC-005**: The first log line of every command has the settings hash and version that `config show` prints, at all four log levels.
- **SC-006**: Every command gives exactly one span, with the run id from its logs.
- **SC-007**: The test suite passes without a network connection, and sends no trace to another machine.

## Assumptions

- **A fixed table instead of a list of forbidden names.** A list of forbidden names always misses some, such as `qty` or `antal`. The cost is that a new field needs a code change. Later phases add their own.
- **The form of a value cannot prove what it means.** A token can look like a class name, and an amount like a duration. Fields with such open values are therefore filled in only by the logging code itself. A new field that callers fill in needs a fixed list of values, or a review of this risk.
- **An unknown field stops the app instead of being ignored**, like every other invalid setting (NFR-081).
- **Library text is left out completely.** Libraries put web addresses, data and tokens in their messages, and no filter catches all of that. The line still shows which library, the level and the error type.
- **`error_location` is added**, because an error type alone is too little to find a fault when messages and stack traces are left out. It shows only code positions.
- **Logs go to standard error**, so command output can still be piped. At the default level, the investor sees at least two JSON lines per command. `logging.level: WARNING` leaves only the first.
- **Libraries that print directly, or set up their own log output**, bypass these rules. This is checked when a library is added.
- **`otlp_endpoint` may be another machine.** The architecture expects a local collector, but in Docker that has its own host name. Spans hold nothing private either way.
- **`scorecard` is included**, as decided in the phase file.
