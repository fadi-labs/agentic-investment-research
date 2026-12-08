# Research: Database and migrations

Results marked "tested" come from throwaway scripts on Windows on 2026-12-08, with Docker 29.9.2, Docker Compose 5.7.0 and the versions in [plan.md](plan.md), unless another version is given.

## 1. Database driver

**Decision**: `psycopg[binary]` 3.3.9.

**Rationale**: it is SQLAlchemy's current driver for PostgreSQL, and the binary package needs no compiler or PostgreSQL installation on Windows. 3.3.10 came out on the day of planning, so the previous version is used.

**Alternatives considered**: `pg8000`, which is pure Python and gives error codes at sign-in, but is less widely used.

## 2. Telling connection failures apart

**Decision**: check whether the server asked for a password, and never read the error text.

**Rationale**: psycopg gives no error code for a failed connection (tested). The text contains the user name and depends on the server's language.

| Situation | Result (tested) |
| --- | --- |
| Wrong password or user name | `used_password` is true |
| Database missing | `used_password` is true, so it looks the same |
| Closed port, unknown host, server that never answers | No connection object |

Connecting to the `postgres` database first removes the second case. One gap remains: a server with no free connections can be reported as a refused sign-in.

## 3. `PG*` variables

**Decision**: remove them from the process environment before connecting.

**Rationale**: with all connection values passed explicitly, `PGHOST`, `PGUSER`, `PGPASSWORD` and `PGDATABASE` have no effect. `PGHOSTADDR`, `PGSERVICE`, `PGREQUIREAUTH`, `PGCHANNELBINDING` and `PGTARGETSESSIONATTRS` still broke the connection. Removing each one from the running process worked (all tested, with a server that needs a password).

## 4. Time limits

**Decision**: `statement_timeout` before each statement, plus a background thread that the caller stops waiting for.

**Rationale**:

- Setting the time before each statement ended a 5-second statement after 0.33 seconds with a limit of 0.3, and rolled back the table created before it (tested).
- It does not help if the server stops answering, so the caller has its own limit.
- `connect_timeout=1` takes 2 seconds (tested).
- On Windows, Ctrl+C does not interrupt a 3-second wait, but does interrupt waits of 0.1 seconds (tested).

**Alternatives considered**: `transaction_timeout`, which needs PostgreSQL 17.

## 5. Running Alembic

**Decision**: `alembic.command.upgrade`, with our own open connection handed to `env.py`.

**Rationale**: this is Alembic's documented way to share a connection. Both migrations were rolled back when the surrounding transaction failed, and it works in a background thread (tested). There is no `alembic.ini`, so nothing replaces the log handlers.

**Alternatives considered**: running without `env.py`. It works (tested), but uses private Alembic functions.

## 6. Creating the database

**Decision**: the step creates it, under a lock in the `postgres` database.

**Rationale**: `CREATE DATABASE` copies a template database and can fail if another session is doing the same. The lock avoids this.

## 7. Docker image

**Decision**: the Debian image `16.16-trixie`, pinned by digest.

**Rationale**: the Alpine image has limited support for language-specific sorting, and Danish text will be stored. Moving to another base image later can change the sort order and require rebuilding indexes, so the newest Debian version is used from the start.

## 8. `.env` in Docker Compose and the app

**Decision**: both read the same `.env`, with secrets in single quotes.

**Rationale**: the password `p@/:%$x#y \z "q` in single quotes gave the same value in both, as did `\\` and `\'` (tested). An empty or missing variable stops Compose with a message that names it (tested).

## 9. PostgreSQL in tests

**Decision**: one container per test run, started by the main pytest process.

**Rationale**:

| Option, with 48 small tests | Time (tested) |
| --- | --- |
| One container per worker, 16 workers | 23 s |
| One container, one worker | 8 s |

`--dist loadgroup`, which should keep the database tests on one worker, has no effect with pytest 9.2.0 and pytest-xdist 3.8.0 (tested).

Testcontainers opens its port to the network (tested). Such a database holds only test data and exists for seconds. Testcontainers also starts a small helper container, Ryuk, which removes the database if a test run is killed.

`testcontainers.postgres` gives a deprecation warning (tested). `testcontainers.community.postgres` replaces it.
