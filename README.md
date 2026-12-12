# Agentic Investment Research

**You already check your portfolio. This makes that check count.**

A local-first investment research workbench for one private investor.

Import your broker exports, maintain a structured view of your holdings and market data, and calculate technical indicators using deterministic code. The planned research workflow builds on that foundation to identify what has changed, explain why it matters to your portfolio, and assess potential investment decisions against your strategy.

Research and decision support — never trade execution.

**AI for interpretation. Code for accuracy. Rules for discipline. History for accountability.**

> **Current state:** The foundation and initial market-data pipeline are implemented. Portfolio analytics, investment policy checks and AI-powered research are still in development.

## Contents

- [Status](#status)
- [Commands](#commands)
- [How it works](#how-it-works)
- [Current limitations](#current-limitations)
- [Why not just use a chat agent?](#why-not-just-use-a-chat-agent)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [Data sources](#data-sources)
- [Paid providers and other models](#paid-providers-and-other-models)
- [Security and privacy](#security-and-privacy)
- [Documentation](#documentation)

## Status

The project is built in phases ([roadmap](docs/roadmap.md)). The foundation and the first part of the data layer work today. The AI research does not exist yet.

| Area | Status |
| --- | --- |
| Settings, database, logging, Docker stack (Phase 1) | Works |
| Broker import, instruments, end-of-day prices and FX rates, price history and technical indicators (Phase 2, slices 1 to 5) | Works |
| Cost basis, valuation, exposure, policy checks (rest of Phase 2) | Planned |
| AI research, portfolio-aware assessment, `run` workflow, reports, track record (Phases 3 to 5) | Planned |

## Commands

| Command | What it does | Status |
| --- | --- | --- |
| `health` | Checks the settings, the database and which API keys are set | Works |
| `config show` | Prints the settings in use, with secrets masked | Works |
| `import` | Reads new broker exports, resolves instruments, fetches prices, price history and FX rates, and computes the indicators | Works |
| `status` | Shows what was imported, which instruments need attention, how fresh the market data is and how complete each price history is | Works |
| `run` | What changed since my last run, and does it matter to me? | Planned |
| `allocate 10000` | I have cash. Where should it go? | Planned |
| `sell-check NOVO-B` | Should I sell some or all of this holding? | Planned |
| `report`, `scorecard` | Reports and the track record of past recommendations | Planned |

Run each one as `uv run agentic-investment-research <command>`. `run`, `allocate` and `sell-check` will first import new broker files and fetch the latest prices and news. Nothing runs in the background: data is fetched only when you run a command. A planned command says that it is not implemented yet and exits with code 1.

## How it works

1. **You export** your holdings and transactions from your broker and save the files in `data/imports/`. There is no broker connection: this step is always manual. You only need to export again after your holdings change, such as a buy or sell; between exports the app fetches prices itself.
2. **`import` reads them** through a mapping file for your broker. Account numbers are replaced by a keyed hash, rows already stored are skipped, and each row is linked to an instrument (ISIN, exchange and currency).
3. **It fetches market data**: the latest end-of-day close of each holding, benchmark and watchlist name, with up to a year of price history in the same request, and one daily FX rate per currency. Free providers limit the number of requests, so it spends them in a fixed order and never fetches a value that is still current.
4. **It computes technical indicators** in code, such as moving averages, RSI and ATR, from the split-adjusted history. A value that lacks data is marked `unavailable`, never estimated.
5. **`status` shows** what is missing or stale, and the exact entry to copy into your settings to fix it. Nothing is guessed.

Every number is computed in code, from stored data and your settings. Free data and broker exports have limits; see [current limitations](#current-limitations).

Read [how it works](docs/guide/how-it-works.md) for the details: where the data comes from, what is calculated, the request limits, what happens when data is missing, and the manual work you do.

## Current limitations

**Markets and instruments**

- Prices are fetched only for the US exchanges (NYSE, Nasdaq, NYSE Arca, NYSE American) and Copenhagen. Holdings on other markets, such as Xetra, keep the price from your last broker export, and have no price history or indicators.
- Only stocks and ETFs are covered (`markets.instrument_types`). The accepted currencies are DKK, USD and EUR by default (`portfolio.currencies`).
- Prices are end-of-day closes, never intraday. FX rates are the ECB's daily reference rates.

**Free data plans**

- EODHD's free plan allows 20 requests a day across all US and Copenhagen instruments. That is enough for about 20 instruments a day; beyond that, watchlist names take turns and show as stale in between.
- Its price history goes back one year (about 249 sessions), below the default window of 260. Such histories show as `limited`, and an indicator that needs more sessions stays `unavailable` until the history grows. A new instrument takes one extra request for its split list, so a large watchlist needs a few days to fill.
- The data is for your personal use only: no sharing, publishing or business use.

**Broker exports**

- There is no connection to your broker. You download the exports yourself, and export again after a buy, sell or other change in quantity.
- Only a Nordnet mapping ships. Another broker needs a mapping file, written once, with no code ([Broker mappings](docs/guide/importing.md#broker-mappings)).
- Exports often leave out details the app needs, such as an ISIN, an exchange or the instrument type. The app never guesses: a row without an ISIN holds back its whole file, and `status` lists what is missing with an entry to copy into `config/local/instrument_overrides.yaml` ([Fixing unresolved instruments](docs/guide/importing.md#fixing-unresolved-instruments)).
- A Nordnet holdings export has no date, so `import` asks for one.

**Not built yet**

- No portfolio value, cost basis, returns or policy checks yet. These come in the rest of Phase 2.
- The indicators are computed and stored, but not shown yet: the research agents use them from Phase 3.
- No AI research, news, filings or recommendations yet (Phases 3 to 5).
- Models will run only through Azure AI Foundry at first ([Paid providers and other models](#paid-providers-and-other-models)).

**By design**

- One user on one machine. Nothing runs in the background, so there are no alerts: data is fetched only when you run a command.
- It never places trades.

[How it works](docs/guide/how-it-works.md) explains each limit and what happens when data is missing.

## Why not just use a chat agent?

A capable chat agent can research companies, analyse financial news, calculate indicators and make investment recommendations. With the right tools, data and instructions, it can do much of what this project aims to do.

The difference is not what the AI can answer. It is how the investment process is organised.

A chat agent is primarily a conversational interface. This project is designed as a persistent, repeatable and measurable investment workflow, where portfolio data, calculations, investment rules and historical decisions are managed consistently.

| Area | Chat agent | This project |
|---|---|---|
| **Portfolio context** | You provide the context or connect the necessary tools for each workflow. | Broker data is imported into a structured, persistent portfolio database. |
| **Market data** | Depends on the connected data sources and how the agent retrieves them. | A defined data pipeline maintains prices, FX rates, price history and technical indicators. |
| **Calculations** | Can use code and tools, but the implementation must be supplied and verified. | Calculations run through the same tested code, never through model-generated arithmetic. |
| **Investment rules** | Relies on instructions unless executable checks are explicitly implemented. | Explicit investment policies are designed to be evaluated consistently in code. |
| **Decision history** | Conversations provide context, but structured decision tracking needs additional tooling. | Research, recommendations and decisions are intended to be preserved and evaluated against subsequent market performance. |
| **Privacy** | Depends on the provider, connected tools and information shared. | Portfolio data is stored locally, broker account identifiers are keyed-hashed, and model inputs are designed to be restricted to the information needed for analysis. |

Some of these capabilities are already implemented; others are part of the planned research workflow.

The goal is not to build an AI that gives better answers to individual investment questions. It is to make the entire investment review process more consistent, transparent and accountable.

**Use a chat agent to explore an investment idea. Use this project to evaluate it in the context of your portfolio, your rules and your previous decisions.**

## Quick start

You need git, [Docker](https://docs.docker.com/get-started/get-docker/) with Docker Compose 2.24 or later, and [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13.10 or later.

```shell
git clone https://github.com/fadi-labs/agentic-investment-research.git
cd agentic-investment-research
cp .env.example .env                 # then fill in the database user, password and account hash key
git config core.hooksPath .githooks  # refuses commits of real broker exports
uv sync
docker compose up --wait postgres
uv run agentic-investment-research health
```

[Getting started](docs/guide/getting-started.md) has every step, what `health` prints, and how to run the database and the Docker stack. [Importing your portfolio](docs/guide/importing.md) continues from there.

## Configuration

The defaults are in `config/*.yaml`. You change them without touching those files. Each source below overrides the ones above it:

1. Defaults, `config/<area>.yaml`
2. Profile (`dev`, `test`, `demo` or `prod`), `config/profiles/<profile>.yaml`
3. Your own values, `config/local/<area>.yaml` (git-ignored)
4. `.env` (git-ignored) and environment variables, such as `AIR_POLICY__MAX_SINGLE_STOCK_WEIGHT=0.05`

API keys and passwords go only in `.env`. Any mistake stops every command with a message that says what to fix.

| Group | What it controls | Main defaults | Used today |
| --- | --- | --- | --- |
| `portfolio` | Your accounts, base currency, accepted currencies, default sleeve per instrument type | `DKK`; `[DKK, USD, EUR]`; no accounts | Yes |
| `brokers` | Enabled broker mappings, import folders, file size limit, account hash key | `[nordnet]`; `data/imports`; 20 MB | Yes |
| `instrument_overrides` | Your fixes for instruments the exports leave incomplete: ISIN, exchange, type, provider symbols | none | Yes |
| `markets` | Research markets, trading calendars, time zone, benchmark per exchange ([how](docs/guide/watchlist-and-benchmarks.md)) | Copenhagen and the US exchanges; no benchmarks | Yes |
| `watchlist` | Instruments you follow but do not hold | empty, at most 40 | Yes |
| `providers` | Price provider per market, FX provider, rate limits, timeouts, cache lifetimes | EODHD for the US and Copenhagen; Frankfurter for FX | Yes |
| `policy` | Your investment rules: position caps, sleeves, review triggers, data freshness | 7% per stock; 15% per narrow ETF; data at most 1 trading day old | Freshness only |
| `database` | PostgreSQL address, database name per profile, timeouts | `127.0.0.1:5432` | Yes |
| `logging` | Log level, allowed log fields, tracing | `INFO`; tracing off | Yes |
| `retention` | How long imported files, reports and backups are kept | Imported files and reports 365 days; backups 14 | Imported files |
| `technicals` | Price history length and technical indicators | 260 trading days; SMA, EMA, MACD, RSI, ATR | History and indicators; triggers planned |
| `analytics` | Cost-basis method, risk window, return periods | average cost; 252 days | Planned |
| `rules` | Events that make a holding worth a look | 5% daily move | Planned |
| `models` | Azure AI Foundry models per agent, limits, sign-in | `gpt-5-mini` for research | `health` only |
| `privacy` | Which relative position data models may see (can only be narrowed) | all allowed fields | Planned |
| `guardrails` | Content filters and prompt-attack protection | medium severity; attacks blocked | Planned |
| `evaluation` | Quality checks of the AI output | groundedness, relevance, coherence | Planned |
| `budget` | Monthly cost caps for models and data | 50 DKK each | Planned |
| `track_record` | How past recommendations are scored | 5, 20 and 60 trading days | Planned |
| `reports` | Report folder and formats | `data/reports`; Markdown and HTML | Planned |

- [Configuration guide](docs/guide/configuration.md): profiles, precedence and how to write values.
- [Configuration reference](config/README.md): every setting with its description and default.

## Data sources

| Source | Used for | API key | Free-plan limit | Status |
| --- | --- | --- | --- | --- |
| Your broker's exports | Holdings, transactions, and prices of instruments outside the routed markets (such as Xetra) | — | As fresh as your last export | Works (Nordnet mapping ships) |
| [EODHD](https://eodhd.com/) | End-of-day prices and price history for the US exchanges and Copenhagen, split lists, symbol search | Yes | 20 requests a day, 1 year of history | Works |
| [Frankfurter](https://frankfurter.dev/) | Daily ECB FX rates | No | No published quota | Works |
| [Twelve Data](https://twelvedata.com/) | End-of-day prices for a market you route to it | Yes | Free plan forbids display, so nothing is routed to it by default | Optional |
| SEC EDGAR | US filings | No | Polite request rate | Planned |
| Nasdaq Nordic RSS | Copenhagen company announcements | No | — | Planned |
| [Finnhub](https://finnhub.io/) | Company news | Yes | To verify | Planned |

Market data is for your personal use only: don't share, publish or show others the prices or anything derived from them. [Market data](docs/guide/market-data.md) has each provider's terms, how many instruments fit the free plans, and how to fix symbols. The research behind the choices is in [data sources](docs/brd/05-data-sources.md).

## Paid providers and other models

The defaults are chosen to cost little or nothing: free data plans, and models in Microsoft Azure AI Foundry, within a budget of 50 DKK a month (`budget.model_monthly_cap`).

**Data providers.** Every provider sits behind an adapter, and the setting `providers.prices.routing` chooses one per market.

| You want | What it takes |
| --- | --- |
| A paid EODHD plan | Your key as today, and a higher `providers.eodhd.rate_limit` in `config/local/providers.yaml` |
| A paid Twelve Data plan | Its key in `.env`, and the market routed to `twelvedata` in `providers.prices.routing`. Its adapter exists already |
| Another provider | A new adapter in the code first, then the same routing setting |

**Models.** For now, models run only through Azure AI Foundry deployments in your own Azure subscription ([why](docs/decisions/ADR-0002-local-runtime-foundry-models.md)). The model for each agent is a setting (`models.agents.<agent>.model`), but the endpoint is not. Support for other model providers, such as Anthropic or OpenRouter with your own API key through [LiteLLM](https://github.com/BerriAI/litellm), is being considered. It needs a decision first, because it changes how models are signed in to, guarded and kept private.

## Security and privacy

- **Local only.** The app, the database and your data stay on your machine. The database accepts connections only from it.
- **No account numbers.** They are replaced by a keyed hash the moment an export is read, and are never stored, logged or shown.
- **Logs are safe to share.** They hold no amounts, holdings, account numbers or error messages.
- **Models see percentages, not money.** Once the AI part exists, a model will see your weights and gains in %, never quantities, values or account details.
- **Secrets only in `.env`.** Commands never print one, and `config show` masks them.
- **No real data in git.** `data/`, `config/local/` and `.env` are git-ignored, and a git hook and CI refuse any file that looks like a real broker export.

[Security and privacy](docs/guide/security-and-privacy.md) has the details and what to do if a secret leaks.

## Documentation

**Using the app**

| Guide | Covers |
| --- | --- |
| [How it works](docs/guide/how-it-works.md) | Data flow, calculations, limits, missing data, manual work |
| [Getting started](docs/guide/getting-started.md) | Set-up, `health`, the database, the Docker stack |
| [Importing your portfolio](docs/guide/importing.md) | `import`, `status`, fixing instruments, broker mappings, the account hash key |
| [Market data](docs/guide/market-data.md) | Prices, price history, indicators and FX rates, provider terms, free-plan capacity |
| [Watchlist and benchmarks](docs/guide/watchlist-and-benchmarks.md) | What they are for, how a benchmark is matched to each market, how to set them |
| [Configuration](docs/guide/configuration.md) | Profiles, precedence, how to write values |
| [Configuration reference](config/README.md) | Every setting and its default |
| [Security and privacy](docs/guide/security-and-privacy.md) | What is protected and how |
| [Logs and traces](docs/guide/logs-and-traces.md) | Log output, tracing, the trace viewer |

**Developing it**

- [Contributing](CONTRIBUTING.md): checks, tests and the secret scan.
- [Design documents](docs/README.md): product requirements, architecture, decisions and the roadmap.
