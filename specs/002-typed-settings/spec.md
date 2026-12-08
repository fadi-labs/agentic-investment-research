# Feature Specification: Typed settings

**Feature Branch**: `feat/spec-002-typed-settings`

**Created**: 2026-12-08

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 1, slice 2 in `docs/phases/phase-01-foundation.md` | **BRD**: FR-091, FR-096, FR-097, NFR-080, NFR-081, NFR-082 | **ADRs**: ADR-0001

**Input**: User description: "Phase 1, slice 2 "Typed settings" from docs/phases/phase-01-foundation.md. Build the typed settings layer described under "How settings work" in docs/brd/08-configuration.md, with profiles, precedence, strict validation, secret masking, a settings hash and version, and the `config show` command. Include only portfolio.yaml, policy.yaml and budget.yaml. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-091, FR-096, FR-097, NFR-080, NFR-081, NFR-082."

**Testing**: TDD is explicitly requested. Every acceptance scenario gets an automated test, written first. Pure configuration may use a named verification command instead.

## User Scenarios & Testing *(mandatory)*

The user is the investor running their own installation, unless a story says otherwise. An "area" is one settings file: `portfolio`, `policy` or `budget`. A setting is written `area.key`, for example `policy.max_single_stock_weight`.

### User Story 1 - See the effective settings (Priority: P1)

The investor runs `config show` and sees every setting the app will use, with the profile, settings version and settings hash.

**Why this priority**: It is the smallest complete use of the settings layer, and every later feature reads its settings the same way.

**Independent Test**: Run `config show` in a clean clone and compare the output with the tables below.

Defaults in `config/`, from brd/08, with the values each setting accepts:

| Setting | Default | Accepted |
| --- | --- | --- |
| `portfolio.base_currency` | DKK | One of `portfolio.currencies` |
| `portfolio.currencies` | [DKK, USD, EUR] | Unique codes of three capital letters |
| `portfolio.accounts` | [] | List of {`id`, `broker`, `type`, `label`}, all non-empty text, with unique `id` |
| `portfolio.sleeve_rules` | {broad_etf: core, stock: core_stock} | Map of instrument, tag or instrument type to `core`, `core_stock` or `opportunity` |
| `policy.max_single_stock_weight` | 0.07 | 0 to 1 |
| `policy.max_broad_etf_weight` | null (no cap) | 0 to 1, or null |
| `policy.max_narrow_etf_weight` | 0.15 | 0 to 1 |
| `policy.opportunity_sleeve_cap` | 0.15 | 0 to 1 |
| `policy.opportunity_sleeve_mode` | paper | `paper`, `live` |
| `policy.review_drop_threshold` | 0.10 | Above 0, up to 1 |
| `policy.review_drop_basis` | {core: purchase_price, core_stock: purchase_price, opportunity: recent_high} | Exactly these three sleeves, each `purchase_price` or `recent_high` |
| `policy.max_data_age_trading_days` | 1 | Whole number, 0 or more |
| `policy.min_sources_per_material_claim` | 1 | Whole number, 1 or more |
| `policy.max_critic_rounds` | 1 | Whole number, 0 or more |
| `policy.limit_scope` | new_positions | `new_positions`, `all_positions` |
| `budget.currency` | DKK | Code of three capital letters |
| `budget.model_monthly_cap` | 50 | 0 or more |
| `budget.model_monthly_warn_at` | 40 | 0 or more, not above `model_monthly_cap` |
| `budget.data_monthly_cap` | 50 | 0 or more |
| `budget.live_eval_monthly_runs` | 3 | Whole number, 0 or more |
| `budget.on_cap_reached` | rules_only_digest | `rules_only_digest` |

**Acceptance Scenarios**:

1. **Given** a clean clone without `config/local/`, `.env` or a database, **When** the investor runs `config show`, **Then** it exits 0 and prints every setting in the table with its default, the profile `dev`, the settings version and the settings hash.
2. **Given** `max_single_stock_weight: 0.07` in YAML, **When** settings load, **Then** the value is exactly `Decimal("0.07")`. Every weight, threshold and money amount loads as an exact `Decimal`, also when written as a whole number or set by an environment variable.
3. **Given** a test settings model with a secret set to `fake-secret-123`, **When** it is printed with the code behind `config show`, **Then** the output shows `********` for it and `fake-secret-123` appears nowhere. A secret that is not set shows as `null`.

---

### User Story 2 - Change settings without changing code (Priority: P1)

The investor overrides a default for one profile, for their own installation, or for one run.

**Why this priority**: Personal limits must stay out of git, and the precedence order decides which limit the app applies.

**Independent Test**: Set one key in each source in turn and check which value wins.

Sources, from lowest to highest precedence:

| Source | Example |
| --- | --- |
| Defaults, `config/<area>.yaml` | `max_single_stock_weight: 0.07` in `config/policy.yaml` |
| Profile, `config/profiles/<profile>.yaml`, grouped by area | `policy: {max_single_stock_weight: 0.06}` |
| Local overrides, `config/local/<area>.yaml`, only for `dev` and `prod` | `max_single_stock_weight: 0.05` in `config/local/policy.yaml` |
| Environment, `AIR_<AREA>__<KEY>`, from `.env` or, with higher precedence, the process | `AIR_POLICY__MAX_SINGLE_STOCK_WEIGHT=0.04` |

**Acceptance Scenarios**:

1. **Given** the example values above, **When** the sources are added one at a time in table order under `dev`, **Then** the effective value is 0.07, 0.06, 0.05 and then 0.04, and every other setting keeps its default.
2. **Given** the same variable in `.env` and in the process environment, **When** settings load, **Then** the process value wins.
3. **Given** `AIR_PROFILE` set to `dev`, `test`, `demo` or `prod`, **When** `config show` runs, **Then** it uses and names that profile. With `AIR_PROFILE` unset, it uses `dev`.
4. **Given** `AIR_PROFILE=staging`, **When** any command runs, **Then** it exits non-zero and the message names `AIR_PROFILE` and the four valid profiles.
5. **Given** an override of only `review_drop_basis.core`, **When** settings load, **Then** the other two sleeves keep their defaults. **Given** `currencies: [DKK, EUR]` as an override, **Then** it replaces the whole list.
6. **Given** a default of 0.15 for `max_narrow_etf_weight` and 0.20 in `config/local/policy.yaml`, **When** settings load under `demo` or `test`, **Then** the value is 0.15, because those profiles ignore `config/local/`.

---

### User Story 3 - Stop on a bad setting (Priority: P1)

A typo or impossible value stops the app before it does anything, with a message that says what to fix.

**Why this priority**: A silently ignored limit could lead to a wrong recommendation.

**Independent Test**: Plant one mistake at a time and run `config show` and `health`.

Every message names the source (file or environment variable) and the setting, and says what is expected. It never repeats the rejected value or shows a stack trace. Names that could contain a value or a held instrument are left out (REQ-007).

**Acceptance Scenarios**:

1. **Given** `max_single_stock_weight: 7` in `config/local/policy.yaml`, **When** any command runs, **Then** it exits non-zero, does nothing else, and the message names that file, `max_single_stock_weight` and the range 0 to 1.
2. **Given** the unknown key `max_single_stock_wieght` in any YAML source, or the variable `AIR_POLICY__MAX_SINGLE_STOCK_WIEGHT`, **When** a command runs, **Then** it exits non-zero and names the source and the key.
3. **Given** any one setting removed from `config/` and not set elsewhere, **When** a command runs, **Then** it exits non-zero and names the default file and the missing key. This includes settings that accept null.
4. **Given** mistakes in two files, **When** a command runs, **Then** one message lists both.
5. **Given** a test settings model with a secret that has an invalid value, **When** it loads, **Then** the message names the variable and the secret's value appears nowhere in the output.
6. **Given** `model_monthly_cap: 30` as the only override, **When** a command runs, **Then** it exits non-zero and the message names `model_monthly_cap` and `model_monthly_warn_at`.
7. **Given** the `.env` line `AIR_POLICY__MAX_SINGLE_STOCK_WEIGHT:0.04`, `AIR_PROFILE:demo` or `AIR_MAIL__PASSWORD:ZmFrZQ==`, **When** a command runs, **Then** it exits non-zero and the message gives `.env` and the line number, and nothing from the line.
8. **Given** `review_drop_basis: {core:recent_high}` (missing space) in a YAML file, **When** a command runs, **Then** it exits non-zero and the message names the file and `review_drop_basis`, but not `core:recent_high`.
9. **Given** a `sleeve_rules` entry with an invalid sleeve, **When** a command runs, **Then** it exits non-zero and the message names the source, `sleeve_rules` and the accepted sleeves, but not the entry.
10. **Given** `sleeve_rules:` with nothing under it in the profile file and `sleeve_rules: {x: core}` in `config/local/portfolio.yaml`, **When** a command runs, **Then** it exits non-zero and the message names the profile file and `portfolio.sleeve_rules`. An empty `policy:` in the profile file is reported the same way, whatever the local files contain.
11. **Given** `max_broad_etf_weight: # 0.3` in `config/local/policy.yaml`, **When** a command runs, **Then** it exits non-zero and the message names that file and `max_broad_etf_weight`. With `null` or `~` as the value, it loads with no cap.
12. **Given** `air_policy__max_single_stock_weight=0.04` or `air_profile=demo` in `.env`, **When** a command runs, **Then** it exits non-zero and the message names the variable and says that names must be in capitals.

---

### User Story 4 - Identify the settings behind a result (Priority: P2)

The settings hash and version show whether two runs used the same settings.

**Why this priority**: Runs need it for reproducibility, but nothing records it until slice 4.

**Independent Test**: Load pairs of settings and compare their hashes.

**Acceptance Scenarios**:

1. **Given** the same effective settings, **When** they load twice, on Windows or Linux, from different sources or profiles, with keys in another order, or with 0.10 written as 0.1, **Then** the hash is the same.
2. **Given** a change to any one setting, **When** settings load, **Then** the hash changes.
3. **Given** a test settings model with a secret, **When** the secret is added, changed or removed, **Then** the hash stays the same.

---

### User Story 5 - Keep infrastructure behind one file (Priority: P2)

For the maintainer: `interfaces/composition.py` connects the settings loader to the CLI, and is the only `interfaces` module that may import `infrastructure`.

**Why this priority**: This is the first real adapter, so the rule can now be enforced (spec 001).

**Independent Test**: Plant an import and run the layering check.

**Acceptance Scenarios**:

1. **Given** the delivered code, **When** the layering check runs, **Then** it exits 0, although the CLI reaches `infrastructure` through `composition.py`.
2. **Given** a direct import of `infrastructure` in an existing or newly added `interfaces` module other than `composition.py`, **When** the check runs, **Then** it exits non-zero and names both modules.

### Edge Cases

- **Empty files**: an empty or comment-only profile or local file changes nothing.
- **Empty maps**: an area in a profile file, or a setting that is a map (`sleeve_rules`, `review_drop_basis`), must be a map with at least one entry in every source that sets it. Nothing, `null`, `{}` or a single value is an error, even if a later source overrides it.
- **Empty values**: a key with nothing after it, or only a comment, is an error in every YAML file and in maps inside variables, even if a later source overrides it. Only a written `null` or `~` sets null.
- **Missing files**: a missing `config/` folder, default file or selected profile file is an error that names it. A missing `config/local/` or `.env` is fine.
- **Misnamed files**: a YAML file in `config/` or `config/local/` that is not a known area, such as `polcy.yaml` or `policy.yml`, is an error. Subfolders are not searched.
- **Malformed YAML**: the message gives the file and line, without quoting the content.
- **Duplicate keys in one YAML file**: an error, because YAML would silently keep the last one.
- **Non-finite numbers** (`.nan`, `.inf`), and `true` or `false` for a number: an error.
- **Environment values**: read like YAML values, so `null`, `[DKK, EUR]` and `{core: recent_high}` work. A variable that is empty or holds only a comment counts as not set, so the next lower source applies. Any other variable without a value, such as `---` or `&a`, is an error. Only a written `null` or `~` sets null. Secrets are plain text, so a secret may start with `#`.
- **`.env` lines**: every line that is not blank or a comment must be `NAME=value`, with only letters, digits and underscores in the name. `export` may come first. Any other line is an error, with or without the `AIR_` prefix.
- **Other variables**: correctly written ones without the `AIR_` prefix are ignored. The prefix is recognised in any mix of capitals and small letters, but a name that is not all capitals is an error.
- **`--help`**: works even when the settings are invalid.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (FR-091, FR-096): Every command MUST get its settings from one typed settings layer that covers `portfolio`, `policy` and `budget`, with the settings in User Story 1.
- **REQ-002** (FR-096): Settings MUST combine in the order defaults < profile < local overrides < environment. Maps merge key by key. Lists and single values are replaced. A map cannot be emptied or replaced by another kind of value.
- **REQ-003** (FR-091): `AIR_PROFILE` MUST select `dev`, `test`, `demo` or `prod`, with `dev` when unset. Any other value is an error.
- **REQ-004** (FR-091): `demo` and `test` MUST ignore `config/local/`.
- **REQ-005** (NFR-080): Default values MUST exist only in `config/`. A setting with no value from any source is an error.
- **REQ-006** (NFR-081): Every command MUST validate all settings before doing anything else. An invalid value, unknown key, or missing or malformed file MUST stop it with a non-zero exit code. Apart from empty maps and empty values (Edge Cases), a value that a later source replaces is not validated.
- **REQ-007** (NFR-081): One error message MUST list every invalid, unknown or missing setting, with its source and key. A file that cannot be parsed may be reported on its own. Settings missing from an area or map that is already reported as empty may be listed only once that is fixed. Messages MUST NOT contain setting values or stack traces. An unknown name with characters other than letters, digits and underscores MUST NOT be shown, because a typo can make a value part of it. `sleeve_rules` entries MUST NOT be named, because they can be held instruments. The message then gives the source and the closest setting or area that can be named, or for `.env` the line number.
- **REQ-008** (NFR-080): Weights, thresholds and money MUST load as exact `Decimal` values and never pass through `float`.
- **REQ-009** (FR-097): `config show` MUST print the effective settings, profile, settings version and settings hash, without a database or network. Secrets MUST appear only as a fixed mask.
- **REQ-010** (FR-097, NFR-082): The settings layer MUST provide a hash that depends only on the effective non-secret settings, and a settings version, ready for slice 4 to log and later phases to store.
- **REQ-011** (FR-091): A clean clone MUST start without `config/local/` or `.env`.
- **REQ-012** (supporting, ADR-0001): The layering check MUST reject a direct `infrastructure` import from any `interfaces` module except `composition.py`.
- **REQ-013** (supporting): The README MUST explain how to select a profile, override a setting and run `config show`. brd/08 MUST record the `AIR_` names, the merge rule and that `demo` and `test` ignore `config/local/`.

### Key Entities

- **Settings**: the effective, validated settings, with their hash and version (`docs/architecture/domain-model.md`).
- **Settings version**: a whole number, starting at 1, that identifies the structure of the settings. It is raised when a setting is added, removed, renamed or changes meaning, not when a value changes.
- **Profile**: a named set of overrides: `dev`, `test`, `demo` or `prod`.

## Non-goals *(mandatory)*

- The other settings files, real secrets, `.env.example`, rejecting secrets in YAML and the search for hard-coded values (slice 3).
- Logging the hash and version (slice 4) and storing them with a run (once run records exist).
- Configuration status in `health` (slice 6). Here, `health` only stops on invalid settings.
- Building `InvestmentPolicy` from the settings and applying any limit (Phase 2).
- Demo content and the demo banner (Phase 5). All four profile files start with no overrides, because none of these three areas differs by profile yet.
- Editing settings from the CLI, and reloading them while the app runs.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: `config/local/` and `.env` can hold account labels, held instruments and secrets. Both are git-ignored. `config show` prints account and sleeve settings to the investor's own terminal, so its output should not be shared. Error messages contain no values. Tests use synthetic settings only.
- **Sent to models**: None, no model is called.
- **Provenance**: None, no market or portfolio data is handled. The settings hash and version support it later.
- **Settings**: All of `portfolio.yaml`, `policy.yaml` and `budget.yaml`. `AIR_PROFILE` selects the profile and is not itself a setting.
- **Running cost**: 0 DKK.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In a clean clone, `config show` exits 0 and shows all 21 settings with their documented defaults.
- **SC-002**: Each precedence step has a passing test, and all four profiles can be selected.
- **SC-003**: Every planted invalid value, unknown key and missing setting stops the app with a non-zero exit code and a message naming its source and key, except for names that REQ-007 hides.
- **SC-004**: Removing any of the 21 defaults from `config/` causes an error, which shows that no default is hidden in code.
- **SC-005**: A planted secret appears 0 times in `config show` output and error messages, also when its `.env` line uses `:` in place of `=`.
- **SC-006**: Changing any of the 21 settings changes the hash. Changing a secret, the key order or the source of a value does not.
- **SC-007**: All weights, thresholds and money amounts equal their written decimal value exactly.
- **SC-008**: The layering check passes on the delivered code and fails on a planted `infrastructure` import in another `interfaces` module.

## Assumptions

- **`demo` and `test` ignore `config/local/`.** Read literally, brd/08 lets local overrides win in every profile. Real accounts and limits would then appear in demos (threat T10), and test results would depend on the machine. Environment variables still apply in every profile, so personal values belong in `config/local/`.
- **`dev` is the default profile**, so a real installation opts in to `prod`.
- **The settings version is a structure number**, because brd/08 does not define it. The app version would stay the same across most settings changes.
- **Accepted ranges** are proposed here, because brd/08 gives only defaults and some options.
- **`portfolio.accounts` starts empty**, because accounts are personal. An account `id` is a short name the investor chooses, never the broker's account number. `broker` is not checked against `brokers.yaml`, which arrives in slice 3.
- **`broad_etf` and `stock`** are the proposed keys for the default sleeve rules. How rules match instruments is decided in Phase 2.
- The app runs from the repository root, as in the README, and finds `config/` and `.env` there.
- No real secret exists in these three files, so secret handling is tested with a test-only settings model.
