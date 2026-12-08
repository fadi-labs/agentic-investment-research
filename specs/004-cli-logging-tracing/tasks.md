# Tasks: CLI stubs, logging and tracing

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/004-cli-logging-tracing/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/cli.md](contracts/cli.md), [quickstart.md](quickstart.md)

**Tests**: MANDATORY and test-first. Pure configuration and documentation use a named verification instead.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: The user story this task belongs to; only in user story phases
- `US1-AS2` means User Story 1, acceptance scenario 2

Short paths: `application/`, `infrastructure/` and `interfaces/` are under `src/agentic_investment_research/`. "Field table" means "Log fields" in `spec.md`. "The fake values" are one distinctive account number, quantity, amount and token, defined once in `tests/unit/conftest.py`. Each check for them searches all of standard output and standard error.

---

## Phase 1: Setup

- [X] T001 Add `opentelemetry-sdk==1.46.1` and `opentelemetry-exporter-otlp-proto-common==1.46.1` to the runtime dependencies in `pyproject.toml` and `uv.lock` (verify: `uv sync` succeeds, and `uv tree` does not list `requests`)
- [X] T002 RED: add `opentelemetry` to the forbidden packages in `tests/unit/test_checks.py`, for `domain` and `application` (ADR-0001)
- [X] T003 GREEN: add `opentelemetry` to the same import-linter contract in `pyproject.toml`

---

## Phase 2: Foundational

**Purpose**: the settings and the field table that logs and spans share.

- [X] T004 RED: test the settings:
  - In `tests/unit/conftest.py`: add `error_location` and the three tracing defaults to `documented`, by hand from the spec. In `tests/unit/test_cli.py`, expect version 3
  - In `tests/unit/test_settings.py`: accepted and rejected values of each tracing setting, following data-model.md "Settings". Rejected endpoints include one with a user name, a query, a fragment, a blank, a line break at the end, port 0, port 65536 and `ftp://`. Change the existing `logging.allowed_fields` cases to real field names
  - In `tests/unit/test_settings_loader.py`: `quantity`, `account_number`, `api_key` and `qty` in `allowed_fields`, from a local file and a variable, are errors that name the source and setting but not the entry (US1-AS5). Each missing required field is named, and two missing ones are both named (US1-AS6, second half)
- [X] T005 GREEN: in `application/settings_models.py`, implement data-model.md `LogField`, `LoggingSettings.allowed_fields`, `TracingSettings.exporter`, `TracingSettings.otlp_endpoint` (type `OtlpEndpoint`) and `TracingSettings.otlp_timeout_seconds` (REQ-005). Update `config/logging.yaml`, and set `SETTINGS_VERSION = 3` in `application/settings.py`. Messages follow `contracts/cli.md`
- [X] T006 RED: test `safe_fields()` in `tests/unit/test_log_fields.py`. For `command`, `profile` and `outcome`, a fitting value is kept and unfitting ones are left out: each fake value, a wrong type and a line break at the end. Every other field passed in by a caller, except the event, is left out, also with a value that looks right, such as a token as `error_type` or an amount as `duration_ms`. A field that is not allowed, or not in the table, is left out. An unfitting event becomes `unknown_event`. The field names match `LogField`
- [X] T007 GREEN: implement the events, commands, outcomes and `safe_fields()` in `application/log_fields.py` (REQ-003; data-model.md "Where each field comes from", "Events" and "Commands")

**Checkpoint**: all tests pass, and `config show` prints version 3

---

## Phase 3: User Story 1 - Keep private data out of the logs (Priority: P1)

**Goal**: a log line can hold only fields from the table, whatever is logged.

**Independent Test**: `uv run pytest tests/unit/test_logs.py`.

- [X] T008 [US1] RED: add a fixture to `tests/unit/conftest.py` that restores the root logger, warnings, error hooks and environment. With it, test in `tests/unit/test_logs.py`, at INFO and DEBUG, from an app logger and a library logger (US1-AS4):
  - The fake values as extra fields, as values of allowed fields, in the message and in its arguments do not appear. This includes a token as `error_type` and a number as `duration_ms`. An app line keeps its other fields, and a library line has only the standard fields, even if it passes `outcome: ok` (US1-AS1, US1-AS2)
  - A logged exception with the fake values in its message, notes and cause gives only `error_type` and `error_location`. The location is the last line in the app's code, also when a library raised the error, and is left out when there is none (US1-AS3)
  - A field removed from `allowed_fields` is not written (US1-AS6, first half)
  - A log call whose text and arguments do not match, and a stream that fails on write, print nothing extra and raise nothing
  - A message with a line break gives one line. A library logger name with a line break gives a line without `logger` (T030 narrows this to imported modules)
- [X] T009 [US1] GREEN: implement the formatter and handler in `infrastructure/telemetry/logs.py`, with an empty `infrastructure/telemetry/__init__.py` (REQ-002, REQ-003, REQ-004)
- [X] T010 [US1] RED: test in `tests/unit/test_logs.py` that an uncaught error in a thread, an error in `__del__`, an error passed to `sys.excepthook` and a Python warning, each with the fake values, give a log line and no stack trace. Before logging starts, library messages and warnings print nothing
- [X] T011 [US1] GREEN: add the silent state before logging starts, the removal of `OTEL_*` variables, the hooks and the capture of warnings to `infrastructure/telemetry/logs.py` (REQ-007)

**Checkpoint**: no fake value appears in any log line

### Review fixes for T001 to T011

Do these before T012. The numbers in square brackets are the findings of the first review.

- [X] T026 [US1] RED: test in `tests/unit/test_logs.py` that the root logger always has a handler while `silence()` and `start_logging()` replace them, and that a library warning logged at any point of the swap is never printed as raw text (REQ-004) [1]
- [X] T027 [US1] GREEN: replace the handlers in one step in `infrastructure/telemetry/logs.py` [1]
- [X] T028 [US1] RED: test in `tests/unit/test_logs.py`, in subprocesses, that an object whose `__del__` fails at shutdown, kept as an attribute of `threading`, `os`, `yaml` and `application/settings_models.py` in turn, prints no stack trace and no fake value (REQ-007) [2]
- [X] T029 [US1] GREEN: make the error hooks in `infrastructure/telemetry/logs.py` independent of module globals and unable to raise [2]
- [X] T030 [US1] RED: test in `tests/unit/test_logs.py` that a library logger named after the fake token or account number, also as the first part of a dotted name, gives a line without `logger`. The name of an imported module, `root` and `py` are written (REQ-003)
- [X] T031 [US1] GREEN: apply the rule for `logger` in the field table in `infrastructure/telemetry/logs.py`

**Checkpoint**: the log code is ready to be connected to the CLI

---

## Phase 4: User Story 2 - Follow one command through its logs (Priority: P1)

**Goal**: every command logs its start, settings and result under one run id.

**Independent Test**: step 2 of `quickstart.md`.

- [X] T012 [US2] RED: test `health` and `config show` in `tests/unit/test_cli.py`:
  - Every line on standard error is JSON with both ids and a UTC timestamp with offset (US2-AS1). Two runs have different run ids (US2-AS2)
  - The first line is `command_started` with command, profile, and the hash and version that `config show` prints, at all four levels (US2-AS3). The last is `command_finished` with `duration_ms` and `ok` (US2-AS4)
  - A library warning logged while the command runs, also from a background thread, is a `library_message` with the same ids and without its text (US2-AS5)
  - `config show` prints only the settings on standard output (US2-AS6)
  - With `duration_ms` removed from `allowed_fields`, no line has it (US1-AS6, first half)
  - Invalid settings and wrong usage give the same output and exit codes as before, without log lines
  - One command in a real subprocess gives only valid log lines on standard error
- [X] T013 [US2] GREEN: in `infrastructure/telemetry/logs.py`, write `command_started` whatever the level, and add the settings hash, settings version and measured `duration_ms`. Connect logging in `interfaces/composition.py` and `interfaces/cli/main.py`, following "Steps of a command" in `plan.md` without the span (REQ-002, REQ-006)
- [X] T014 [US2] RED: test in `tests/unit/test_cli.py` that an unexpected error with the fake values, in a command and while settings load, exits 1 with the plain line in `contracts/cli.md` and no stack trace. In a command, it also logs `unexpected_error` and the outcome `failed` (US1-AS3). `sys.exit` with the fake values as text gives the same result, in both places. Ctrl+C exits 130 without a stack trace, in both places, and in a command the outcome is `failed`
- [X] T015 [US2] GREEN: add the guard to `interfaces/cli/main.py` (REQ-007)

**Checkpoint**: every existing command is logged, and no error prints a stack trace

---

## Phase 5: User Story 3 - See every planned command (Priority: P2)

**Goal**: the six stubs exist.

**Independent Test**: step 1 of `quickstart.md`.

- [X] T016 [US3] RED: test in `tests/unit/test_cli.py`:
  - `--help` lists all commands, each with a description (US3-AS1), and the parser's commands match the list in `application/log_fields.py`
  - Each stub prints its message to standard error and nothing to standard output, exits 1, logs `not_implemented`, and leaves every file in the working folder unchanged (US3-AS2)
  - `allocate 20000`, `import -5 --x=1 y` and `run -- z` give the same result, and their arguments appear nowhere (US3-AS3). `health extra` is still wrong usage
  - Each stub shows the settings error when a setting is invalid (US3-AS4). Add the stubs to the existing tests that run every command
- [X] T017 [US3] GREEN: add the stubs to `interfaces/cli/main.py` (REQ-001)

**Checkpoint**: all eight commands run and are logged

### Review fixes for T012 to T017 and T026 to T031

Do these before T018.

- [X] T032 [US2] RED: test in `tests/unit/test_cli.py` that an unexpected error whose class name is not an identifier, with a fake value and a line break in it, gives one plain line with `Exception` as the type and no fake value (REQ-007). Also close these test gaps, where the code is already right, and show that each test can fail by breaking the code briefly:
  - In `tests/unit/test_logs.py`: `extra={"own_fields": {"duration_ms": ...}}` from an app logger and a library logger is not written (REQ-003)
  - In the same file: the hooks for uncaught errors and for thread errors print nothing and raise nothing when logging the error fails (REQ-007)
  - In the same file: the shutdown test of T028 also searches the output for the fake values
- [X] T033 [US2] GREEN: use the same identifier rule for the plain error line in `interfaces/cli/main.py` as for `error_type` in the logs

---

## Phase 6: User Story 4 - Trace a command (Priority: P2)

**Goal**: one safe span per command, sent only where the settings say.

**Independent Test**: step 4 of `quickstart.md`.

- [X] T018 [US4] RED: test span contents in `tests/unit/test_traces.py`, with the console exporter. The fake values in attributes, events, links, trace state, status description, tracer name and a recorded exception do not appear, from an app tracer and a library tracer (US4-AS4). This includes a token as the attribute `error_type` and a number as `duration_ms`. A library span is named `library_span` and has only the ids as attributes. A field missing from `allowed_fields` is missing from the span. The resource has exactly the four entries in data-model.md "Span". The three variables in US4-AS6, and `OTEL_SDK_DISABLED=true` and `OTEL_TRACES_SAMPLER=always_off`, change nothing
- [X] T019 [US4] GREEN: implement the provider, the rebuilding of spans and the console exporter in `infrastructure/telemetry/traces.py`, importing OpenTelemetry only inside functions (REQ-009, REQ-010; data-model.md `Span.name`, `Span.attributes`, `Span.resource`)
- [X] T020 [US4] RED: test `otlp` in `tests/unit/test_traces.py`, with a receiver on `127.0.0.1` (REQ-011):
  - The span arrives at the exact path, decodes, and holds none of the fake values (US4-AS3, US4-AS4). With `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_EXPORTER_OTLP_HEADERS` and `HTTP_PROXY` set, the request is the same (US4-AS6)
  - A closed port, a receiver that never answers, status 500 and a redirect each give one `trace_export_failed` warning. With a one-second timeout, each ends within two seconds (US4-AS5). A timeout of 10**10 seconds still exports normally
- [X] T021 [US4] GREEN: implement the OTLP exporter in `infrastructure/telemetry/traces.py`, as described in `plan.md`, "Tracing" (REQ-010). An export that is given up on writes nothing afterwards and does not keep the process running
- [X] T022 [US4] RED: test in `tests/unit/test_cli.py` that every command gives exactly one console span, named after it, on one line, with the run id and outcome from its log lines (US4-AS1). The span status is `OK` for `ok` and `ERROR` for `failed` and `not_implemented`. A failing command's span has `error_type` and no message. The default `none` writes no span and opens no connection (US4-AS2). With `otlp` and a closed port, `health` still prints `ok`, exits 0 and ends with `command_finished` (US4-AS5). With a receiver that never answers, `duration_ms` does not include the wait, the process ends in time and writes nothing after `command_finished`. Ctrl+C during the wait gives 130, and `command_finished` is still written. Arguments of a stub are not in the span (US3-AS3). In a subprocess, `health` with `OTEL_PYTHON_CONTEXT=nonsense` prints no stack trace (REQ-007)
- [X] T023 [US4] GREEN: open and end the span in `interfaces/cli/main.py`, through `interfaces/composition.py` (REQ-008; data-model.md `Span.status`). Stop the clock for `duration_ms` before the span ends. `silence()` stays the first step, because an error before it would print its text

**Checkpoint**: spans follow the same rules as log lines

---

## Phase 7: Polish

- [X] T024 Update the documentation (REQ-012; verify: the README's commands work as described, and brd/08 matches the spec):
  - `docs/brd/08-configuration.md`: the tracing settings, the field table and the rule that `allowed_fields` can only narrow it
  - `README.md`: the stubs, where logs go, how to hide them and how to turn on tracing. Correct what `health` prints
  - `config/README.md`: `error_location`, the tracing settings and the rule for `allowed_fields`
  - `docs/architecture/context.md`: `infrastructure/telemetry/`
  - `docs/phases/phase-01-foundation.md`: open question 2 resolved for the trace exporter, still open for `database.yaml`
- [X] T025 Run every check listed in `CLAUDE.md`, then `quickstart.md` in a temporary copy of the repository without `.venv`, `.env` and `config/local/` (verify: every step gives its expected result). Run `uv run --offline pytest` once with the network turned off, for example in a container with `--network none`, or report it as not run (SC-007). Remind the maintainer to run the README's secret scan after committing and before pushing

---

## Phase 8: Review fixes

**Goal**: fix the findings of the review of the whole slice. The numbers in square brackets are its findings.

- [X] T034 [US2] RED: test in `tests/unit/test_cli.py`, in subprocesses, that `health` and `config show` with a closed standard output pipe exit 1, print the plain error line and no stack trace, log `unexpected_error` and the outcome `failed`, and write nothing after `command_finished` (US2-AS4, REQ-007) [1]
- [X] T035 [US2] GREEN: flush standard output as part of the command in `interfaces/cli/main.py`, following step 5 in `plan.md`, "Steps of a command" [1]
- [X] T036 [US4] RED: test in `tests/unit/test_traces.py` that a status code that is not a real `StatusCode`, with the fake token as its `name`, does not appear in a console span and does not stop an `otlp` export (REQ-009) [2]. Also test that endpoints without a port or a path use the default port and `/`, without contacting another machine. The code for this is already right, so show that the test can fail by breaking it briefly [3]
- [X] T037 [US4] GREEN: check the type of the status code in `infrastructure/telemetry/traces.py`, as for the kind [2]
- [X] T038 Correct "Log fields" in `docs/brd/08-configuration.md`: the settings hash and version are on the first log line of a command, and in its span (verify: it matches data-model.md "Span") [4]. Then run every check listed in `CLAUDE.md` (verify: all pass)

**Checkpoint**: the whole slice is ready to ship

---

## Dependencies & Execution Order

- Phases run in order, with T026 to T031 at the end of Phase 3, and T032 and T033 at the end of Phase 5. US2 needs the log handler from US1. US3 and US4 need the command steps from US2, but not each other.
- Finish each RED and GREEN pair before starting the next. Where a RED task lists several behaviours, add them one test at a time, each with its code. If a test passes at once, show that it can fail by breaking the code briefly.
- **Parallel**: T018 to T021 use their own files, so they can run beside US2 and US3 once T031 is done. No task is marked [P], because the rest share files.
- **Smallest useful part**: Phases 1 to 4 give safe logs for the existing commands. All phases ship in one pull request.
- **Building in parts**: T001 to T011 and T026 to T031, then T012 to T017, then T032, T033 and T018 to T025, with a review after each.

## Coverage

| Scenario or requirement | Test task or verification | Code task |
| --- | --- | --- |
| US1-AS1, US1-AS2, US1-AS4 (REQ-003, REQ-004) | T006, T008, T026, T030, T032 | T007, T009, T027, T031 |
| US1-AS3 (REQ-004, REQ-007) | T008, T014 | T009, T015 |
| US1-AS5 (REQ-005) | T004 | T005 |
| US1-AS6 (REQ-003, REQ-005) | T004, T008, T012 | T005, T009, T013 |
| US2-AS1, US2-AS2, US2-AS4, US2-AS5, US2-AS6 (REQ-002) | T012, T034 | T009, T013, T035 |
| US2-AS3 (REQ-006) | T012 | T013 |
| US3-AS1, US3-AS2, US3-AS4 (REQ-001) | T016 | T017 |
| US3-AS3 (REQ-001, REQ-004) | T016, T022 | T017, T023 |
| US4-AS1, US4-AS2 (REQ-008) | T022 | T019, T023 |
| US4-AS3 (REQ-010, REQ-011) | T020 | T021 |
| US4-AS4 (REQ-009) | T018, T020, T036 | T019, T021, T037 |
| US4-AS5 (REQ-010) | T020, T022 | T021, T023 |
| US4-AS6 (REQ-010) | T018, T020 | T019, T021 |
| REQ-012 | verify: T024 | T024 |
| OpenTelemetry only outside `domain` and `application` (ADR-0001) | T002 | T003 |
| Edge case: settings that do not load | T010, T012 | T011, T013 |
| Edge case: wrong usage | T012, T016 | T013, T017 |
| Edge case: output that cannot be written | T034 | T035 |
| Edge cases: unexpected error, Ctrl+C | T014, T022, T032 | T015, T023, T033 |
| Edge case: errors outside the normal flow, warnings | T010, T028, T032 | T011, T029 |
| Edge cases: a log call that fails, line breaks | T008 | T009 |
