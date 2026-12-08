# Implementation Plan: Settings catalogue

**Branch**: `feat/spec-003-settings-catalogue` | **Date**: 2026-12-08 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/003-settings-catalogue/spec.md`

## Summary

Add 17 Pydantic area models and their YAML files to the settings layer from slice 2. Extend the loader for nested maps, environment-only settings, stricter hiding of names and unreadable paths. Add a test that searches the syntax tree of `domain/` and `application/` for hard-coded values.

The reasons and tested library behaviour are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv` 0.13.10

**Primary Dependencies**: as in slice 2, plus `tzdata==2026.6` at run time, because Windows has no timezone data

**Storage**: YAML files in `config/`, and an optional `.env`

**Testing**: pytest with temporary `config/` folders

**Target Platform**: Windows 11 locally, `ubuntu-24.04` in CI

**Project Type**: CLI application, single package

**Performance Goals**: none in the spec

**Constraints**: no database or network; no setting value, secret or instrument in an error message; no `float`

**Scale/Scope**: 20 areas, nine environment-only settings, ten rules between settings, no new command

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. Every non-integer number loads as `Decimal` |
| II. Test first | Pass. Every scenario gets a test that is seen failing first |
| III. Private by default | Pass. Secrets are accepted only from the environment, and errors show less than before. ADR-0017 changes where prompts may be processed, not what they contain |
| IV. Configuration over constants | Pass. This slice adds the check for it |
| V. Layered modular monolith | Pass. `domain` is untouched, and the models stay in `application` |
| VI. Evidence with provenance | Not touched |
| VII. Untrusted input, read-only tools | Pass. `evidence_as_documents` and document-attack blocking cannot be turned off |
| VIII. Bounded and idempotent | Pass. Timeouts, retries and caps become settings with validated ranges |
| IX. One slice at a time | Pass. No feature uses the new settings yet |

ADR-0017 (approved with the spec) covers the Global Standard default. No other ADR is contradicted or needed.

## Design

### Parts

| File | Responsibility |
| --- | --- |
| `application/settings_models.py` (new) | All types, area models, `Settings` and `is_secret()`. Existing models move here from `settings.py`. The only module the search for hard-coded values skips |
| `application/settings.py` | `SETTINGS_VERSION = 2`, profiles, `SettingsError`, `LoadedSettings`, `masked()`, `settings_hash()` |
| `infrastructure/settings/loader.py` | The changes below |
| `config/*.yaml`, `.env.example` | Defaults, and the list of variables |
| `tests/unit/test_hard_coded_values.py` (new) | The search and its tests. One file, because pytest's `importlib` mode does not let a test import a file next to it |

Models and types are in [data-model.md](data-model.md). Message formats are in [contracts/settings.md](contracts/settings.md).

### Loader changes

1. **Types at any depth.** One function walks from the root model to the type at a path, through models, maps, lists and "or null". It replaces the lookup by area and key. The rules for empty maps, empty values and entries of free maps then work at every level.
2. **Field aliases.** `from` is a Python keyword, so those fields use an alias. The type lookup, `masked()` and the hash use the alias.
3. **Environment-only settings** are the fields with a secret type. One in any YAML source is reported and left out before the merge, whatever its value.
4. **Hidden names.** An area is open when it has no secret field and is not `portfolio` or `watchlist`. An unknown name is shown only inside an open area, and only if it is made of letters, digits and underscores. For `.env`, the loader keeps the line number of each variable.
5. **Unknown variables** are no longer dropped when they hold only a comment. Only blank ones are.
6. **Conflicts.** A rule between settings gives the paths that break it and the path of the other setting, both relative to the area. The loader writes one line per broken path, with both sources.
7. **Unreadable paths.** Existence is checked with `lstat`, so a broken link or a denied path counts as existing. `config/`, `config/profiles/` and `config/local/` go through one function that lists the folder and checks that it can be entered. A folder that fails gives one problem, and its files are not tried. `demo` and `test` still never touch `config/local/`.

### Search for hard-coded values

- It parses the bytes of each `.py` file with `ast`, so comments never count and a byte order mark, which PowerShell adds, is accepted. Text that is a statement of its own, such as a docstring, is skipped.
- It reads the names to search for from the default files in `config/`, at a fixed list of paths: currencies, markets, timezone, providers, models and region. A new model or provider in those places is picked up automatically.
- The `# not a setting: <reason>` comments are found with `tokenize`, so the same words inside text do not count.

### Test design

| File | Covers |
| --- | --- |
| `tests/unit/test_settings.py` | Accepted and rejected values, rules between settings, hash, masking: US1.3, US1.5, US3.1, US3.4 |
| `tests/unit/test_settings_loader.py` | Defaults, removed defaults, nested overrides, environment-only settings, hidden names, unreadable paths: US1.2, US1.4, US2.1, US2.2, US3.2 to US3.4, US4 |
| `tests/unit/test_cli.py` | `config show`, exit codes: US1.1, and one case each for US2.2, US3.1, US4.1 and US4.6 |
| `tests/unit/test_env_example.py` (new) | US2.3 |
| `tests/unit/test_hard_coded_values.py` (new) | US5 |

- The `documented` fixture grows to all 20 areas. It is written by hand from the spec, never generated from `config/`. Loading, removal and hash tests run over it.
- Removal tests go through every field at every depth. Entries of free maps are covered by comparing the defaults.
- Fake secrets are obviously fake, with little randomness, such as `fake-key-123`, so gitleaks does not report them.
- Every US4 test uses one distinctive fake secret and checks that no part of four or more characters appears in the output.
- Unreadable paths are tested twice: with a patched file system on every platform, and with real permissions and links on Linux. Windows needs extra rights for links, so the real ones are skipped there and run in CI.
- These slice 2 tests change because names are now hidden: `test_unknown_variable`, `test_unknown_key_in_override`, and those that use `AIR_OTHER`. Tests that use an unknown name in `portfolio` change too.

## Project Structure

### Documentation (this feature)

```text
specs/003-settings-catalogue/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── contracts/settings.md
├── quickstart.md
├── checklists/requirements.md
└── tasks.md             # from /speckit-tasks
```

### Source Code (repository root)

```text
.env.example                                           # new
config/                                                # new: 17 default files
src/agentic_investment_research/
├── application/settings_models.py                     # new: models, partly moved
├── application/settings.py                            # change
└── infrastructure/settings/loader.py                  # change
tests/unit/
├── test_hard_coded_values.py, test_env_example.py     # new
└── conftest.py, test_settings.py, test_settings_loader.py, test_cli.py   # change
pyproject.toml, uv.lock                                # change: tzdata
README.md                                              # change: .env.example, nested keys, times
docs/brd/08-configuration.md                           # change: proposed values and changed rules
```

**Structure Decision**: the layout in `docs/architecture/context.md`. The models get their own module, so the exception in the search covers only them.

## Notes for later slices

- **Slice 4** adds `tracing.exporter` to `logging.yaml` and **slice 5** adds `database.yaml`. Each raises the settings version. The database password becomes an environment-only setting, so names in that area are hidden too.
- **Phase 3** passes `client_id`, `tenant_id` and `certificate_path` to the credential chain itself, because `.env` is never written to the process environment.
- `tests/unit/test_settings_loader.py` is already long. Split it by topic if it becomes hard to review.

## Complexity Tracking

No violations.
