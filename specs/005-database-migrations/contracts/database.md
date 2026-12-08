# Contract: database

## Start-up step

`prepare_database(loaded)` in `interfaces/composition.py` returns nothing when the database is up to date, and otherwise raises `DatabaseError`. The text of the error is safe to print. It is always one of these:

| Kind | Text |
| --- | --- |
| Not set | `The database user name or password is not set. Set AIR_DATABASE__USER and AIR_DATABASE__PASSWORD, for example in .env.` |
| Unreachable | `The database cannot be reached. Start it with "docker compose up --wait", or check database.host and database.port.` |
| Refused | `The database refused the sign-in. Check AIR_DATABASE__USER and AIR_DATABASE__PASSWORD.` |
| Not allowed | `The database does not exist, and the database user may not create it. Give the user that right, or check database.name.` |
| Migration failed | `Database migration <id> failed. No migration was applied.` |
| Too slow | `Preparing the database took too long. No migration was applied. Try again, or raise database.migration_timeout_seconds.` |
| Newer | `The database was made by a newer version of the app. Update the app.` |
| Other | `The database could not be prepared. No migration was applied.` |

`<id>` is the migration's own four-digit id. A connection that is lost halfway counts as "Other".

## Docker Compose

| Command | Result |
| --- | --- |
| `docker compose up --wait` | Returns when PostgreSQL is healthy. Exits non-zero and names the variable if a credential is missing or empty |
| `docker compose down` | Stops PostgreSQL and keeps the data |
| `docker compose down --volumes` | Stops PostgreSQL and **deletes all data**, of every profile |

| Variable | Used for |
| --- | --- |
| `AIR_DATABASE__USER`, `AIR_DATABASE__PASSWORD` | The database owner, created at the first start only |
| `AIR_DATABASE__PORT` | The port on `127.0.0.1`, 5432 if not set |

Compose does not read `config/`, so a changed port belongs in `.env`, not in `config/local/database.yaml`.

## Test runs

| Variable | Meaning |
| --- | --- |
| `TEST_POSTGRES_PORT` | Port of a throwaway PostgreSQL on `127.0.0.1`, with user name and password `test`. If it is not set, the tests start their own with Docker |
