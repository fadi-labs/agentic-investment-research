# Implementation Plan: Database and migrations

**Branch**: `feat/spec-005-database-migrations` | **Date**: 2026-12-08 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/005-database-migrations/spec.md`

## Summary

Add a PostgreSQL 16 service in Docker Compose, a `database` settings area, and a database adapter with one start-up step. The step creates the database if needed and applies all pending Alembic migrations in one transaction, within fixed time limits. Every failure becomes one of a few fixed messages.

The reasons and tested library behaviour are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv` 0.13.10

**Primary Dependencies**: as in slice 4, plus `sqlalchemy==2.1.10`, `alembic==1.20.1` and `psycopg[binary]==3.3.9`. For development: `testcontainers==4.15.0`

**Storage**: PostgreSQL 16.16, image `postgres:16.16-trixie@sha256:ce81150802644ddfac1db4da9e63be6f2a3818aa6ee98a7a28838aeea65dc37a`

**Testing**: pytest against a real PostgreSQL: Testcontainers locally, a service container in CI

**Target Platform**: Windows 11 locally, `ubuntu-24.04` in CI

**Project Type**: CLI application, single package

**Performance Goals**: none in the spec

**Constraints**: the step ends within its time limit plus one second; no credentials, SQL or library text in any output

**Scale/Scope**: seven settings, one empty migration, one start-up step

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Not touched |
| II. Tested behaviour | Pass. Keeping credentials out of the output is test-first. Only the CI workflow uses a verification step instead of a test |
| III. Private by default | Pass. Credentials are environment-only, the port is local, and tests and CI use throwaway values |
| IV. Configuration over constants | Pass. Address, name and time limits are settings |
| V. Layered modular monolith | Pass. Only `infrastructure` imports SQLAlchemy, Alembic and psycopg |
| VI. Evidence with provenance | Not touched |
| VII. Untrusted input, read-only tools | Pass. Text from the database is never shown |
| VIII. Bounded and idempotent | Pass. Two time limits, no retries, and a lock so that each migration is applied once |
| IX. One slice at a time | Pass. No business tables, repositories, app container or command behaviour |

This follows ADR-0003. No new ADR is needed: the driver is used in one module and is easy to replace.

## Design

### Parts

| File | Responsibility |
| --- | --- |
| `application/settings_models.py`, `settings.py` | `DatabaseSettings`, and `SETTINGS_VERSION = 5` |
| `infrastructure/settings/loader.py` | Passes the profile to validation, for the `_demo` rule |
| `application/database.py` (new) | `DatabaseError`, so that the CLI can catch it without importing `infrastructure` |
| `infrastructure/database/connection.py` (new) | The only place that builds a connection from the settings |
| `infrastructure/database/startup.py` (new) | `prepare_database()`, the start-up step |
| `infrastructure/database/migrations/` (new) | Alembic's `env.py` and `versions/0001_baseline.py` |
| `interfaces/composition.py` | Offers the step to commands, for slice 6 |

Settings and states are in [data-model.md](data-model.md). Messages and Docker Compose behaviour are in [contracts/database.md](contracts/database.md).

### Settings

- The loader validates with `context={"profile": profile}`. A field validator on `database.name` applies REQ-007, so the error names the source like any other. Without a profile in the context, as in tests of the models alone, only the form of the name is checked.
- `host` accepts only letters, digits, `.`, `-`, `_` and `:`. This rules out libpq's lists of hosts and socket paths.
- The database name is part of the settings hash, so each profile now has a different hash.

### Connection

- Values are passed as separate parameters, never as a URL in text, so special characters in a password need no escaping.
- All `PG*` variables are removed from the process environment first, as slice 4 does with `OTEL_*`. `sslmode` and `gssencmode` are set to `disable`.
- No connection pool, and `hide_parameters=True`.
- SQLAlchemy, Alembic and psycopg are imported only when the step is used, so other commands do not load them.

### The start-up step

1. Stop if the user name or password is not set.
2. Connect to the server's own `postgres` database, within `connect_timeout_seconds`.
3. Take a lock there. If the configured database is missing, create it. Release the lock.
4. Connect to the configured database and start one transaction.
5. Take a second lock, which ends with the transaction. Read the current migration, and stop if this version does not know it.
6. Run Alembic's `upgrade` to the latest migration on this connection.
7. Check the time limit once more, then commit.

`migration_timeout_seconds` covers steps 3 to 7.

**Time limits**

- Before every statement, PostgreSQL's `statement_timeout` is set to the time that is left. This also ends waits for a lock.
- Steps 2 to 7 run in a background thread that does not keep the process alive. The caller stops waiting half a second after the limit, in case the server no longer answers.
- The caller waits in short intervals, because Ctrl+C does not interrupt one long wait on Windows.
- A thread that is left behind cannot apply anything later: step 7 fails after the limit, and PostgreSQL rolls back when the process ends.

**Errors**

- The background thread returns a fixed kind of failure, not an exception. The caller raises a new `DatabaseError`, which therefore has no link to the original error and its text.
- At sign-in, psycopg gives no error code. If the server asked for a password and then refused, the failure is "sign-in refused". Anything else is "cannot be reached".
- Alembic reports each applied migration, so the first pending one that is not reported is the one that failed.

**Logs**: Alembic's logger is set to `WARNING`. At `INFO` it would add several empty `library_message` lines to every command.

### Docker Compose

- `docker-compose.yml` has one service, `postgres`, with a named volume. The port is published on `127.0.0.1` only.
- User name, password and port come from the `AIR_DATABASE__*` variables. `${NAME:?...}` stops Compose when a credential is missing or empty.
- The health check connects over TCP, because PostgreSQL's temporary server during the first set-up accepts only local socket connections.

### Test design

| File | Covers |
| --- | --- |
| `tests/unit/test_settings.py`, `test_settings_loader.py`, `test_env_example.py` | Accepted values, US4.1 to US4.3, masking, commands without a database |
| `tests/unit/test_database_startup.py` (new) | Failures that need no server: credentials not set, closed port, unknown host, a local server that never answers |
| `tests/unit/test_compose.py` (new) | Same image in Compose and CI, health check, volume and local port, read from the files |
| `tests/unit/test_database_setup.py` (new) | US5.4: what a test run does without Docker |
| `tests/unit/test_checks.py` | `alembic` and `psycopg` are refused in `domain` and `application` |
| `tests/integration/test_database_startup.py` (new) | US1, the other failures in US2, US2.2, US2.3, US4.4, `PG*` variables, Ctrl+C, US5.3 |
| `tests/integration/test_compose.py` (new) | US3, with a real `docker compose` and a password with special characters |

- **One server per test run.** `tests/conftest.py` starts the container in the main pytest process if the run includes `tests/integration`, and puts its port in `TEST_POSTGRES_PORT`. Parallel workers inherit the variable. CI sets it for its service container, so no container is started there.
- **Without Docker**, the variable stays unset. Every integration test then fails with "Integration tests need Docker", and the unit tests still run.
- **A new database per test**, with a random name. Tests build their settings themselves and never read the repository's `.env`.
- **Test migrations** (slow, failing, one step behind) are written to a temporary folder that is passed to the step.
- **Two steps at once** and **all output** are tested in real subprocesses, because Alembic keeps state per process.
- **The Compose test** uses its own project name, port and `--env-file`, and removes only its own volume.

## Project Structure

### Documentation (this feature)

```text
specs/005-database-migrations/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── contracts/database.md
├── quickstart.md
├── checklists/requirements.md
└── tasks.md             # from /speckit-tasks
```

### Source Code (repository root)

```text
docker-compose.yml                                     # new
config/database.yaml                                   # new
config/profiles/dev.yaml, demo.yaml, test.yaml         # change: database name
.env.example                                           # change: two variables
src/agentic_investment_research/
├── application/database.py                            # new
├── application/settings_models.py, settings.py        # change
├── infrastructure/settings/loader.py                  # change
├── infrastructure/database/                           # new
│   ├── __init__.py, connection.py, startup.py
│   └── migrations/__init__.py, env.py, versions/__init__.py, versions/0001_baseline.py
└── interfaces/composition.py                          # change
tests/
├── conftest.py                                        # new: PostgreSQL for the test run
├── integration/conftest.py, test_database_startup.py, test_compose.py   # new
├── unit/test_database_startup.py, test_database_setup.py, test_compose.py   # new
└── unit/conftest.py, test_settings.py, test_settings_loader.py, test_env_example.py, test_checks.py   # change
pyproject.toml, uv.lock                                # change: dependencies, import-linter
.github/workflows/ci.yml                               # change: PostgreSQL service
README.md, config/README.md                            # change
docs/brd/08-configuration.md                           # change: settings, environment-only table
docs/architecture/test-strategy.md                     # change: integration tests from Phase 1
docs/phases/phase-01-foundation.md                     # change: open question 2
```

**Structure Decision**: the layout in `docs/architecture/context.md`, which already has `infrastructure/database/`.

## Notes for later slices

- **Slice 6**: the app container uses the `prod` profile by default and reads `config/local/` through a read-only mount. `health` calls the step and prints a `DatabaseError` as one plain line. In the app container, `database.host` is the service name and the port is 5432, whatever `AIR_DATABASE__PORT` is on the host.
- **Slice 7**: the guard against external connections must allow the test database and Docker's local connection.
- **Phase 2**: add `script.py.mako`, and the table definitions in `env.py`, for generating migrations. All pending migrations run in one transaction, so a statement that cannot, such as `CREATE INDEX CONCURRENTLY`, is not possible.
- **Phase 5**: back up before migrations are applied, not only before the update step.

## Complexity Tracking

No violations.
