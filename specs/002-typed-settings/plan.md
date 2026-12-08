# Implementation Plan: Typed settings

**Branch**: `feat/spec-002-typed-settings` | **Date**: 2026-12-08 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/002-typed-settings/spec.md`

## Summary

Strict Pydantic models without defaults describe the settings. A small loader reads the four sources, merges them while remembering where each value came from, and validates the result once. The CLI gets its settings through `interfaces/composition.py`, and one new import-linter contract makes that the only way to reach `infrastructure`.

The reasons and prototype results are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv` 0.13.10

**Primary Dependencies**: first runtime dependencies: pydantic 2.14.4, PyYAML 6.0.4, python-dotenv 1.2.4. New dev dependency: types-PyYAML 6.0.12.20261206. All pinned with `==`, like the existing ones.

**Storage**: YAML files in `config/`, and an optional `.env`

**Testing**: pytest, with temporary `config/` folders; the layering tests run the real check on a copy of the project

**Target Platform**: Windows 11 locally, `ubuntu-24.04` in CI

**Project Type**: CLI application, single package

**Performance Goals**: none in the spec

**Constraints**: no database or network; no setting value in an error message; no `float` for weights, thresholds or money

**Scale/Scope**: 21 settings in three areas, four profiles, one new command

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. Numbers go from text to `Decimal` without `float` |
| II. Test first | Pass. Every scenario gets a test that is seen failing first |
| III. Private by default | Pass. `config/local/` and `.env` are git-ignored, errors hold no values, secrets are masked, tests use synthetic values |
| IV. Configuration over constants | Pass. Defaults exist only in `config/`. The models hold only accepted values |
| V. Layered modular monolith | Pass. `domain` is untouched, and the composition rule is now enforced |
| VI. Evidence with provenance | Not touched |
| VII. Untrusted input, read-only tools | Pass. Files are parsed with a safe YAML loader and never executed |
| VIII. Bounded and idempotent | Not touched. No external calls |
| IX. One slice at a time | Pass. Only three areas. Secret support is the minimum the spec asks for |

No ADR is contradicted or needed. `docs/architecture/context.md` names "Pydantic Settings" for this layer. The plan uses plain Pydantic instead, so that line changes (research 1).

## Design

### Parts

| File | Responsibility |
| --- | --- |
| `application/settings.py` | Settings models ([data-model.md](data-model.md)), `SETTINGS_VERSION = 1`, `settings_hash()`, and `masked()`, which returns the values to print |
| `infrastructure/settings/yaml_values.py` | Safe YAML parsing with exact numbers and duplicate-key errors |
| `infrastructure/settings/loader.py` | Reads the sources, merges, validates, and raises `SettingsError` |
| `interfaces/composition.py` | `load_settings()`: calls the loader with the current folder and `os.environ` |
| `interfaces/cli/main.py` | Parses arguments, loads settings, then runs `health` or `config show` |

`SettingsError` and `LoadedSettings` (settings and profile) are defined in `application/settings.py`, so the CLI can use them without importing `infrastructure`.

### Loading

`load(model, root, environ)` takes the model as a parameter, so tests can pass one with a secret.

1. Read `.env`, then put the process variables on top, leaving out those that count as not set. A `.env` line without `=`, or with a name that is not only letters, digits and underscores, is malformed. Nothing is written to `os.environ`.
2. Choose the profile from `AIR_PROFILE`. An unknown profile stops here.
3. Read the default files, the selected profile file and, for `dev` and `prod`, `config/local/`. Report unknown file names.
4. Turn `AIR_` variables into settings. The valid names are built from the model's areas and keys. Any other name that starts with `AIR_`, in any mix of capitals and small letters, is an error.
5. If any file or variable could not be read or parsed, stop and report every problem found so far. Validating now would only add false "missing" errors.
6. Merge, validate once, and report all problems together.

While merging, each source's areas and map settings, known from the model, must be maps with at least one entry. One that is not is reported against that source and left out of the merge. Nothing at or below it is then also reported as missing.

The YAML parser returns a marker of its own for an empty value, so it differs from a written `null`. The merge reports the marker in the same way, against its source, and leaves it out. An empty or comment-only file still changes nothing.

All files are read as UTF-8, with or without a byte order mark.

### Where a value came from

The merge keeps a map from setting path to source:

- A single value or list belongs to the last source that set it.
- A map belongs to the first source that created it, and its entries to their own sources.

An error uses the source of the longest known part of its path. A setting missing from everywhere is therefore reported against its default file.

When two settings conflict, the message names both keys and both sources.

### Error text

The message uses Pydantic's path and text but never its input value. The path is cut before a `sleeve_rules` entry, and before an unknown key with characters other than letters, digits and underscores. Ranges have their own text, such as "must be a number from 0 to 1". The format is in [contracts/cli.md](contracts/cli.md).

### Hash

SHA-256 over JSON with sorted keys and without secret fields. `Decimal` values are written in plain notation without trailing zeros, without rounding. The profile and settings version are not part of it.

### Layering

A new `protected` contract: `infrastructure` may be imported directly only by `interfaces.composition`. It covers future `interfaces` modules automatically. The other contracts stay as they are.

### Test design

| File | Covers |
| --- | --- |
| `tests/unit/test_settings.py` | Models, `Decimal` values, hash, masking: US1.2, US1.3, US4 |
| `tests/unit/test_settings_loader.py` | Sources, profiles, merge and errors: US2, US3, edge cases |
| `tests/unit/test_cli.py` | `config show`, `health`, exit codes, `--help`: US1.1, US3.1, US3.4 |
| `tests/unit/test_checks.py` | US5 |

- Loader tests use a temporary copy of the real `config/` without `local/`, and pass their own environment. CLI tests also change to that folder and remove `AIR_` variables. The maintainer's own settings can therefore never affect a test.
- The defaults test compares all 21 values with the spec's table. Parametrised tests remove each default in turn (SC-004) and change each setting in turn (SC-006).
- A fixed expected hash for a small test model runs on Windows and in Linux CI, so a platform difference fails.
- `test_layering_accepts_all_allowed_imports_together` currently lets `interfaces/planted.py` import `infrastructure`. That import moves to the copy's `interfaces/composition.py`.

## Project Structure

### Documentation (this feature)

```text
specs/002-typed-settings/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── contracts/cli.md
├── quickstart.md
├── checklists/requirements.md
└── tasks.md             # from /speckit-tasks
```

### Source Code (repository root)

```text
config/
├── portfolio.yaml, policy.yaml, budget.yaml           # new: the defaults
└── profiles/{dev,test,demo,prod}.yaml                 # new: comment only
src/agentic_investment_research/
├── application/settings.py                            # new
├── infrastructure/settings/__init__.py                # new
├── infrastructure/settings/yaml_values.py             # new
├── infrastructure/settings/loader.py                  # new
├── interfaces/composition.py                          # new
└── interfaces/cli/main.py                             # change
tests/unit/test_settings.py, test_settings_loader.py   # new
tests/unit/test_cli.py, test_checks.py                 # change
pyproject.toml, uv.lock                                # change: dependencies, contract
README.md                                              # change: settings section
docs/brd/08-configuration.md                           # change: AIR_ names, merge rule, demo and test
docs/architecture/context.md                           # change: settings technology
```

**Structure Decision**: the layout in `docs/architecture/context.md`. The models sit in `application` because use cases will need their types, and `application` may use Pydantic.

## Notes for later slices

- **Slice 3**: the search for hard-coded values must allow for `application/settings.py`, which lists accepted options such as `paper`. Nested settings, such as `agents.triage.model`, are set through their top-level key in an environment variable.
- **Phase 2**: `config/instrument_overrides.yaml` (brd/07) must be added to the known files, or it will be reported as misnamed.

## Complexity Tracking

No violations.
