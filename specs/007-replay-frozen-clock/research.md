# Research: Replay clients and frozen clock

Decisions behind [plan.md](plan.md). Each one gives the decision, why, and what else was considered.

## R1. Where the parts live

**Decision**: the interfaces (ports) are in `application`: `application/transport.py` for requests, responses and the two transport protocols, and `application/clock.py` for the `Clock` protocol and `local_date`. The replay clients, the recording loader and both clocks are in `infrastructure`: `infrastructure/replay/` and `infrastructure/clock.py`. The network guard is test code in `tests/network_guard/`.

**Rationale**: the replay clients read files and stand in for a network client, which is adapter work (`architecture/context.md`). Phases 2 and 3 put the real clients in `infrastructure/market_data/` and `infrastructure/models/` behind the same ports, and `composition.py` picks real or replay for the `demo` profile (Phase 5). `SystemClock` reads the computer's clock, which the new check forbids in `application`, so it lives in `infrastructure` with `FrozenClock`. The demo profile may need the frozen clock at run time, so it ships with the app too. The guard is only for tests and must not ship.

**Alternatives**: everything in `application` (rejected: reading files and the real clock are adapter work, and it would need an exception in the clock check); the replay clients in `tests/` (rejected by the phase file's assumption: the demo profile needs them).

## R2. The smallest port that serves the scenarios

**Decision**: both transports take a request and return a `Response` (status, headers, body text), or raise `TransportTimeout`. A `ProviderRequest` is a provider name, method, path, query parameters and an optional body. A `ModelRequest` is a deployment name and a Responses API request body as JSON. Neither has a field for credentials or headers: the real transports add them (Phases 2 and 3).

**Rationale**: returning what the service sent, unparsed, lets Phase 2 contract tests and Phase 3 replay evaluations run the real parsing code on recorded bytes (test strategy, contract layer). Leaving credentials out of the request type means they can never be recorded or matched on (US6.3), without a scrubbing step. An HTTP error status is a normal response, so the caller handles it as it would a live one (US3.1, US3.3).

**Alternatives**: parsed results per provider operation (rejected: it would fix the Phase 2 port shapes now and skip the parsing code under test); recording at the HTTP-library level with a cassette tool such as VCR.py (rejected: it ties tests to one HTTP library, records headers that can hold keys, and adds a dependency for little gain).

## R3. Recording file format

**Decision**: one JSON file per recording, UTF-8, under a folder that a replay client loads in full (sub-folders included). Contract: [contracts/recording-format.md](contracts/recording-format.md). The top level has `format` (1), `synthetic` (`true`), `kind` (`provider` or `model`), an optional `description`, `request` and `responses` (a list). A response gives `status`, optional `headers`, and either `body` (text, served as is) or `json` (served as compact JSON text), or is `{"timeout": true}`.

**Rationale**: JSON parses without type guessing. YAML would turn `2026-01-01` into a date or `on` into `true`, which would make matching depend on the parser. The Responses format is JSON, so model recordings read naturally. `json` saves escaping a JSON body inside a string. Strict loading (unknown keys, other file types and wrong kinds refused) catches typos that would otherwise show up as a puzzling "no recording".

**Alternatives**: YAML (rejected, see above); one file holding many recordings (rejected: harder to review, and duplicates are harder to report by file).

## R4. Matching a request

**Decision**: a request becomes canonical JSON text: sorted keys, no spaces, non-ASCII kept, JSON number types kept. Two requests match when their canonical texts are equal. The fingerprint in errors is the first 12 hex digits of its SHA-256. Recordings with the same canonical request are refused when loaded, naming both files.

**Rationale**: sorted keys make parameter and key order irrelevant (US1.3). Comparing text rather than Python values keeps `1`, `1.0` and `true` distinct, so "every part equal" means that. List order still matters, as it does in a prompt. The fingerprint lets an author find the request in a test's `received` list without the error carrying content (US2.4).

**Alternatives**: matching on a subset of fields chosen by the recording (rejected for now: a changed prompt would still replay an old answer, against the spec's assumption); Python equality (rejected: `True == 1`).

## R5. Sequences and repeated requests

**Decision**: a recording with one response answers every time. With more than one, each call takes the next, and a call after the last raises `RecordingUsedUp`. Each replay client has its own position per recording, guarded by a lock. A test that needs a fresh sequence creates a new client.

**Rationale**: US1.4, US1.5, US2.2 and US3.5. Bounded retries (principle VIII) need "timeout, then success". The lock costs nothing and keeps the order correct if a later phase calls in parallel.

## R6. Network guard: an audit hook, not monkeypatching

**Decision**: the guard is a Python audit hook (`sys.addaudithook`). It watches `socket.connect`, `socket.getaddrinfo`, `socket.gethostbyname`, `socket.gethostbyname_ex`, `socket.gethostbyaddr`, `socket.getnameinfo`, `socket.sendto` and `socket.sendmsg`. For an address that is not local it records the attempt and raises `ExternalConnectionError` (a `RuntimeError`), so the operation never happens.

Local means: a Unix socket address (a path); a host that is `None`, `localhost` or a loopback literal (`127.0.0.0/8`, `::1`, or an IPv4-mapped loopback). Everything else, including `0.0.0.0`, the machine's own name and an empty host, is external.

**Rationale**: an audit hook cannot be removed or replaced by the code under test. Existing tests replace `socket.getaddrinfo` themselves (`test_cli.py`), which would silently undo a monkeypatched guard. Audit events fire inside the C socket module, so `http.client`, `urllib`, OpenTelemetry's exporter and the Docker SDK all pass through it. Checked on this machine with Python 3.13.18: `socket.create_connection(("192.0.2.1", 443))` and `getaddrinfo("example.invalid", 80)` are both stopped before anything is sent.

**Known limits** (spec Assumptions):

- `sock.connect(("name", port))` with a host name resolves the name in C before the `socket.connect` event fires. The connection is still stopped, but one name lookup may leave the machine. Libraries use `create_connection`, which raises `getaddrinfo` first.
- Compiled libraries that open their own sockets, such as libpq under psycopg, are not seen.
- Windows named pipes (Docker Desktop) are not sockets and are not seen. They are local anyway.

**Alternatives**: `pytest-socket` (rejected: it patches `socket.socket`, so tests that replace socket functions defeat it, it does not reach child processes, and it adds a dependency for about 60 lines); a firewall or network namespace in CI (rejected: not available the same way on Windows, and it would not name the test).

## R7. Failing the test even when the error is caught

**Decision**: every blocked attempt is also written down. In the test process it goes into a list. In a child process it goes as one line to a report file (R8). A pytest plugin wraps each test's setup, call and teardown. If new attempts appeared during a phase, it fails that phase with a message naming each host and port.

**Rationale**: US5.4. Code such as the trace exporter catches every error and only logs `trace_export_failed`, so the raised error alone would not fail the test.

**Alternatives**: raising a `BaseException` subclass that `except Exception` does not catch (rejected: it can kill background threads in ways that hide the cause, and it still misses `except BaseException`, as in `telemetry/logs.py`).

## R8. Reaching child processes

**Decision**: when pytest starts, in the main process and in each xdist worker, the plugin puts `tests/network_guard/child/` first on `PYTHONPATH` and sets `NETWORK_GUARD_REPORT` to a report file of its own in a temporary folder. That folder holds only `sitecustomize.py`. Python imports it at start-up, and it loads the guard module by file path and installs the hook with that report file. Nested children inherit both variables.

**Rationale**: about a dozen places in the tests start `sys.executable` (the app, the database step, nested pytest runs). They all copy `os.environ`, so nothing has to change in them, and later tests are covered without remembering a helper. Checked: a `sitecustomize.py` on `PYTHONPATH` runs in the project's virtual environment, which has none of its own. The variable names do not start with `AIR_`, so the settings loader ignores them.

**Not covered**: `test_checks.py` replaces `PYTHONPATH` for its linter runs on planted code, and Python started with `-I` or `-S`. Neither applies to app code. Docker and the image build are not Python processes.

**Alternatives**: changing the shared `run_process` helper only (rejected: misses most child processes); a `.pth` file in the virtual environment (rejected: it would apply outside tests too and is not in the repository).

## R9. Proving the guard

**Decision**: `tests/unit/test_network_guard.py` writes planted test files to a temporary folder and runs them in a child pytest with the guard plugin. It runs once in one process and once with `-n 2`, and checks the outcome per planted test. The planted tests connect to `192.0.2.1:443` (TEST-NET-1, never routed) with a 1-second timeout, look up `example.invalid`, do either with the error caught, do it from a child Python process, and connect to a local listener on `127.0.0.1` and `localhost`. The existing suite passing with the guard on proves US5.7 and SC-005's last part.

**Rationale**: a guard that fails tests can only be tested by running tests. The targets send nothing anywhere, even if the guard were broken.

## R10. Clock design and time zones

**Decision**: `Clock` is a protocol with one method, `now() -> datetime`, which returns an aware time in UTC. `local_date(clock, zone)` in `application/clock.py` gives the date in a `ZoneInfo`. `SystemClock.now()` returns `datetime.now(UTC)`. `FrozenClock(at)` stores `at` converted to UTC, and has `set(at)` and `advance(by)`. Both refuse a naive time. `advance` refuses a negative `timedelta`. Arithmetic is in UTC, so advancing by one hour is always 3,600 seconds, across both daylight-saving changes (US4.4, US4.5).

A local time that does not exist is refused: one whose `ZoneInfo` round trip (to UTC and back) gives a different wall time, such as 2026-03-29 02:30 in Europe/Copenhagen. An ambiguous one (2026-10-25 02:30) is accepted, and its `fold` decides which occurrence, as in Python (`fold=0` is the earlier, UTC+2).

**Rationale**: UTC storage removes Python's wall-clock arithmetic on aware datetimes, which keeps the wall time across a change instead of the elapsed time. The timezone comes from the caller (`markets.timezone`), so nothing is hard-coded (principle IV).

**Alternatives**: `freezegun` or `time-machine` (rejected: they patch the clock for every library, including log timestamps and timeouts, which the spec keeps on real time, and they hide direct reads instead of forbidding them); a `today()` method on the protocol (rejected: each clock would repeat it).

## R11. Checking for direct clock reads

**Decision**: `tests/unit/test_clock_reads.py` parses every module in `domain`, `application`, `agents` and `orchestration` with `ast`, follows the imports of `datetime` and `time` (including aliases and `from` imports), and reports `file: line` for:

- `now`, `utcnow` or `today` on the `datetime` or `date` class, however imported;
- `time.time`, `time.time_ns`, `time.localtime`, `time.gmtime`, `time.ctime`, `time.asctime` and `time.strftime`, referenced or imported by name.

`time.monotonic`, `time.perf_counter` and `time.sleep` stay allowed (elapsed time). It runs on the real package and on a copy with one planted read per layer.

**Rationale**: a call on a `Clock` object is also named `now`, so matching the attribute name alone would flag the correct use. Following imports keeps it precise. This is the same kind of AST check as `test_hard_coded_values.py`.

**Alternatives**: a ruff rule (rejected: `DTZ` forbids naive calls, not aware ones, and ruff has no rule for "any current-time read"); import-linter (rejected: it cannot forbid one function of a module it must allow).

## R12. Guardrail block and filtered output in the Responses format

**Decision**: the synthetic guardrail block is HTTP 400 with `{"error": {"code": "content_filter", ...}}`, as ADR-0012 says. The synthetic filtered output is HTTP 200 with `"status": "incomplete"` and `"incomplete_details": {"reason": "content_filter"}`. That is the Responses format's form of ADR-0012's `finish_reason: content_filter`, which is the Chat Completions name.

**Rationale**: the replay clients do not read either body, so this slice depends on neither shape. ADR-0014 requires the Responses format for recordings.

**Follow-up for Phase 3**: check both shapes against a live Foundry call before the model client relies on them, and correct ADR-0012's wording if needed.

## R13. Credential checks on recordings

**Decision**: the loader refuses a recording in which any object key, header name or parameter name, ignoring case, `-` and `_`, is one of: `authorization`, `apikey`, `xapikey`, `apitoken`, `token`, `accesstoken`, `password`, `secret`, `clientsecret`, `certificate`, `ocpapimsubscriptionkey`, `cookie`, `setcookie`. A unit test also searches every fixture recording for each value in `tests/secrets.py`. gitleaks already scans the repository.

**Rationale**: US6.3 and US6.4. The loader ships with the app and cannot know the test's fake secrets, so that part is a test.
