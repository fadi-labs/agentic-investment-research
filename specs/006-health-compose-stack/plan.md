# Implementation Plan: Health and one-command stack

**Branch**: `feat/spec-006-health-compose-stack` | **Date**: 2026-12-09 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/006-health-compose-stack/spec.md`

## Summary

`health` becomes a real check. It reports the configuration, brings the database up to date through the slice 5 start-up step, reports which provider keys are set, and says whether Foundry is configured, without requesting a token. A two-stage, non-root image and an `app` service in Docker Compose let `docker compose up --build` start PostgreSQL and run `health`. An optional Aspire Dashboard service receives traces from the host and the container. New integration tests build the image and start the stack, so CI checks both on every push. The README becomes a complete setup guide.

The reasons and tested Docker behaviour are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13 (3.13.18 in the image), `uv` 0.13.10

**Primary Dependencies**: as in slice 5. No new Python dependency

**Storage**: PostgreSQL 16.16 from slice 5. Nothing new is stored

**Testing**: pytest. Unit tests replace the database step; integration tests use a real PostgreSQL, a real image build and a real `docker compose`

**Target Platform**: Windows 11 with Docker Desktop locally, `ubuntu-24.04` in CI; the image is `linux/amd64` or `linux/arm64`, whichever the host builds

**Project Type**: CLI application, single package, plus a container image

**Performance Goals**: clean clone to working `health` in under 15 minutes (SC-006)

**Constraints**: no secret or part of one in any output; no token request; image without personal files and not run as root; ports only on `127.0.0.1`

**Scale/Scope**: six report lines, one image, two new Compose services

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Not touched |
| II. Tested behaviour | Pass. Keeping secrets out of the output and personal files out of the image is test-first. Every scenario has a test; only the 15-minute measurement is manual, recorded in the completion record |
| III. Private by default | Pass. Secrets reach the container only through the read-only `.env` mount; the image is built from an allow-list; tests use throwaway values |
| IV. Configuration over constants | Pass. No new business value. Image pins, ports and the user id are deployment files |
| V. Layered modular monolith | Pass. `application/health.py` receives the database step as a callable and imports no `infrastructure` |
| VI. Evidence with provenance | Not touched |
| VII. Untrusted input, read-only tools | Pass. Database text is still never shown |
| VIII. Bounded and idempotent | Pass. `health` uses the slice 5 time limits; running it again changes nothing |
| IX. One slice at a time | Pass. No token check, certificate mount, provider call or long-running process |

This follows ADR-0002, ADR-0009, ADR-0015 and ADR-0018. No new ADR: the image and Compose services are easy to replace, and the dashboard is optional.

## Design

### Parts

| File | Responsibility |
| --- | --- |
| `application/health.py` (new) | `HealthReport`, `Check`, `check_health(loaded, prepare_database)`, the Foundry rule and the variable names ([data-model.md](data-model.md)) |
| `application/database.py` | "Unreachable" text names `docker compose up --wait postgres` |
| `interfaces/cli/main.py` | `health` calls `check_health` with `composition.prepare_database`, prints the six lines, returns `failed` if the database check failed |
| `Dockerfile`, `.dockerignore` (new) | The image ([contracts/stack.md](contracts/stack.md)) |
| `docker-compose.yml` | `attach: false` on `postgres`; new `app` and `aspire-dashboard` services |
| `.github/workflows/ci.yml` | `timeout-minutes: 20` for the `checks` job |

### `health`

1. Settings load as for every command. A `SettingsError` stops the command before `health` runs (unchanged).
2. `check_health` builds the configuration line from the profile, `SETTINGS_VERSION` and `settings_hash`, the same values as `config show`.
3. It calls the database step. `DatabaseError` becomes `database: failed. <text>`; anything else propagates to the existing unexpected-error handling.
4. It adds the three key lines and the Foundry line from the settings alone.
5. The CLI prints the lines to standard output, flushes, and returns `ok` or `failed`. The log and span are unchanged.

Variable names come from one function, `AIR_<AREA>__<FIELD>` in capitals, so that the key and Foundry lines cannot drift from brd/08. A unit test checks each name against `.env.example`.

### Image and Compose

As in [contracts/stack.md](contracts/stack.md) and research R1 to R6:

- The `.dockerignore` is an allow-list, so a new file is left out unless allowed.
- `.env` and `config/` are mounted read-only rather than copied. The app reads `.env` with its own parser.
- Compose sets `AIR_PROFILE`, `AIR_DATABASE__HOST` and `AIR_DATABASE__PORT` as process variables, which override `.env`.
- `attach: false` on `postgres` makes plain `up` return when `health` ends.

### Test design

| File | Covers |
| --- | --- |
| `tests/unit/test_health.py` (new) | US1.1, US1.3, US1.5 (every row), US1.6, line order and texts, variable names against `.env.example`, `DatabaseError` per kind (US1.4) with a fake step |
| `tests/unit/test_cli.py` | `health` output and exit codes through `main()`, US2.1 (the step is never called), US3 in subprocesses at `DEBUG` with the console exporter. An autouse fixture replaces `composition.prepare_database`, so the existing tests that use `health` need no database |
| `tests/unit/test_compose.py` | Rewritten for three services: pins, `attach: false`, profile, ports on `127.0.0.1`, read-only mounts, app environment, hardening, depends-on condition |
| `tests/unit/test_dockerignore.py` (new) | The allow-list rules, read from the file |
| `tests/integration/test_health.py` (new) | US1.2 and US3.2 against a real PostgreSQL: a missing database, one behind, and wrong credentials with seeded fake secrets |
| `tests/integration/test_image.py` (new) | US5.1, US5.2: build from a temporary copy with planted `.env`, `.env.local`, `data/`, `config/local/` and `cert.pem`, then inspect the image |
| `tests/integration/test_stack.py` (new) | US4.1 to US4.6 and US6.1 to US6.5 with the real `docker compose`, each test its own project, ports and `.env` |

- **Secret search** (US3, research R9): one helper takes the output and the seeded values, and fails on any 8-character part of a value.
- **Image build once per worker**, tagged with a random name and removed afterwards. BuildKit's cache makes later builds quick.
- **Stack tests** copy the slice 5 Compose fixture: their own project name, free ports for PostgreSQL and the dashboard, and `--env-file` in a temporary folder that holds `.env` and `config/`. The app's mounts point there, not to the repository, so a developer's own `.env` and `config/local/` are never read.
- **Dashboard traces** are read from `GET /api/telemetry/traces` on the web port (research R6).
- **US7** is the manual measurement in [quickstart.md](quickstart.md); its README content is checked in review.

## Project Structure

### Documentation (this feature)

```text
specs/006-health-compose-stack/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── contracts/health.md, contracts/stack.md
├── quickstart.md
├── checklists/requirements.md
└── tasks.md             # from /speckit-tasks
```

### Source Code (repository root)

```text
Dockerfile                                             # new
.dockerignore                                          # new
docker-compose.yml                                     # change: app, aspire-dashboard, attach: false
src/agentic_investment_research/
├── application/health.py                              # new
├── application/database.py                            # change: one message
└── interfaces/cli/main.py                             # change: health
tests/
├── unit/test_health.py, test_dockerignore.py          # new
├── unit/test_cli.py, test_compose.py                  # change
└── integration/test_health.py, test_image.py, test_stack.py   # new
.github/workflows/ci.yml                               # change: timeout
README.md                                              # change: setup guide, stack, dashboard
docs/architecture/test-strategy.md                     # change: image and stack tests
docs/phases/phase-01-foundation.md                     # change: coverage note, completion record time
```

**Structure Decision**: the layout in `docs/architecture/context.md`. The check logic is application code; only `composition.py` touches `infrastructure`.

## Notes for later slices

- **Phase 3**: add the token check to the Foundry line (FR-098), mount the certificate read-only in the `app` service, and decide whether `azure_cli` belongs in the container's chain, since the image has no Azure CLI.
- **Phase 2 and later**: each command that needs data calls `composition.prepare_database` first, as `health` does. Commands that write files need a writable mount, because the app container's file system is read-only.
- **Phase 5**: `data/` will need a mount for reports and backups.

## Complexity Tracking

No violations.
