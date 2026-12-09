# Contract: image and Docker Compose stack

## Services in `docker-compose.yml`

| Service | Started by plain `up` | Image | Ports on the host |
| --- | --- | --- | --- |
| `postgres` | yes, without showing its logs (`attach: false`) | as in slice 5 | `127.0.0.1:${AIR_DATABASE__PORT:-5432}` |
| `app` | yes, after `postgres` is healthy; runs `health` and exits | built from `Dockerfile` | none |
| `aspire-dashboard` | no (`profiles: [dashboard]`) | `mcr.microsoft.com/dotnet/aspire-dashboard:13.6.5@sha256:e2b7cf9a4ead932de46c6fa2a289c7d6159cfcf06a51aa65f38253a8fae75407` | `127.0.0.1:${DASHBOARD_PORT:-18888}` web page, `127.0.0.1:${DASHBOARD_OTLP_PORT:-4318}` OTLP over HTTP |

## The `app` service

| Item | Value |
| --- | --- |
| Build | `.` with `Dockerfile`; image name `${APP_IMAGE:-agentic-investment-research:local}`. Leave `APP_IMAGE` unset in normal use; the tests set it to a throwaway name so they never touch the developer's image |
| Command | `health` by default; any CLI command through `docker compose run --rm app <command>` |
| `AIR_PROFILE` | `${AIR_PROFILE:-prod}` |
| `AIR_DATABASE__HOST`, `AIR_DATABASE__PORT` | `postgres`, `5432`, whatever `.env` says |
| Mounts, all read-only | `./.env` at `/app/.env` (must exist); `./config` at `/app/config` |
| Hardening | `read_only: true`, `cap_drop: [ALL]`, `security_opt: [no-new-privileges:true]` |
| Depends on | `postgres`, condition `service_healthy` |
| Restart | `no` |

## The image

| Item | Value |
| --- | --- |
| Base | `python:3.13.18-slim-trixie`, pinned by digest |
| User | `app`, uid and gid 10001 |
| Entry point | `agentic-investment-research`, default argument `health` |
| Working folder | `/app`, holding `.venv/` and `config/` only |
| Never contains | `.env`, `.env.*`, `data/`, `config/local/`, `*.pem`, `*.pfx`, `*.key`, tests, docs, `.git` |
| Published | never |

## Commands (README)

| Task | Command | Result |
| --- | --- | --- |
| Build and start the stack, run `health` | `docker compose up --build` | Shows only the app's output. Ends with `app-1 exited with code 0` when `health` passed. PostgreSQL keeps running |
| Start only the database | `docker compose up --wait postgres` | As in slice 5 |
| Run another command in the stack | `docker compose run --rm app <command>` | Starts PostgreSQL if needed; returns the command's exit code |
| Start the dashboard | `docker compose up -d aspire-dashboard` | Web page at `http://localhost:18888`, without sign-in |
| Send traces from the host | `AIR_LOGGING__TRACING={exporter: otlp}` in `.env` | The default `otlp_endpoint` reaches the dashboard |
| Send traces from the container | `docker compose run --rm -e "AIR_LOGGING__TRACING={exporter: otlp, otlp_endpoint: 'http://aspire-dashboard:18890/v1/traces'}" app health` | The trace of that command reaches the dashboard |
| Stop everything, keep the data | `docker compose --profile dashboard down` | |
| Reset the database | `docker compose down --volumes` | Deletes all data, as in slice 5 |
