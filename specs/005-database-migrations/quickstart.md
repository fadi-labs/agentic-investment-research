# Quickstart: verify database and migrations

Run from the repository root in PowerShell, in a fresh clone of the slice's branch, with Docker running. Use a separate clone: step 5 deletes the Compose database. If another clone has used Docker Compose, set `$env:COMPOSE_PROJECT_NAME = "air-quickstart"` first, so that its data is not touched. Expected messages are in [contracts/database.md](contracts/database.md).

## 1. Missing credentials (US3)

```powershell
uv sync
docker compose up --wait
$LASTEXITCODE
```

Expected: a message that names `AIR_DATABASE__USER` or `AIR_DATABASE__PASSWORD`, and a non-zero exit code.

## 2. Start PostgreSQL (US3)

Port 5433 avoids a PostgreSQL that is already running.

```powershell
@"
AIR_DATABASE__USER='research'
AIR_DATABASE__PASSWORD='p@/:%`$x#y z'
AIR_DATABASE__PORT=5433
"@ | Out-File -Encoding ascii .env
docker compose up --wait
docker compose port postgres 5432
```

Expected: the service is healthy, and the port is `127.0.0.1:5433`.

## 3. Start-up step (US1, US2)

```powershell
$step = "from agentic_investment_research.interfaces.composition import load_settings, prepare_database; prepare_database(load_settings()); print('ready')"
uv run python -c $step
uv run python -c $step
docker compose exec postgres psql -U research -d research_dev -c "\dt"
docker compose down
docker compose up --wait
docker compose exec postgres psql -U research -d research_dev -c "table alembic_version"
```

Expected: `ready` twice. The only table is `alembic_version`, and after the restart it still holds `0001`.

## 4. Demo database (US4)

```powershell
$env:AIR_PROFILE = "demo"
uv run python -c $step
docker compose exec postgres psql -U research -d postgres -c "\l"
$env:AIR_DATABASE__NAME = "research"
uv run agentic-investment-research health
Remove-Item Env:AIR_PROFILE, Env:AIR_DATABASE__NAME
```

Expected: `ready`, and both `research_dev` and `research_demo` are listed. Then `health` exits with code 1, and the message names `AIR_DATABASE__NAME`.

## 5. Clean up

```powershell
docker compose down --volumes
Remove-Item .env
```

## 6. All checks (US2, US5)

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run lint-imports
uv run pytest -n auto
docker ps --filter "label=org.testcontainers=true"
```

Expected: every check exits 0, no test is skipped, and no container is listed after about 10 seconds.

## 7. CI (US5)

Push the branch and open the CI run. Expected: the `checks` job starts a PostgreSQL service container, and the test step passes with 0 skipped.
