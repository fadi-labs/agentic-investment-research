# Tasks: Database and migrations

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/005-database-migrations/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/database.md](contracts/database.md), [quickstart.md](quickstart.md)

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. Tasks marked `TEST-FIRST` write the test first and see it fail. Pure configuration with no behaviour of its own may use a named verification command instead.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: The user story this task belongs to; only in user story phases
- **TEST-FIRST**: High-risk behaviour, as listed in the constitution, principle II
- `US1-AS2` means User Story 1, acceptance scenario 2

Short paths: `application/`, `infrastructure/` and `interfaces/` are under `src/agentic_investment_research/`. "The step" is `prepare_database()`. "The contract" is `contracts/database.md`.

---

## Phase 1: Setup

- [ ] T001 Add `sqlalchemy==2.1.10`, `alembic==1.20.1` and `psycopg[binary]==3.3.9` to the runtime dependencies, and `testcontainers==4.15.0` to the `dev` group, in `pyproject.toml` and `uv.lock` (verify: `uv sync` succeeds)
- [ ] T002 [P] Create `docker-compose.yml` as in plan.md "Docker Compose", with the image from plan.md (REQ-006). In `tests/unit/test_compose.py`, read the file and check the pinned image, the health check over TCP, the named volume, the port on `127.0.0.1` only, and that no password is written in it
- [ ] T003 Add `alembic` and `psycopg` to the packages refused in `domain` and `application` (REQ-011), in `pyproject.toml` and in `FRAMEWORKS` in `tests/unit/test_checks.py`

---

## Phase 2: Foundational

**Purpose**: the settings and the test server that the stories share.

- [ ] T004 Add the `database` area:
  - In `application/settings_models.py`, implement data-model.md `DatabaseSettings.host`, `DatabaseSettings.port`, `DatabaseSettings.name` (its form only; T013 adds the `_demo` rule), `DatabaseSettings.connect_timeout_seconds`, `DatabaseSettings.migration_timeout_seconds`, `DatabaseSettings.user` and `DatabaseSettings.password`. Set `SETTINGS_VERSION = 5` in `application/settings.py`
  - Add `config/database.yaml`, the database names in `config/profiles/dev.yaml`, `demo.yaml` and `test.yaml`, and the two variables in `.env.example`, with the defaults in spec.md
  - Test accepted and rejected values in `tests/unit/test_settings.py`. Rejected hosts include `a,b`, `/tmp`, `@x`, an empty one and one with a line break at the end. Rejected names include `Research`, `1a`, `a-b`, 64 characters and one with a line break at the end
  - Update `documented` in `tests/unit/conftest.py` by hand from the spec, with the `dev` database name, the version in `tests/unit/test_cli.py`, and the count in `tests/unit/test_env_example.py`. In `tests/unit/test_settings_loader.py`, `database.user` and `database.password` are masked, not hashed and refused in a file. The hash test there expects a different hash for each profile with the default names, and the same hash for `dev`, `test` and `prod` when `AIR_DATABASE__NAME` gives them the same name
- [ ] T005 Start one PostgreSQL per test run in a new `tests/conftest.py`, as in plan.md "Test design" (REQ-009). Read the image from `docker-compose.yml`. Workers and runs without `tests/integration` start nothing, and a set `TEST_POSTGRES_PORT` is used as it is. Add fixtures in `tests/integration/conftest.py` for settings with a new database name per test, and for a temporary folder with test migrations (verify: a first test in `tests/integration/test_database_startup.py` that runs `select 1` passes with and without `-n auto`, and no container is left after 10 seconds)

**Checkpoint**: all tests pass, and `config show` prints version 5 with the database settings

---

## Phase 3: User Story 2, first part - Safe errors (Priority: P1)

**Goal**: the part of the step that connects, and can only fail with a fixed message. It comes first, so that unsafe errors never exist.

**Independent Test**: `uv run pytest tests/unit/test_database_startup.py`.

- [ ] T006 [US2] TEST-FIRST: implement `DatabaseError` in `application/database.py`, with the kinds and texts in the contract. Implement the connection in `infrastructure/database/connection.py`, and steps 1 and 2 of the step in `infrastructure/database/startup.py`, with the background thread and its time limits (REQ-003, REQ-004). Add `prepare_database(loaded)` to `interfaces/composition.py`, importing the adapter only when called. Use a fake user name and password with special characters. Test:
  - In `tests/unit/test_database_startup.py`: credentials not set (also only one of them), a closed port, an unknown host, and a local server that accepts and never answers. With a one-second limit, each ends within two seconds (US2-AS1)
  - In `tests/integration/test_database_startup.py`: a wrong password and a wrong user name
  - Each error has exactly the text in the contract, and no cause or context
- [ ] T007 [US2] Remove `PG*` variables in `infrastructure/database/connection.py` (REQ-008). In `tests/integration/test_database_startup.py`, the step connects to the configured server, database and user with each of `PGHOST`, `PGHOSTADDR`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD`, `PGSERVICE`, `PGREQUIREAUTH` and `PGTARGETSESSIONATTRS` set to a wrong value

**Checkpoint**: a failed connection gives one safe message in time

---

## Phase 4: User Story 1 - An up-to-date database without manual work (Priority: P1)

**Goal**: the step creates the database and applies migrations.

**Independent Test**: `uv run pytest tests/integration/test_database_startup.py`.

- [ ] T008 [US1] Implement steps 3 to 7 of the step in `infrastructure/database/startup.py`, with `infrastructure/database/migrations/env.py` and the empty `versions/0001_baseline.py` (REQ-001, REQ-005; data-model.md "Migrations" and "Database states"). The migrations folder is a parameter, for tests. In `tests/integration/test_database_startup.py`, test a missing database (US1-AS1), also with a reserved word such as `select` as its name; a second run that changes nothing, comparing tables and the row version (`xmin`) in `alembic_version` (US1-AS2); one migration behind, with a row that stays (US1-AS3); and the baseline up and down (US1-AS5)
- [ ] T009 [US1] Test two steps at once in `tests/integration/test_database_startup.py`, in two subprocesses that start together on a missing database, with a test migration that inserts one row. Both succeed and there is one row (US1-AS4, REQ-001). Fix the locks in `infrastructure/database/startup.py` if needed

**Checkpoint**: User Story 1 works on its own and all tests pass

---

## Phase 5: User Story 2, second part - Failed migrations (Priority: P1)

**Goal**: every other failure is safe, in time, and changes nothing.

**Independent Test**: `uv run pytest tests/integration/test_database_startup.py`.

- [ ] T010 [US2] TEST-FIRST: map every failure after connecting to its kind in `infrastructure/database/startup.py` (REQ-002, REQ-003, REQ-004). In `tests/integration/test_database_startup.py`, test with texts from the contract (US2-AS1):
  - A missing database and a user without the right to create it
  - Two pending migrations of which the second fails with the fake credentials in its error, or runs `pg_sleep` past a one-second limit, or waits for a locked table. Neither is applied and existing rows are unchanged (US2-AS3)
  - Many short statements that together pass the limit
  - An unknown migration in `alembic_version`, which stays as it was
  - A connection through a small local proxy that stops answering during a migration: the step ends in time
  - Any other error, such as a lost connection, gives "Other"
- [ ] T011 [US2] TEST-FIRST: keep libraries quiet and all output safe (REQ-004). In `tests/integration/test_database_startup.py`, run the step in a subprocess with the real logging and tracing from `interfaces/composition.py`, at DEBUG and with the `console` exporter, for a success, a refused sign-in and a failed migration. Every line on standard error is a JSON log line or span, or the contract's text. The fake credentials, also URL-encoded, SQL and stack traces appear 0 times (US2-AS2). At INFO, a successful step adds no `library_message` lines. Set Alembic's log level in `infrastructure/database/startup.py`
- [ ] T012 [US2] Test Ctrl+C in `tests/integration/test_database_startup.py`: a subprocess interrupts itself during a 30-second migration, ends within two seconds, and the migration is not applied (REQ-002). Wait in short intervals in `infrastructure/database/startup.py`

**Checkpoint**: User Story 2 is complete and all tests pass

---

## Phase 6: User Story 4 - Keep demo and development data apart from real data (Priority: P1)

**Goal**: each profile has its own database, and no setting can give `demo` the name of the real one.

**Independent Test**: `uv run pytest tests/unit/test_settings_loader.py -k demo`.

- [ ] T013 [US4] TEST-FIRST: add the profile rule for data-model.md `DatabaseSettings.name` (REQ-007): pass the profile as validation context in `infrastructure/settings/loader.py`, and check it in `application/settings_models.py`. In `tests/unit/test_settings_loader.py`, test that the four default names are the ones in spec.md (US4-AS1); `demo` with `research` from a variable, `.env` and the profile file (US4-AS2); and `dev`, `test` and `prod` with a name ending in `_demo`, from each source they read, including `config/local/` for `dev` and `prod` (US4-AS3). Each error names the source and `database.name` or its variable. In `tests/unit/test_cli.py`, a command then exits 1
- [ ] T014 [US4] Test in `tests/integration/test_database_startup.py` that a row stored in a `prod` database is not in the `demo` and `dev` databases on the same server, and that the `prod` database is unchanged after the step runs for those two (US4-AS4)

**Checkpoint**: User Story 4 works on its own and all tests pass

---

## Phase 7: User Story 3 - Start PostgreSQL with one command (Priority: P1)

**Goal**: Docker Compose and the app work from the same `.env`.

**Independent Test**: `uv run pytest tests/integration/test_compose.py`.

- [ ] T015 [US3] Test `docker-compose.yml` with the real `docker compose` in `tests/integration/test_compose.py` (REQ-006), with its own random project name, free port and `--env-file`, and without `AIR_*` variables from the environment. Always remove that project and its volume at the end. Test:
  - A missing or empty user name or password stops Compose and names the variable (US3-AS4)
  - `up --wait` with the password `p@/:%$x#y z` in single quotes gives PostgreSQL 16, and the step succeeds with settings loaded from the same `.env` (US3-AS1), including the port (US3-AS5)
  - The published port is bound to `127.0.0.1` only (US3-AS3)
  - A stored row is still there after `down` and `up --wait` (US3-AS2)

**Checkpoint**: User Story 3 works on its own and all tests pass

---

## Phase 8: User Story 5 - Test against a real PostgreSQL (Priority: P1)

**Goal**: the same tests run in CI, and never touch the investor's database.

**Independent Test**: steps 6 and 7 of `quickstart.md`.

- [ ] T016 [US5] Test the test set-up in `tests/unit/test_database_setup.py`, with pytest in a subprocess. Without a reachable Docker (`DOCKER_HOST` set to a closed local port) and without `TEST_POSTGRES_PORT`, an integration test fails, is not skipped, and says "Integration tests need Docker", while a unit test in the same run passes (US5-AS4). In `tests/integration/test_database_startup.py`, one integration test run in a subprocess, with `AIR_DATABASE__*` variables that point at a local listener, passes without connecting to it (US5-AS3)
- [ ] T017 [US5] Add a PostgreSQL service container with a health check, and `TEST_POSTGRES_PORT`, to the `checks` job in `.github/workflows/ci.yml` (REQ-009). In `tests/unit/test_compose.py`, check that its image is the one in `docker-compose.yml` (REQ-010). Verify US5-AS2 after the push: the CI test step passes with 0 skipped

**Checkpoint**: all tests pass

---

## Phase 9: Polish

- [ ] T018 [P] Update the documentation (REQ-012; verify: read it against the spec and the contract):
  - `docs/brd/08-configuration.md`: `database.yaml`, nine environment-only settings instead of seven, a database per profile, the `_demo` rule, `database` among the areas that hide unknown names, and settings version 5
  - `config/README.md`: the `database.yaml` settings
  - `README.md`: Docker as a prerequisite for the full test run; how to start, stop and reset the database; that `down --volumes` deletes the data of every profile; changing the port in `.env`; that real data belongs in `prod` and is only visible with `AIR_PROFILE=prod`; why not to set `database.name` in `.env` or `config/local/`; and that a new password in `.env` does not change the one in an existing database
  - `docs/architecture/test-strategy.md`: integration tests from Phase 1, with Testcontainers locally
  - `docs/phases/phase-01-foundation.md`: open question 2 resolved
- [ ] T019 Run every check listed in `CLAUDE.md`. No test is skipped because of a missing database (US5-AS1)
- [ ] T020 Run steps 1 to 6 of `specs/005-database-migrations/quickstart.md`, with `COMPOSE_PROJECT_NAME` set to a name of its own. Step 5 deletes `.env`, so do not run this where a real `.env` exists

---

## Dependencies & Execution Order

- Setup, then Foundational, then Phases 3 to 8 in order, then Polish.
- US2 is split: its first part comes before US1, because the step must connect before it can migrate. Its second part needs the migrations from US1.
- US4 needs only T004 for T013, and US1 for T014. US3 needs T002 and US1. T016 needs T005, and T017 needs T002 and T005.
- **In parallel**: T002 with T001. After Phase 4, T013, T015 and T017 touch different files. T018 can be done any time after T013.
- Within a story, finish each task, with its tests passing, before starting the next.

## Implementation Strategy

Phases 1 to 4 give the smallest useful result: a database that updates itself, with safe connection errors. Phases 5 to 8 complete the slice. All of them belong in one pull request.

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1, AS2, AS3, AS5 (REQ-001, REQ-005) | T008 | `tests/integration/test_database_startup.py` |
| US1-AS4 (REQ-001) | T009 | `tests/integration/test_database_startup.py` |
| US2-AS1 (REQ-003) | T006, T010 | `tests/unit/test_database_startup.py`, `tests/integration/test_database_startup.py` |
| US2-AS2 (REQ-004) | T006, T010, T011 | `tests/integration/test_database_startup.py` |
| US2-AS3, Ctrl+C (REQ-002) | T010, T012 | `tests/integration/test_database_startup.py` |
| US3-AS1 to AS5 (REQ-006), special characters | T002, T015 | `tests/unit/test_compose.py`, `tests/integration/test_compose.py` |
| US4-AS1 to AS3 (REQ-007) | T013 | `tests/unit/test_settings_loader.py`, `tests/unit/test_cli.py` |
| US4-AS4 (REQ-007) | T014 | `tests/integration/test_database_startup.py` |
| US5-AS1 (REQ-009) | T005, T019 | verify: `uv run pytest -n auto` passes with the Compose service stopped, and no container is left |
| US5-AS2 (REQ-009) | T017 | verify: the CI test step passes with 0 skipped |
| US5-AS3, AS4 (REQ-009) | T016 | `tests/unit/test_database_setup.py`, `tests/integration/test_database_startup.py` |
| `PG*` variables (REQ-008) | T007 | `tests/integration/test_database_startup.py` |
| Commands without a database | T004 | the existing tests in `tests/unit/test_cli.py`, which have no database |
| Same image (REQ-010) | T005, T017 | `tests/unit/test_compose.py` |
| Layering (REQ-011) | T003 | `tests/unit/test_checks.py` |
| Documentation (REQ-012), changed password, port in use | T018 | verify: read against the spec and the contract |
