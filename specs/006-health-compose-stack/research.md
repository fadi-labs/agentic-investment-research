# Research: Health and one-command stack

Facts marked **tested** were checked on 2026-12-09 with Docker 29.9.2 and Docker Compose v5.7.0 on Windows 11, using throwaway containers.

## R1. How "one command" behaves with a container that exits

- **Decision**: The `postgres` service gets `attach: false`. Plain `docker compose up --build` then shows only the app's output, returns when the app container exits, and leaves PostgreSQL running. CI and the tests use `docker compose up --build --exit-code-from app` or `docker compose ps` when they need the exit code.
- **Tested**:
  - `docker compose up --wait` fails with `container ... exited (0)` even when the one-shot container succeeds. It cannot be the start command.
  - Plain `up`, with every service attached, never returns while PostgreSQL runs.
  - With `attach: false` on PostgreSQL, plain `up` returns when the app exits, and PostgreSQL keeps running. Its own exit code is 0 even when the app fails, but the output ends with `app-1 exited with code N`.
  - `up --exit-code-from app` returns the app's code, but stops PostgreSQL.
  - `docker compose run --rm app` starts PostgreSQL, waits for it to be healthy, returns the app's code and leaves PostgreSQL running.
- **Rationale**: This meets phase AC 1 and keeps PostgreSQL available for `uv run` on the host. The README tells the user to read the last line, and that `docker compose run --rm app health` gives a real exit code.
- **Alternatives**: A long-running app process (against ADR-0018); `--exit-code-from` as the README command (stops the database the host needs); two commands (`up -d` then `logs`).

## R2. `config/local/` that may not exist

- **Decision**: Mount the whole host `./config` read-only at `/app/config`. It contains the defaults, the profiles and `config/local/` if it exists.
- **Tested**: A bind mount of a missing folder with `create_host_path: false` stops Compose (`bind source path does not exist`). With the short syntax, Docker creates the folder on the host, which the spec forbids.
- **Rationale**: The parent folder always exists, so the container starts with or without `config/local/`, and nothing is created on the host. The mount shadows the copy in the image, which is the same checkout because Compose builds the image from it.
- **Alternatives**: An entrypoint script that looks for a mount (more code, still needs the folder); asking the user to create `config/local/` (fails the spec).

## R3. Secrets in the container

- **Decision**: Mount the host `.env` read-only at `/app/.env`, with `create_host_path: false`. The app reads it with its own parser, exactly as on the host. Compose's `environment:` sets only `AIR_PROFILE`, `AIR_DATABASE__HOST` and `AIR_DATABASE__PORT`, which override `.env` (slice 2 precedence).
- **Rationale**: Compose's `env_file` parser differs from the app's (comments, `export`, quoting), so the same `.env` could mean different things on the host and in the container. A mount keeps one parser and one set of error messages. A missing `.env` is already an error for Compose (slice 5), so `create_host_path: false` changes nothing for the user.
- **Alternatives**: `env_file: .env` (two parsers); listing each variable in `environment:` (nine entries to keep in step with brd/08).

## R4. Profile in the container

- **Decision**: `AIR_PROFILE: ${AIR_PROFILE:-prod}` in `environment:`.
- **Rationale**: `:-` also replaces an empty value, so the empty `AIR_PROFILE=` from `.env.example` gives `prod`. Because the variable is set in the process, it overrides `.env` in the app. A value such as `AIR_PROFILE=# demo` is a known edge: Compose reads it as the text `# demo`, and the app then reports an unknown profile. The README says to write a plain profile name.

## R5. The image

- **Decision**: Two stages. A build stage copies `uv` 0.13.10 from its pinned image and runs `uv sync --locked --no-dev --no-editable`. The final stage is `python:3.13.18-slim-trixie`, copies only `/app/.venv` and `config/`, creates user `app` (uid and gid 10001), and runs `USER 10001:10001`, `ENTRYPOINT ["agentic-investment-research"]`, `CMD ["health"]`. `PYTHONDONTWRITEBYTECODE=1`.
- **Pins** (tested with `docker buildx imagetools inspect`):
  - `python:3.13.18-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7`
  - `ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f`
- **Tested**: A draft of this image builds, runs `health` with `--read-only`, runs as uid 10001, and contains the Alembic migrations in the installed package. Size 268 MB.
- **`.dockerignore`**: an allow-list. It starts with `*`, then allows `pyproject.toml`, `uv.lock`, `src/` and `config/`, then excludes `config/local/`, `**/.env`, `**/.env.*`, `**/*.pem`, `**/*.pfx`, `**/*.key` and `**/__pycache__/`. A new file in the repository is then left out by default.
- **Compose hardening**: `read_only: true`, `cap_drop: [ALL]` and `security_opt: [no-new-privileges:true]` on the app service. Nothing in this slice writes to disk.
- **Alternatives**: one stage with uv in the final image (bigger, and a build tool at run time); a distroless base (no shell for the tests' file checks, and a second Python build to trust).

## R6. Aspire Dashboard

- **Decision**: Service `aspire-dashboard` with `profiles: [dashboard]`, image `mcr.microsoft.com/dotnet/aspire-dashboard:13.6.5@sha256:e2b7cf9a4ead932de46c6fa2a289c7d6159cfcf06a51aa65f38253a8fae75407`, and `ASPIRE_DASHBOARD_UNSECURED_ALLOW_ANONYMOUS: "true"`. Ports, both on `127.0.0.1`:
  - web page: `${DASHBOARD_PORT:-18888}` to 18888
  - OTLP over HTTP: `${DASHBOARD_OTLP_PORT:-4318}` to 18890
- **Tested**: With the OTLP port published as 4318, `health` on the host with `AIR_LOGGING__TRACING={exporter: otlp}` and the default `otlp_endpoint` (`http://localhost:4318/v1/traces`) sends its span, and `GET /api/telemetry/traces` on the web port returns it. So the host needs no other address, and the tests can read the dashboard without a browser.
- **From the container**: `http://aspire-dashboard:18890/v1/traces`, which the `otlp_endpoint` validator accepts. The README gives `docker compose run --rm -e "AIR_LOGGING__TRACING={exporter: otlp, otlp_endpoint: 'http://aspire-dashboard:18890/v1/traces'}" app health`.
- **Port variables** are not `AIR_` names, because the app refuses unknown `AIR_` variables in `.env`.
- **Start**: `docker compose up -d aspire-dashboard`. Naming the service enables its profile, and a plain `up` leaves it out.
- **Rationale**: The 13.6 line is current (tags listed from `mcr.microsoft.com` on 2026-12-09). The gRPC port 18889 and the MCP port 18891 are not published, because the app sends OTLP over HTTP only.
- **Alternatives**: Jaeger (another UI, no gain); keeping the sign-in token (it changes on each start and must be read from the logs, while only the local host can connect).

## R7. Where the checks live

- **Decision**: `application/health.py` builds the report from the settings and a database step passed in as a callable. `interfaces/cli/main.py` prints it. The Foundry rule and the variable names are plain functions, unit-tested without a database.
- **Rationale**: `application` may not import `infrastructure` (context.md). The CLI already gets the database step from `composition.prepare_database`. The unit tests replace that step, so the many CLI tests that use `health` as their simple command keep running without PostgreSQL.
- **Variable names**: derived as `AIR_<AREA>__<FIELD>` in capitals, the rule in brd/08, and checked against `.env.example` by a test.

## R8. How CI builds the image and starts the stack

- **Decision**: New integration tests build the image and start the stack through `docker compose`, each as its own project, so they run locally and in the existing `checks` job. CI gains no separate job. Its `timeout-minutes` goes from 10 to 20, for the image build and the dashboard image download.
- **Rationale**: One place for the behaviour, and the same tests locally. The tests use only a throwaway `.env` in a temporary folder, as the slice 5 Compose test does. Nothing is pushed.
- **Alternatives**: A separate `image` job with shell steps (duplicates the tests, and does not run locally).

## R9. Secret fragments in the output

- **Decision**: The fake secrets are made of letters outside `0-9a-f`, are distinct, and are at least 24 characters long. The check searches for every 8-character part of each.
- **The endpoint** must have the form `https://<resource>.openai.azure.com/openai/v1/`, so only its resource name is searched. The fixed parts are not secret.
- **Rationale**: The settings hash and run ids are hexadecimal, so a fake value that is also hexadecimal could match by chance and make the test flaky.
