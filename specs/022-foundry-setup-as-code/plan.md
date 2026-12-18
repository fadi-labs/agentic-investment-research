# Implementation Plan: Foundry setup as code

**Branch**: `feat/spec-022-foundry-setup-as-code` | **Date**: 2026-12-18 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/022-foundry-setup-as-code/spec.md`

## Summary

`infra/foundry/` gets a Bicep template and a Python az CLI wrapper. The maintainer runs `apply` once after `az login`: it renders the template parameters from the settings, creates the GitHub live-evaluation identity, deploys the Foundry resource, project, one deployment per distinct model, the custom guardrail on each, the role assignments, key access off and the budget alert, then reads everything back. Rendering and comparing are pure functions in `application`, tested without Azure. CI builds and lints the template with a pinned Bicep and no sign-in.

The reasons and the Azure facts are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv`; Bicep (pinned in CI)

**Primary Dependencies**: no new Python package. The Azure CLI on the maintainer's machine only. The Bicep CLI binary in CI only

**Storage**: none. Rendered parameters go to a temporary file outside the repository

**Testing**: pytest. Pure functions test-first. The wrapper is tested with a fake `az`. No test signs in to Azure or calls it (constitution II)

**Target Platform**: the maintainer's Windows 11 machine; `ubuntu-24.04` in CI

**Project Type**: CLI application with an `infra/` folder

**Performance Goals**: none

**Constraints**: idempotent; maintainer only; refuses in CI; no key, secret or certificate created; no id or name in the repository, logs or test output

**Scale/Scope**: 1 template, 1 wrapper, 1 application module, 6 environment variables and 1 setting, 1 CI job, 1 guide

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. The budget percentage is `Decimal` arithmetic in code; no model |
| II. Tested behaviour | Pass. Each scenario has a test below. Rendering, the key-access refusal, the output redaction and the CI refusal are test-first. The template has no behaviour of its own and uses the named verification `bicep build` and `bicep lint` |
| III. Private by default | Pass. Personal values are environment-only and masked; output carries no token or key; fixtures are synthetic |
| IV. Configuration over constants | Pass. Every business value comes from settings. The constants left are technical (Azure role ids, filter names, model format) and are named and commented |
| V. Layered modular monolith | Pass. The pure module sits in `application` and imports no Azure package; the wrapper in `infra/` imports it like `scripts/` does |
| VI. Evidence with provenance | Pass. The check report is time-stamped and shows expected and actual |
| VII. Untrusted input | Pass. No retrieved content is read. Nothing executes trades |
| VIII. Bounded and idempotent | Pass. Each `az` call has a timeout, the run is idempotent, and a failure stops it at a named step |
| IX. One slice at a time | Pass. No model call, no `live-evals` workflow, no model client |

ADR-0009, ADR-0012, ADR-0015, ADR-0017 and ADR-0019 are followed, and ADR-0020 records how key access is turned off. No ADR is contradicted. Two points go beyond the spec's wording and are recorded in the spec: spotlighting `true` is refused, because the API version has no property for it (ADR-0012 leaves it off by default), and a new resource is created with key access on, because Azure refused to create one with it off, then a second deployment turns key access off. No key is regenerated. No violations to track.

## Design

### Parts

| File | Change |
| --- | --- |
| `infra/foundry/main.bicep` (new) | Account, project, guardrail, deployments, role assignments, budget ([contracts/template.md](contracts/template.md)) |
| `infra/foundry/bicepconfig.json` (new) | Lint rules raised to `error` |
| `infra/foundry/setup.py` (new) | The wrapper: `render`, `apply`, `check` ([contracts/cli.md](contracts/cli.md)). Runs `az` with a timeout, never through a shell |
| `src/agentic_investment_research/application/foundry_setup.py` (new) | `render_parameters`, `build_check_report`, the value types ([data-model.md](data-model.md)), `SetupError` |
| `application/settings_models.py` | `models.deployment_capacity`; the six environment-only fields; `SETTINGS_VERSION` 14 ([contracts/settings.md](contracts/settings.md)) |
| `config/models.yaml`, `config/README.md`, `docs/brd/08-configuration.md`, `.env.example` | The new setting and variables, documented |
| `.github/workflows/ci.yml` | Job `bicep` with a pinned, checksum-verified Bicep CLI |
| `pyproject.toml` | Ruff per-file ignore for `infra/**` like `scripts/**` |
| `docs/guide/foundry-setup.md` (new), links from `docs/guide/getting-started.md` and `README.md` | The setup guide, with the portal steps |
| `docs/architecture/threat-model.md`, `docs/phases/phase-03-first-agents.md` | Status and completion record only, when done |

### Behaviour

- **Render**: collect the distinct models from the agents and the judge, require a price and a `gpt-` prefix for each, map the deployment type to its SKU, compute the budget percentages, and refuse on the cases in the spec (missing personal value, `disable_local_auth` false, `api_key`, spotlighting on, capacity not positive). Missing values are named by variable name, never shown.
- **Apply**: the seven steps of research.md section 5. A fake-able `Az` object runs each command and returns text. Errors map the `az` message to a cause (permission, quota, region, name taken, soft-deleted) and name the step.
- **Check**: gather the facts with read-only `az` commands, then `build_check_report(expected, actual)` compares them. A role assignment missing within 5 minutes of its creation is `applying`, not `fail`.
- **Output**: no value of `.env`, token or key is printed. The three GitHub variable values are printed once, to the terminal, at the end of `apply`.

### Tests

| Scenario | Test |
| --- | --- |
| US1-1 to 3, 5, 6 | `test_foundry_parameters.py`: default settings give 3 deployments; shared and judge models give one; `eu_data_zone`; severity `low` |
| US1-4, 7, 8, 9; edge: capacity | the same file: unpriced model, key access on, missing variable named, no secret in the output |
| US2-1 to 3, 7 | `test_foundry_setup.py` with a fake `az`: order of steps, second run creates nothing, a new model adds only its deployment, dry run changes nothing |
| US2-4 to 6 | the same file: signed out, wrong subscription, `CI` set, permission error names the step |
| US3, US4-1, 4 to 6, US5-1 to 3, US6-1 to 3 | `test_foundry_check.py`: each mismatch gives the right item and exit status; budget follows `budget.yaml`; no password or certificate on the identity; currency mismatch |
| US4-2, 3 | `test_foundry_setup.py`: a new resource gets two deployments (key access on, then off), an existing one gets one with key access off, and no key command runs |
| US7-1, 2 | CI job `bicep`; `test_foundry_template.py` scans for literals that belong in settings and builds when `bicep` exists |
| US7-3 | The guide is read against the acceptance criteria in review; `test_foundry_template.py` also checks that the guide names the three GitHub variables and the 5-minute delay |
| Settings | existing settings tests updated: version 14, the six variables in `.env.example`, `deployment_capacity` accepted and rejected values |

`tests/unit/test_hard_coded_values.py` scans `application/`, so `foundry_setup.py` carries the few technical constants with the `# not a setting:` marker and holds no model, region or currency name.

### Order of work

1. Settings, with their tests and documentation.
2. The pure module, test-first.
3. The wrapper with the fake `az`.
4. The template and CI job.
5. The guide.
6. The maintainer's run, recorded in the completion record (REQ-019). This is the only step that needs Azure.

## Project Structure

### Documentation (this feature)

```text
specs/022-foundry-setup-as-code/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── cli.md
│   ├── settings.md
│   └── template.md
└── tasks.md             # /speckit-tasks, not created here
```

### Source Code (repository root)

```text
infra/foundry/
├── main.bicep
├── bicepconfig.json
└── setup.py
src/agentic_investment_research/application/
├── foundry_setup.py
└── settings_models.py        # changed
config/models.yaml            # changed
docs/guide/foundry-setup.md
tests/unit/
├── test_foundry_parameters.py
├── test_foundry_check.py
├── test_foundry_setup.py
└── test_foundry_template.py
.github/workflows/ci.yml      # changed
```

**Structure Decision**: Single project. Azure-facing glue is in `infra/foundry/`, as `docs/architecture/context.md` already places it. Anything worth a unit test is in `application`, where mypy and the layering rules cover it.

## Complexity Tracking

No violations to justify.
