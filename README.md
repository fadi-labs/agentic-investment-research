# Agentic Investment Research

A self-hosted research assistant for a single self-directed investor. It does research only and never places trades.

The project is in its foundation phase, so there is little to run yet. The [documentation index](docs/README.md) covers the vision, requirements, architecture and roadmap.

## Prerequisites

- git
- Docker, only for the [secret scan](#secret-scan)
- [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13.10 or later. It installs Python 3.13 if needed.

## Set up

```shell
git clone https://github.com/fadi-labs/agentic-investment-research.git
cd agentic-investment-research
uv sync
uv run agentic-investment-research health
```

`health` prints `ok`.

## Settings

```shell
uv run agentic-investment-research config show
```

This prints the settings in use, with the profile, settings version and settings hash. Secrets are masked, but the output can contain your accounts and limits, so do not share it.

The defaults are in `config/*.yaml`. Each source below overrides the ones above it:

| Source | Example |
| --- | --- |
| Profile, `config/profiles/<profile>.yaml` | `policy: {max_single_stock_weight: 0.06}` |
| Your own values, `config/local/<area>.yaml` (git-ignored) | `max_single_stock_weight: 0.05` in `config/local/policy.yaml` |
| `.env` (git-ignored) | `AIR_POLICY__MAX_SINGLE_STOCK_WEIGHT=0.04` |
| Environment variable | `AIR_POLICY__MAX_SINGLE_STOCK_WEIGHT`, set in your shell |

Keep personal values in `config/local/`. The `demo` and `test` profiles ignore that folder, but not `.env` or environment variables.

`AIR_PROFILE` selects the profile: `dev` (the default), `test`, `demo` or `prod`. Set it in `.env` or for the current shell:

```powershell
$env:AIR_PROFILE = "demo"     # PowerShell; undo with: Remove-Item Env:AIR_PROFILE
```

```bash
export AIR_PROFILE=demo       # bash; undo with: unset AIR_PROFILE
```

How to write values, in YAML and in variables:

- Write numbers plainly, such as `50` or `0.07`. Forms such as `.5`, `050`, `1_000`, `1.5e+3` and `0x1F` are errors.
- In YAML files, put quotes around text that looks like a number, a time, `null`, or a yes/no word such as `true`, `no` or `on`. For example, `id: "1"`.
- YAML tags such as `!!str` are errors.
- An area in a profile file, and the map settings `sleeve_rules` and `review_drop_basis`, need at least one entry. To keep the default, leave the name out or comment it out, instead of leaving it empty.
- Every `.env` line must be blank, a comment or `NAME=value` on one line, with only letters, digits and underscores in the name. `export` may come first.
- A variable that is empty or holds only a comment, such as `AIR_PROFILE=# demo`, counts as not set. Secrets are plain text, so a secret may start with `#`.
- A key with nothing after it, or only a comment, such as `max_broad_etf_weight: # 0.3`, is an error, even if a later source overrides it. Write `null` or `~` to set null.
- Write `AIR_` names in capitals. On Linux and in `.env`, a name such as `air_profile` is an error.

Any mistake, including an unknown setting or `AIR_` variable, stops every command with a message that says what to fix. Messages leave out values, and names that could contain a value or a held instrument.

## Checks

Each check exits 0 when it passes.

```shell
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run lint-imports
uv run pytest
```

To fix formatting, run `uv run ruff format .`.

## Secret scan

gitleaks scans every commit reachable from the checked-out one. It needs a running [Docker](https://docs.docker.com/get-started/get-docker/). On Windows, run it in PowerShell, not Git Bash, which rewrites the paths.

```shell
docker run --rm -v "${PWD}:/repo:ro" ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f git /repo --redact --verbose --no-banner --log-opts="-m HEAD"
```

It passes only if the output says `no leaks found`, the number of scanned commits is not 0 and there is no `ERR` line. The exit code alone is not enough, because gitleaks also exits 0 when git fails.

**If it finds a secret**, revoke the secret first. Once pushed, it is public, and removing it from git is not enough.

**If the finding is a false positive**, add a line `file:rule:line` to `.gitleaksignore` with the values from the output, for example `docs/example.md:generic-api-key:12`. Never exclude a whole folder.
