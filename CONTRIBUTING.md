# Contributing

How to check a change before it is committed. How the project is planned and built, slice by slice, is in [development workflow](docs/development-workflow.md) and [engineering principles](docs/engineering-principles.md). Set up first with [getting started](docs/guide/getting-started.md).

## Checks

Each check exits 0 when it passes.

```shell
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run lint-imports
uv run pytest --ignore=tests/integration -n auto
uv run python scripts/check_broker_signatures.py
```

`-n auto` runs the tests in parallel. Leave it out when you run only a few.

The integration tests take longer to run, so the checks above leave them out. CI runs them on every push. Run them yourself when you change database, Docker or Compose code: `uv run pytest tests/integration -n auto`, or one file by path.

The last check fails if a tracked file outside `tests/fixtures/synthetic/` holds the header of a broker export, from any mapping in `config/brokers/` or `config/local/brokers/` (threat T5). It names the file, broker and kind, never the content. The git hook runs it on the staged files before each commit, after you install it with `git config core.hooksPath .githooks`; CI runs it on every tracked file.

The integration tests need a running Docker. They start their own throwaway PostgreSQL, never use yours, and remove it afterwards. They also build the app image under their own throwaway name, never `agentic-investment-research:local`, and start the stack, each test as its own Docker Compose project with its own ports, and never read your `.env` or `config/local/`. The first run downloads the images. Without Docker, they fail with a message that says so.

To fix formatting, run `uv run ruff format .`.

The tests also search `domain/` and `application/` for hard-coded business values, such as limits, times, currencies and model names. Those belong in `config/`. If a value is not a setting, say why at the end of its line:

```python
months = 12  # not a setting: months in a year
```

## Secret scan

gitleaks scans every commit reachable from the checked-out one. It needs a running [Docker](https://docs.docker.com/get-started/get-docker/). On Windows, run it in PowerShell, not Git Bash, which rewrites the paths.

```shell
docker run --rm -v "${PWD}:/repo:ro" ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f git /repo --redact --verbose --no-banner --log-opts="-m HEAD"
```

It passes only if the output says `no leaks found`, the number of scanned commits is not 0 and there is no `ERR` line. The exit code alone is not enough, because gitleaks also exits 0 when git fails.

**If it finds a secret**, revoke the secret first. Once pushed, it is public, and removing it from git is not enough.

**If the finding is a false positive**, add a line `file:rule:line` to `.gitleaksignore` with the values from the output, for example `docs/example.md:generic-api-key:12`. Never exclude a whole folder.
