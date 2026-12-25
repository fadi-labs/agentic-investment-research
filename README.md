# Agentic Investment Research

**AI that explains. Code that calculates. Checks that verify.**

A local-first research assistant for one private investor. You import your broker's holdings and transactions exports, and your data and database stay on your machine. AI agents help explain what your rules flag: they triage, research, critique and assess each item. When they help, they see public data and, at most, your positions as percentages. They never see how much you own in money or shares, your account numbers or your name.

It works with any broker whose exports include a holdings snapshot and transactions, once its mapping configuration is in the solution. Nordnet is the example that ships.

Research and decision support, never trade execution. It is not investment advice: every figure and finding is there to inform your own decisions.

## How it fits together

You run a command. Code imports your files, fetches public data and applies your rules. Through a privacy allowlist, AI agents then triage, research, critique and assess what a rule flagged. The result is a local report, and you decide.

<p align="center"><img src="docs/assets/system-overview.svg" alt="System overview: you run a command; deterministic code imports your files, fetches public data and applies your rules; through a privacy allowlist, AI agents triage, research, critique and assess; the result is a local report, and you decide." width="100%"></p>

## Guarded at every layer

<p align="center"><img src="docs/assets/research-item.svg" alt="One research item: a rule result passes a privacy allowlist to the research agent, which uses six read-only tools. Code checks the answer, a critic agent challenges it, and code decides to accept, send back (once by default) or reject. The item ends accepted, as insufficient evidence or blocked by the safety filter. An accepted item goes to the portfolio assessor agent, and code rules decide its category for the item report. Every call runs in your own Azure resource behind a guardrail, with limits." width="100%"></p>

- **Before the model.** Only allowlisted fields leave, with amounts as percentages. Tests prove fake account numbers never reach a prompt, tool result, log or trace.
- **While the agent works.** Six read-only tools. News and filings are evidence, never instructions.
- **Checking the answer.** Every claim needs a source, and every number must match a tool value.
- **A second opinion.** A critic can send weak claims back once by default (`policy.max_critic_rounds`). Code decides.
- **When something fails.** The item ends as "Insufficient evidence" or "Blocked by safety filter". Other items continue.
- **Around every call.** Your own Azure resource, keyless sign-in, nothing stored, a safety guardrail, and caps on calls, time and cost.

<table>
<tr>
<th width="50%">✅ Goes to the model</th>
<th width="50%">↩️ Comes back</th>
</tr>
<tr>
<td valign="top">
<ul>
<li><b>The instrument:</b> name, ticker, ISIN, exchange, sector, country</li>
<li><b>Public market data:</b> prices, indicators, market structure</li>
<li><b>Evidence:</b> filings, announcements and news, as untrusted documents</li>
<li><b>Your position, as percentages only:</b> weight, gain, days held</li>
</ul>
</td>
<td valign="top">
<ul>
<li><b>A structured answer</b> in a fixed schema</li>
<li><b>A summary:</b> what happened and why it matters</li>
<li><b>Bull and bear points,</b> each tied to its claims</li>
<li><b>Sourced claims,</b> with source and date, or marked as inference or unknown</li>
</ul>
</td>
</tr>
<tr>
<td valign="top">🚫 <b>Never sent:</b> quantities, values, amounts, cash, account numbers, your name, raw export rows</td>
<td valign="top">🔢 <b>No maths by the model:</b> every number it states must match a tool value</td>
</tr>
</table>

Full rules: [Data sent to models](docs/brd/09-data-sent-to-models.md), [Agents](docs/architecture/agents.md) and [Threat model](docs/architecture/threat-model.md).

### Why not just a chat agent?

A chat agent can sound right about your portfolio without being right. It starts from whatever you paste in, does its own arithmetic, forgets last month, and nobody checks its numbers or its sources. Here, code owns the facts and the maths, your portfolio and rules persist between runs, and every claim is checked against a source and a tool value before you see it. A gap reads `unavailable` instead of being filled in, and recommendations will be stored and scored against what the market did next. Use a chat agent to explore an idea. Use this project to test it against your portfolio and your rules.

## Data providers

Every provider is a setting behind an adapter, and the free plans are enough to start. A provider without a key is skipped.

**Prices and rates**

| Provider | Gives you | Key | Free limit |
| --- | --- | :---: | --- |
| [Massive](https://massive.com/) | US prices: NYSE, Nasdaq, NYSE Arca, NYSE American | 🔑 | 5 calls a minute, 2 years of history |
| [EODHD](https://eodhd.com/) | Copenhagen, Xetra and Stockholm prices, and the US if you route it there | 🔑 | 20 calls a day, 1 year of history |
| [Frankfurter](https://frankfurter.dev/) (ECB) | FX rates: DKK, USD, EUR and more | – | None published |
| Your broker export | Markets with no price route: price only, no history, so no returns or risk figures for them, and no portfolio return | – | As fresh as your last export |

**Evidence**

| Provider | Gives you | Key | Free limit |
| --- | --- | :---: | --- |
| [SEC EDGAR](https://www.sec.gov/) | US filings and fundamentals | Contact address | 5 requests a second |
| [Nasdaq Nordic RSS](https://subscribe.news.eu.nasdaq.com/rss) | Copenhagen exchange notices, a low yield | – | 1 request a minute |
| [Finnhub](https://finnhub.io/) | US company news | 🔑 | 30 calls a minute, about 250 newest items |
| Danish annual reports | Candidate: Danish Business Authority; terms check pending | – | Planned and optional |

**Good to know**

- **Free plans together**
  - Massive waits out its per-minute limit during a run, up to five minutes.
  - EODHD's 20 daily calls cover about 5 Copenhagen holdings, 3 benchmarks and 12 watchlist names a day. The rest take turns.
  - A paid EODHD plan also covers the US, so it alone is then enough.
- **Twelve Data** is an optional adapter for a paid plan. Its free plan forbids displaying the data, so nothing is routed to it.
- **Personal use only.** Provider terms let you view the data yourself, not share or publish it.
- **News and announcements are off by default.**
  - The terms of Nasdaq Nordic and Finnhub are only conditionally clear: storing the text and sending it to a model are not confirmed.
  - Neither sends a request until you list it in `evidence.enabled_providers`. See [data sources](docs/brd/05-data-sources.md#nasdaq-nordic-and-finnhub-terms-assessment-2026-12-21).

[Market data](docs/guide/market-data.md) has the details, and [data sources](docs/brd/05-data-sources.md) the research behind the choices.

## What you get

- **Broker import.** Reads your holdings and transactions exports and skips rows already stored. Nordnet ships. Another broker needs one [mapping file](docs/guide/importing.md#broker-mappings), no code.
- **A portfolio you can trust.** Positions are rebuilt from your transactions and checked against your holdings, with splits applied. Cost basis is for your own review, not a tax calculation.
- **Valuation.** Value, weights, exposure, concentration, currency effect and income, in your base currency.
- **Returns.** Time-weighted and money-weighted (XIRR) returns over your periods, beside each market's benchmark, or `unavailable` with the reason.
- **Risk.** Volatility, maximum drawdown, beta and correlations for each holding and the portfolio, from daily returns.
- **Your rules, checked.** Position caps and review drops from your own policy, shown in `status`.
- **Market context.** End-of-day prices, daily ECB rates, technical indicators, trend state and support and resistance zones for US and Copenhagen instruments.
- **What the evidence covers.** `status` shows, for filings, announcements and news, what each instrument has, how far back it goes and why something is missing.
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

1. **Download** your holdings and transactions exports from your broker, for example Nordnet. The first time, export all transactions from the account's start.
2. **Save** both files in `data/imports/`.
3. **Import** them: `uv run agentic-investment-research import`. It also fetches prices, FX rates, filings, announcements and news for what you hold and watch.
4. **Read `status`**: `uv run agentic-investment-research status`. It lists what needs your attention, such as instruments it could not identify, with an entry to copy for each.
5. **Fix what it reports.** Copy the entries into `config/local/instrument_overrides.yaml` and fill in the blanks, following [Investment settings](docs/guide/investment-settings.md) and [Fixing unresolved instruments](docs/guide/importing.md#fixing-unresolved-instruments).

   > [!NOTE]
   > You can also ask your AI assistant to do the editing. Give it only the entries `status` printed. Never give it amounts, quantities, account numbers or the `status --report` file, because those hold your real holdings.

6. **Run `import` again**, and repeat until nothing needs attention.

Export again only when your holdings change. Prices, filings, announcements and news are fetched on every `import`.

## Make it yours

Everything that shapes your portfolio is a plain YAML file in `config/local/`, which git ignores. Put only what you want to change there. `config show` checks it and `status` shows the effect.

| You set | In | Example |
| --- | --- | --- |
| Your account and broker | `portfolio.yaml` | `{id: depot, broker: nordnet}` |
| Sleeves, such as core, core stock and opportunity | `portfolio.yaml` | Group holdings by purpose |
| Instruments the import could not identify | `instrument_overrides.yaml` | Fix an ISIN or ticker |
| Benchmarks and markets | `markets.yaml` | Which index each market is compared with |
| Watchlist | `watchlist.yaml` | Names you follow but don't own |
| Investment rules | `policy.yaml` | Position caps and review drops |

API keys and passwords go only in `.env`. One broker and one account per installation.

**[See every investment setting, with examples](docs/guide/investment-settings.md).**

## Evaluations

The research, critic and assessor agents are tested on a golden set of made-up cases over a synthetic portfolio. Rule checks replay recorded responses in CI at no cost. Live runs, which would call the real models and score the answers with an LLM judge, are optional and not built yet.

| Type | Checks | When |
| --- | --- | --- |
| Rules | Valid output, sourced claims, figures from tools, limited critic rounds | Every push |
| Safety and privacy | Planted instructions change nothing, documents stay marked, no portfolio values sent | Every push |
| AI quality | Groundedness, Relevance, Coherence | Live run (not built) |
| Agent behaviour | Intent Resolution, Task Adherence, Tool Call Accuracy | Live run (not built) |
| Custom rubric | Bear case and flagged unknowns | Live run (not built) |

## Limits

- **Markets:** prices are fetched only for US exchanges and Copenhagen, for stocks and ETFs, in DKK, USD and EUR by default. Other holdings keep the price from your last broker export.
- **End-of-day only:** no intraday prices.
- **Returns need stored history:** free price history is about 1 to 2 years, so long periods often show as `unavailable`. They cover securities only, and benchmarks exclude dividends.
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
