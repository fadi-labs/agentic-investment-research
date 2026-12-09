# Tasks: Replay clients and frozen clock

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/007-replay-frozen-clock/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/recording-format.md](contracts/recording-format.md), [contracts/ports.md](contracts/ports.md), [quickstart.md](quickstart.md)

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Pure configuration with no behaviour of its own may use a named verification command instead.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: The user story this task belongs to; only in user story phases
- **TEST-FIRST**: High-risk behaviour, as listed in the constitution, principle II. Here: the network guard, and keeping credentials and request content out of recordings and error messages
- `US1-AS2` means User Story 1, acceptance scenario 2

Short paths: `application/` and `infrastructure/` are under `src/agentic_investment_research/`. "The format contract" is `contracts/recording-format.md`, and "the ports contract" is `contracts/ports.md`. "Fixtures" means `tests/fixtures/synthetic/recordings/`, with `providers/` and `models/` folders. "Planted network targets" are `192.0.2.1:443` and `example.invalid`, always with a 1-second timeout (research.md R9).

---

## Phase 1: Setup

None. No new dependency, setting or configuration file.

---

## Phase 2: Foundational

**Purpose**: the ports and the recording loader, which the replay stories (US1, US2, US3, US6) all need. US4 and US5 do not depend on this phase.

- [X] T001 Add `application/transport.py` with `JsonValue`, `ProviderRequest`, `ModelRequest`, `Response`, `TransportTimeout` (a `TimeoutError`), `ProviderTransport` and `ModelTransport`, exactly as in the ports contract. Frozen dataclasses and protocols only, no I/O (REQ-001, research.md R2) (verify: `uv run mypy src` and `uv run lint-imports` pass)
- [X] T002 Implement `load(folder, kind)` in `infrastructure/replay/recordings.py`, with `RecordingError` and `ReplayError` in `infrastructure/replay/__init__.py` (ports contract). It reads every file under the folder, sub-folders included, and returns a map from canonical request text to recording (data-model.md `Recording.format`, `Recording.kind`, `Recording.request`, `Recording.responses`, `Recording.Source file`; `RecordedResponse`). Canonical form and fingerprint as in the format contract, "Matching". Leave the `synthetic` and credential checks to T013, but accept and require the key. In `tests/unit/test_recordings.py`, writing files to `tmp_path`, test each row of the format contract's "Refused when loading" table except the `synthetic` and credential rows, each message naming the file:
  - Invalid JSON, wrong `format`, wrong `kind`, an unknown key at each level, a wrongly typed key, empty `responses`, `body` and `json` together or neither, `timeout` with another key, a status outside 100 to 599, a non-`.json` file
  - Two files with the same request after key reordering are refused, naming both
  - One bad file among good ones refuses the whole folder (all or nothing)
  - An empty folder loads as no recordings
  - Canonical form: key and parameter order do not matter; `1`, `1.0` and `true` differ; list order matters; defaults (`parameters` `{}`, `body` `null`) give the same form as written-out defaults (US1-AS3, REQ-003)
  - The fingerprint is 12 lowercase hex digits and stable for the same request

**Checkpoint**: all tests pass

---

## Phase 3: User Story 1 - Replay a recorded response (Priority: P1)

**Goal**: both replay clients return the recorded response for a matching request.

**Independent Test**: `uv run pytest tests/unit/test_replay.py -k "replays or sequence or received"`.

- [X] T003 [US1] Implement `ReplayProviderTransport` and `ReplayModelTransport` in `infrastructure/replay/clients.py`, exported from `infrastructure/replay/__init__.py` (ports contract; plan.md "Replay flow"; data-model.md "Replay state, per client"). Sequences keep one position per recording behind a lock. `received` returns every request, in order, including failed ones. Add these fixtures: `providers/twelvedata-time-series.json` (the format contract's first example) and `models/research-success.json` (a made-up `completed` Responses body). In `tests/unit/test_replay.py`, test:
  - The provider fixture returns its status, headers and body unchanged; a `json` body comes back as compact JSON text (US1-AS1)
  - The model fixture returns its response unchanged (US1-AS2)
  - Reordered parameters and reordered JSON keys match (US1-AS3)
  - The same request twice gets the same single response (US1-AS4)
  - A three-response sequence written to `tmp_path` comes back in order (US1-AS5)
  - `received` lists every request in order, including one with no recording (US1-AS7, REQ-006)
  - Each client satisfies its protocol (a mypy-checked assignment to `ProviderTransport` and `ModelTransport`)
  - A model recording in the provider client's folder is refused, and the other way round
- [X] T004 [P] [US1] Write `docs/architecture/recordings.md` from the format contract, as the maintained copy (REQ-002). Add a test in `tests/unit/test_recordings.py` that extracts every `json` code block from that file, writes each to `tmp_path`, and loads it with the loader for its `kind`, so the documented provider and model examples follow the one format the code reads (US1-AS6)

**Checkpoint**: User Story 1 works on its own and all tests pass

---

## Phase 4: User Story 2 - A missing recording fails, never the network (Priority: P1)

**Goal**: a request with no recording, or past its sequence, fails at once with an error that holds no content.

**Independent Test**: `uv run pytest tests/unit/test_replay.py -k "no_recording or used_up"`.

- [X] T005 [US2] TEST-FIRST: raise `NoRecording` and `RecordingUsedUp` in `infrastructure/replay/clients.py`, with the messages in the format contract, "Errors when replaying" (REQ-004). Neither error is an `OSError` or `TimeoutError` (ports contract). In `tests/unit/test_replay.py`, test:
  - A provider request with no recording gives `no recording for <provider> <method> <path> (request <fingerprint>)`, and a model request gives the deployment form (US2-AS1)
  - No socket event happens during the failing call, checked with an audit hook the test installs for the call's duration (US2-AS1)
  - A sequence of two used three times: the third call raises `RecordingUsedUp` naming the file (US2-AS2)
  - A request that differs from a fixture only in one parameter value gets `NoRecording` (US2-AS3)
  - With a distinctive marker string in a parameter value, the request body and the model prompt, neither error's text nor its `repr` contains the marker (US2-AS4)

**Checkpoint**: User Stories 1 and 2 work and all tests pass

---

## Phase 5: User Story 3 - Recorded failures replay too (Priority: P1)

**Goal**: errors, timeouts, guardrail blocks and filtered outputs replay like any response.

**Independent Test**: `uv run pytest tests/unit/test_replay.py -k "failure or timeout or guardrail or filtered"`.

- [X] T006 [US3] Add the failure fixtures and the timeout handling in `infrastructure/replay/clients.py` (REQ-005, REQ-011; research.md R12). Fixtures: `providers/eodhd-server-error.json` (HTTP 500), `providers/twelvedata-rate-limited.json` (HTTP 429), `providers/frankfurter-timeout.json`, `models/guardrail-block.json` (HTTP 400, `error.code` `content_filter`), `models/filtered-output.json` (HTTP 200, `status` `incomplete`, `incomplete_details.reason` `content_filter`), `models/timeout.json`, and `models/timeout-then-success.json` (the format contract's second example). All content is made up. In `tests/unit/test_replay.py`, test:
  - HTTP 500 and HTTP 429 come back with their status and body (US3-AS1)
  - A recorded timeout raises `TransportTimeout`, for a provider and for a model, in under 1 second each, with the message in the format contract (US3-AS2, SC-003)
  - The guardrail block comes back as HTTP 400 with its body unchanged (US3-AS3)
  - The filtered output comes back as an ordinary HTTP 200 response (US3-AS4)
  - Timeout then success: the first call times out, the second succeeds, and a third raises `RecordingUsedUp` (US3-AS5)

**Checkpoint**: User Stories 1 to 3 work and all tests pass

---

## Phase 6: User Story 4 - Time comes from a clock the code is given (Priority: P1)

**Goal**: a real and a frozen clock, and a check that forbids reading the time any other way.

**Independent Test**: `uv run pytest tests/unit/test_clock.py tests/unit/test_clock_reads.py`.

- [X] T007 [P] [US4] Add the `Clock` protocol and `local_date(clock, zone)` in `application/clock.py`, and `SystemClock` and `FrozenClock` in `infrastructure/clock.py`, as in the ports contract and data-model.md `Clock` (REQ-007, research.md R10). In `tests/unit/test_clock.py`, using `ZoneInfo("Europe/Copenhagen")` as a test value, test:
  - `SystemClock.now()` is aware, in UTC, and between two readings of the real time taken around it (US4-AS1)
  - Frozen at 2026-06-15 14:00 UTC, two readings with real time between are equal (US4-AS2)
  - Advance by 2 days 3 hours, then `set` to another aware time (US4-AS3)
  - 2026-03-29 00:30 UTC plus 1 hour reads 01:30 UTC, 03:30 local with offset +02:00 (US4-AS4)
  - 2026-10-25 00:30 UTC plus 1 hour reads 01:30 UTC, 02:30 local with offset +01:00, and differs from the starting instant (US4-AS5)
  - `local_date` at 2026-12-09 23:30 UTC is 2026-12-10 (US4-AS6)
  - A naive time is refused by the constructor and `set`; a negative `advance` is refused; zero changes nothing (US4-AS7)
  - 2026-03-29 02:30 Copenhagen is refused as non-existent; 2026-10-25 02:30 is accepted with `fold=0` as 00:30 UTC and `fold=1` as 01:30 UTC (Edge Cases)
  - `now()` returns `tzinfo=UTC` when set with a Copenhagen time
- [X] T008 [P] [US4] Add the direct clock-read check in `tests/unit/test_clock_reads.py`, following research.md R11 (REQ-008). It parses every module in `domain`, `application`, `agents` and `orchestration`, follows `datetime` and `time` imports and aliases, and reports `file: line` per read. Test:
  - The real package has no reads (US4-AS8)
  - In a copy of the package in `tmp_path`, one planted read per layer is reported with its file and line, using `datetime.now(UTC)`, `date.today()`, `import datetime as dt; dt.datetime.now(dt.UTC)` and `from time import time` (US4-AS8, SC-004)
  - `clock.now()`, `time.monotonic()` and `time.perf_counter()` are not reported

**Checkpoint**: User Story 4 works on its own and all tests pass

---

## Phase 7: User Story 5 - Tests cannot reach the network (Priority: P1)

**Goal**: every test, and every Python child it starts, fails on an external connection, even when the error is caught.

**Independent Test**: `uv run pytest tests/unit/test_network_guard.py`, then the whole suite.

- [X] T009 [US5] TEST-FIRST: implement the guard core in `tests/network_guard/__init__.py`: `is_local`, `install(report)`, `attempts()` and `ExternalConnectionError`, as an audit hook on the events in research.md R6, with the failure message in the ports contract, "Network guard" (REQ-009). In `tests/unit/test_network_guard.py`, test `is_local` for: a Unix socket path, `None`, `localhost`, `127.0.0.1`, `127.1.2.3`, `::1`, `::ffff:127.0.0.1` (all local); `0.0.0.0`, an empty host, `192.0.2.1`, `example.invalid` and the machine's own name (all external). Test that with the guard installed in the test process, a connection to `192.0.2.1:443` raises `ExternalConnectionError` and is listed in `attempts()`
- [X] T010 [US5] TEST-FIRST: implement the pytest plugin in `tests/network_guard/plugin.py` and register it from `tests/conftest.py`: install the guard at `pytest_configure` in every process, and fail the setup, call or teardown phase that added attempts (plan.md "Guard flow", steps 1, 3 and 4; research.md R7). In `tests/unit/test_network_guard.py`, write planted test files to `tmp_path` and run them in a child pytest with `-p tests.network_guard.plugin`, once in one process and once with `-n 2` (research.md R9). Check per planted test:
  - A test that does nothing with the network passes, with the guard active without asking (US5-AS1)
  - Connecting to a planted network target fails, naming host and port (US5-AS2)
  - Looking up `example.invalid` fails the same way (US5-AS3)
  - Either of the above with the error caught and ignored still fails (US5-AS4)
  - Connecting to a listener on `127.0.0.1` and on `localhost` passes (US5-AS5)
  - An attempt made in a fixture fails that test's setup
- [X] T011 [US5] TEST-FIRST: implement `tests/network_guard/child/sitecustomize.py` (the only file in its folder) and the `PYTHONPATH` and `NETWORK_GUARD_REPORT` setup in the plugin (plan.md "Guard flow", step 2; research.md R8). Extend the planted tests of T010: a test whose Python child process connects to a planted network target, with the error caught in the child, fails and names host and port (US5-AS6). A child that connects only to `127.0.0.1` passes
- [X] T012 [US5] Run the whole suite with the guard (US5-AS7, SC-005). If a test reaches the network, stop and report it to the maintainer instead of allowing its address (verify: `uv run pytest -n auto` and `uv run pytest tests/unit tests/integration -p no:xdist` both pass, with Docker running)

**Checkpoint**: User Story 5 works and the whole suite passes with the guard on

---

## Phase 8: User Story 6 - Recordings are synthetic and kept with the test fixtures (Priority: P1)

**Goal**: only marked, credential-free, made-up recordings are accepted, and they all live in the fixtures.

**Independent Test**: `uv run pytest tests/unit/test_recordings.py -k "synthetic or credential or fixtures"`.

- [X] T013 [US6] TEST-FIRST: in `infrastructure/replay/recordings.py`, refuse a recording whose `synthetic` is missing or not `true`, and one with a credential field name anywhere in its request or responses, as in research.md R13 and the format contract's refusal table (REQ-010; data-model.md `Recording.synthetic`, `Recording.request`). In `tests/unit/test_recordings.py`, test: `synthetic` missing, `false` and `"true"` are refused naming the file (US6-AS2); each listed name, in a header, a parameter, a model request's `json` and a response's `json`, with `-`, `_` and mixed case, is refused with `credentials must not be recorded` (US6-AS3, US6-AS4); a harmless key such as `tokens_used` is accepted
- [X] T014 [P] [US6] Add the fixture checks in `tests/unit/test_recordings.py` (REQ-010, SC-006): every file under the fixtures loads with its folder's client kind; no fixture contains any value from `tests/secrets.py` (US6-AS4); no `.json` file under `tests/` or `src/` outside the fixtures has the top-level keys `format`, `kind` and `responses` (US6-AS1); every fixture has `"synthetic": true` (US6-AS1)

**Checkpoint**: all user stories work and all tests pass

---

## Phase 9: Polish

- [X] T015 Update `docs/architecture/test-strategy.md`: a paragraph on the network guard (what is local, that a caught error still fails, child processes, the limits in research.md R6 and R8), a link to `recordings.md`, and the replay clients and frozen clock as introduced in Phase 1 (REQ-012)
- [X] T016 Run every check listed in `CLAUDE.md` (verify: all pass)
- [X] T017 Run the [quickstart.md](quickstart.md) validation, steps 2 to 5

---

## Dependencies & Execution Order

- T001 and T002 come before US1, US2, US3 and US6. US2 and US3 extend T003's client. US6's T013 extends T002's loader.
- US4 (T007, T008) and US5 (T009 to T012) depend on nothing in this slice. They can be done first or in parallel with the replay work.
- Doing US5 early is safest: every later test then runs under the guard. T012 must come after all other test tasks except T013 and T014, and be repeated in T016.
- Within a story, finish each task, with its tests passing, before starting the next.

**Parallel examples**

- After T002: T004 alongside T003.
- Any time: T007 and T008 alongside the replay tasks; T009 to T011 in sequence alongside both.
- After T013: T014 alongside T015.

## Implementation strategy

1. MVP: T001 to T003, so a recording can be replayed.
2. Then the safety parts: T005, then T009 to T012 (the guard), then T013.
3. Then the rest: T006, T007, T008, T004, T014, and Polish.

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1, US1-AS2, US1-AS4, US1-AS5 (REQ-001) | T003 | tests/unit/test_replay.py |
| US1-AS3 (REQ-003) | T002, T003 | tests/unit/test_recordings.py, tests/unit/test_replay.py |
| US1-AS6 (REQ-002) | T004 | tests/unit/test_recordings.py (documented examples load) |
| US1-AS7 (REQ-006) | T003 | tests/unit/test_replay.py |
| US2-AS1 to US2-AS4 (REQ-004) | T005 | tests/unit/test_replay.py |
| US3-AS1 to US3-AS5 (REQ-005, REQ-011) | T006 | tests/unit/test_replay.py |
| US4-AS1 to US4-AS7 (REQ-007) | T007 | tests/unit/test_clock.py |
| US4-AS8 (REQ-008) | T008 | tests/unit/test_clock_reads.py |
| US5-AS1 to US5-AS5 (REQ-009) | T009, T010 | tests/unit/test_network_guard.py |
| US5-AS6 (REQ-009) | T011 | tests/unit/test_network_guard.py |
| US5-AS7 (REQ-009) | T012 | verify: the whole suite passes with the guard on |
| US6-AS1 (REQ-010) | T014 | tests/unit/test_recordings.py |
| US6-AS2, US6-AS3 (REQ-010) | T013 | tests/unit/test_recordings.py |
| US6-AS4 (REQ-010) | T013, T014 | tests/unit/test_recordings.py |
| Edge cases: malformed, duplicate, empty set | T002 | tests/unit/test_recordings.py |
| Edge cases: non-existent and ambiguous local time, advancing by zero | T007 | tests/unit/test_clock.py |
| Edge cases: elapsed time, `localhost` lookup | T008, T009 | tests/unit/test_clock_reads.py, tests/unit/test_network_guard.py |
| REQ-001 ports | T001 | verify: `uv run mypy src` and `uv run lint-imports` pass |
| REQ-002 documented format | T004, T015 | docs/architecture/recordings.md, test-strategy.md link |
| REQ-012 | T015; phase file status per the workflow | docs/architecture/test-strategy.md |
| SC-001 to SC-006 | T003, T005, T006, T007, T008, T010 to T014 | as above |
