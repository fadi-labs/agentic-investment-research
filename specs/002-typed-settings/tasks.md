# Tasks: Typed settings

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/002-typed-settings/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/cli.md](contracts/cli.md), [quickstart.md](quickstart.md)

**Tests**: MANDATORY and test-first. Pure configuration and documentation use a named verification instead.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: The user story this task belongs to; only in user story phases
- `US1-AS2` means User Story 1, acceptance scenario 2

Short paths: `application/`, `infrastructure/` and `interfaces/` are under `src/agentic_investment_research/`. "Secret model" means a test-only settings model with one optional secret. Test isolation follows `plan.md`, section "Test design".

---

## Phase 1: Setup

- [ ] T001 Add the runtime and dev dependencies from `plan.md`, pinned with `==`, to `pyproject.toml` and `uv.lock` (verify: `uv sync` succeeds, and `uv run python -c "import pydantic, yaml, dotenv"` exits 0)
- [ ] T002 [P] Create `config/portfolio.yaml`, `config/policy.yaml` and `config/budget.yaml` with the defaults from the table in `spec.md`, and `config/profiles/{dev,test,demo,prod}.yaml` with only a comment (REQ-005; verify: the files exist and `git status` lists them; T007 checks the values)

---

## Phase 2: Foundational

**Purpose**: YAML parsing, settings models and the hash, which every story needs.

- [ ] T003 RED: test YAML parsing in `tests/unit/test_settings_loader.py` (REQ-008): `0.07`, `0.10` and a 30-digit decimal become exact `Decimal` values. `050`, `0x1F`, `1:30`, `1_000`, duplicate keys, keys that are not text and malformed YAML are errors that give the line without quoting it
- [ ] T004 GREEN: implement the parser in `infrastructure/settings/yaml_values.py`, with `infrastructure/settings/__init__.py`
- [ ] T005 RED: test the models in `tests/unit/test_settings.py` (REQ-001, REQ-005, REQ-008): the documented values are accepted, whole numbers become `Decimal` for weights and money, and for every setting a value outside the "Accepted" column in `spec.md` is rejected. Include the range limits, `true`, quoted numbers, NaN, infinity, unknown keys, duplicate currencies and account ids, and both checks between two settings
- [ ] T006 GREEN: implement the models and shared types, without defaults, in `application/settings.py`. Constraints come from these definitions in `data-model.md`:
  - data-model.md `Settings.portfolio`, `Settings.policy`, `Settings.budget`
  - data-model.md `PortfolioSettings.currencies`, `PortfolioSettings.base_currency`, `PortfolioSettings.accounts`, `PortfolioSettings.sleeve_rules`
  - data-model.md `AccountSettings.id`, `AccountSettings.broker`, `AccountSettings.type`, `AccountSettings.label`
  - data-model.md `PolicySettings.max_single_stock_weight`, `PolicySettings.max_broad_etf_weight`, `PolicySettings.max_narrow_etf_weight`, `PolicySettings.opportunity_sleeve_cap`, `PolicySettings.opportunity_sleeve_mode`, `PolicySettings.review_drop_threshold`, `PolicySettings.review_drop_basis`, `PolicySettings.max_data_age_trading_days`, `PolicySettings.min_sources_per_material_claim`, `PolicySettings.max_critic_rounds`, `PolicySettings.limit_scope`
  - data-model.md `BudgetSettings.currency`, `BudgetSettings.model_monthly_cap`, `BudgetSettings.model_monthly_warn_at`, `BudgetSettings.data_monthly_cap`, `BudgetSettings.live_eval_monthly_runs`, `BudgetSettings.on_cap_reached`
- [ ] T007 RED: test in `tests/unit/test_settings_loader.py` that `load()` with the real `config/` files and an empty environment returns all 21 documented defaults with the right types, and profile `dev` (US1-AS2, REQ-011)
- [ ] T008 GREEN: implement `load(model, root, environ)` for the default files in `infrastructure/settings/loader.py`, and `LoadedSettings` in `application/settings.py` (data-model.md `LoadedSettings.settings`, `LoadedSettings.profile`)
- [ ] T009 RED: test the hash in `tests/unit/test_settings.py`: a small test model gives a fixed expected hash; key order and 0.10 or 0.1 make no difference (US4-AS1, in part); changing any one of the 21 settings changes it, including two decimals that differ only in the 30th digit (US4-AS2); adding, changing or removing the secret in the secret model does not (US4-AS3)
- [ ] T010 GREEN: implement `settings_hash()` and `SETTINGS_VERSION` in `application/settings.py` (REQ-010)

**Checkpoint**: the defaults load and have a stable hash

---

## Phase 3: User Story 1 - See the effective settings (Priority: P1)

**Goal**: `config show` prints the settings, profile, version and hash.

**Independent Test**: step 1 of `quickstart.md`.

- [ ] T011 [US1] RED: test in `tests/unit/test_settings.py` that `masked()` on the secret model gives `********` for a set secret of any length and `None` for one that is not set, and that `fake-secret-123` appears nowhere (US1-AS3)
- [ ] T012 [US1] GREEN: implement `masked()` in `application/settings.py`
- [ ] T013 [US1] RED: test in `tests/unit/test_cli.py` that `config show` exits 0 and prints the format in `contracts/cli.md`, with all 21 defaults and 0.10 shown as `0.10` (US1-AS1), and that a label with a character the output encoding lacks is escaped. Move the existing `health` test to the isolated folder
- [ ] T014 [US1] GREEN: add `load_settings()` in `interfaces/composition.py`, and `config show` in `interfaces/cli/main.py`. Parse arguments first, then load settings for every command (REQ-001, REQ-009)

**Checkpoint**: `config show` works in a clean clone

---

## Phase 4: User Story 2 - Change settings without changing code (Priority: P1)

**Goal**: the profile, local files and environment override the defaults in order.

**Independent Test**: step 2 of `quickstart.md`.

- [ ] T015 [US2] RED: test in `tests/unit/test_settings_loader.py`: each precedence step (US2-AS1); process over `.env` (US2-AS2); map and list merging (US2-AS5); exact `Decimal` from a variable (US1-AS2); `null`, list and map values in variables; empty variables and files; variables without the `AIR_` prefix; files with a byte order mark; and a secret such as `*12: $x` in the secret model kept as plain text
- [ ] T016 [US2] GREEN: read the profile, local files, `.env` and variables, and merge them, in `infrastructure/settings/loader.py` (REQ-002)
- [ ] T017 [US2] RED: test that `AIR_PROFILE` selects each of the four profiles, from the process or `.env` (US2-AS3), and that `demo` and `test` ignore `config/local/` (US2-AS6) in `tests/unit/test_settings_loader.py`. Test that `AIR_PROFILE=staging` makes `config show` and `health` exit 1 with a message naming `AIR_PROFILE` and the four profiles (US2-AS4) in `tests/unit/test_cli.py`
- [ ] T018 [US2] GREEN: implement profile selection in `infrastructure/settings/loader.py`, `SettingsError` in `application/settings.py`, and its handling in `interfaces/cli/main.py` (REQ-003, REQ-004)

**Checkpoint**: every override works

---

## Phase 5: User Story 3 - Stop on a bad setting (Priority: P1)

**Goal**: every mistake stops the app, with a message that says what to fix.

**Independent Test**: step 3 of `quickstart.md`.

- [ ] T019 [US3] RED: test file and variable problems in `tests/unit/test_settings_loader.py`: malformed YAML or `.env`, a file that is not UTF-8, a missing `config/` folder, default file or selected profile file, misnamed files (`polcy.yaml`, `policy.yml`), an unparsable variable, and an unknown `AIR_` variable (US3-AS2, in part). Messages follow `contracts/cli.md` and contain no values
- [ ] T020 [US3] GREEN: collect and report these problems in `infrastructure/settings/loader.py` (REQ-006, REQ-007)
- [ ] T021 [US3] RED: test invalid settings. In `tests/unit/test_settings_loader.py`: unknown keys in each YAML source (US3-AS2); each of the 21 defaults removed in turn (US3-AS3); an invalid secret whose value appears nowhere (US3-AS5); the cap and warning conflict naming both keys and sources (US3-AS6); invalid values from a profile, `.env` and the process; and a bad nested value after a partial map override. In `tests/unit/test_cli.py`: `max_single_stock_weight: 7` makes `config show` and `health` exit 1 with nothing on standard output and no stack trace (US3-AS1), mistakes in two files are both listed (US3-AS4), and `--help` still exits 0
- [ ] T022 [US3] GREEN: track the source of each value and turn validation errors into messages in `infrastructure/settings/loader.py` (REQ-005, REQ-006, REQ-007)

**Checkpoint**: every planted mistake exits 1 with its source and key

---

## Phase 6: User Story 4 - Identify the settings behind a result (Priority: P2)

**Goal**: the hash depends only on the effective settings.

**Independent Test**: the hash tests in `tests/unit/test_settings.py` and `tests/unit/test_settings_loader.py` pass.

- [ ] T023 [US4] Test in `tests/unit/test_settings_loader.py` that the same effective settings from different sources and from all four profiles give the same hash (US4-AS1). T010 and T016 already provide this, so there is no RED (verify: it fails while the profile is temporarily added to the hash, and passes once restored)

---

## Phase 7: User Story 5 - Keep infrastructure behind one file (Priority: P2)

**Goal**: only `interfaces/composition.py` may import `infrastructure`.

**Independent Test**: `uv run lint-imports` exits 0, and the layering tests pass.

- [ ] T024 [US5] RED: test in `tests/unit/test_checks.py` that a direct `infrastructure` import in `interfaces/cli/`, in a new `interfaces` subpackage and in `interfaces/__init__.py` each fails and names both modules (US5-AS2). Move the allowed `infrastructure` import in `test_layering_accepts_all_allowed_imports_together` to the copy's `interfaces/composition.py`. The existing unmodified-copy test covers US5-AS1
- [ ] T025 [US5] GREEN: add the `protected` contract to `pyproject.toml` (REQ-012)

**Checkpoint**: all five checks pass

---

## Phase 8: Polish

- [ ] T026 Update `README.md` with profiles, overrides and `config show`, including that its output can contain personal settings and that text resembling a number needs quotes. Update `docs/brd/08-configuration.md` with the `AIR_` names, the merge rule and that `demo` and `test` ignore `config/local/`. Update the settings row in `docs/architecture/context.md` (REQ-013; verify: the README's commands work as described)
- [ ] T027 Run every check listed in `CLAUDE.md`, then `quickstart.md` in a temporary copy of the repository without `.venv`, `.env` and `config/local/` (verify: every step gives its expected result)

---

## Dependencies & Execution Order

- Phases run in order. US2 and US3 extend the loader from T008. US4 needs US2. US5 needs `composition.py` from T014.
- Finish each RED and GREEN pair before starting the next. Where a RED task lists several behaviours, add them one test at a time, each with its code.
- **Parallel**: only T001 and T002. Most other tasks share the loader, the models or their test files.
- **Smallest useful part**: Phases 1 to 3 give a working `config show` with defaults. All phases ship in one pull request.
- **Building in parts**: T001 to T014, then T015 to T027, with a review after each.

## Coverage

| Scenario or requirement | Test task or verification | Code task |
| --- | --- | --- |
| US1-AS1 (REQ-001, REQ-009, REQ-011) | T013 | T002, T014 |
| US1-AS2 (REQ-008) | T003, T005, T007, T015 | T004, T006, T008, T016 |
| US1-AS3 (REQ-009) | T011 | T012 |
| US2-AS1, US2-AS2, US2-AS5 (REQ-002) | T015 | T016 |
| US2-AS3, US2-AS4 (REQ-003) | T017 | T018 |
| US2-AS6 (REQ-004) | T017 | T018 |
| US3-AS1, US3-AS4, US3-AS5, US3-AS6 (REQ-006, REQ-007) | T021 | T022 |
| US3-AS2 (REQ-006, REQ-007) | T019, T021 | T020, T022 |
| US3-AS3 (REQ-005) | T021 | T006, T022 |
| US4-AS1 (REQ-010) | T009, T023 | T010, T016 |
| US4-AS2, US4-AS3 (REQ-010) | T009 | T010 |
| US5-AS1, US5-AS2 (REQ-012) | T024 | T025 |
| REQ-013 | verify: T026 | T026 |
| Edge cases: files and parsing | T003, T019 | T004, T020 |
| Edge cases: empty files, environment values, other variables | T015 | T016 |
| Edge cases: non-finite numbers and `true` | T005 | T006 |
| Edge case: `--help` | T021 | T014 |
