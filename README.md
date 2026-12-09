# Agentic Investment Research

**You already check your portfolio. This makes that check count.**

Run one command when reviewing your portfolio or considering a buy or sell. It shows what has changed since your last run, what matters for your holdings, and how a possible trade fits your investment rules.

It provides research and decision support only. It never places trades.

> **Status:** foundation phase. The features described here are planned; see the [roadmap](docs/roadmap.md). All documentation is in the [index](docs/README.md).

## AI for analysis. Code for discipline. History for accountability.

- **AI** interprets news and filings, and explains what they mean for your holdings.
- **Code** does the calculations and checks your rules.
- **History** records every recommendation and scores it against the market.

## Why not just use a chat agent?

A capable chat agent can do much of this with the right files, tools and instructions. This project makes the process repeatable, consistent and measurable.

| | Cloud chat agent | This project |
| --- | --- | --- |
| **Portfolio review** | You assemble the context and instructions | One command checks your holdings and highlights what's new |
| **Calculations** | Depend on the tools and code it uses | Always run through the same tested code, never the model |
| **Your rules** | Instructions the agent may overlook | Checked in code every time |
| **Track record** | Doesn't score its past advice by default | Recommendations are saved and scored against the market |
| **Privacy** | Depends on what you share | Models see positions as percentages and purchase price per share, never quantities, position values or account numbers |

Use a chat agent to explore an idea. Use this project to check it against your portfolio and your rules.

## Planned commands

| Command | Question it answers |
| --- | --- |
| `run` | What changed since my last run, and does it matter to me? |
| `allocate 10000` | I have cash. Where should it go? |
| `sell-check NOVO-B` | Should I sell some or all of this holding? |

All three first import new broker files and fetch the latest prices and news. Nothing runs in the background.

## Prerequisites

- git
- [Docker](https://docs.docker.com/get-started/get-docker/), for the [database](#database), the full test run and the [secret scan](#secret-scan)
- [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13.10 or later. It installs Python 3.13 if needed.

## Set up

```shell
git clone https://github.com/fadi-labs/agentic-investment-research.git
cd agentic-investment-research
uv sync
uv run agentic-investment-research health
```

`health` prints `ok`, between two lines of [log output](#logs-and-traces).

`import`, `run`, `report`, `allocate`, `sell-check`, `status` and `scorecard` are planned. For now they only say that they are not implemented yet, and exit with code 1.

## Settings

```shell
uv run agentic-investment-research config show
```

This prints the settings in use, with the profile, settings version and settings hash. Secrets are masked, but the output can contain your accounts, limits and watchlist, so do not share it.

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

API keys and the Foundry endpoint and identity can only be set in `.env` or the shell, never in YAML. Copy the example and fill in what you have:

```shell
cp .env.example .env
```

Put secrets in single quotes, such as `AIR_PROVIDERS__EODHD_API_KEY='your-key'`. Without them, text after a space and `#` is lost, and double quotes change backslashes.

How to write values, in YAML and in variables:

- Write numbers plainly, such as `50` or `0.07`. Forms such as `.5`, `050`, `1_000`, `1.5e+3` and `0x1F` are errors.
- In YAML files, put quotes around text that looks like a number, a time, `null`, or a yes/no word such as `true`, `no` or `on`. For example, `id: "1"`.
- A variable sets one top-level key. Set a nested key with a map, which changes only the keys it names: `AIR_MODELS__RUN={max_research_items: 5}`. In `config/local/models.yaml`, write `run: {max_research_items: 5}`.
- YAML tags such as `!!str` are errors.
- An area in a profile file, and every setting that is a map, such as `sleeve_rules`, need at least one entry. None of them may be `null`. To keep the default, leave the name out or comment it out, instead of leaving it empty.
- Every `.env` line must be blank, a comment or `NAME=value` on one line, with only letters, digits and underscores in the name. `export` may come first.
- A known variable that is empty or holds only a comment, such as `AIR_PROFILE=# demo`, counts as not set. Secrets are plain text, so a secret may start with `#`. An unknown `AIR_` variable is always an error, also when it is blank.
- A key with nothing after it, or only a comment, such as `max_broad_etf_weight: # 0.3`, is an error, even if a later source overrides it. Write `null` or `~` to set null.
- Write `AIR_` names in capitals. On Linux and in `.env`, a name such as `air_profile` is an error.

Any mistake, including an unknown setting or `AIR_` variable, stops every command with a message that says what to fix. Messages leave out values, and names that could contain a secret or a held instrument. An unknown name in `portfolio`, `watchlist`, `providers` or `models`, or in place of an area, is therefore reported only by its file and parent setting, or its line in `.env`.

## Database

The app keeps its data in PostgreSQL 16, which Docker Compose runs on your machine. Only your own machine can connect to it.

Choose a user name and password, and put them in `.env`, in single quotes:

```text
AIR_DATABASE__USER='research'
AIR_DATABASE__PASSWORD='choose-a-long-password'
```

| Task | Command |
| --- | --- |
| Start it, and wait until it is ready | `docker compose up --wait` |
| Stop it, and keep the data | `docker compose down` |
| Reset it: **delete all its data**, of every profile | `docker compose down --volumes` |

Docker Compose stops with a message if the user name or password is missing. The app creates its database and brings it up to date itself, when a command needs it. You never run a migration by hand.

- **Port.** PostgreSQL uses port 5432. If another program already uses it, Docker Compose says so. Choose another port in `.env`, such as `AIR_DATABASE__PORT=5433`. Docker Compose and the app both read it there, but Docker Compose does not read `config/`.
- **One database per profile.** `prod` uses `research`, `dev` uses `research_dev`, `demo` uses `research_demo` and `test` uses `research_test`, all on the same server. Your real data belongs in `prod`, so it is only visible with `AIR_PROFILE=prod`. A demo can never use a database whose name does not end in `_demo`.
- **Do not set `database.name` in `.env` or `config/local/`.** Both apply to `dev` and `prod` alike, so development code could then change your real data.
- **Changing the password.** PostgreSQL stores the user name and password at its first start. A new password in `.env` does not change it, and sign-in is then refused. Change it in PostgreSQL too, or reset the database.

## Logs and traces

Every command writes its logs to standard error, one JSON object per line. They never contain amounts, holdings, account numbers, error messages or command arguments, so you can share them. All lines of one command have the same `run_id`.

To see fewer lines, set `AIR_LOGGING__LEVEL=WARNING` in `.env`. The first line, with the settings hash and version, is always written. To hide everything on standard error, including error messages, add `2>$null` in PowerShell or `2>/dev/null` in bash:

```powershell
uv run agentic-investment-research config show 2>$null
```

Tracing is off by default. Turn it on in `.env`:

```text
AIR_LOGGING__TRACING={exporter: console}
```

| Exporter | Where the trace of a command goes |
| --- | --- |
| `none` | Nowhere |
| `console` | Standard error, as one line of JSON |
| `otlp` | The OpenTelemetry receiver at `otlp_endpoint`, by default `http://localhost:4318/v1/traces` |

If the receiver does not answer within `otlp_timeout_seconds`, the command logs `trace_export_failed` and its result stays the same. `OTEL_*` variables have no effect.

## Checks

Each check exits 0 when it passes.

```shell
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run lint-imports
uv run pytest -n auto
```

`-n auto` runs the tests in parallel. Leave it out when you run only a few.

The integration tests need a running Docker. They start their own throwaway PostgreSQL, never use yours, and remove it afterwards. The first run downloads the PostgreSQL image. Without Docker, they fail with a message that says so.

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
