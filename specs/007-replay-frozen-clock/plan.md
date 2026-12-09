# Implementation Plan: Replay clients and frozen clock

**Branch**: `feat/spec-007-replay-frozen-clock` | **Date**: 2026-12-09 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/007-replay-frozen-clock/spec.md`

## Summary

Two small ports in `application` describe a provider transport and a model transport: a request goes in, and the raw HTTP response or a timeout comes back. Two replay clients in `infrastructure/replay/` implement them from synthetic JSON recordings in one documented format. They match requests exactly (key order ignored) and replay errors, timeouts, guardrail blocks and sequences. A missing recording fails with no content in the error. A `Clock` protocol with `SystemClock` and `FrozenClock` gives code its time, and an AST check stops direct clock reads in four layers. A Python audit hook, installed in every test process and in Python child processes through `sitecustomize`, fails any test that reaches beyond the local host, even if the code catches the error.

The reasons are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv` 0.13.10

**Primary Dependencies**: none new. Standard library only: `json`, `hashlib`, `zoneinfo` with `tzdata`, `sys.addaudithook`, `ast`

**Storage**: JSON recording files under `tests/fixtures/synthetic/recordings/`. Nothing in the database

**Testing**: pytest with pytest-xdist. The guard is tested by running planted tests in a child pytest

**Target Platform**: Windows 11 locally, `ubuntu-24.04` in CI

**Project Type**: CLI application, single package

**Performance Goals**: a recorded timeout returns in under 1 second (SC-003). The guard adds no noticeable time to the suite

**Constraints**: no network in tests; no credentials or request content in recordings or errors; no new settings

**Scale/Scope**: 2 ports, 2 replay clients, 2 clocks, 1 guard plugin, 9 synthetic recordings

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Not touched. Recorded bodies are text; parsing numbers is Phase 2 work |
| II. Tested behaviour | Pass. The network guard and the credential and content rules are test-first. Every scenario has a test. The guard itself makes "CI calls no external service" enforced rather than assumed |
| III. Private by default | Pass. Recordings are synthetic and marked; requests have no credential field; credential keys are refused; errors carry a fingerprint, not content |
| IV. Configuration over constants | Pass. No business value added. The timezone comes from the caller (`markets.timezone`). The recordings folder is passed in |
| V. Layered modular monolith | Pass. Ports in `application`, adapters in `infrastructure`, nothing wired in `composition.py` yet. Import-linter rules unchanged |
| VI. Evidence with provenance | Pass. Each recording states it is synthetic |
| VII. Untrusted input, read-only tools | Pass. Recorded bodies are returned as data, never interpreted |
| VIII. Bounded and idempotent | Pass. Timeouts replay at once; a timeout-then-success sequence makes bounded retries testable |
| IX. One slice at a time | Pass. No real clients, record mode, calendars, demo wiring or golden set |

Follows ADR-0010 (layer 1 runs on recordings), ADR-0012 (recorded blocks), ADR-0014 (Responses format). No new ADR: the ports and format are small and easy to change before Phase 2 uses them. Research R12 notes a wording check for ADR-0012 in Phase 3.

## Design

### Parts

| File | Responsibility |
| --- | --- |
| `application/transport.py` (new) | `ProviderRequest`, `ModelRequest`, `Response`, `TransportTimeout`, `ProviderTransport`, `ModelTransport`, `JsonValue` ([contracts/ports.md](contracts/ports.md)) |
| `application/clock.py` (new) | `Clock` protocol, `local_date` |
| `infrastructure/replay/__init__.py` (new) | Exports the clients and errors |
| `infrastructure/replay/recordings.py` (new) | Loading a folder: parsing, strict checks, credential check, canonical form, fingerprint, duplicates |
| `infrastructure/replay/clients.py` (new) | `ReplayProviderTransport`, `ReplayModelTransport`: lookup, sequences with a lock, `received` |
| `infrastructure/clock.py` (new) | `SystemClock`, `FrozenClock` |
| `tests/network_guard/__init__.py`, `plugin.py`, `child/sitecustomize.py` (new) | The guard (R6 to R8) |
| `tests/conftest.py` | Registers the guard plugin (`pytest_plugins`) |
| `tests/fixtures/synthetic/recordings/` (new) | The REQ-011 recordings |
| `docs/architecture/recordings.md` (new) | The recording format, from the contract |
| `docs/architecture/test-strategy.md` | Network guard paragraph, link to the format, replay and clock under "Introduced: Phase 1" |

### Replay flow

1. The client is built with a folder. `recordings.load(folder, kind)` reads every file, checks it, and builds a map from canonical request text to recording. Any problem raises `RecordingError` naming the file. Nothing is half-loaded.
2. `send(request)` appends the request to `received`, then builds its canonical text.
3. No entry: raise `NoRecording` with the provider, method and path, or the deployment, and the fingerprint.
4. An entry: take the response at the recording's position (moving it on for sequences), or raise `RecordingUsedUp`.
5. A timeout response raises `TransportTimeout`. Otherwise return `Response(status, headers, body)`, where a `json` body becomes compact JSON text.

### Guard flow

1. `pytest_configure` (main process and every xdist worker): install the audit hook, create this process's report file, and set `NETWORK_GUARD_REPORT` and `PYTHONPATH` (guard `child/` folder first, then what was there).
2. A Python child inherits both. Its `sitecustomize.py` installs the hook with the report file.
3. A blocked attempt raises `ExternalConnectionError` where it happened and is written down: in memory in the test process, or as a line in the report file from a child.
4. Wrappers on `pytest_runtest_setup`, `pytest_runtest_call` and `pytest_runtest_teardown` compare the attempts before and after the phase and fail it if any are new, listing each one.

### Test design

| File | Covers |
| --- | --- |
| `tests/unit/test_replay.py` (new) | US1.1 to US1.5, US1.7, US2.1 to US2.4, US3.1 to US3.5 with the fixture recordings. Timing for SC-003. Errors hold no prompt or parameter value |
| `tests/unit/test_recordings.py` (new) | US1.6, US6.1 to US6.4 and the loading edge cases: each refusal in the contract table, written to `tmp_path`; every fixture loads; no fixture holds a fake secret from `tests/secrets.py`; no recording-shaped JSON outside the fixture folder |
| `tests/unit/test_clock.py` (new) | US4.1 to US4.7, including both 2026 Copenhagen changes, the missing and ambiguous local times, and advancing by zero |
| `tests/unit/test_clock_reads.py` (new) | US4.8: passes on the package; fails with `file: line` on a planted read in each of the four layers, through `datetime.now`, `date.today`, an alias and `from time import time`; allows `Clock.now()` and `time.monotonic` |
| `tests/unit/test_network_guard.py` (new) | US5.1 to US5.6: planted tests run in a child pytest, in one process and with `-n 2` (R9). `is_local` for each address kind |
| Whole suite | US5.7 |

Planted network targets are `192.0.2.1:443` and `example.invalid`, with 1-second timeouts, so nothing leaves the machine even if the guard fails.

## Project Structure

### Documentation (this feature)

```text
specs/007-replay-frozen-clock/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── contracts/recording-format.md, contracts/ports.md
├── quickstart.md
├── checklists/requirements.md
└── tasks.md             # from /speckit-tasks
```

### Source Code (repository root)

```text
src/agentic_investment_research/
├── application/transport.py, clock.py                 # new
└── infrastructure/
    ├── clock.py                                       # new
    └── replay/__init__.py, recordings.py, clients.py  # new
tests/
├── conftest.py                                        # change: register the guard plugin
├── network_guard/__init__.py, plugin.py               # new
├── network_guard/child/sitecustomize.py               # new
├── fixtures/synthetic/recordings/providers/*.json     # new: success, 500, 429, timeout
├── fixtures/synthetic/recordings/models/*.json        # new: success, block, filtered, timeout, timeout then success
└── unit/test_replay.py, test_recordings.py, test_clock.py, test_clock_reads.py, test_network_guard.py   # new
docs/architecture/recordings.md                        # new
docs/architecture/test-strategy.md                     # change
docs/phases/phase-01-foundation.md                     # change: slice status
```

**Structure Decision**: the layout in `docs/architecture/context.md`. Ports in `application`, adapters in `infrastructure`, test-only code in `tests/`. `composition.py` is unchanged until a command needs a transport or clock.

## Notes for later slices

- **Phase 2**: real provider transports implement `ProviderTransport` in `infrastructure/market_data/` and siblings, adding keys and base addresses. Contract tests use `ReplayProviderTransport` with provider-shaped recordings. The first live smoke test needs a deliberate way past the network guard.
- **Phase 3**: the Foundry client implements `ModelTransport`. Check the guardrail block and filtered-output shapes against a live call (R12). Layer-1 evaluations use `ReplayModelTransport` and its `received` list for prompt-privacy checks.
- **Phase 5**: `composition.py` picks the replay clients, and maybe the frozen clock, for the `demo` profile. Demo recordings need a home outside `tests/`.

## Complexity Tracking

No violations.
