# Quickstart: Health and one-command stack

How to check the slice by hand. The automated tests cover the same scenarios; this is for the review and for the 15-minute measurement (User Story 7).

## Prerequisites

git, Docker with Compose v2.24 or later, and uv 0.13.10 or later. Nothing else installed.

## 1. Clean clone to working `health` (time this)

Start a timer, then follow only the README's "Set up" section on a clean clone:

```shell
git clone https://github.com/fadi-labs/agentic-investment-research.git
cd agentic-investment-research
cp .env.example .env            # then set AIR_DATABASE__USER and AIR_DATABASE__PASSWORD
uv sync
docker compose up --build       # expect the six health lines, then "app-1 exited with code 0"
uv run agentic-investment-research health   # on the host, dev profile; exit code 0
uv run pytest -n auto           # all pass, none skipped
```

Stop the timer. Record the minutes, the machine and the network in the completion record of `docs/phases/phase-01-foundation.md`. Expected: under 15 minutes (SC-006).

## 2. What `health` reports

| Try | Expected (see [contracts/health.md](contracts/health.md)) |
| --- | --- |
| No provider keys in `.env` | Three `missing, set AIR_PROVIDERS__...` lines; exit 0 |
| `AIR_PROVIDERS__FINNHUB_API_KEY='fake-finnhub-key-0001'` | `finnhub key: set`; the value appears nowhere in the output or logs |
| No `AIR_MODELS__ENDPOINT` | `foundry: not configured, set AIR_MODELS__ENDPOINT` |
| An endpoint, default credential chain | `foundry: configured, not checked` |
| `docker compose stop postgres`, then `health` on the host | `database: failed. The database cannot be reached...`; exit 1 within `connect_timeout_seconds` + 1 s, plus Python start-up (about 1 s) when timed as a whole process |
| `AIR_POLICY__NOPE=1` in `.env` | Only the settings message; exit 1 |

## 3. The stack

| Try | Expected (see [contracts/stack.md](contracts/stack.md)) |
| --- | --- |
| `docker compose ps -a` after `up` | `postgres` running, `app` exited (0), no dashboard |
| `docker compose run --rm app config show` | `# profile: prod` |
| `AIR_PROFILE=demo` in `.env`, then `docker compose run --rm app health` | `profile demo`, database `research_demo` |
| `AIR_DATABASE__PORT=5433` in `.env`, then `docker compose up --build` | `health` passes; the host reaches PostgreSQL on 5433 |
| Remove `config/local/`, then `docker compose up` | Starts; no `config/local/` created on the host |
| `docker compose run --rm --entrypoint sh app -c "touch /app/config/x"` | Fails: read-only |
| `docker compose run --rm --entrypoint id app` | `uid=10001(app)` |
| `docker compose run --rm --entrypoint ls app -A /app` | `.venv`, `config` and `.env`. `.env` is mounted read-only by Compose at run time; the image alone holds only `.venv` and `config` |

## 4. Traces

```shell
docker compose up -d aspire-dashboard
```

1. Open `http://localhost:18888`. It is not reachable from another machine.
2. With `AIR_LOGGING__TRACING={exporter: otlp}` in `.env`, run `uv run agentic-investment-research health`. A `health` trace appears under Traces.
3. Run the container command from the README. A second `health` trace appears.
4. `docker compose stop aspire-dashboard`, then `health` on the host: a `trace_export_failed` log line, the same six lines and exit code.

## 5. Checks

The checks in `CLAUDE.md` pass. CI on the pull request passes, including the image and stack tests.
