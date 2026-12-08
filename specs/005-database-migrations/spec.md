# Feature Specification: Database and migrations

**Feature Branch**: `feat/spec-005-database-migrations`

**Created**: 2026-12-08

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 1, slice 5 in `docs/phases/phase-01-foundation.md` | **BRD**: FR-092, NFR-055 | **ADRs**: ADR-0003

**Input**: User description: "Phase 1, slice 5 "Database and migrations" from docs/phases/phase-01-foundation.md. Add PostgreSQL 16 in Docker Compose, SQLAlchemy 2, an Alembic baseline without business tables, a shared start-up step that applies migrations, and an integration test that runs against PostgreSQL locally and in CI. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-092, NFR-055, ADR-0003."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first; here, that is keeping credentials out of messages, logs and traces. Pure configuration may use a named verification command instead.

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation, unless a story says otherwise. "The start-up step" is the shared step that brings the database up to date. No command calls it yet (see Assumptions), so its scenarios are tested by calling it directly.

### User Story 1 - An up-to-date database without manual work (Priority: P1)

The app brings its own database up to date. The investor never runs a migration by hand.

**Why this priority**: This is FR-092, and every later phase stores data this way.

**Independent Test**: Run the start-up step twice against an empty PostgreSQL server and compare the database after each run.

**Acceptance Scenarios**:

1. **Given** a server without the configured database, **When** the step runs, **Then** the database exists and is at the latest migration.
2. **Given** a database at the latest migration, **When** the step runs again, **Then** it succeeds and changes nothing.
3. **Given** a database one migration behind, with a row in a test table, **When** the step runs, **Then** only the missing migration is applied and the row is still there.
4. **Given** a server without the configured database, **When** two steps start at the same time, **Then** both succeed and each migration is applied once.
5. **Given** an empty database, **When** the baseline is applied, **Then** the only table is the migration tool's own version table. **When** it is then downgraded, **Then** that table is empty and nothing else is left.

---

### User Story 2 - A clear message when the database fails (Priority: P1)

When the database cannot be used, the investor soon gets one message that says what to check, and it never shows a credential.

**Why this priority**: Database errors often contain connection details. From Phase 2, every command that needs data can show one.

**Independent Test**: Cause each failure below with a fake user name and password, and search all output for them.

**Acceptance Scenarios**:

1. **Given** each situation in the table, **When** the step runs, **Then** it stops within the time limit plus one second, with a message that says what the table gives.

   | Situation | The message says | Time limit |
   | --- | --- | --- |
   | User name or password not set | Which variable to set | None: no connection is tried |
   | Nothing listening, unknown host, or a server that never answers | The database cannot be reached. Start it, or check `database.host` and `database.port` | `connect_timeout_seconds` |
   | Wrong user name or password | Sign-in was refused. Check the two variables | `connect_timeout_seconds` |
   | Database missing, and the user may not create it | The user needs that right | Both limits together |
   | A migration fails | Which migration failed | Both limits together |
   | A migration takes too long, or waits for a lock | The time limit was reached. Check `database.migration_timeout_seconds` | Both limits together |
   | The database has a migration this version does not know | The database is from a newer version of the app | Both limits together |

2. **Given** any of these failures, with `logging.level: DEBUG` and a trace exporter on, **When** messages, logs and traces are searched, **Then** the fake user name and password appear 0 times, also in URL-encoded form. There is no stack trace, SQL or text from the database or its libraries.
3. **Given** two pending migrations of which the second fails or takes too long, **When** the step stops, **Then** neither is applied and the data is unchanged.

---

### User Story 3 - Start PostgreSQL with one command (Priority: P1)

The investor starts the database with Docker Compose. Data survives a restart, and other machines cannot connect.

**Why this priority**: The app needs a database to run against, and it will hold real holdings from Phase 2.

**Independent Test**: Start the service, store a row, recreate the container, read the row, and inspect the published port.

**Acceptance Scenarios**:

1. **Given** the user name and password in `.env`, **When** `docker compose up --wait` runs, **Then** it returns once PostgreSQL 16 is healthy, and the start-up step succeeds with the same `.env`.
2. **Given** a stored row, **When** `docker compose down` and `docker compose up --wait` run, **Then** the row is still there.
3. **Given** the running service, **When** its published port is inspected, **Then** it is bound to `127.0.0.1` only.
4. **Given** no user name or password, or an empty one, **When** Docker Compose starts, **Then** it stops and names the missing variable.
5. **Given** `AIR_DATABASE__PORT=5433` in `.env`, **When** the service starts, **Then** both PostgreSQL and the app use port 5433.

---

### User Story 4 - Keep demo and development data apart from real data (Priority: P1)

The investor can show a demo without any risk that it reads or changes their real portfolio. Development code does not use the real database by default either.

**Why this priority**: Threat T10. A single `AIR_DATABASE__NAME` in `.env` overrides every profile, so for `demo` a different default is not enough.

**Independent Test**: Load every profile, with and without a database name in the environment.

**Acceptance Scenarios**:

1. **Given** the default settings, **When** each profile is loaded, **Then** all four have a different database name.
2. **Given** the `demo` profile and `AIR_DATABASE__NAME=research`, **When** any command runs, **Then** it exits non-zero with a message that names the setting.
3. **Given** `dev`, `test` or `prod` and a name ending in `_demo`, from any source, **When** any command runs, **Then** the result is the same.
4. **Given** a row stored with the `prod` profile, **When** the step runs with the `demo` and `dev` profiles on the same server, **Then** their databases do not contain the row, and the `prod` database is unchanged.

---

### User Story 5 - Test against a real PostgreSQL (Priority: P1)

For the maintainer: integration tests use a real PostgreSQL, both locally and in CI, without any preparation beyond Docker.

**Why this priority**: This is NFR-055 and a Phase 1 acceptance criterion.

**Independent Test**: Run the checks locally with Docker running and the Compose service stopped, then push and read the CI result.

**Acceptance Scenarios**:

1. **Given** a running Docker and no Compose service, **When** `uv run pytest -n auto` runs, **Then** the integration tests start their own PostgreSQL, apply the migrations through the start-up step, pass, and leave no container behind.
2. **Given** a push, **When** CI runs, **Then** the same tests pass against a PostgreSQL service container. None is skipped.
3. **Given** a running Compose database and a filled-in `.env`, **When** the tests run, **Then** they do not connect to that database.
4. **Given** Docker is not running, **When** the tests run locally, **Then** the integration tests fail with a message that says Docker is needed, and the unit tests still pass.

### Edge Cases

- **No database**: `config show`, `health` and the stubs work as before, without a database, user name or password.
- **Password with special characters**, such as `@`, `/`, `:`, `%`, `$`, `#` or a space, in single quotes in `.env`: works in both Docker Compose and the app.
- **Password changed after the first start**: PostgreSQL keeps the old one, so sign-in is refused. The README explains this.
- **`PG*` variables, or a PostgreSQL password or service file**, on the machine: they do not change which server, database or user the app connects with. This includes `PGHOSTADDR`.
- **Ctrl+C during a migration**: the migration is rolled back.
- **Port 5432 already in use**: Docker Compose reports it. The README shows how to change the port.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (FR-092): One shared start-up step MUST create the configured database if it is missing and apply all pending migrations. Running it again, or twice at the same time, MUST NOT apply a migration twice.
- **REQ-002** (FR-092): If a migration fails or is interrupted, the step MUST leave the database as it was before the pending migrations.
- **REQ-003** (FR-092): The step MUST stop within its configured time limits and report each failure as described in User Story 2.
- **REQ-004** (supporting, NFR-010): Database credentials, SQL and text from the database or its libraries MUST NOT appear in messages, logs or traces, at any log level. The rules from slice 4 MUST still hold after the step has run.
- **REQ-005** (FR-092): The baseline migration MUST contain no business tables, and MUST upgrade and downgrade cleanly.
- **REQ-006** (supporting, ADR-0003): Docker Compose MUST run PostgreSQL 16 with a health check and a persistent volume, reachable only from the local host. It MUST take the user name, password and port from the same variables as the app, and contain no default password.
- **REQ-007** (supporting, ADR-0003, T10): In the `demo` profile the database name MUST end in `_demo`. In every other profile it MUST NOT. A violation stops start-up, whichever source set the name.
- **REQ-008** (supporting): Only the settings MUST decide which server, database and user the app connects with.
- **REQ-009** (NFR-055): Integration tests MUST run against a real PostgreSQL: Testcontainers locally and a service container in CI. Each test session MUST use a fresh database and apply the migrations through the start-up step. Tests MUST NOT use the investor's database, and MUST NOT be skipped when PostgreSQL is missing.
- **REQ-010** (NFR-055): Docker Compose, CI and the local tests MUST use the same pinned PostgreSQL image.
- **REQ-011** (supporting, NFR-051): The layering check MUST keep the migration tool and database driver out of `domain` and `application`, as it already does for SQLAlchemy.
- **REQ-012** (supporting): These MUST be updated: brd/08 and `.env.example` with the new settings; the README with how to start, stop and reset the database, which command deletes its data, and that the tests need Docker; `test-strategy.md`, where integration tests now start in Phase 1; and open question 2 in the phase file, marked resolved.

### Key Entities

None. Domain tables arrive in Phase 2.

## Non-goals *(mandatory)*

- Domain tables and repositories (Phase 2).
- Backups (Phase 5) and pgvector (extension E2).
- The app container, and the database check in `health` (slice 6).
- A command for migrating or downgrading. Downgrades are for tests and development.
- Encrypted connections and databases on other machines.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: The database user name and password. They come only from the environment or `.env`, are masked in `config show` and left out of the settings hash. Tests and CI use made-up, throwaway values. No portfolio data is stored yet.
- **Sent to models**: None, no model is called.
- **Provenance**: None, no market or portfolio data is handled.
- **Settings**: Adds `database.yaml`, below. The settings version goes from 4 to 5.
- **Running cost**: 0 DKK.

| New setting | Default | Accepted |
| --- | --- | --- |
| `database.host` | `127.0.0.1` | Host name or IP address |
| `database.port` | 5432 | Whole number, 1 to 65535 |
| `database.name` | `research`, used by `prod`; `research_dev` in `dev`, `research_demo` in `demo`, `research_test` in `test` | 1 to 63 lowercase letters, digits and underscores, starting with a letter, and REQ-007 |
| `database.connect_timeout_seconds` | 5 | Whole number, 1 or more |
| `database.migration_timeout_seconds` | 60 | Whole number, 1 or more. Covers everything after connecting, including waiting for another step |
| `database.user` | null | Environment-only: `AIR_DATABASE__USER` |
| `database.password` | null | Environment-only: `AIR_DATABASE__PASSWORD` |

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: With a filled-in `.env`, one command gives a healthy database. Its data survives recreating the container, and 0 ports are open to other machines.
- **SC-002**: An empty server reaches the latest migration in one start-up step. A second step makes 0 changes.
- **SC-003**: Every failure in User Story 2 ends within its time limit plus one second, with a message that says what to check. The credentials appear 0 times in all output.
- **SC-004**: The baseline creates 0 business tables, and leaves 0 objects after a downgrade, apart from the empty version table.
- **SC-005**: In CI and locally, the integration tests pass against a real PostgreSQL 16, with 0 skipped.
- **SC-006**: By default, the four profiles use four databases. No combination of profile and settings sources lets `demo` use the same database name as another profile.

## Assumptions

- **No command runs the start-up step yet.** `config show` must work without a database, the stubs change nothing, and `health` gets its database check in slice 6. Slice 6 is therefore the first to call it, and each later command that needs data does too.
- **Every profile has its own database.** The BRD asks for this only for `demo`. With a shared one, development code could change real data, or apply an unfinished migration that makes the installed app refuse the database. The cost is that real data is only visible with `AIR_PROFILE=prod`, while `dev` stays the default. Only `demo` has a rule like REQ-007: a name set in `.env` or `config/local/` applies to both `dev` and `prod`, so the README advises against it.
- **The step creates a missing database.** PostgreSQL's own set-up creates only one, and only on an empty volume. The cost is that a mistyped name gives a new, empty database instead of an error.
- **There is no default password**, although only the local host can connect. The investor sets the user name and password once in `.env`.
- **The step does not wait for a database that is still starting.** `docker compose up --wait` does that.
- **The default host is `127.0.0.1`, not `localhost`**, which on Windows can try IPv6 first and cause a delay.
- **Missing Docker fails the integration tests instead of skipping them**, so green checks always include PostgreSQL. Docker becomes a prerequisite for the full test run.
- **The first local test run downloads the PostgreSQL image.** After that, the tests need no external network.
