# Tasks: Health and one-command stack

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/006-health-compose-stack/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/health.md](contracts/health.md), [contracts/stack.md](contracts/stack.md), [quickstart.md](quickstart.md)

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Pure configuration with no behaviour of its own may use a named verification command instead.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: The user story this task belongs to; only in user story phases
- **TEST-FIRST**: High-risk behaviour, as listed in the constitution, principle II
- `US1-AS2` means User Story 1, acceptance scenario 2

Short paths: `application/` and `interfaces/` are under `src/agentic_investment_research/`. "The step" is `composition.prepare_database`. "The health contract" is `contracts/health.md`, and "the stack contract" is `contracts/stack.md`. "Fake secrets" are the values described in research.md R9.

---

## Phase 1: Setup

- [X] T001 Change the "unreachable" text of `DatabaseError` in `application/database.py` to name `docker compose up --wait postgres` (contracts/health.md, "Changed in slice 5's contract"). Update the expected text in `tests/unit/test_database_startup.py`, and use `up --wait postgres` instead of `up --wait` in `tests/integration/test_compose.py`, so the slice 5 tests keep passing once the `app` service exists (verify: `uv run pytest tests/unit/test_database_startup.py tests/integration/test_compose.py` passes)

---

## Phase 2: Foundational

**Purpose**: the shared test helper and the CLI test fixture that every `health` story needs.

- [X] T002 Add a helper `assert_no_secret(text, secrets)` in `tests/secrets.py` that fails on any 8-character part of each value, and searches only the resource name of an endpoint (research.md R9). Add a fixture that returns the nine fake secrets as `AIR_*` variables, each at least 24 characters long, distinct, and made of letters outside `0-9a-f`. Test the helper itself in `tests/unit/test_secrets_helper.py`: it finds a whole value, an 8-character part, and nothing in a 64-character hex hash
- [X] T003 Add an autouse fixture in `tests/unit/test_cli.py` (or `tests/unit/conftest.py`) that replaces `composition.prepare_database` with a step that succeeds, and lets a test plant one that raises a given `DatabaseError` kind. Keep the test that `health` prints `ok` failing on purpose until T005 replaces it (verify: every other existing test in `tests/unit/test_cli.py` passes without PostgreSQL)

**Checkpoint**: all existing tests pass, except the old `health` output test

---

## Phase 3: User Story 1 - See what works and what is missing (Priority: P1)

**Goal**: `health` prints the six lines of the health contract.

**Independent Test**: `uv run pytest tests/unit/test_health.py tests/integration/test_health.py`.

- [X] T004 [US1] Implement `check_health(loaded, prepare_database)` in a new `application/health.py`, with data-model.md `HealthReport.checks`, `HealthReport.passed`, `Check.name`, `Check.status` and `Check.detail`, the Foundry rule in data-model.md "Foundry rule", and one function that builds `AIR_<AREA>__<FIELD>` names. It imports nothing from `infrastructure`. In `tests/unit/test_health.py`, with a fake step, test:
  - All six checks in the contract's order and texts, with the profile, version and hash of `config show` (US1-AS1)
  - No keys: three `missing` lines, and `passed` is true (US1-AS3)
  - Each `DatabaseError` kind gives `failed` with its exact text, and the key and Foundry checks are still there (US1-AS4)
  - Each row of US1-AS5, including the default chain, a chain of only `azure_cli`, and each subset of missing identity variables, in the order of the contract
  - Each variable name the report can contain appears in `.env.example`
  - An exception other than `DatabaseError` propagates
- [X] T005 [US1] Wire `health` in `interfaces/cli/main.py`: call `check_health` with `composition.prepare_database`, print the six lines to standard output and flush, and return `failed` when `passed` is false. Update the `health` help text. Replace the old `ok` test in `tests/unit/test_cli.py` with: the six lines and exit 0; a planted `DatabaseError` gives the six lines and exit 1; the log lines end with outcome `ok` or `failed` and contain no new event (health contract, "Exit codes", "Guarantees"). For US1-AS6, run `health` in a subprocess with the endpoint and all keys set and every socket connection other than the fake step refused, and check it passes
- [X] T006 [US1] Test `health` against the real test PostgreSQL in `tests/integration/test_health.py`, through `main()` with settings for a new database: a missing database ends at the latest migration, and a second run says the same and changes nothing (US1-AS2, REQ-002). A wrong password gives `database: failed. The database refused the sign-in...` and exit 1 within `connect_timeout_seconds` plus one second (US1-AS4)

**Checkpoint**: `uv run agentic-investment-research health` prints the six lines against the Compose database

---

## Phase 4: User Story 2 - Invalid configuration stops `health` (Priority: P1)

**Goal**: broken settings stop `health` before any check.

**Independent Test**: `uv run pytest tests/unit/test_cli.py -k health`.

- [X] T007 [US2] In `tests/unit/test_cli.py`, test an invalid value and an unknown setting in a YAML file, `.env` and an environment variable: `health` prints only the settings message on standard error, nothing on standard output, exits 1, and the planted step is never called (US2-AS1, REQ-003). Change `interfaces/cli/main.py` only if a test fails

**Checkpoint**: User Story 2 passes

---

## Phase 5: User Story 3 - No secret is ever shown (Priority: P1)

**Goal**: no secret reaches the output, the logs or the trace.

**Independent Test**: `uv run pytest -k secret tests/unit/test_cli.py tests/integration/test_health.py`.

- [X] T008 [US3] TEST-FIRST: in `tests/unit/test_cli.py`, run `health` in a subprocess with the fake secrets from T002, at `AIR_LOGGING__LEVEL=DEBUG` and with `AIR_LOGGING__TRACING={exporter: console}`, once with a succeeding step and once with a step that raises each `DatabaseError` kind, and once with an invalid setting. Check standard output and standard error with `assert_no_secret` (US3-AS1 to AS3, REQ-005). Fix `application/health.py` or `interfaces/cli/main.py` if a test fails
- [X] T009 [US3] TEST-FIRST: in `tests/integration/test_health.py`, run `health` in a subprocess against the test PostgreSQL with the fake secrets, a wrong database password among them, at `DEBUG` with the console exporter. `assert_no_secret` passes for all output (US3-AS2)

**Checkpoint**: User Story 3 passes

---

## Phase 6: User Story 5 - A safe, verified image (Priority: P1)

Before User Story 4, because the stack needs the image.

**Goal**: a non-root image without personal files.

**Independent Test**: `uv run pytest tests/integration/test_image.py tests/unit/test_dockerignore.py`.

- [X] T010 [US5] TEST-FIRST: add `.dockerignore` as the allow-list in research.md R5. In `tests/unit/test_dockerignore.py`, read the file and check that it starts by excluding everything, allows only `pyproject.toml`, `uv.lock`, `src/` and `config/`, and then excludes `config/local/`, `**/.env`, `**/.env.*`, `**/*.pem`, `**/*.pfx`, `**/*.key` and `**/__pycache__/` (REQ-008)
- [X] T011 [US5] TEST-FIRST: add `Dockerfile` as in research.md R5 and the stack contract, "The image", with the pins in research.md (REQ-008, REQ-011). In `tests/integration/test_image.py`, build once per worker from a temporary copy of the repository's allowed files plus a planted `.env`, `.env.local`, `data/x.csv`, `config/local/policy.yaml` and `cert.pem`, with a random tag that is removed at the end. Test: the image user is uid 10001 and `id -u` in a container is not 0 (US5-AS1); none of the planted files exists in the image, `/app` holds only `.venv` and `config`, and the default `config/*.yaml` files are there (US5-AS2); `health` with `--read-only` and no database exits 1 with the database message. In `tests/unit/test_compose.py`, check that every `FROM` line in `Dockerfile` is pinned by digest

**Checkpoint**: the image builds and passes its tests

---

## Phase 7: User Story 4 - One command starts the stack (Priority: P1)

**Goal**: `docker compose up --build` starts PostgreSQL and runs `health` in the app container.

**Independent Test**: `uv run pytest tests/integration/test_stack.py -k "not dashboard"`.

- [X] T012 [US4] Add the `app` service and `attach: false` on `postgres` in `docker-compose.yml`, as in the stack contract, "The `app` service" (REQ-006, REQ-007). Rewrite `tests/unit/test_compose.py` for the new services: `attach: false`, build, default command, `AIR_PROFILE: ${AIR_PROFILE:-prod}`, host `postgres` and port `5432`, both mounts read-only with `create_host_path: false` on `.env`, `read_only`, `cap_drop: [ALL]`, `no-new-privileges`, `depends_on` with `service_healthy`, no published ports on `app`
- [X] T013 [US4] Test the stack with the real `docker compose` in a new `tests/integration/test_stack.py`, reusing the project, `--env-file` and clean-up fixture from `tests/integration/test_compose.py` (move it to `tests/integration/conftest.py`). Each test passes `--project-directory` to a temporary folder holding `.env` and copies of `Dockerfile`, `.dockerignore`, `pyproject.toml`, `uv.lock`, `src/` and `config/` without `config/local/`. Relative paths in Compose, the build context and both mounts, then point there, so the repository's own `.env` and `config/local/` are never read. Share the copy with T011's helper. Test:
  - `up --build` returns, `ps -a` shows `app` exited 0 and `postgres` running, and the app's log holds the six lines (US4-AS1)
  - `run --rm app config show` prints the same profile and hash (US4-AS2)
  - `AIR_PROFILE` empty gives `prod`, and `demo` gives `demo` with `research_demo` (US4-AS3)
  - With `config/local/policy.yaml`, `config show` in the container shows its value, and writing into `/app/config` fails; without `config/local/`, `health` passes and no such folder is created (US4-AS4)
  - `AIR_DATABASE__PORT` set to a free port: the host reaches PostgreSQL there, and `health` in the container passes (US4-AS5)
  - With `postgres` stopped, `run --rm --no-deps app` exits non-zero with the database message (US4-AS6)
- [ ] T014 [US4] Raise `timeout-minutes` of the `checks` job in `.github/workflows/ci.yml` to 20 (REQ-009; research.md R8). Verify US5-AS3 after the push: the CI test step runs `tests/integration/test_image.py` and `tests/integration/test_stack.py` with 0 skipped, and no workflow step pushes an image

**Checkpoint**: User Stories 4 and 5 pass

---

## Phase 8: User Story 6 - View traces locally (Priority: P2)

**Goal**: an optional local trace viewer.

**Independent Test**: `uv run pytest tests/integration/test_stack.py -k dashboard`.

- [X] T015 [US6] Add the `aspire-dashboard` service to `docker-compose.yml` as in the stack contract and research.md R6 (REQ-010, REQ-011). In `tests/unit/test_compose.py`, check its pinned image, `profiles: [dashboard]`, both ports on `127.0.0.1` with `DASHBOARD_PORT` and `DASHBOARD_OTLP_PORT`, and no other published port. In `tests/integration/test_stack.py`, with free ports, test:
  - Plain `up` starts no dashboard (US6-AS1)
  - `up -d aspire-dashboard` starts it, and its ports are bound to `127.0.0.1` only (US6-AS2)
  - `health` on the host with `{exporter: otlp, otlp_endpoint: http://localhost:<port>/v1/traces}` and in the container with the README's command each add a `health` span to `GET /api/telemetry/traces` (US6-AS3, AS4)
  - With the dashboard stopped, `health` logs `trace_export_failed` and keeps its lines and exit code (US6-AS5)

**Checkpoint**: User Story 6 passes

---

## Phase 9: User Story 7 and Polish

- [X] T016 [P] [US7] Rewrite the setup part of `README.md` (REQ-012, US7-AS2; verify: read it against the spec and both contracts): the set-up steps of `quickstart.md` step 1; the six `health` lines and the exit code; that `health` now needs the database; the stack commands in the stack contract, including reading `app-1 exited with code N`; the `prod` profile in the container and its separate database; a plain profile name in `AIR_PROFILE`; the dashboard, its sign-in being off, and sending traces from the host and the container; what the image leaves out; and `--wait postgres` in the "Database" section
- [X] T017 [P] Update `docs/architecture/test-strategy.md` with the image and stack tests among the integration tests, and in `docs/phases/phase-01-foundation.md` note in the coverage table that FR-093's token check stays in Phase 3 (REQ-012)
- [X] T018 Run every check listed in `CLAUDE.md`. No test is skipped
- [X] T019 Run `quickstart.md` steps 2 to 4 by hand, with `COMPOSE_PROJECT_NAME` set to a name of its own
- [ ] T020 [US7] The maintainer runs `quickstart.md` step 1 on a clean clone and records the minutes, machine and network in the completion record of `docs/phases/phase-01-foundation.md` (US7-AS1, SC-006)

---

## Dependencies & Execution Order

- T001, then T002 and T003, then the stories in the order of the phases, then T016 to T020.
- US1 needs T002 and T003. US2 and US3 need T005. T009 needs T006.
- US5 comes before US4: T012 builds the image from T011's `Dockerfile`. US6 needs T012 and T013's fixtures.
- **In parallel**: T002 with T003. T010 and T011 can start after T001, alongside US1 to US3, because they touch other files. T016 and T017 can be written any time after T015.
- Within a story, finish each task, with its tests passing, before starting the next.
- T020 is manual and done by the maintainer, after the pull request's checks pass.

## Implementation Strategy

Phases 1 to 5 give a useful `health` on the host. Phases 6 and 7 add the image and the one-command stack, and Phase 8 the dashboard. All of them belong in one pull request.

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1, AS3, AS5 (REQ-001, REQ-004) | T004, T005 | `tests/unit/test_health.py`, `tests/unit/test_cli.py` |
| US1-AS2 (REQ-002) | T006 | `tests/integration/test_health.py` |
| US1-AS4 (REQ-003) | T004, T005, T006 | `tests/unit/test_health.py`, `tests/unit/test_cli.py`, `tests/integration/test_health.py` |
| US1-AS6 (REQ-004) | T005 | `tests/unit/test_cli.py` |
| US2-AS1 (REQ-003) | T007 | `tests/unit/test_cli.py` |
| US3-AS1 to AS3 (REQ-005) | T002, T008, T009 | `tests/unit/test_cli.py`, `tests/integration/test_health.py` |
| US4-AS1 to AS6 (REQ-006, REQ-007) | T012, T013 | `tests/unit/test_compose.py`, `tests/integration/test_stack.py` |
| US5-AS1, AS2 (REQ-008) | T010, T011 | `tests/unit/test_dockerignore.py`, `tests/integration/test_image.py` |
| US5-AS3 (REQ-009) | T014 | verify: the CI test step passes with the image and stack tests, 0 skipped, nothing pushed |
| US6-AS1 to AS5 (REQ-010) | T015 | `tests/unit/test_compose.py`, `tests/integration/test_stack.py` |
| US7-AS1 | T020 | verify: the measured time, under 15 minutes, in the completion record |
| US7-AS2 (REQ-012) | T016, T017 | verify: read against the spec and both contracts |
| Pinned images (REQ-011) | T011, T015 | `tests/unit/test_compose.py` |
| Slice 5 message and Compose test | T001 | `tests/unit/test_database_startup.py`, `tests/integration/test_compose.py` |
