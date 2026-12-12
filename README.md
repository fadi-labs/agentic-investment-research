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
- [Docker](https://docs.docker.com/get-started/get-docker/) with Docker Compose 2.24 or later, for the [stack](#the-stack), the full test run and the [secret scan](#secret-scan)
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

Also in `.env`, set the key that replaces your broker account number by a hash when exports are read. See [broker mappings](#broker-mappings) for how to create it, and keep it: it must never change.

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

[`import` and `status`](#import-and-status) work. `run`, `report`, `allocate`, `sell-check` and `scorecard` are planned. For now they only say that they are not implemented yet, and exit with code 1.

## `health`

```shell
uv run agentic-investment-research health
```

`health` brings the database up to date, then prints one line per check, between two lines of [log output](#logs-and-traces):

```text
configuration: ok (profile dev, settings version 5, settings hash 9faa54...)
database: ok (research_dev is at the latest migration)
twelvedata key: set
eodhd key: missing, set AIR_PROVIDERS__EODHD_API_KEY
finnhub key: set
foundry: not configured, set AIR_MODELS__ENDPOINT
```

| Line | Says |
| --- | --- |
| `configuration` | The profile, settings version and settings hash, as `config show` prints them |
| `database` | `ok`, or `failed.` with what to do, such as starting the database or setting the user name and password |
| Each provider key | `set`; `missing` with the variable to set in `.env`; or, for a price provider no market is routed to, `not needed` |
| `foundry` | `not configured` with the variables to set, or `configured, not checked`. The sign-in to Microsoft Foundry is checked from Phase 3 |

It exits 0 when the database is ready, and 1 when it is not or the settings are invalid. Missing keys and the Foundry line never change the exit code. `health` needs the database: start it first, with `docker compose up --wait postgres` or the [stack](#the-stack). It never prints a secret, only whether it is set, and contacts nothing but the database.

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

API keys and the Foundry endpoint and identity can only be set in `.env` or the shell, never in YAML. Fill in what you have in the `.env` you copied from `.env.example` during [set-up](#set-up).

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

Any mistake, including an unknown setting or `AIR_` variable, stops every command with a message that says what to fix. Messages leave out values, and names that could contain a secret or a held instrument. An unknown name in `portfolio`, `watchlist`, `brokers`, `providers` or `models`, or in place of an area, is therefore reported only by its file and parent setting, or its line in `.env`.

## `import` and `status`

1. Add your account to `config/local/portfolio.yaml`, one per broker, with an `id` you choose, never the account number:

    ```yaml
    accounts:
      - {id: depot, broker: nordnet, type: regular, label: Nordnet depot}
    ```

2. Set the [account hash key](#account-hash-key) in `.env`.
3. Export the holdings and transactions files from your broker and save them in `data/imports/`. The folder is created on the first import.
4. Run the import:

    ```shell
    uv run agentic-investment-research import
    ```

It prints one line per file, then a summary. Imported files move to `data/imports/processed/`. A file that fails moves to `data/imports/failed/`, with `<name>.error.txt` next to it, which names each bad row and column but never a value; nothing from it is stored. A file of a broker with no account, or of another account, is held back and stays in `data/imports/`. Exporting a period that overlaps the last export is fine: rows already stored are skipped. Files in `processed/` and `failed/` are deleted after `retention.imports_days`; what was imported stays.

Nordnet's holdings export has no date. The import asks for one, with the file's date as the default. Give it with `--as-of 2026-12-08`, or accept each file's date with `--yes`, to run without questions.

The exit code is 0 when every file was imported or was a duplicate, and 1 when any file failed or was held back.

```shell
uv run agentic-investment-research status
```

`status` shows, for each account, when each kind of export was last imported, how many rows were new, the date of the current holdings and any failures since. It never shows an amount, a quantity or an account number.

After the files, `import` prints `Instruments: 14 in use, 2 new, 1 completed, 3 unresolved. Run status for details.` The imported rows are linked to instruments (ISIN, exchange and currency); `status` also runs this when something changed.

### Prices and FX rates

`import` also fetches the end-of-day close of each held, benchmark and watchlist instrument and one daily FX rate per currency in `portfolio.currencies`, after resolving instruments. By default the US markets (`XNYS`, `XNAS`, `ARCX`, `XASE`) and Copenhagen are priced by EODHD, so `AIR_PROVIDERS__EODHD_API_KEY` in `.env` is enough; a Twelve Data key (`AIR_PROVIDERS__TWELVEDATA_API_KEY`) is only needed for a market you route to `twelvedata` in `providers.prices.routing`. Frankfurter needs no key. A provider without a key is skipped, and `status` names a missing key only when an instrument is routed to that provider. Requests respect each provider's free limit across commands, and nothing is fetched again while the stored value is current. A failure shows in the summary and never changes the exit code.

```text
Market data:
  frankfurter  2 fetched
  eodhd        3 fetched, 2 not fetched (rate limit)
Run status for details.
```

`status` has a `Market data` section: the date, source and freshness of each current price and rate (fresh means at most `policy.max_data_age_trading_days` sessions old on the market's own calendar), the last failure beside a stale or missing value, the benchmarks not chosen, currencies without a configured rate and missing keys. It never fetches.

### Price history and indicators

The one price request of an instrument asks for the whole history window (`technicals.history_days`, 260 sessions by default), so the price and the history come together. A split list costs one more request per instrument, and the budget is spent on due prices first. Bars are stored as the provider gave them; split adjustment is worked out in code and never stored. After each update every configured indicator is computed in code for each held, benchmark and watchlist instrument and stored once per set of inputs, with a reason when it is `unavailable`:

```text
Price history:
  eodhd  12 backfilled, 3 extended, 2 pending (rate limit)
         split lists: 12 fetched
Indicators: 180 computed, 26 unavailable, 12 already stored
```

`status` has a `Price history and indicators` section: the state of each history (`complete`, `limited`, `pending`, `failed`, `no source`), its sessions and dates, and the counts of current indicator values. EODHD's free year is below 260 sessions, so such histories stay `limited` until they grow. Start-up fails if `technicals.history_days` is shorter than a configured indicator needs.

Each provider finds its symbol from the ISIN and stores it. Where a search finds none or several, `status` shows the entry to add to your overrides file:

```yaml
instruments:
  - match: {isin: DK0000000019}
    symbols: {eodhd: SYN.CO}
```

A failed search, and a price that was not found, are not tried again for `providers.cache_ttl.reference_data_days` (7 by default), or until the `symbols` of the overrides change. A fix to the code, or to an override's `exchange` or `type`, does not end the wait: `import --retry-failed` does, for that run only. It tries each such failure again, within the rate limits and the usual order, and never fetches a price that is still current. `status` names the option beside a failure that is waiting, with the day the wait ends.

The synthetic demo has its symbols in `config/profiles/demo.yaml`. `uv run --env-file .env python scripts/smoke_providers.py --live` is a manual check of the real providers for the maintainer, never run by tests.

### Data usage

The market data is for personal use only: the person who runs the app, with their own API keys, views it on their own console or screen. Do not share, publish or show to others the prices, rates or anything derived from them, such as charts, reports or screenshots. Do not share your keys, and do not run the app for an employer or a business. Each provider's terms, as read on 2026-12-11, are summarised in [docs/brd/05-data-sources.md](docs/brd/05-data-sources.md#terms-and-coverage-check-2026-12-11):

- **Twelve Data** (free Basic plan): internal non-display use only. Twelve Data says that displaying its data, even privately on your own screen, needs at least its paid Grow plan. No redistribution and no commercial use. For that reason the US markets go to EODHD by default.
- **EODHD** (personal plan): store and analyse the data, and view it on your own devices; no redistribution, no publishing and no business use.
- **Frankfurter**: ECB reference rates; free to use. Cite the ECB as the source if you ever reproduce them.

### How many instruments fit the free plans

EODHD's free plan allows 20 requests a day. They are spent only on instruments whose market is routed to EODHD (by default the US exchanges and Copenhagen):

- one price a day for each such holding, benchmark and watchlist name;
- one symbol search per instrument, the first time it is seen.

Holdings on other markets, such as Xetra, use the price in your broker's export and cost nothing. FX rates come from Frankfurter and cost nothing.

So with 5 such holdings and 3 benchmarks, about 12 watchlist names get a fresh close every day. The watchlist is for names you follow but do not hold; a holding on it too costs nothing extra. Above that, holdings go first, then benchmarks, then the watchlist names with the oldest price, so the rest rotate over the following days and show as `stale` in between. For more room, take a paid EODHD plan, or route the US to a paid Twelve Data plan (see [Data usage](#data-usage)).

### Fixing unresolved instruments

`status` lists, under `Instruments`, each row that has no instrument, with the reason and an entry to copy, and the held instruments that have no sleeve. Copy the entry into the file `status` names (`config/local/instrument_overrides.yaml` under `dev` and `prod`; under `demo`, `config/profiles/demo.yaml`, which holds the synthetic demo entries) and fill in the `<...>` parts:

```yaml
instruments:
  - match: {name: Synthetic Tech Inc}
    isin: US0000000010
    exchange: XNAS
  - match: {isin: IE0000000012}
    type: etf
    etf_kind: broad
```

An entry matches by exactly one of `name`, `ticker` or `isin`, and sets at least one of `isin`, `exchange`, `currency`, `type`, `etf_kind`, `sector`, `country` or `tags`. A `currency` fills the price currency of a transaction that has none (for example a spin-off); it never replaces one the broker gave. For an unknown market, `status` suggests adding the text to the `markets` map of your broker mapping instead. The next `status` or `import` resolves again; nothing is guessed. The keys are in [brd/08](docs/brd/08-configuration.md#instrument_overridesyaml).

`import` also needs an ISIN. A holdings row, or a buy, sell, dividend, split or corporate action row of a transactions export, without a valid ISIN holds its whole file back: nothing is stored, the file stays in the import folder and the command exits 1. Cash rows (deposits, interest, fees and so on) never block. The message lists each instrument once with the entry to copy. Copy the entries into the overrides file it names, fill in the `<ISIN>` (and `<MIC>`, the exchange code, where it shows one), and run `import` again; do not edit the export. Where the ISIN is not at hand, the message lists lookup links; they are the setting `brokers.lookup_links` in [config/README.md](config/README.md). A holding whose ISIN is blank but whose name or ticker and currency match exactly one ISIN in the account's transactions is filled from them; Nordnet holdings give a name and its transactions a ticker, so for Nordnet an override is the fix.

The synthetic demo portfolio in `tests/fixtures/synthetic/demo/` shows what exports look like.

## Broker mappings

Your broker's exports are read through a mapping file, which describes the format of each export: encoding, separator, number and date style, which column holds which value, the transaction types, and the columns to hash or drop. `config/brokers/nordnet.yaml` ships with the app. `config show` lists each mapping in use with its version and file.

To add a broker without changing code:

1. Export the holdings and transactions files from your broker, and look at their format on your own machine. Never commit them, nor copy them into the repository: the hook and CI refuse any file with the header of a known export outside `tests/fixtures/synthetic/`.
2. Write `config/local/brokers/<broker>.yaml`, with `broker: <broker>`. The keys are in [brd/08](docs/brd/08-configuration.md#broker-mapping-files-configbrokersbrokeryaml), and `config/brokers/nordnet.yaml` and `tests/fixtures/synthetic/brokers/examplebroker/examplebroker.yaml` are examples. A file there named like a shipped one replaces it whole.
3. Enable it in `config/local/brokers.yaml`, for example `enabled: [nordnet, <broker>]`.
4. Run `uv run agentic-investment-research config show`. A mistake in the mapping stops every command with a message that names the file and the key.

To ship a mapping with the app instead, put it in `config/brokers/`, with synthetic samples and their expected rows in `tests/fixtures/synthetic/brokers/<broker>/` and a case in `tests/contract/test_broker_mappings.py`. The `demo` and `test` profiles read only shipped mappings.

### Account hash key

Account numbers are replaced by a keyed hash as soon as an export is read, so the number itself is never stored, logged or shown. The key is `AIR_BROKERS__ACCOUNT_HASH_KEY`, at least 32 characters. It is a random value you create once, never a broker password:

```shell
uv run python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Put the result in `.env` in single quotes, as `AIR_BROKERS__ACCOUNT_HASH_KEY='...'`, and keep it with your other secrets. **Never change or lose it:** with another key, the same account gets another hash, and an import would take it for a different account. Commands that read no export do not need it.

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
- **Settings.** The container reads `.env` and the whole `config/` folder from your machine, read-only, so your own `config/local/` applies there too. It also starts without `config/local/`.
- **Database address.** Docker Compose sets the database host and port of the app container, whatever `.env` says. `AIR_DATABASE__PORT` in `.env` changes only the port on your machine.
- **Files.** The container cannot write files, and runs as a user without root rights.
- **What the image leaves out.** It holds only the installed app and the default `config/`. It never contains `.env` or other `.env.*` files, `data/`, `config/local/`, certificates or keys (`*.pem`, `*.pfx`, `*.key`), the tests, the docs or the git history. `.dockerignore` lists what may go in, so a new file stays out unless it is added there. The image is never published.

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

### Trace viewer

The Aspire Dashboard shows traces in your browser. A plain `docker compose up` does not start it. Start it with:

```shell
docker compose up -d aspire-dashboard
```

Then open `http://localhost:18888`. It has no sign-in, because only your own machine can connect to it, and traces contain only the allowed log fields.

| Send traces from | How |
| --- | --- |
| Your machine | `AIR_LOGGING__TRACING={exporter: otlp}` in `.env`. The default `otlp_endpoint` reaches the dashboard |
| The app container | `docker compose run --rm -e "AIR_LOGGING__TRACING={exporter: otlp, otlp_endpoint: 'http://aspire-dashboard:18890/v1/traces'}" app health` |

If port 18888 or 4318 is already in use, Docker Compose says so. Choose others in `.env`, such as `DASHBOARD_PORT=18889` for the page and `DASHBOARD_OTLP_PORT=4319` for the traces, and use that port in `otlp_endpoint` on your machine. Stop the dashboard with `docker compose stop aspire-dashboard`.

## Checks

Each check exits 0 when it passes.

```shell
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run lint-imports
uv run pytest -n auto
uv run python scripts/check_broker_signatures.py
```

`-n auto` runs the tests in parallel. Leave it out when you run only a few.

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
