# Agentic Investment Research

**You already check your portfolio. This makes that check count.**

A local-first investment research workbench for one private investor.

Import your broker exports, maintain a structured view of your holdings and market data, and calculate technical indicators using deterministic code. The planned research workflow builds on that foundation to identify what has changed, explain why it matters to your portfolio, and assess potential investment decisions against your strategy.

Research and decision support — never trade execution.

> It is not investment advice. Every figure and finding is there to inform your own decisions.

## One command for each question

| You ask | Command | Status |
| --- | --- | --- |
| What do I own, what is it worth, and does it add up? | `import`, then `status` | Works today |
| What changed since my last run, and does it matter to me? | `run` | Planned |
| I have cash. Where should it go? | `allocate 10000` | Planned |
| Should I sell some or all of this holding? | `sell-check <holding>` | Planned |
| How have past recommendations done? | `report`, `scorecard` | Planned |

Today the routine is three steps:

```shell
# 1. Export holdings and transactions from your broker into data/imports/
uv run agentic-investment-research import   # 2. read them and fetch prices and FX rates
uv run agentic-investment-research status   # 3. see your portfolio and what needs fixing
```

## How it fits together

<p align="center"><img src="docs/assets/system-overview.svg" alt="System overview: you run a command; deterministic code imports your files, fetches public data and applies your rules; through a privacy allowlist, AI agents triage, research, critique and assess; the result is a local report, and you decide." width="100%"></p>

The target design, after Phase 5. Today the import, market data, ledger and valuation work. The event rules, policy engine, AI agents and reports are planned ([roadmap](#limitations-and-roadmap)).

Code does all the maths and applies your rules. The agents read, reason and explain: they get numbers only from tools backed by that code, and see positions only as percentages.

## Why not just use a chat agent?

A capable chat agent can do much of this with the right files, tools and instructions. The difference is not what the AI can answer, but how your investment process is organised.

- **Your portfolio is remembered.** A chat starts from what you give it. Here, broker data is kept in a structured database that builds up over time.
- **The numbers are repeatable.** The same tested code calculates them every time, never a model.
- **Gaps are shown, not filled.** A figure that cannot be known reads `unavailable`, with the reason.
- **Your rules are checked, not remembered.** Investment policies will be evaluated in code. *(planned)*
- **Decisions are kept and scored.** Recommendations will be preserved and measured against what the market did next. *(planned)*
- **Your data stays local.** It is stored on your machine, and account numbers are replaced by a keyed hash. Model inputs will be limited to what the analysis needs, without quantities or position values.

Use a chat agent to explore an investment idea. Use this project to evaluate it in the context of your portfolio, your rules and your previous decisions.

## What you get today

**Your portfolio**

| | Feature | What it does |
| --- | --- | --- |
| 📥 | **Broker import** | Reads your exports and skips rows already stored. Nordnet ships; another broker needs one [mapping file](docs/guide/importing.md#broker-mappings), no code, and runs in its own copy of the app |
| ✅ | **Reconciliation** | Rebuilds positions from your transactions and flags where they differ from your holdings |
| 🔀 | **Splits and spin-offs** | Applies splits, and asks you for the cost fraction of a split with redemption or a spin-off instead of guessing it |
| 🏷️ | **Instrument overrides** | Fill in the ISIN, exchange or type an export leaves out. `status` prints the entry to copy |
| 💰 | **Valuation** | Value, weights, exposure, concentration, currency effect and income, in your base currency |
| 📄 | **Status report** | `status --report` saves it as Markdown to `data/reports/status.md`, which git ignores |

**Market data**

| | Feature | What it does |
| --- | --- | --- |
| 📈 | **Prices and FX** | End-of-day prices for US and Copenhagen instruments, and daily ECB rates, marked stale when old |
| 📊 | **Technical indicators** | SMA, EMA, MACD, RSI, ATR, 52-week range, volume ratio, relative strength. Stored for the research agents; not shown yet |
| 🧭 | **Market structure** | Swing highs and lows, market state (uptrend, downtrend, range) and support and resistance zones, from stored prices. `status` shows each instrument's state and zones |
| 🎯 | **Benchmarks and watchlist** | A benchmark per exchange for relative strength, and the names you follow |

## Calculations you can check

- **Exact arithmetic.** Money and quantities are decimals, never floating point, and no model produces a number.
- **Tested against references.** Indicators are compared with independently calculated values, and cost basis with hand-worked cases.
- **Same input, same result.** Importing files in a different order gives the same positions.
- **Nothing estimated.** Missing data is reported with what to do about it.

Cost and return figures are for your own review, not a tax calculation. [How it works](docs/guide/how-it-works.md) explains where each figure comes from.

## Security and safety decisions

The AI research agent reads outside text and talks to a language model, so it is the riskiest part of the project. These rules are enforced in code, and tests check each one.

| When | What happens |
| --- | --- |
| **Before the model** | Only approved fields go to the model: no amounts, quantities, cash, account numbers or names, and positions as %. An item starts only from a policy result; one with no instrument or value produces no item. Models run only in your own Azure deployment, with responses not stored. |
| **While the agent runs** | The model can call six tools, and code runs each call. Collecting evidence records the source, date and number from fixed fields of each result, and ignores notes and article text. News and filings are data, never instructions. Each run has a limit on tool calls and a deadline. |
| **Checking the answer** | Every claim cites a source from this run with the same date, or is marked "inference" or "unknown". Numbers, dates and labels in the text must match a tool value under one rounding rule, and text that cannot be told from a figure fails the check. Price targets and predictions fail it too. Unavailable, stale or missing values cannot be stated as current. A failed check is never repaired. |
| **If the run fails or stops** | Refusals, cut-off output, filters, errors, budget or timeout end as "Insufficient evidence", with no retries. Blocked input ends as "Blocked". Logs keep approved fields only, and prompts are stored as hashes. |

Full rules: [Model data rules](docs/brd/09-data-sent-to-models.md) and [Security and privacy](docs/guide/security-and-privacy.md).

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

Then add your account and [import your portfolio](docs/guide/importing.md). [Getting started](docs/guide/getting-started.md) has every step. Prices need a free [EODHD](https://eodhd.com/) API key.

## Make it yours

Your account, instrument overrides, benchmarks, watchlist and investment rules are plain YAML files in `config/local/`, which git ignores. One broker and one account per installation. For example:

```yaml
# config/local/portfolio.yaml
accounts:
  - {id: depot, broker: nordnet, type: regular, label: Nordnet depot}
```

**[See every investment setting, with examples](docs/guide/investment-settings.md).**

## Limitations and roadmap

**Limits today**

- **Markets:** prices are fetched only for US exchanges and Copenhagen, for stocks and ETFs, in DKK, USD and EUR by default. Other holdings keep the price from your last broker export.
- **End-of-day only:** no intraday prices.
- **Free data plan:** 20 requests a day, about 20 instruments, and one year of price history. The data is for your personal use only.
- **Manual exports:** there is no broker connection, and only a Nordnet mapping ships: export holdings and transactions as two CSV files. The first time, export all transactions from the account's start; later exports may overlap, as rows already stored are skipped. Export again when your holdings change.
- **On demand:** nothing runs in the background, so there are no alerts.
- **Research only:** it never places trades. This one stays.

**What comes next**

| Phase | Adds | Status |
| --- | --- | --- |
| 1. Foundation | Settings, database, logging, Docker stack | Done |
| 2. Data foundation | Import, prices, indicators, cost basis, reconciliation, valuation | Done |
| | Policy checks and purchase simulation | Next |
| 3. First agents | AI research on news and filings, checked by a critic agent | Planned |
| 4. Portfolio-aware assessment | Recommendations, `allocate`, `sell-check`, returns and risk | Planned |
| 5. Workflow and reports | `run`, reports and the track record | Planned |

The [roadmap](docs/roadmap.md) has the full scope, including optional extensions after Phase 5.

## Learn more

| Guide | Covers |
| --- | --- |
| [Getting started](docs/guide/getting-started.md) | Set-up, `health`, the database, the Docker stack |
| [Foundry setup](docs/guide/foundry-setup.md) | Creating the Azure side with one script: resource, models, guardrail, roles, budget |
| [Model calls](docs/guide/model-calls.md) | The `health` sign-in line, call records, cost and the monthly cap, and the live check |
| [Importing your portfolio](docs/guide/importing.md) | `import`, `status`, reconciliation, fixing instruments, broker mappings |
| [Investment settings](docs/guide/investment-settings.md) | Every investment setting, with examples |
| [Watchlist and benchmarks](docs/guide/watchlist-and-benchmarks.md) | Choosing them, and how a benchmark is matched to each market |
| [How it works](docs/guide/how-it-works.md) | Data flow, calculations, missing data, manual work |
| [Market data](docs/guide/market-data.md) | Providers, free-plan capacity, indicators |
| [Security and privacy](docs/guide/security-and-privacy.md) | What is protected and how |
| [Reference](docs/guide/reference.md) | Status, all commands, limitations, configuration, data sources, paid providers |

To develop it, see [Contributing](CONTRIBUTING.md) and the [design documents](docs/README.md).

## License

[MIT](LICENSE)
