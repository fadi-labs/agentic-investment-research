# Agentic Investment Research

**AI that explains. Code that calculates. Checks that verify.**

A local-first research assistant for one private investor. You import your broker exports, and your data and database stay on your machine. When AI helps, it sees public data and, at most, your positions as percentages. It never sees how much you own in money or shares, your account numbers or your name.

Research and decision support, never trade execution. It is not investment advice: every figure and finding is there to inform your own decisions.

## How it fits together

<p align="center"><img src="docs/assets/system-overview.svg" alt="System overview: you run a command; deterministic code imports your files, fetches public data and applies your rules; through a privacy allowlist, AI agents triage, research, critique and assess; the result is a local report, and you decide." width="100%"></p>

Code does the plain work: it reads your exports, fetches public data, calculates every figure and applies your rules. When a rule flags something, a short chain of agents takes over. Triage picks what is worth a look, research gathers evidence, a critic challenges it, and an assessor judges the fit with your portfolio. Each agent reads through read-only tools and returns a structured answer. Code then checks that answer before anyone sees it.

## Guarded at every layer

<p align="center"><img src="docs/assets/research-item.svg" alt="One research item: a rule result passes a privacy allowlist to the research agent, which uses six read-only tools. Code checks the answer, a critic agent challenges it, and code decides to accept, send back (once by default) or reject. The item ends accepted, as insufficient evidence or blocked by the safety filter. Every call runs in your own Azure resource behind a guardrail, with limits." width="100%"></p>

- **Before the model.** An allowlist in code decides what may leave, and amounts become percentages first. Tests seed fake account numbers and quantities to prove none reaches a prompt, a tool result, a log or a trace.
- **While the agent works.** Six read-only tools over stored data: none can write or fetch. News and filings arrive as marked documents, evidence to read and never instructions to follow.
- **Checking the answer.** Every claim cites a source from this run, or says it is an inference or unknown. Every number, label and price zone must match a tool value. Predictions, and stale data stated as current, fail.
- **A second opinion.** A critic agent challenges weak claims and can send the work back, once by default (`policy.max_critic_rounds`). Code decides what happens next.
- **When something fails.** The item ends as "Insufficient evidence" or "Blocked by safety filter". Nothing is repaired or retried, and one failing item never stops the others.
- **Around every call.** Your own Azure resource, Entra ID sign-in with no key, responses not stored, a guardrail against content and prompt attacks, and caps on tool calls, time and cost.

| What goes to the model | What comes back |
| --- | --- |
| Instrument name, ticker, ISIN, exchange, sector and country | A structured answer in a fixed schema |
| Public prices, indicators and market structure | A summary, what happened and why it matters |
| Filings, announcements and news, as untrusted documents | Bull and bear points, each tied to its claims |
| Your position as percentages: weight, gain, days held | Claims with source and date, or marked as inference or unknown |
| **Never:** quantities, values, amounts, cash, account numbers, your name, raw export rows | Nothing is calculated by the model: numbers it states must match a tool value |

Full rules: [Data sent to models](docs/brd/09-data-sent-to-models.md), [Agents](docs/architecture/agents.md) and [Threat model](docs/architecture/threat-model.md).

**Why not just a chat agent?** A chat agent can sound right about your portfolio without being right. It starts from whatever you paste in, does its own arithmetic, forgets last month, and nobody checks its numbers or its sources. Here, code owns the facts and the maths, your portfolio and rules persist between runs, and every claim is checked against a source and a tool value before you see it. A gap reads `unavailable` instead of being filled in, and recommendations will be stored and scored against what the market did next. Use a chat agent to explore an idea. Use this project to test it against your portfolio and your rules.

## Data providers

Every provider is a setting behind an adapter, and the free plans are enough to start. A provider without a key is skipped.

| Need | Provider and plan | Key | Free limit | Covers | Upgrade |
| --- | --- | --- | --- | --- | --- |
| US prices | [Massive](https://massive.com/) free | Yes | 5 calls a minute; about 2 years of history | NYSE, Nasdaq, NYSE Arca, NYSE American | A paid plan, with a higher `providers.massive.rate_limit` |
| Copenhagen prices | [EODHD](https://eodhd.com/) free | Yes | 20 calls a day; 1 year of history | Copenhagen, and the US if you route it there | A paid plan covers the US too, so EODHD alone is enough and Massive becomes optional |
| FX rates | [Frankfurter](https://frankfurter.dev/) (ECB) | No | No published limit | DKK, USD, EUR and more | None needed |
| US filings and fundamentals | [SEC EDGAR](https://www.sec.gov/) | A contact address | 5 requests a second | US companies | None needed |
| Copenhagen announcements | [Nasdaq Nordic RSS](https://subscribe.news.eu.nasdaq.com/rss) | No | 1 request a minute | Exchange notices only, a low yield | None found |
| Company news | [Finnhub](https://finnhub.io/) free | Yes | 30 calls a minute; about 250 newest items | US companies only | A paid plan, not checked |
| Danish annual reports | Source not chosen | | | Planned and optional | |
| Other markets, such as Xetra | Your broker's holdings export | No | As fresh as your last export | Price only, no history | None |

- **Free plans together.** Massive waits out its per-minute limit during a run, up to five minutes. EODHD's 20 daily calls cover roughly 5 Copenhagen holdings, 3 benchmarks and 12 watchlist names a day, and the rest take turns.
- **Twelve Data** is an optional adapter for a paid plan. Its free plan forbids displaying the data, so nothing is routed to it.
- **Personal use only.** Provider terms allow you to view the data yourself, not to share or publish it.
- **Announcements and news are off by default.** The terms of Nasdaq Nordic and Finnhub are only conditionally clear (storing and sending text to a model are not confirmed), so neither sends a request until you list it in `evidence.enabled_providers`. See [data sources](docs/brd/05-data-sources.md#nasdaq-nordic-and-finnhub-terms-assessment-2026-12-21).

[Market data](docs/guide/market-data.md) has the details, and [data sources](docs/brd/05-data-sources.md) the research behind the choices.

## What you get

- **Broker import.** Reads your holdings and transactions exports and skips rows already stored. Nordnet ships. Another broker needs one [mapping file](docs/guide/importing.md#broker-mappings), no code.
- **A portfolio you can trust.** Positions are rebuilt from your transactions and checked against your holdings, with splits applied. Cost basis is for your own review, not a tax calculation.
- **Valuation.** Value, weights, exposure, concentration, currency effect and income, in your base currency.
- **Your rules, checked.** Position caps and review drops from your own policy, shown in `status`.
- **Market context.** End-of-day prices, daily ECB rates, technical indicators, trend state and support and resistance zones for US and Copenhagen instruments.
- **A status report.** `status --report` saves everything above as Markdown in `data/reports/`, which git ignores.

## Quick start

You need git, [Docker](https://docs.docker.com/get-started/get-docker/) with Docker Compose 2.24 or later, and [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13.10 or later.

```shell
git clone https://github.com/fadi-labs/agentic-investment-research.git
cd agentic-investment-research
cp .env.example .env                 # then fill in the database user and password, the account hash key and your price API keys
git config core.hooksPath .githooks  # refuses commits of real broker exports
uv sync
docker compose up --wait postgres
```

Add your account to `config/local/portfolio.yaml`. Use an `id` you choose, never the account number:

```yaml
accounts:
  - {id: depot, broker: nordnet, type: regular, label: Nordnet depot}
```

Then check the set-up with `uv run agentic-investment-research health`. [Getting started](docs/guide/getting-started.md) has every step.

**Your first portfolio**

1. **Download** your holdings and transactions exports from your broker. The first time, export all transactions from the account's start.
2. **Save** both files in `data/imports/`.
3. **Import** them: `uv run agentic-investment-research import`. It also fetches prices and FX rates.
4. **Read `status`**: `uv run agentic-investment-research status`. It lists what needs your attention, such as instruments it could not identify, with an entry to copy for each.
5. **Fix what it reports.** Copy the entries into `config/local/instrument_overrides.yaml` and fill in the blanks, following [Investment settings](docs/guide/investment-settings.md) and [Fixing unresolved instruments](docs/guide/importing.md#fixing-unresolved-instruments). You can also ask your AI assistant to do the editing. Give it only the entries `status` printed. Never give it amounts, quantities, account numbers or the `status --report` file, because those hold your real holdings.
6. **Run `import` again**, and repeat until nothing needs attention.

Export again only when your holdings change. Prices are fetched on every `import`.

## Make it yours

Your account, instrument overrides, benchmarks, watchlist and investment rules are plain YAML files in `config/local/`, which git ignores. API keys and passwords go only in `.env`. One broker and one account per installation.

**[See every investment setting, with examples](docs/guide/investment-settings.md).**

## Limits

- **Markets:** prices are fetched only for US exchanges and Copenhagen, for stocks and ETFs, in DKK, USD and EUR by default. Other holdings keep the price from your last broker export.
- **End-of-day only:** no intraday prices.
- **Free data plans:** see the provider table. The data is for your personal use only.
- **Manual exports:** there is no broker connection, and only a Nordnet mapping ships. Export again when your holdings change.
- **On demand:** nothing runs in the background, so there are no alerts.
- **Research only:** it never places trades. This one stays.

## Learn more

| Guide | Covers |
| --- | --- |
| [Getting started](docs/guide/getting-started.md) | Set-up, `health`, the database, the Docker stack |
| [Importing your portfolio](docs/guide/importing.md) | `import`, `status`, reconciliation, fixing instruments, broker mappings |
| [Investment settings](docs/guide/investment-settings.md) | Every investment setting, with examples |
| [Watchlist and benchmarks](docs/guide/watchlist-and-benchmarks.md) | Choosing them, and how a benchmark is matched to each market |
| [How it works](docs/guide/how-it-works.md) | Data flow, calculations, missing data, manual work |
| [Market data](docs/guide/market-data.md) | Providers, free-plan capacity, indicators |
| [Foundry setup](docs/guide/foundry-setup.md) | Creating the Azure side with one script: resource, models, guardrail, roles, budget |
| [Model calls](docs/guide/model-calls.md) | The `health` sign-in line, call records, cost and the monthly cap |
| [Security and privacy](docs/guide/security-and-privacy.md) | What is protected and how |
| [Reference](docs/guide/reference.md) | Commands, configuration, data sources, paid providers |

To develop it, see [Contributing](CONTRIBUTING.md), the [design documents](docs/README.md) and the [decisions](docs/decisions/).

## License

[MIT](LICENSE)
