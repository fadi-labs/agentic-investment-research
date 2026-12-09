# Feature Specification: Replay clients and frozen clock

**Feature Branch**: `feat/spec-007-replay-frozen-clock`

**Created**: 2026-12-09

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 1, slice 7 in `docs/phases/phase-01-foundation.md` | **BRD**: NFR-050, NFR-054 (prepares), FR-082 (prepares) | **ADRs**: ADR-0010, ADR-0012, ADR-0014

**Input**: User description: "Phase 1, slice 7 "Replay clients and frozen clock" from docs/phases/phase-01-foundation.md. Add replay clients that serve recorded provider and model responses, including recorded failures, an injectable clock with a frozen version, and a guard that fails any test that opens an external network connection. Use synthetic recordings only. Cover the slice's acceptance criteria and respect its non-goals. Refs: NFR-050, NFR-054, ADR-0010."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first. Here that is the network guard, which keeps CI free of paid and external calls, and keeping credentials and request content out of recordings and error messages. Pure configuration may use a named verification command instead.

## User Scenarios & Testing *(mandatory)*

The user is the maintainer writing tests now and in later phases. Terms used below:

- A **provider** is a market-data, FX, filings, announcements or news source (brd/05). A **model** is a Foundry deployment called through the Responses API (ADR-0014).
- A **recording** is a synthetic file that pairs one request with the response, or the sequence of responses, to give for it.
- A **replay client** answers requests from recordings instead of the network. There is one for providers and one for models.
- An **external connection** is a network connection, or a name lookup, to any address other than the local host (`localhost`, `127.0.0.0/8`, `::1`). Local sockets that are not network addresses, such as the Docker socket, are not external.

### User Story 1 - Replay a recorded response (Priority: P1)

A test, and later the demo profile, gives code a replay client in place of a real provider or model client. Each request gets the recorded response for it, exactly as the provider or model would have sent it, so later adapters parse the same bytes they parse in production.

**Why this priority**: NFR-050 and NFR-054 require tests on recorded responses without network. Phases 2, 3 and 5 build on it.

**Independent Test**: Load synthetic recordings for a provider and a model, send each recorded request and compare what comes back with the recording.

**Acceptance Scenarios**:

1. **Given** a provider recording, **When** the provider replay client receives its request, **Then** it returns the recorded status, headers and body unchanged.
2. **Given** a model recording in the Responses format, **When** the model replay client receives its request, **Then** it returns the recorded response unchanged.
3. **Given** a request whose parameters are the same as a recording's but in another order, **When** it is sent, **Then** it matches that recording.
4. **Given** the same request sent twice, **When** its recording holds one response, **Then** both calls get that response.
5. **Given** a recording that holds a sequence of responses, **When** its request is sent that many times, **Then** the responses come back in recorded order.
6. **Given** a provider recording and a model recording, **When** their files are compared, **Then** both follow the one documented recording format, which differs only in what the request and response contain.
7. **Given** a replay client that served requests, **When** a test asks for them, **Then** it gets every request received, in order, so it can check, for example, that no prompt contains a seeded account number (test strategy, end-to-end privacy assertions).

---

### User Story 2 - A missing recording fails, never the network (Priority: P1)

A request that no recording answers fails at once with a clear error, so a test can never pass, or cost money, by reaching a live service.

**Why this priority**: Phase AC 2. Silent fallback to the network would break NFR-050 and principle II.

**Independent Test**: Send a request with no recording while the network guard is active, and check the error and that no connection was attempted.

**Acceptance Scenarios**:

1. **Given** no recording for a request, **When** it is sent, **Then** the replay client fails with a "no recording" error that names the provider and operation, or the model deployment, and a short fingerprint of the request, and makes no connection.
2. **Given** a recording with a sequence of responses, **When** its request is sent once more than the sequence holds, **Then** the client fails with a "recording used up" error naming the recording.
3. **Given** a request that differs from a recording only in one parameter value, **When** it is sent, **Then** it gets the "no recording" error.
4. **Given** the error from Scenario 1, **When** it is read, **Then** it contains no request body, prompt text or credential.

---

### User Story 3 - Recorded failures replay too (Priority: P1)

Failures are recorded like any response, so later phases can test partial runs (FR-085, end-to-end scenario 4) and guardrail handling (FR-048, ADR-0012, scenario 6) without a live failure.

**Why this priority**: Phase AC 3. Failure paths are the ones least likely to be tested otherwise.

**Independent Test**: Replay each recorded failure kind and check what the caller receives.

**Acceptance Scenarios**:

1. **Given** a provider recording of an error, such as HTTP 500 or HTTP 429 with its body, **When** its request is sent, **Then** the caller gets that status and body as the provider would have sent them.
2. **Given** a recording of a timeout, for a provider or a model, **When** its request is sent, **Then** the caller gets a timeout failure at once, without waiting for any timeout to pass.
3. **Given** a model recording of a guardrail block (HTTP 400 with error code `content_filter`), **When** its request is sent, **Then** the caller gets that status and error body unchanged.
4. **Given** a model recording of a filtered output (ADR-0012's `finish_reason: content_filter`; in the Responses format, an incomplete response with reason `content_filter`), **When** its request is sent, **Then** it is returned as an ordinary recorded response.
5. **Given** a sequence of a timeout followed by a success, **When** the request is sent twice, **Then** the first call times out and the second succeeds, so a bounded retry can be tested (principle VIII).

---

### User Story 4 - Time comes from a clock the code is given (Priority: P1)

Application code never reads the computer's clock itself. It gets a clock: the real one in the app, a frozen one in tests, so "today" and "since the last run" are deterministic.

**Why this priority**: Phase AC 4. Trading-day logic, gaps between runs and track-record scoring (end-to-end scenarios 3 and 7) depend on it.

**Independent Test**: Drive the frozen clock through set and advance steps, including both 2026 daylight-saving changes in Europe/Copenhagen, and check each reading. Plant a direct clock read in each layer the rule covers and check that the build fails.

**Acceptance Scenarios**:

1. **Given** the real clock, **When** it is read, **Then** it returns the current time, timezone-aware, in UTC.
2. **Given** a frozen clock set to 2026-06-15 14:00 UTC, **When** it is read twice with real time passing between, **Then** both readings are 2026-06-15 14:00 UTC.
3. **Given** a frozen clock, **When** it is advanced by 2 days and 3 hours, **Then** the next reading is exactly that much later. **When** it is set to another aware time, **Then** it reads that time.
4. **Given** a frozen clock at 2026-03-29 00:30 UTC (01:30 in Copenhagen, UTC+1), **When** it is advanced by 1 hour, **Then** it reads 01:30 UTC, which is 03:30 in Copenhagen (UTC+2).
5. **Given** a frozen clock at 2026-10-25 00:30 UTC (02:30 in Copenhagen, UTC+2), **When** it is advanced by 1 hour, **Then** it reads 01:30 UTC, which is 02:30 in Copenhagen (UTC+1), a different instant with a different offset.
6. **Given** a frozen clock at 2026-12-09 23:30 UTC, **When** today's date in Europe/Copenhagen is asked for, **Then** it is 2026-12-10.
7. **Given** a time without a timezone, **When** a frozen clock is created or set with it, **Then** it is refused. **Given** a negative duration, **When** the clock is advanced by it, **Then** it is refused.
8. **Given** code in `domain`, `application`, `agents` or `orchestration` that reads the current date or time directly, **When** the checks run, **Then** they fail and name the file and line. The current code passes.

---

### User Story 5 - Tests cannot reach the network (Priority: P1)

Every test runs with a guard that fails it if it opens an external connection, even if the code under test catches the error. Connections to the local host, such as the test PostgreSQL, still work.

**Why this priority**: Phase AC 5. NFR-050 and principle II require CI without network calls, and this proves it instead of trusting it.

**Independent Test**: Run planted tests that connect out and that look up a public name, with and without catching the error, and a test that uses the local PostgreSQL. Run them in one process and in parallel workers.

**Acceptance Scenarios**:

1. **Given** any test, **When** it runs, **Then** the guard is active without the test asking for it.
2. **Given** a test that opens a connection to an external address, **When** it runs, **Then** it fails, and the failure names the host and port.
3. **Given** a test that looks up an external name, **When** it runs, **Then** it fails the same way.
4. **Given** code under test that catches the connection error and carries on (as trace export does with `trace_export_failed`), **When** the test runs, **Then** the test still fails.
5. **Given** a test that connects to the local PostgreSQL, a local trace receiver or the Docker socket, **When** it runs, **Then** the guard does not interfere.
6. **Given** a test that starts a Python child process, such as the app, that inherits the test's environment, **When** that process connects out, **Then** the test fails the same way.
7. **Given** the whole suite, run in one process and with parallel workers, **When** it runs with the guard, **Then** it passes, which shows that no existing test connects out.

---

### User Story 6 - Recordings are synthetic and kept with the test fixtures (Priority: P1)

All recordings are written by hand, contain no real portfolio data or credentials, and live in the test fixtures, so they can be committed and shared.

**Why this priority**: Phase AC 6, principle III and brd/09.

**Independent Test**: Load every recording in the fixtures and check its marker, its location and that it contains no credential.

**Acceptance Scenarios**:

1. **Given** the repository, **When** recordings are listed, **Then** all of them are under the synthetic test fixtures.
2. **Given** a recording without the statement that it is synthetic, **When** it is loaded, **Then** it is refused with a message naming the file.
3. **Given** the documented format, **When** it is read, **Then** neither a request nor a response holds a credential (API key, token, authorization header or certificate). Credentials are not part of what a request is matched on, so recordings work without them.
4. **Given** a recording that holds a field the format reserves for credentials, or a value from the test's fake secrets, **When** it is loaded or checked, **Then** it is refused.

### Edge Cases

- **Malformed recording**: a file that does not follow the format, or has an unknown format version, is refused when loaded, with a message naming the file and the problem. Loading never half-succeeds.
- **Two recordings for the same request**: refused when loaded, naming both files, because which one answers would be a guess.
- **Empty recording set**: allowed; every request then gets the "no recording" error.
- **Request content that is not text**, such as a compressed body: compared as given; recordings in this slice are text only.
- **Setting the frozen clock to a Copenhagen local time that does not exist** (02:30 on 2026-03-29): refused. A local time that occurs twice (02:30 on 2026-10-25) is accepted and means the occurrence its offset states.
- **Advancing by zero**: allowed, nothing changes.
- **A test that needs real time to pass**, such as a timeout test: unaffected, because elapsed-time measurement is not part of the clock rule (Assumptions).
- **Name lookup of `localhost`**: allowed, even if it resolves through the system resolver.
- **A connection by a compiled library outside Python**, such as the PostgreSQL client library: not seen by the guard (Assumptions). The database settings already limit where it connects.
- **Docker and image builds started by the stack tests**: not guarded. They download pinned build dependencies, which principle II allows.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (NFR-050, NFR-054, FR-082): A provider replay client and a model replay client MUST return the recorded response for a matching request, unchanged, as described in User Story 1. They MUST ship with the app, not only with the tests, because the demo profile will use them (FR-082).
- **REQ-002** (NFR-050, ADR-0014): Both MUST use one recording format, documented where later phases find it and linked from `docs/architecture/test-strategy.md`. The format MUST have a version, a synthetic marker, the request, and one response or a sequence of responses. Model responses MUST be in the Responses format.
- **REQ-003** (NFR-050): A request MUST match a recording only when every part of it, except credentials, is equal, with parameter order ignored. Two recordings for the same request MUST be refused when loaded.
- **REQ-004** (NFR-050): A request with no recording, or past the end of its sequence, MUST fail at once with the errors in User Story 2, and MUST NOT fall back to the network. The error MUST NOT contain request content or credentials.
- **REQ-005** (NFR-054, FR-048, ADR-0012): Recordings MUST be able to hold a provider error status with its body, a timeout for a provider or a model, a guardrail block (HTTP 400 `content_filter`) and a filtered output, and the replay clients MUST replay each as in User Story 3. A recorded timeout MUST NOT wait.
- **REQ-006** (NFR-054): Each replay client MUST keep the requests it received, in order, for tests to inspect.
- **REQ-007** (NFR-054): The app MUST have a clock that application code is given: a real clock returning the current time, timezone-aware in UTC, and a frozen clock that can be set and advanced and returns timezone-aware times, as in User Story 4. Both MUST ship with the app.
- **REQ-008** (NFR-054): A check MUST fail when code in `domain`, `application`, `agents` or `orchestration` reads the current date or time other than through a given clock. It MUST pass on the code and fail on a planted example.
- **REQ-009** (NFR-050): Every test MUST run with a network guard that fails the test on an external connection or name lookup, even if the error is caught, and names the host and port. Local host connections and local sockets MUST keep working. It MUST also cover Python child processes that inherit the test's environment, and parallel test workers.
- **REQ-010** (NFR-050, principle III): Recordings MUST be synthetic, carry the synthetic marker, live under the synthetic test fixtures, and contain no credentials. A recording without the marker, or with a credential field or a fake-secret value, MUST be refused.
- **REQ-011** (NFR-050): Synthetic recordings MUST cover, at least: a provider success, a provider error status, a provider timeout, a model success, a model guardrail block, a model filtered output, a model timeout, and a sequence (a timeout then a success). Their content is made up, not copied from a live response.
- **REQ-012** (supporting): `docs/architecture/test-strategy.md` MUST describe the network guard and link the recording format, and the phase file MUST mark the slice's progress as the workflow describes.

### Key Entities

- **Recording**: one synthetic request and the response, or sequence of responses, given for it. A response is a status with headers and body, or a timeout. Not stored in the database.
- **Clock**: the source of the current time. Real or frozen. Not stored.

## Non-goals *(mandatory)*

- Real provider and model clients, and the ports' full shape for them (Phases 2 and 3). This slice gives the replay clients the smallest interface the scenarios need; later phases may extend it.
- Recording live responses, or a record mode (ADR-0010 lets a passing live run refresh recordings, in Phase 3).
- Trading calendars, market hours and "last close" logic (Phase 2).
- Golden-set cases, layer-1 evaluation checks and contract tests for adapters (Phases 2 and 3).
- Wiring the replay clients and the frozen clock into the `demo` profile, and demo recordings (Phase 5).
- The end-to-end workflow test (Phases 3 and 5).
- A way for a test to switch the network guard off, for example for live provider smoke tests (Phase 2 decides).
- Using the injected clock for log and trace timestamps, or for measuring timeouts.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: None real. Recordings are hand-written, marked synthetic and checked for credentials and fake-secret values. Requests are matched without credentials. The "no recording" error carries only names and a fingerprint, never content. No new log or trace fields.
- **Sent to models**: None. Nothing calls a model; the model replay client only reads recordings.
- **Provenance**: Each recording states it is synthetic. Provenance of real data starts in Phase 2.
- **Settings**: None added; the settings version stays 5. The recording folder is given to a replay client by its caller, as a value.
- **Running cost**: 0 DKK. The guard proves no test reaches a paid service.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: For each recording in the fixtures, the matching request gets a response identical to the recording, from both replay clients, which share 1 documented format (phase AC 1).
- **SC-002**: 100% of requests without a recording fail with the "no recording" error, with 0 connection attempts (phase AC 2).
- **SC-003**: A provider error, a timeout and a guardrail block each replay as recorded, and a recorded timeout returns in under 1 second (phase AC 3).
- **SC-004**: The frozen clock passes every reading in User Story 4, including both 2026 Copenhagen daylight-saving changes, and the direct-clock check passes on the code and fails on a planted read in each of the 4 covered layers (phase AC 4).
- **SC-005**: Planted tests that connect out or look up an external name fail in 100% of runs, also when the error is caught, in one process and in parallel workers; the full existing suite, including the PostgreSQL integration tests, passes with the guard on (phase AC 5).
- **SC-006**: 100% of recordings are under the synthetic fixtures, carry the marker and contain 0 credentials or fake-secret values (phase AC 6).

## Assumptions

- **"Ships with the app" means the installed package, not the `application` layer.** Where each part sits follows `architecture/context.md`; the plan decides.
- **Exact matching, credentials aside.** A request matches only an identical recording, so a changed prompt or parameter fails loudly instead of replaying a stale answer. Phase 3 refreshes model recordings when prompts change (ADR-0010).
- **Same request, same answer.** A recording with one response answers every time; a sequence is served once, in order. Each test gets its own replay client, so sequences do not leak between tests.
- **The guard sees connections made from Python**, in the test process and in Python child processes that inherit its environment. Compiled libraries such as the PostgreSQL client are not seen; they connect only where the settings say. Docker and image builds run as separate programs and may fetch pinned dependencies. A child started with a replaced `PYTHONPATH` (the check tests in `test_checks.py`) is not guarded; it runs only linters on planted code.
- **The clock rule covers reading the current date or time.** Measuring elapsed time for timeouts (slices 5 and 6) and timestamps in logs and traces use real time, because they record what really happened.
- **The clock gives UTC; local dates come from a named timezone.** The market timezone is a setting (`markets.timezone`), passed in by the caller, never hard-coded.
- **No new settings.** Nothing selects replay clients by setting until the demo profile does (Phase 5).
