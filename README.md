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
