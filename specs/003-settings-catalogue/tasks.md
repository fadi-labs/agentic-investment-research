# Tasks: Settings catalogue

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/003-settings-catalogue/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/settings.md](contracts/settings.md), [quickstart.md](quickstart.md)

**Tests**: MANDATORY and test-first. Pure configuration and documentation use a named verification instead.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: The user story this task belongs to; only in user story phases
- `US1-AS2` means User Story 1, acceptance scenario 2

Short paths: `application/` and `infrastructure/` are under `src/agentic_investment_research/`. "Catalogue" means that section of `spec.md`. All secrets, instruments and addresses in tests are fake. Fake secrets have little randomness, so gitleaks does not report them.

---

## Phase 1: Setup

- [X] T001 Add `tzdata==2026.6` to the runtime dependencies in `pyproject.toml` and `uv.lock` (verify: `uv sync` succeeds, and `uv run python -c "import zoneinfo; print('Europe/Copenhagen' in zoneinfo.available_timezones())"` prints `True`)

---

## Phase 2: Foundational

**Purpose**: room for the new models, and a loader that understands nested settings.

- [X] T002 Move the types, area models, `Settings` and `is_secret()` from `application/settings.py` to `application/settings_models.py`, and update the imports in `src/` and `tests/`. No behaviour changes (verify: every check in `CLAUDE.md` passes, with only imports changed in the tests)
- [X] T003 RED: with test-only models in `tests/unit/test_settings_loader.py` and `tests/unit/test_settings.py`, test:
  - **Nested maps**: an empty one is reported at its own source, and an empty value inside one too. A map that may be null accepts `null`, also over an earlier map, but not `{}`
  - **Free maps below the top level**: an invalid key, invalid value, missing key or unknown key in an entry is reported without naming the entry
  - **Alias**: a field with the alias `from` appears as `from` in messages, `masked()` and the hash
  - **Conflicts**: one conflict error with two broken nested paths gives two lines, each naming both settings and both sources
- [X] T004 GREEN: in `infrastructure/settings/loader.py`, look up types at any depth, use aliases, and describe conflicts with `at` and `other` (data-model.md, "Conflict error"). Use aliases in `application/settings.py`. Move the checks for `base_currency` and `model_monthly_warn_at` in `application/settings_models.py` to the new conflict form, with unchanged messages

**Checkpoint**: all slice 2 tests still pass

---

## Phase 3: User Story 1 - See and change every setting (Priority: P1)

**Goal**: all 20 areas load from `config/` and appear in `config show`.

**Independent Test**: step 1 of `quickstart.md`, without the `.env.example` lines.

Each RED task below adds its areas to the `documented` fixture in `tests/unit/conftest.py`, written by hand from the catalogue, so the existing tests for defaults, required settings and unknown keys cover them. In `tests/unit/test_settings.py` it also tests, for every setting, an accepted value other than the default where there is one, and a value outside "Accepted". That includes both ends of each range, `0` and `1` for booleans, repeats, and empty lists where they are not allowed. It tests each of the area's rules between settings (US1-AS3, US1-AS5).

Each GREEN task adds the models to `application/settings_models.py`, without defaults, and the default files to `config/`.

- [X] T005 [US1] RED: test `markets`, `watchlist`, `brokers`, `providers`, `schedule` and `notifications`. Include a misspelled timezone and `Europe`, a market in both lists, a market without a calendar or benchmark entry, a watchlist above `max_size`, routing without `fallback`, and the times "24:00" and "7:00"
- [X] T006 [US1] GREEN: implement these areas and the shared types they need. The five environment-only settings in `providers` and `notifications` are fields of type `EnvironmentOnly`. Constraints come from the catalogue and these definitions:
  - data-model.md "New shared types": `Positive`, `Percent`, `Market`, `Time`, `EmailAddress`, `Unique`, `EnvironmentOnly`
  - data-model.md "Areas": `MarketsSettings.exchange_calendars`, `MarketsSettings.benchmark_per_market`, `WatchlistSettings.max_size`, `WatchlistSettings.instruments`, `ProvidersSettings.prices.routing`, `ProviderSettings.rate_limit`, `ProviderSettings.timeout_seconds`, `ProviderSettings.max_retries`, `NotificationsSettings.email.from`, `NotificationsSettings.quiet_hours`
- [X] T007 [US1] RED: test `models`, `evaluation`, `guardrails` and `privacy`. Include every "Only" setting with another value (US3-AS4), such as `auth.token_scope: https://example.com/.default`, and two agents without a price, which give two problems. Leave the `api_key` rule and the form of the endpoint to T015
- [X] T008 [US1] GREEN: implement these areas. The four environment-only settings in `models` are fields of type `EnvironmentOnly`. Constraints come from the catalogue, data-model.md "New shared types" `OnlyTrue` and `OnlyFalse`, and data-model.md "Areas": `ModelsSettings.prices_per_million_tokens`, `ModelsSettings.agents` (with `AgentSettings`), `ModelsSettings.auth.disable_local_auth`, `ModelsSettings.auth.mode`
- [X] T009 [US1] RED: test `technicals`, `analytics`, `track_record`, `rules`, `reports`, `logging` and `retention`. Include an SMA trigger period that is not in `indicators.sma`, `fast` not below `slow`, `oversold` not below `overbought`, and `min_history_days` above `risk_window_days`
- [X] T010 [US1] GREEN: implement these areas. Constraints come from the catalogue and data-model.md "Areas": `TechnicalsSettings.indicators`, `TechnicalsSettings.triggers`, `TechnicalsSettings.indicators.macd`, `TechnicalsSettings.triggers.rsi_extreme`, `AnalyticsSettings.risk_window_days`, `AnalyticsSettings.min_history_days`
- [X] T011 [US1] RED: test the whole catalogue. In `tests/unit/test_cli.py`, `config show` prints all 20 areas, version 2 and `null` for the nine environment-only settings (US1-AS1). In `tests/unit/test_settings_loader.py`, removing any setting with a default, at any depth, names its file and key (US1-AS2), and both nested overrides work (US1-AS4). So do `AIR_SCHEDULE__DAILY_RUN_TIME='"21:15"'` in `.env` and `quiet_hours` turned on and off again. In `tests/unit/test_settings.py`, a change at any depth changes the hash
- [X] T012 [US1] GREEN: set `SETTINGS_VERSION = 2` in `application/settings.py`, and fix whatever else T011 finds in `infrastructure/settings/loader.py` or `application/settings_models.py` (REQ-001, REQ-002, REQ-005). Where a T011 test passes at once, show that it can fail by breaking the code briefly

**Checkpoint**: `config show` prints the whole catalogue in a clean clone

---

## Phase 4: User Story 2 - Keep secrets in the environment (Priority: P1)

**Goal**: secrets load only from the environment, and `.env.example` lists them.

**Independent Test**: steps 1 and 2 of `quickstart.md`, except the `ZmFrZQ` line.

- [X] T013 [US2] RED: test the environment-only settings:
  - In `tests/unit/test_settings_loader.py`: all nine from `.env` and from the process, including a single-quoted secret with a space, `#` and a backslash, load exactly, are masked and leave the hash unchanged (US2-AS1). Each one in a default, profile and local file, with a value, `null`, nothing and a map, gives exactly one problem, which names the file, setting and variable (US2-AS2)
  - In `tests/unit/test_cli.py`: one US2-AS2 case exits 1 without printing the value
  - In `tests/unit/test_env_example.py`: `.env.example` lists exactly the nine variables, found from the models, and `AIR_PROFILE`, all blank. Copied to `.env`, it changes neither settings nor profile (US2-AS3)
- [X] T014 [US2] GREEN: reject environment-only settings in YAML sources in `infrastructure/settings/loader.py` (REQ-003), and write `.env.example` as described in `contracts/settings.md` (REQ-004)

**Checkpoint**: no secret can be set in YAML

---

## Phase 5: User Story 3 - Refuse unsafe settings (Priority: P1)

**Goal**: no setting can weaken ADR-0015 or brd/09.

**Independent Test**: step 3 of `quickstart.md`.

- [X] T015 [US3] RED: test `api_key` with `disable_local_auth` true and false in `tests/unit/test_settings.py`, and the refused case with exit code 1 in `tests/unit/test_cli.py` (US3-AS1). In `tests/unit/test_settings_loader.py`, test that a valid endpoint loads and the three endpoints in US3-AS3 fail without showing the value. So do one with a user name (`https://x@y.openai.azure.com/openai/v1/`), a port, a query, a missing last slash and a line break at the end
- [X] T016 [US3] GREEN: add both checks to `application/settings_models.py` (REQ-006, REQ-007; data-model.md `ModelsSettings.auth.mode`, `ModelsSettings.endpoint`)
- [X] T017 [US3] Test in `tests/unit/test_settings_loader.py` that an extra key in `privacy.yaml`, at the top and under `share_with_models`, is refused and named from every kind of source, that each of the four keys can be `false` (US3-AS2), and that each value in US3-AS4 is refused and its setting named. T008 already provides this, so there is no RED (verify: the tests fail while `privacy` temporarily allows extra keys and the "Only" types accept anything, and pass once restored)

**Checkpoint**: every unsafe value stops the app

---

## Phase 6: User Story 4 - Get errors that reveal nothing (Priority: P1)

**Goal**: messages are safe to share, and unreadable files are never skipped.

**Independent Test**: the `ZmFrZQ` line in step 2 of `quickstart.md`, and the tests for this story.

- [X] T018 [US4] RED: test hidden names:
  - In `tests/unit/test_settings_loader.py`: both names in US4-AS1 from `.env`, after a blank line and a comment, give the right line number. The same names from the process (US4-AS2), and a mistyped secret name with a value that starts with `#`, from both (US4-AS3), are errors. A blank unknown variable is not
  - In the same file: an unknown name in each of the five hidden areas and in place of an area name, from every kind of source, is hidden, at the top level and nested. This includes the lost indentation in US4-AS4. Unknown names in `policy` are still shown (US4-AS5)
  - In `tests/unit/test_cli.py`: US4-AS1 exits 1. No part of the secret with four or more characters appears, and the message is the same for a longer secret
  - Update the slice 2 tests listed in `plan.md`, "Test design", which expect these names to be shown
- [X] T019 [US4] GREEN: hide these names, keep `.env` line numbers and report comment-only unknown variables in `infrastructure/settings/loader.py` (REQ-008, REQ-009; data-model.md, "Name visibility")
- [X] T020 [US4] RED: test each path and problem in US4-AS6. In `tests/unit/test_settings_loader.py`, use a patched file system on every platform, and real permissions and links on Linux, skipped on Windows and for root. Each gives one "cannot be read" line, also for a folder that can be listed but not entered, and for an optional file that is a broken link. `demo` and `test` ignore an unreadable `config/local/`. Missing optional paths are still fine. In `tests/unit/test_cli.py`, one case exits 1 without a stack trace
- [X] T021 [US4] GREEN: check existence with `lstat`, and list and enter folders in one function, in `infrastructure/settings/loader.py` (REQ-010)

**Checkpoint**: no planted secret or instrument appears in any output

---

## Phase 7: User Story 5 - Catch hard-coded business values (Priority: P2)

**Goal**: CI fails on a business value in `domain/` or `application/`.

**Independent Test**: step 4 of `quickstart.md`.

- [X] T022 [P] [US5] RED: test the search in `tests/unit/test_hard_coded_values.py`, with files planted in a temporary folder. Each US5-AS2 example, in `domain/`, `application/` and a subfolder, is reported with its file and line. So are `-0.08`, `"must be dkk"`, an f-string with a market and a value in a file with a byte order mark. Not reported: 0, 1, -1, booleans, comments, docstrings, `"codkk"`, and a marked line with a reason (US5-AS3). A marker without a reason, or inside text, does not count
- [X] T023 [US5] GREEN: implement the search in the same file, and add the test that runs it on the real code, skipping only `application/settings_models.py` (US5-AS1, REQ-011). Mark `SETTINGS_VERSION` in `application/settings.py` as not a setting

**Checkpoint**: the search passes on the code and fails on every planted example

---

## Phase 8: Polish

- [X] T024 Update `docs/brd/08-configuration.md` with the † values and structures, the environment-only settings, the "Only" settings, the hidden names and the rule for unknown variables. Update `README.md` with `.env.example`, single quotes for secrets, nested keys, times, hidden names and `# not a setting:`, and warn that `config show` also prints the watchlist and email addresses (REQ-012; verify: the README's commands work as described, and a comparison of brd/08 with the catalogue finds no difference)
- [X] T025 Run every check listed in `CLAUDE.md`, then `quickstart.md` in a temporary copy of the repository without `.venv`, `.env` and `config/local/` (verify: every step gives its expected result). The tests with real permissions and links run on Linux in CI once the branch is pushed, so report them as not yet run. Remind the maintainer to run the README's secret scan after committing and before pushing

---

## Phase 9: Review fixes

**Goal**: fix findings 1 and 2 of the first review. Finding 3 was fixed in `config/README.md` by hand.

- [X] T026 [US4] RED: test in `tests/unit/test_settings_loader.py` that a map in place of a list never shows its keys, with an empty, single, list and nested empty value, from every kind of source. Cover `watchlist.instruments`, `tags` inside an instrument, `portfolio.accounts` and `models.auth.credential_chain` (REQ-008) [1]
- [X] T027 [US4] GREEN: use a list's item type only for list positions in `infrastructure/settings/loader.py` [1]
- [X] T028 [US4] RED: test in `tests/unit/test_settings_loader.py` that an unknown `AIR_` variable is an error when blank, from `.env` and the process, including the single `=` case in US4-AS1 and an unknown name repeated with a blank value. This replaces the T018 test that a blank one is accepted. Blank known variables still count as not set (REQ-009) [2]
- [X] T029 [US4] GREEN: report blank unknown variables in `infrastructure/settings/loader.py`, and update the rule in `README.md` and `docs/brd/08-configuration.md`
- [X] T030 Run every check listed in `CLAUDE.md`, and steps 1 and 2 of `quickstart.md` in a temporary copy (verify: every step gives its expected result)

**Checkpoint**: the whole slice is ready for a second review

---

## Dependencies & Execution Order

- Phases run in order. Every story needs the models from US1. US2, US3 and US4 do not depend on each other, but share the loader or its test files.
- Finish each RED and GREEN pair before starting the next. Where a RED task lists several behaviours, add them one test at a time, each with its code.
- **Parallel**: T022 and T023 use their own test file, so US5 can run beside US2 to US4 once T012 is done. Nothing else can, because the tasks share files.
- **Smallest useful part**: Phases 1 to 3 give a `config show` with the whole catalogue. All phases ship in one pull request, because only Phase 4 keeps secrets out of YAML.
- **Building in parts**: T001 to T012, then T013 to T021, then T022 to T025, with a review after each. T026 to T030 follow the review of the whole slice.

## Coverage

| Scenario or requirement | Test task or verification | Code task |
| --- | --- | --- |
| US1-AS1 (REQ-001, REQ-005) | T005, T007, T009, T011 | T006, T008, T010, T012 |
| US1-AS2 (REQ-001) | T011 | T006, T008, T010 |
| US1-AS3 (REQ-001) | T005, T007, T009 | T006, T008, T010 |
| US1-AS4 (REQ-001) | T003, T011 | T004, T012 |
| US1-AS5 (REQ-002) | T003, T005, T007, T009 | T004, T006, T008, T010 |
| US2-AS1, US2-AS2 (REQ-003) | T013 | T006, T008, T014 |
| US2-AS3 (REQ-004) | T013 | T014 |
| US3-AS1 (REQ-006) | T015 | T016 |
| US3-AS2, US3-AS4 (REQ-007) | T007, T017 | T008 |
| US3-AS3 (REQ-007) | T015 | T016 |
| US4-AS1, US4-AS2, US4-AS4, US4-AS5 (REQ-008) | T018 | T019 |
| US4-AS3 (REQ-009) | T018, T028 | T019, T029 |
| US4-AS6 (REQ-010) | T020 | T021 |
| US5-AS1, US5-AS2, US5-AS3 (REQ-011) | T022, T023 | T023 |
| REQ-012 | verify: T024 | T024 |
| Edge cases: maps at any depth, free maps | T003 | T004 |
| Edge case: times | T005, T011 | T006 |
| Edge case: secrets with special characters | T013 | T014 |
| Edge case: unknown `AIR_` variable | T018, T028 | T019, T029 |
| Edge case: a map where a list belongs (REQ-008) | T026 | T027 |
| Edge case: `demo` and `test` | T020 | T021 |
| Edge case: paths and folders are not checked | T011 (the defaults load without those folders) | T006, T008, T010 |
