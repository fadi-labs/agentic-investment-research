# Feature Specification: Health and one-command stack

**Feature Branch**: `feat/spec-006-health-compose-stack`

**Created**: 2026-12-09

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 1, slice 6 in `docs/phases/phase-01-foundation.md` | **BRD**: FR-090, FR-093, NFR-060 | **ADRs**: ADR-0002, ADR-0009, ADR-0015, ADR-0018

**Input**: User description: "Phase 1, slice 6 "Health and one-command stack" from docs/phases/phase-01-foundation.md. Make the health command report database, configuration, provider-key and Foundry configuration status without printing secrets. Add the app image and Docker Compose service so one command starts the stack, build the image in CI, add the Aspire Dashboard as an optional service for viewing traces, and complete the README setup guide. Do not acquire a Foundry token yet. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-090, FR-093, NFR-060, ADR-0002, ADR-0009."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first; here, that is keeping secrets out of the `health` output, logs and traces, and keeping personal files out of the image. Pure configuration may use a named verification command instead.

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation, unless a story says otherwise. "The start-up step" is the shared step from slice 5 that creates the database if needed and applies pending migrations. "The stack" is PostgreSQL and the app container, started by Docker Compose. "Secrets" are the nine environment-only settings in brd/08 (the database user name and password, three provider keys, and the Foundry endpoint, client id, tenant id and certificate path).

### User Story 1 - See what works and what is missing (Priority: P1)

The investor runs `health` and sees, one line per check, whether the configuration loaded, whether the database is usable and up to date, which provider keys are set, and whether Foundry is configured. Nothing on screen is a secret.

**Why this priority**: This is FR-093. It is the first thing the investor runs after setup, and the first command that uses the database.

**Independent Test**: Run `health` against a test PostgreSQL with combinations of provider keys and Foundry settings set to fake values, and compare the output and exit code.

**Acceptance Scenarios**:

1. **Given** valid settings and a reachable database, **When** `health` runs, **Then** it prints one line for each check below and exits 0.

   | Check | The line says |
   | --- | --- |
   | Configuration | ok, with the profile, settings version and settings hash |
   | Database | ok, with the database name, and that it is at the latest migration |
   | Each provider key: Twelve Data, EODHD, Finnhub | `set` or `missing`, and the name of the variable to set when missing |
   | Foundry | `not configured` or `configured, not checked` (Scenario 5) |

2. **Given** a database that does not exist yet or is behind, **When** `health` runs, **Then** the start-up step brings it to the latest migration and the database line says ok.
3. **Given** no provider key set, **When** `health` runs, **Then** each key line says `missing` and the exit code is still 0.
4. **Given** each database failure in slice 5, User Story 2 (credentials not set, unreachable, sign-in refused, not allowed to create, migration failed, too slow, newer version), **When** `health` runs, **Then** it prints the configuration line, then the slice 5 message for that failure, and exits non-zero within the slice 5 time limits plus one second, counted from when `health` starts its checks (interpreter start-up is not counted). The provider and Foundry lines are still printed.
5. **Given** these Foundry settings, **When** `health` runs, **Then** the Foundry line says what the table gives, and it never makes the exit code non-zero.

   | Settings | The line says |
   | --- | --- |
   | No endpoint | `not configured`, and that `AIR_MODELS__ENDPOINT` is missing |
   | An endpoint, and `azure_cli` in `models.auth.credential_chain` | `configured, not checked` |
   | An endpoint, a chain of only `environment`, and the client id, tenant id and certificate path all set | `configured, not checked` |
   | An endpoint, a chain of only `environment`, and one or more of those three missing | `not configured`, and the names of the missing variables |

6. **Given** any of the above, **When** `health` runs, **Then** no token is requested and no provider or Foundry address is contacted.

---

### User Story 2 - Invalid configuration stops `health` (Priority: P1)

If the settings are invalid, `health` fails with the existing settings message, so the investor fixes the configuration before anything else.

**Why this priority**: Every other check depends on the settings. A green `health` with broken settings would mislead.

**Independent Test**: Run `health` with an invalid setting in each source and check the message and exit code.

**Acceptance Scenarios**:

1. **Given** an invalid or unknown setting in YAML, `.env` or an environment variable, **When** `health` runs, **Then** it prints the slice 2 and 3 settings message, no check lines, and exits non-zero without connecting to the database.

---

### User Story 3 - No secret is ever shown (Priority: P1)

The investor can paste the `health` output, its logs and its trace into a bug report without exposing a secret.

**Why this priority**: FR-093 forbids it, and threats T4 and T16 depend on it.

**Independent Test**: Seed every secret with a distinct fake value, run `health` in each outcome of Stories 1 and 2, and search standard output, standard error and the exported trace for each value and for any part of it of 8 characters or more.

**Acceptance Scenarios**:

1. **Given** fake values for all nine secrets, **When** `health` succeeds, **Then** none of them, nor a part of 8 or more characters, appears in standard output, standard error or the trace.
2. **Given** the same values, **When** `health` fails on the database or on the settings, **Then** the same holds.
3. **Given** the same values, **When** `health` runs at the most detailed log level with the console trace exporter, **Then** the same holds.

---

### User Story 4 - One command starts the stack (Priority: P1)

On a prepared clone (a filled-in `.env`), one Docker Compose command builds the app image, starts PostgreSQL, applies the migrations and runs `health` in the app container. Other commands run in the same container image on demand.

**Why this priority**: This is FR-090 and NFR-060.

**Independent Test**: With throwaway credentials, run `docker compose up` on a clean checkout and read the app container's output and exit code.

**Acceptance Scenarios**:

1. **Given** a prepared clone and no running containers, **When** `docker compose up` runs, **Then** PostgreSQL becomes healthy, the app container starts after it, `health` passes in it, and the app container exits with code 0 while PostgreSQL keeps running.
2. **Given** the running stack, **When** `docker compose run --rm app config show` runs, **Then** it uses the same image, profile and settings as the app container.
3. **Given** `AIR_PROFILE` unset or empty in `.env`, **When** the app container starts, **Then** it uses the `prod` profile. **Given** `AIR_PROFILE=demo`, **Then** it uses `demo`.
4. **Given** a `config/local/` folder on the host, **When** the app container starts, **Then** it reads the investor's own settings from it, and cannot write to it. **Given** no such folder, **Then** the container starts as if it were empty, and no folder is created on the host.
5. **Given** `AIR_DATABASE__PORT=5433` in `.env`, **When** the stack starts, **Then** the host reaches PostgreSQL on 5433 and the app container still reaches it inside Compose. The app container's database host and port are set by Compose and override `.env`.
6. **Given** a database that is unreachable from the app container, **When** `docker compose up` runs, **Then** the app container exits non-zero with the slice 5 message.

---

### User Story 5 - A safe, verified image (Priority: P1)

For the maintainer: the image runs without root rights, holds no personal data or secrets, and every push proves it builds and works.

**Why this priority**: ADR-0009 requires CI to build the image. A real `.env`, `data/` or `config/local/` in an image would leak the investor's secrets and holdings.

**Independent Test**: Build the image from a checkout that contains a `.env`, `data/` and `config/local/` with fake content, then inspect the image.

**Acceptance Scenarios**:

1. **Given** the built image, **When** its default user is inspected, **Then** it is not root, and the app runs as that user.
2. **Given** a checkout with `.env`, other `.env.*` files, `data/`, `config/local/` and certificate files (`*.pem`, `*.pfx`, `*.key`), **When** the image is built, **Then** none of them is in the image. The default `config/*.yaml` files are.
3. **Given** a push or pull request, **When** CI runs, **Then** it builds the image, checks Scenarios 1 and 2, starts the stack with throwaway credentials, and fails if `health` does not pass in the app container. No image is pushed to a registry.

---

### User Story 6 - View traces locally (Priority: P2)

The investor or maintainer can start a local trace viewer when needed, and send traces to it from the host or from the app container.

**Why this priority**: Traces from slice 4 can only go to standard error or an unnamed receiver today. A viewer helps with debugging, but nothing depends on it.

**Independent Test**: Start the viewer, send a trace from a host command and from a container command, and find both in the viewer.

**Acceptance Scenarios**:

1. **Given** a plain `docker compose up`, **When** it runs, **Then** the Aspire Dashboard does not start.
2. **Given** the command from the README, **When** it runs, **Then** the Aspire Dashboard starts from a pinned image, and both its web page and its trace receiver are bound to `127.0.0.1` only.
3. **Given** the running dashboard and the README's settings for the host, **When** `health` runs on the host, **Then** its trace appears in the dashboard.
4. **Given** the running dashboard and the README's settings for the container, **When** `health` runs in the app container, **Then** its trace appears in the dashboard.
5. **Given** no running dashboard and tracing set to it, **When** `health` runs, **Then** it logs `trace_export_failed` as in slice 4, and its result and exit code are unchanged.

---

### User Story 7 - From clean clone to working `health` in 15 minutes (Priority: P1)

A new user follows the README alone, on a machine with the prerequisites, and reaches green tests and a working `health`, both on the host and in the stack.

**Why this priority**: This is a Phase 1 acceptance criterion.

**Independent Test**: The maintainer follows the README on a clean clone, times it, and records the time in the phase file's completion record.

**Acceptance Scenarios**:

1. **Given** a machine with git, Docker and uv, and a clean clone, **When** the README's set-up steps are followed in order, **Then** the checks in `CLAUDE.md` pass, `health` passes on the host and in the stack, and the whole takes under 15 minutes. The measured time and the machine are recorded in the completion record.
2. **Given** the README, **When** it is read, **Then** it explains the `health` output and exit code, the stack commands (start, run another command, stop, reset), the profile used in the container, how to start the dashboard and send it traces, and what the image leaves out.

### Edge Cases

- **No database credentials on the host**: `health` reports it with the slice 5 message and exits non-zero. Slice 5 let `health` pass without a database; that ends here, and the README says so.
- **A provider key that is set but blank or a comment only**: counts as not set (brd/08), so the line says `missing`.
- **Foundry certificate path set, but the file does not exist**: still `configured, not checked`. Reading the file is part of the Phase 3 token check.
- **`credential_chain` with only `azure_cli` in the container**: the line says `configured, not checked`, although the image has no Azure CLI. Phase 3 checks it.
- **`health` with no writable standard output**: behaves as other commands do (slice 4).
- **`.env` missing on `docker compose up`**: Compose stops and names the missing database variable, as in slice 5.
- **The app container started before PostgreSQL is healthy**: it waits for the health check; it does not fail on a database that is still starting.
- **Port of the dashboard already in use**: Docker Compose reports it; the README shows how to change it.
- **`docker compose down --volumes`**: deletes the database as in slice 5. The image and `config/local/` are unaffected.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (FR-093): `health` MUST report, one line each, the configuration, the database, each of the three provider keys and Foundry, as described in User Story 1.
- **REQ-002** (FR-093, FR-092): `health` MUST bring the database up to date through the start-up step from slice 5, and report the result.
- **REQ-003** (FR-093): `health` MUST exit non-zero when the settings are invalid or the database cannot be used, and 0 otherwise. Missing provider keys and the Foundry line MUST NOT change the exit code.
- **REQ-004** (FR-093, ADR-0015): The Foundry line MUST say `not configured` or `configured, not checked`, by the rules in User Story 1, Scenario 5. `health` MUST NOT request a token or contact Foundry or any provider.
- **REQ-005** (FR-093, NFR-010): No secret, nor a part of one of 8 or more characters, MUST appear in the `health` output, logs or traces, in any outcome and at any log level. Missing secrets are named only by their variable.
- **REQ-006** (FR-090, NFR-060, ADR-0002): One Docker Compose command on a prepared clone MUST build the app image, start PostgreSQL, wait until it is healthy, and run `health` in the app container, which then exits. Other commands MUST be runnable in the same service on demand (ADR-0018: no long-running process).
- **REQ-007** (FR-090): The app container MUST use the `prod` profile unless `AIR_PROFILE` is set to another non-empty value, take secrets from `.env`, read `config/local/` from the host read-only, start without that folder, and get its database host and port from Compose.
- **REQ-008** (supporting, NFR-013, T4): The image MUST run as a non-root user, and MUST NOT contain `.env` or other `.env.*` files, `data/`, `config/local/`, or certificate and key files.
- **REQ-009** (FR-095, ADR-0009): CI MUST build the image on every push and pull request, check REQ-008, start the stack with throwaway credentials and fail unless `health` passes in the app container. CI MUST NOT publish the image.
- **REQ-010** (supporting): The Aspire Dashboard MUST be an optional Compose service with a pinned image, not started by a plain `docker compose up`, with its web page and trace receiver reachable only from the local host.
- **REQ-011** (supporting): Base images MUST be pinned by version and digest, as the PostgreSQL image is.
- **REQ-012** (supporting): These MUST be updated: the README set-up guide (User Story 7, Scenario 2), including that `health` now needs the database; `test-strategy.md` if the stack test adds a test kind; and the coverage table in the phase file, where FR-093 keeps the token check for Phase 3.

### Key Entities

None. No data is stored besides the migration version table from slice 5.

## Non-goals *(mandatory)*

- Acquiring a Foundry token, and reading or mounting the certificate (Phase 3, FR-098).
- Calling a data provider or model, or checking that a key is valid (Phases 2 to 4).
- A long-running app process or a scheduler (ADR-0018).
- Publishing the image to a registry, or any deployment (ADR-0009).
- The `run` workflow, demo data and the full demo mode (Phase 5).
- Encrypted connections, remote databases and hosting outside the local machine (ADR-0002).

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: The nine environment-only secrets. `health` reports only whether each is set, by variable name. They reach the container only as environment variables from `.env`, never in the image. `config/local/` is mounted read-only and never copied into the image. Tests and CI use made-up, throwaway values. No portfolio data is stored yet.
- **Sent to models**: None, no model is called.
- **Provenance**: None, no market or portfolio data is handled.
- **Settings**: No new setting; the settings version stays 5. Uses `database.*`, `models.endpoint`, `models.client_id`, `models.tenant_id`, `models.certificate_path`, `models.auth.credential_chain`, the three provider keys, and `logging.tracing.*`. Image pins and Compose ports are deployment files, not business values.
- **Running cost**: 0 DKK. Nothing calls Azure or a paid provider.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: On a prepared clone, 1 command starts the stack, and `health` passes in the app container (phase AC 1).
- **SC-002**: `health` shows 6 check lines: configuration, database, 3 provider keys and Foundry. With 9 seeded fake secrets, 0 of them, and 0 parts of 8 or more characters, appear in any output, in every outcome (phase AC 2).
- **SC-003**: An unreachable database or invalid settings give a non-zero exit in 100% of the tested cases. Missing provider keys and any Foundry state give exit 0 when the rest passes (phase AC 3).
- **SC-004**: The Foundry line takes only 2 values, and 0 tokens are requested (phase AC 4).
- **SC-005**: The image's user is not root, and it contains 0 of the excluded files, checked on every CI run (phase AC 5).
- **SC-006**: Following the README, a clean clone reaches green tests and a working `health` in under 15 minutes, measured and recorded (phase AC 6).
- **SC-007**: A plain start runs 0 dashboard containers. With the dashboard started, traces from the host and the container both appear in it, and 0 of its ports accept connections from other machines (phase AC 7).
- **SC-008**: The container's profile is `prod` unless `AIR_PROFILE` says otherwise, `config/local/` is read-only and optional, and Compose sets the database host and port (phase AC 8).

## Assumptions

- **`health` applies migrations.** Slice 5 left the start-up step for slice 6 to call first. A health check that only looked at the version would fail on every fresh database.
- **Missing credentials make `health` fail.** The database is a check like the others, and the README now starts it before `health`.
- **"Configured" for Foundry means usable settings, not a working sign-in.** With `azure_cli` in the chain, only the endpoint is needed, because the CLI login cannot be seen without calling it. Phase 3 adds the token check (FR-098).
- **Only the three keyed providers are listed.** Frankfurter, SEC EDGAR and the Nasdaq Nordic feed need no key, so they have no line.
- **The app container exits after `health`** (ADR-0018). `docker compose up` keeps PostgreSQL running; other commands use `docker compose run --rm app <command>`.
- **The certificate is not mounted in this slice.** Its path only counts as set. Phase 3 mounts it read-only, with the token check.
- **The dashboard runs without its sign-in**, because only the local host can reach it, and traces carry only allow-listed fields (slice 4). The README says so.
- **Tracing from the container needs a different receiver address** from the host. The README gives a one-off override for `docker compose run`, so `.env` keeps the host address.
- **CI starts the stack** to prove AC 1 on every push, instead of a manual check only.
- **The 15-minute measurement excludes downloading Docker, uv and git**, and includes the image and PostgreSQL downloads.
