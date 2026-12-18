# Phase 1: Foundation

Source: the Phase 1 brief in [roadmap.md](../roadmap.md). Depends on Phase 0, completed 2026-12-04.

## Goal

A runnable, tested skeleton that later phases extend without restructuring.

## Non-goals

Business logic, providers and agents. This also leaves out:

- domain entities and their tables (Phase 2)
- broker mapping files and their validation (FR-008, Phase 2), and the commit check for broker header signatures that needs them (T5)
- the Foundry client and sign-in (FR-098, Phase 3)
- the `run` workflow, the `ResearchRun` record and the full demo mode (Phase 5)

## Slices

| # | Name | FRs | Depends on | Status | Spec |
| --- | --- | --- | --- | --- | --- |
| 1 | Developer tooling and CI | FR-095 | none | done | [001](../../specs/001-developer-tooling-ci/) |
| 2 | Typed settings | FR-091, FR-096, FR-097 (part) | 1 | done | [002](../../specs/002-typed-settings/) |
| 3 | Settings catalogue | FR-091, FR-096 (rest) | 2 | done | [003](../../specs/003-settings-catalogue/) |
| 4 | CLI stubs, logging and tracing | FR-081 (stubs), FR-094, FR-097 (part) | 3 | done | [004](../../specs/004-cli-logging-tracing/) |
| 5 | Database and migrations | FR-092 | 4 | done | [005](../../specs/005-database-migrations/) |
| 6 | Health and one-command stack | FR-090, FR-093 | 5 | done | [006](../../specs/006-health-compose-stack/) |
| 7 | Replay clients and frozen clock | none (prepares FR-082) | 4 | done | [007](../../specs/007-replay-frozen-clock/) |
| 8 | SkillSpector CI security check | FR-095 | none | done | [014](../../specs/014-skillspector-ci/) |

**Changed after slice 4 (ADR-0018):** runs are on demand, so the `schedule` and `notifications` settings, the SMTP credentials and the file-watcher settings are gone, and `sell-check` is a seventh stub. The settings version was 4 then; slice 5 raised it to 5. The slices below and their specs describe what was built at the time; `brd/08` is current.

## Slice 1: Developer tooling and CI

**Delivers:** every check runs with one command each, locally and in GitHub Actions, and a layering violation fails the build.

**Refs:** FR-095, NFR-050, NFR-051, ADR-0001, ADR-0009, ADR-0016

**Acceptance criteria**

1. On a clean clone, `uv sync` and the checks in `CLAUDE.md` pass.
2. The layer packages in `architecture/context.md` exist. import-linter enforces its dependency rule and keeps framework, database and provider packages out of `domain`.
3. A planted lint, format, type, test or layering violation fails its check with a non-zero exit code.
4. CI runs all checks and gitleaks on every push and pull request, with no secrets and no deploy step. gitleaks covers the full git history.
5. Tests follow the layout in `architecture/context.md`. The first test covers the existing `health` command.
6. A README gives the steps from clone to green checks. `CLAUDE.md` lists import-linter with the other checks.

**Non-goals:** PostgreSQL in CI (slice 5), Docker image build (slice 6), evaluations, coverage thresholds.

**Decision:** `orchestration` may import `agents`, `application` and `domain`. Only `interfaces` may import it.

```text
/speckit-specify Phase 1, slice 1 "Developer tooling and CI" from docs/phases/phase-01-foundation.md. Set up ruff, mypy, pytest, import-linter and gitleaks so they run locally and in GitHub Actions on every push and pull request. Create the layer packages and test layout from docs/architecture/context.md and a first README. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-095, NFR-050, NFR-051, ADR-0001, ADR-0009.
```

## Slice 2: Typed settings

**Delivers:** `config show` prints the effective settings, built from defaults, profile, local overrides and environment variables. A bad value stops the app.

**Refs:** FR-091, FR-096, FR-097, NFR-080 to NFR-082, brd/08

Builds the loading mechanism with three files: `portfolio.yaml`, `policy.yaml` and `budget.yaml`. Slice 3 adds the rest.

**Acceptance criteria**

1. Precedence is defaults < profile < `config/local/` < environment variables, with a test for each step.
2. The profiles `dev`, `test`, `demo` and `prod` can be selected. An unknown profile is an error.
3. An invalid value or unknown key stops start-up with a non-zero exit code and a message that names the file and key. The message never prints a secret.
4. Default values exist only in `config/`, not in the Python settings models. A missing required value is an error.
5. Money and weights load as exact `Decimal` values: 0.07 in YAML is `Decimal("0.07")`.
6. `config show` prints the effective settings with secrets masked, and the settings hash and version. It needs no database.
7. The hash is the same for the same effective settings, changes when any setting changes, and does not depend on secrets.
8. A clean clone starts without `config/local/` or `.env`.
9. `interfaces/composition.py` connects the settings loader to the CLI. The layering check fails if any other `interfaces` module imports `infrastructure` directly.

**Non-goals:** the other settings files, storing the hash with a run, editing settings from the CLI.

```text
/speckit-specify Phase 1, slice 2 "Typed settings" from docs/phases/phase-01-foundation.md. Build the typed settings layer described under "How settings work" in docs/brd/08-configuration.md, with profiles, precedence, strict validation, secret masking, a settings hash and version, and the `config show` command. Include only portfolio.yaml, policy.yaml and budget.yaml. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-091, FR-096, FR-097, NFR-080, NFR-081, NFR-082.
```

## Slice 3: Settings catalogue

**Delivers:** every setting in brd/08 loads and appears in `config show`, and CI fails when a business value is hard-coded.

**Refs:** FR-091, FR-096, NFR-080, NFR-081, ADR-0012, ADR-0014, ADR-0015, ADR-0017, brd/08, brd/09

**Acceptance criteria**

1. Every file in the brd/08 catalogue exists with its documented defaults, and a test compares the loaded defaults with the expected values.
2. User-supplied values, such as benchmarks, email addresses and the Foundry endpoint, may be empty, so a clean clone still starts. In YAML, empty is written as `null`, `""` or `[]`, because slice 2 rejects a key with nothing after it.
3. Data-provider keys, SMTP credentials and the Foundry identity values come only from environment variables or `.env`. `.env.example` lists every variable with no real values. A secret placed in YAML is rejected.
4. `models.auth.mode: api_key` is refused while `disable_local_auth` is true (ADR-0015).
5. `privacy.yaml` accepts only the four documented keys, so it cannot widen what models see.
6. A test searches `domain/` and `application/` for hard-coded policy, budget, market, provider and model values. It passes on the code and fails on a planted example.
7. Error messages never show any part of a secret, or its length. This includes a `.env` line where the `=` is left out and the secret itself contains one (`AIR_MAIL__PASSWORDZmFrZQ==`). A mistyped secret name is an error even if the value starts with `#`. A `sleeve_rules` entry that lost its indentation is not named.
8. A settings file or folder, or `.env`, that exists but cannot be read is an error that names it, without a stack trace. This includes a folder that cannot be listed or entered, and a broken link.

**Non-goals:** broker mapping files, using the settings in features, the real demo watchlist (Phase 0 open item 5).

**Assumption:** brd/08 gives no exact value for `agents.<name>.max_output_tokens`, `reports.disclaimer` or `logging.allowed_fields`. The spec proposes them for approval.

```text
/speckit-specify Phase 1, slice 3 "Settings catalogue" from docs/phases/phase-01-foundation.md. Add every remaining settings file in docs/brd/08-configuration.md to the typed settings layer from slice 2, with documented defaults, .env.example, the start-up rules from ADR-0015 and brd/09, and a test that finds hard-coded business values in domain/ and application/. Leave out broker mapping files. Propose values where brd/08 gives none. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-091, FR-096, NFR-080, NFR-081.
```

## Slice 4: CLI stubs, logging and tracing

**Delivers:** every command exists, and running one writes structured logs with run and correlation ids and no sensitive fields.

**Refs:** FR-081, FR-094, FR-097, NFR-010, NFR-040, NFR-082, threat T1

**Acceptance criteria**

1. `import`, `run`, `report`, `allocate`, `status` and `scorecard` exist as stubs. Each says it is not implemented yet, exits non-zero and changes nothing.
2. Every log line is structured and carries a run id, a correlation id and a timezone-aware timestamp, including lines from third-party libraries.
3. Only fields in `logging.allowed_fields` are written. A test seeds fake account numbers, quantities, amounts and tokens as fields, in exceptions and at DEBUG level, and finds none in the output.
4. Holdings, quantities, values, account numbers and credentials stay blocked even if a user adds them to `logging.allowed_fields`.
5. Each command's first log line carries the settings hash and version.
6. Each command opens an OpenTelemetry span with the same run id. The same field rules apply to span attributes and recorded exceptions.
7. The trace exporter is a setting. Tests and CI send nothing over the network.

**Non-goals:** command behaviour, agent-call traces, run metrics (NFR-041), a collector container.

**Assumption:** `scorecard` is in FR-081 but not in the brief's stub list. It is included, as a stub costs almost nothing.

```text
/speckit-specify Phase 1, slice 4 "CLI stubs, logging and tracing" from docs/phases/phase-01-foundation.md. Add stub commands for import, run, report, allocate, status and scorecard, structured logging with run and correlation ids and a sensitive-field allow-list, and an OpenTelemetry setup that follows the same field rules. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-081, FR-094, FR-097, NFR-010, NFR-040, NFR-082.
```

## Slice 5: Database and migrations

**Delivers:** PostgreSQL runs in Docker Compose, migrations apply automatically, and an integration test proves it in CI.

**Refs:** FR-092, NFR-055, ADR-0003

**Acceptance criteria**

1. Docker Compose starts PostgreSQL 16 with a health check and a persistent volume, reachable only from the local host.
2. A shared start-up step applies pending migrations. Running it again changes nothing.
3. If the database is unreachable or a migration fails, the step stops within a configured timeout with a clear message and no credentials in the output.
4. The Alembic baseline contains no business tables, and it upgrades and downgrades cleanly.
5. Integration tests run against a real PostgreSQL: a service container in CI, Testcontainers locally. The test session applies migrations itself.
6. The `demo` profile uses a different database from the others, and a test proves it.

**Non-goals:** domain tables, repositories, backups, pgvector, the app container.

```text
/speckit-specify Phase 1, slice 5 "Database and migrations" from docs/phases/phase-01-foundation.md. Add PostgreSQL 16 in Docker Compose, SQLAlchemy 2, an Alembic baseline without business tables, a shared start-up step that applies migrations, and an integration test that runs against PostgreSQL locally and in CI. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-092, NFR-055, ADR-0003.
```

## Slice 6: Health and one-command stack

**Delivers:** one Docker Compose command builds and starts the stack, and `health` shows what works and what is missing.

**Refs:** FR-090, FR-093, NFR-060, ADR-0002, ADR-0009, ADR-0015

**Acceptance criteria**

1. `docker compose up` on a prepared clone starts PostgreSQL, applies migrations and runs `health` successfully in the app container.
2. `health` reports on the database, the configuration and each provider key (set or missing). It prints no secret, and a test seeds fake ones to prove it.
3. An unreachable database or invalid configuration makes `health` exit non-zero. Missing provider keys are only reported.
4. The Foundry line says "not configured" or "configured, not checked".
5. The image runs as a non-root user and contains no `.env`, `data/` or `config/local/`. CI builds it.
6. Following the README, a clean clone reaches green tests and a working `health` in under 15 minutes. The measured time is recorded in the completion record.
7. The Aspire Dashboard is an optional Compose service with a pinned image, reachable only from the local host. A plain `docker compose up` does not start it. The README shows how to start it and send it traces, from the host and from the app container.
8. The app container uses the `prod` profile unless `AIR_PROFILE` says otherwise, and reads the user's own settings from `config/local/` on the host, mounted read-only. It also starts without that folder. Compose sets its database host and port.

**Non-goals:** token acquisition, calls to providers, a long-running app process, publishing the image.

**Assumptions**

- Phase 3 adds the token check, because FR-098 and its acceptance criterion are there.
- The app container exits after `health`, because nothing runs in the background (ADR-0018). Other commands use `docker compose run`.

```text
/speckit-specify Phase 1, slice 6 "Health and one-command stack" from docs/phases/phase-01-foundation.md. Make the health command report database, configuration, provider-key and Foundry configuration status without printing secrets. Add the app image and Docker Compose service so one command starts the stack, build the image in CI, add the Aspire Dashboard as an optional service for viewing traces, and complete the README setup guide. Do not acquire a Foundry token yet. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-090, FR-093, NFR-060, ADR-0002, ADR-0009.
```

## Slice 7: Replay clients and frozen clock

**Delivers:** tests, and later the demo profile, can run on recorded responses and a fixed date without any network.

**Refs:** prepares FR-082 and NFR-054; NFR-050, ADR-0010, `architecture/test-strategy.md`

**Acceptance criteria**

1. A replay client for providers and one for models return the recorded response that matches a request. They share one documented recording format.
2. A request with no recording fails with a clear error and never falls back to the network.
3. Recorded failures replay too: a provider error, a timeout and a guardrail block (HTTP 400 `content_filter`).
4. Application code gets the time from a clock it is given. The frozen clock can be set and advanced, and returns timezone-aware times, including across a daylight-saving change in Europe/Copenhagen.
5. A test that opens an external network connection fails. Local PostgreSQL connections still work.
6. All recordings are synthetic, and live in the test fixtures.

**Non-goals:** real provider or model clients, recording live responses, trading calendars, golden-set cases.

**Assumption:** the replay clients are part of the application package, not the tests, because the demo profile needs them at run time.

```text
/speckit-specify Phase 1, slice 7 "Replay clients and frozen clock" from docs/phases/phase-01-foundation.md. Add replay clients that serve recorded provider and model responses, including recorded failures, an injectable clock with a frozen version, and a guard that fails any test that opens an external network connection. Use synthetic recordings only. Cover the slice's acceptance criteria and respect its non-goals. Refs: NFR-050, NFR-054, ADR-0010.
```

## Coverage

| FR | Slice |
| --- | --- |
| FR-081 | 4 (stubs; behaviour in Phases 2, 4 and 5) |
| FR-090 | 6 |
| FR-091 | 2 (mechanism, profiles), 3 (all files, secrets) |
| FR-092 | 5 |
| FR-093 | 6 (Foundry token check in Phase 3) |
| FR-094 | 4 |
| FR-095 | 1, extended in 5 (PostgreSQL) and 6 (image build) |
| FR-096 | 2 (mechanism), 3 (all settings except broker mappings, Phase 2) |
| FR-097 | 2 (`config show`, hash and version), 4 (logged per command; stored once run records exist) |

| Acceptance criterion in the brief | Slice |
| --- | --- |
| Clean clone to green tests and `health` in under 15 minutes | 6 (README started in 1) |
| CI fails on lint, type, test or layering violations | 1 |
| No secrets in the repo, gitleaks passes | 1 |
| A log test proves sensitive fields are dropped | 4 |
| One integration test runs against PostgreSQL in CI | 5 |
| An invalid or unknown setting stops start-up with a clear message | 2 (mechanism), 3 (all files) |
| A test proves no business value is hard-coded outside `config/` | 3 |

| Other scope in the brief | Slice |
| --- | --- |
| Repository layout, `uv` project, test layout, import-linter | 1 |
| Root `CLAUDE.md`, `.gitignore` | Already present; 1 updates the checks |
| OpenTelemetry setup | 4 |
| Docker Compose, SQLAlchemy and Alembic baseline | 5, 6 |
| Replay infrastructure and frozen clock | 7 |

## Open questions

1. **GitHub repository.** Resolved: `fadi-labs/agentic-investment-research`, public.
2. **Settings missing from brd/08 (blocks slice 5).** Resolved. The trace exporter: `logging.yaml` has `tracing.exporter`, `tracing.otlp_endpoint` and `tracing.otlp_timeout_seconds` (slice 4). The database connection: `database.yaml` has `host`, `port`, `name`, `connect_timeout_seconds` and `migration_timeout_seconds`, with the user name and password from the environment (slice 5, brd/08).

## Completion record

Done 2026-12-18, marked complete by the maintainer. All 8 slices are merged (slice 8 in PR #26). Measurements:

- **Clean clone to working `health` (AC 6, slice 6), 2026-12-09:** under 2 minutes for the README's set-up steps up to `health` on the host, all passing; `uv run pytest -n auto` was the longest step (about 2.5 minutes on this machine: 2624 passed, 22 skipped, the skips being the Windows-only link tests from slice 2). Well under 15 minutes in total. Machine: AMD Ryzen 7 PRO 8840HS (8 cores), 28 GB RAM, Windows 11 Pro build 26300, Docker 29.9.2, uv 0.13.10. Home network; Docker build cache warm.
