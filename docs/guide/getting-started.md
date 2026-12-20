# Getting started

From a clean clone to a working `health` check in a few minutes. Back to the [README](../../README.md).

## Prerequisites

- git
- [Docker](https://docs.docker.com/get-started/get-docker/) with Docker Compose 2.24 or later, for the [stack](#the-stack), the full test run and the [secret scan](../../CONTRIBUTING.md#secret-scan)
- [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13.10 or later. It installs Python 3.13 if needed.

## Set up

```shell
git clone https://github.com/fadi-labs/agentic-investment-research.git
cd agentic-investment-research
cp .env.example .env
```

In `.env`, choose a user name and password for the [database](#database), in single quotes:

```text
AIR_DATABASE__USER='research'
AIR_DATABASE__PASSWORD='choose-a-long-password'
```

Also in `.env`, set the key that replaces your broker account number by a hash when exports are read. See [broker mappings](importing.md#broker-mappings) for how to create it, and keep it: it must never change.

Before running `health` or any other command that loads settings, configure exactly one account for the one enabled broker. With the shipped Nordnet broker, create `config/local/portfolio.yaml` and replace the synthetic placeholders with your own account details:

```yaml
accounts:
  - id: your-account-id
    broker: nordnet
    type: regular
    label: Your account label
```

The shipped `accounts: []` is a template, not a runnable configuration. Zero or multiple accounts, zero or multiple enabled brokers, and an account whose `broker` does not match the enabled broker stop the command before it does any other work. `--help` remains available without valid settings.

Install the git hook that refuses to commit a real broker export, once per clone:

```shell
git config core.hooksPath .githooks
```

Then:

```shell
uv sync
docker compose up --build
uv run agentic-investment-research health
uv run pytest -n auto
```

`docker compose up --build` builds the app image, starts PostgreSQL and runs [`health`](#health) in the app container. It ends with `app-1 exited with code 0`. PostgreSQL keeps running, so `health` on your own machine, in the `dev` profile, also passes. All tests should pass, and none is skipped.

[`import` and `status`](importing.md) work. `run`, `report`, `allocate`, `sell-check` and `scorecard` are planned. For now they only say that they are not implemented yet, and exit with code 1.

## `health`

```shell
uv run agentic-investment-research health
```

`health` brings the database up to date, then prints one line per check, between two lines of [log output](logs-and-traces.md):

```text
configuration: ok (profile dev, settings version 5, settings hash 9faa54...)
database: ok (research_dev is at the latest migration)
twelvedata key: set
eodhd key: missing, set AIR_PROVIDERS__EODHD_API_KEY
massive key: missing, set AIR_PROVIDERS__MASSIVE_API_KEY
finnhub key: set
foundry: not configured, set AIR_MODELS__ENDPOINT
```

| Line | Says |
| --- | --- |
| `configuration` | The profile, settings version and settings hash, as `config show` prints them |
| `database` | `ok`, or `failed.` with what to do, such as starting the database or setting the user name and password |
| Each provider key | `set`; `missing` with the variable to set in `.env`; or, for a price provider no market is routed to, `not needed` |
| `foundry` | `not configured` with the variables to set; `ok` naming the credential that signed in; `failed` with the likely cause; or `not needed` in the `demo` and `test` profiles, which use recorded responses. See [model calls](model-calls.md) |

To create the Azure resource, the model deployments and the guardrail that this line refers to, follow [Foundry setup](foundry-setup.md).

It exits 0 when the database is ready, and 1 when it is not or the settings are invalid. Missing keys and the Foundry line never change the exit code. `health` needs the database: start it first, with `docker compose up --wait postgres` or the [stack](#the-stack). It never prints a secret, only whether it is set. It contacts the database and, once `models.endpoint` is set and the profile is not `demo` or `test`, asks Microsoft Entra ID for a token for the Foundry scope. It sends no prompt and calls no model.

## Database

The app keeps its data in PostgreSQL 16, which Docker Compose runs on your machine. Only your own machine can connect to it.

Its user name and password are the ones you chose in `.env` during [set-up](#set-up).

| Task | Command |
| --- | --- |
| Start only the database, and wait until it is ready | `docker compose up --wait postgres` |
| Stop it, and keep the data | `docker compose down` |
| Reset it: **delete all its data**, of every profile | `docker compose down --volumes` |

Docker Compose stops with a message if the user name or password is missing. The app creates its database and brings it up to date itself, when a command needs it. You never run a migration by hand.

- **Port.** PostgreSQL uses port 5432. If another program already uses it, Docker Compose says so. Choose another port in `.env`, such as `AIR_DATABASE__PORT=5433`. Docker Compose and the app both read it there, but Docker Compose does not read `config/`.
- **One database per profile.** `prod` uses `research`, `dev` uses `research_dev`, `demo` uses `research_demo` and `test` uses `research_test`, all on the same server. Your real data belongs in `prod`, so on your machine it is only visible with `AIR_PROFILE=prod`. The app container uses `prod` by default. A demo can never use a database whose name does not end in `_demo`.
- **Do not set `database.name` in `.env` or `config/local/`.** Both apply to `dev` and `prod` alike, so development code could then change your real data.
- **Changing the password.** PostgreSQL stores the user name and password at its first start. A new password in `.env` does not change it, and sign-in is then refused. Change it in PostgreSQL too, or reset the database.

## The stack

Docker Compose runs PostgreSQL and the app container. The app container runs one command and exits; nothing runs in the background.

| Task | Command |
| --- | --- |
| Build the image, start the database and run `health` | `docker compose up --build` |
| Run another command in the stack | `docker compose run --rm app <command>`, such as `docker compose run --rm app config show` |
| Stop everything, and keep the data | `docker compose --profile dashboard down` |
| Reset the database: **delete all its data** | `docker compose down --volumes` |

`docker compose up` shows only the app's output, and returns when the app exits. Read its last line: `app-1 exited with code 0` means `health` passed, and any other code means it failed. `docker compose up` itself exits 0 either way. `docker compose run --rm app health` returns the real exit code.

- **Profile.** The app container uses `prod`, with its own database `research`, unless `AIR_PROFILE` in `.env` names another profile. Write a plain name, such as `AIR_PROFILE=demo`. Docker Compose reads `AIR_PROFILE=# demo` as the text `# demo`, which is an unknown profile.
- **Settings.** The container reads `.env` and the whole `config/` folder from your machine, read-only, so your own `config/local/` applies there too. The image itself has no `config/local/`; supply the required one-account configuration in your mounted settings or in `.env`.
- **Database address.** Docker Compose sets the database host and port of the app container, whatever `.env` says. `AIR_DATABASE__PORT` in `.env` changes only the port on your machine.
- **Files.** The container cannot write files, and runs as a user without root rights.
- **What the image leaves out.** It holds only the installed app and the default `config/`. It never contains `.env` or other `.env.*` files, `data/`, `config/local/`, certificates or keys (`*.pem`, `*.pfx`, `*.key`), the tests, the docs or the git history. `.dockerignore` lists what may go in, so a new file stays out unless it is added there. The image is never published.
