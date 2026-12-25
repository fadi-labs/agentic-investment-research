# Reference

Status, commands, limits, configuration, data sources, paid providers and security in one place. Back to the [README](../../README.md).

## Status

The project is built in phases ([roadmap](../roadmap.md)). The foundation and the data layer work today, and `import` also fetches filings, announcements and news. The research, critic and portfolio assessor agents are built and tested on recorded responses, but no command runs them yet.

| Area | Status |
| --- | --- |
| Settings, database, logging, Docker stack (Phase 1) | Works |
| Broker import, instruments, end-of-day prices and FX rates, price history and technical indicators (Phase 2, slices 1 to 5) | Works |
| Cost basis, reconciliation, valuation, exposure and concentration (Phase 2, slices 6 and 7) | Works |
| Policy checks and purchase simulation (Phase 2, slice 9) | Works |
| Foundry setup as code, model client with cost records, research tools and allowlist, research agent, critic loop and research workflow, price provider fallback (Phase 3, slices 1 to 7 and 11) | Built; reached by tests, not by a command |
| SEC, announcement and news adapters (Phase 3), run by `import` in the shared update step (Phase 4, slice 4) | Works; announcements and news are off until enabled |
| Golden set of 35 cases and recorded-response evaluations (Phase 3, slice 8) | Built; run by the tests in CI, not by a command |
| Live evaluations (Phase 3, slice 9) | Planned |
| Exchange-rate history and time-weighted and money-weighted returns (Phase 4, slice 1) | Works |
| Risk measures in `status`, and sale simulation with risk and concentration before and after (Phase 4, slice 2) | Works; the simulations have no command |
| Percent-only portfolio tools, portfolio assessor, recommendation categories and the report of one item (Phase 4, slices 3 and 5) | Built; reached by tests, not by a command |
| Portfolio-aware assessment, `run` workflow, reports, track record (Phases 4 and 5) | Planned |

Instrument exposure, top-N concentration, effective holdings, and single-stock/ETF
position caps count listings with the same non-null ISIN as one economic holding.
Exposure by instrument shows one combined line for them. The holdings section of `status`
still shows each listing's own value and weight, and trading-currency exposure counts each one;
missing listing values mark the ISIN group incomplete.

## Commands

| Command | What it does | Status |
| --- | --- | --- |
| `health` | Checks the settings, the database and which API keys are set | Works |
| `config show` | Prints the settings in use, with secrets masked | Works |
| `import` | Reads new broker exports, resolves instruments, fetches prices, price history and FX rates, computes the indicators, and fetches filings, announcements and news | Works |
| `status` | Shows imports, instruments to fix, market data freshness, price history, reconciliation, valuation, current policy results, returns, risk and the state of filings, announcements and news per instrument; `--report` saves the existing Markdown report | Works |
| `run` | What changed since my last run, and does it matter to me? | Planned |
| `allocate 10000` | I have cash. Where should it go? | Planned |
| `sell-check <holding>` | Should I sell some or all of this holding? | Planned |
| `report`, `scorecard` | Reports and the track record of past recommendations | Planned |

Run each one as `uv run agentic-investment-research <command>`. `run`, `allocate` and `sell-check` will start with the same update step as `import` ([what it fetches](importing.md#filings-announcements-and-news)). Nothing runs in the background: data is fetched only when you run a command. A planned command says that it is not implemented yet and exits with code 1.

## Current limitations

**Markets and instruments**

- Prices are fetched only for the US exchanges (NYSE, Nasdaq, NYSE Arca, NYSE American), Copenhagen, Xetra and Stockholm. Holdings on other markets, such as Euronext, keep the price from your last broker export, and have no price history or indicators.
- Only stocks and ETFs are covered (`markets.instrument_types`). The accepted currencies are DKK, USD and EUR by default (`portfolio.currencies`).
- Prices are end-of-day closes, never intraday. FX rates are the ECB's daily reference rates.

**Free data plans**

- Massive's free plan, which prices the US markets by default, allows 5 requests a minute and about 2 years of history. A run waits for the next minute window, up to `providers.prices.max_wait_seconds`; what is left is fetched by the next import.
- EODHD's free plan, which prices Copenhagen by default, allows 20 requests a day. That is enough for about 20 Copenhagen instruments a day; beyond that, watchlist names take turns and show as stale in between.
- EODHD's price history goes back one year (about 249 sessions), below the default window of 260. Such histories show as `limited`, and an indicator that needs more sessions stays `unavailable` until the history grows. A new instrument takes one extra request for its split list, so a large watchlist needs a few days to fill.
- The data is for your personal use only: no sharing, publishing or business use.

**Broker exports**

- There is no connection to your broker. You download the exports yourself, and export again after a buy, sell or other change in quantity.
- One broker and one account per installation, with the account's broker matching the enabled broker. Invalid counts fail with `must have exactly one broker` or `must have exactly one account`; a mismatch fails with `must use the enabled broker`. Only a Nordnet mapping ships. Another broker needs a mapping file, written once, with no code, and runs in its own copy of the app ([Broker mappings](importing.md#broker-mappings)).
- Exports often leave out details the app needs, such as an ISIN, an exchange or the instrument type. The app never guesses: a row without an ISIN holds back its whole file, and `status` lists what is missing with an entry to copy into `config/local/instrument_overrides.yaml` ([Fixing unresolved instruments](importing.md#fixing-unresolved-instruments)).
- A Nordnet holdings export has no date, so `import` asks for one.

**Current limits**

- Purchase and sale simulation are read-only capabilities, not CLI commands or trade orders. They do not check affordability, or estimate fees and taxes.
- Risk measures ([how they are worked out](how-it-works.md)) describe how today's holdings at today's weights have moved: they are not what you earned, and not a forecast. They are price returns without dividends, and markets that close at different times look less correlated than they are. A holding with fewer than `analytics.min_history_days` (default 60) daily returns, a missing session or rate, or no stored split list is `unavailable` with the reason and is left out of the portfolio figures, which show the weight left out. This includes markets priced only from your broker export, such as Xetra.
- Returns ([how they are worked out](how-it-works.md)) cover the securities only, cash excluded, and compare with the benchmarks' price returns, without dividends. A figure with a missing price, rate or split list reads `unavailable` with the reason, as does every period that contains or follows a row which may have changed your shares and was not applied. A holding with no stored split list has no return, and neither has the portfolio then: this includes markets priced only from your broker export, such as Xetra, and providers without split lists (Twelve Data). A split or other share change that the split list does not show holds the figure back until a price of its booked date or later is stored. Known limits: a split that your broker books before the date it takes effect, and that no stored list contains, can show as a gain until the list has it; an unlisted split booked on a day with no closing price (weekend, holiday) can value that day at the old price once newer prices are stored; and if you sell the whole holding after such a change before a newer price is stored, the periods that contain it stay `unavailable`. Massive cannot signal a split, so the returns of what it prices need a list retrieved less than `providers.prices.split_list_max_age_days` (default 1) days before the newest price used. A day without an `import` hides nothing; keeping the lists current costs up to one more request a day for each instrument. Price history reaches back about 1 to 2 years on the free plans, so long periods, `since_start` above all, are often unavailable.
- The indicators are computed and stored, but `status` does not show them: the research tools read them.
- The research, critic and assessor agents exist, but no command runs them, so you see no recommendation yet (Phases 4 and 5).
- Filings and news are asked for by ticker, which comes from your broker export or, for a name you only watch, from the `ticker` of its watchlist entry. Without one, a US instrument gets neither, and the output counts it as not fetched (no ticker).
- A fund (`type: etf`) has no company filings, so none are asked for it; its announcements and news are fetched as for any instrument.
- Models run only through Azure AI Foundry ([Paid providers and other models](#paid-providers-and-other-models)).

**By design**

- One user on one machine. Nothing runs in the background, so there are no alerts: data is fetched only when you run a command.
- It never places trades.

[How it works](how-it-works.md) explains each limit and what happens when data is missing.

## Configuration

The defaults are in `config/*.yaml`. You change them without touching those files. Each source below overrides the ones above it:

1. Defaults, `config/<area>.yaml`
2. Profile (`dev`, `test`, `demo` or `prod`), `config/profiles/<profile>.yaml`
3. Your own values, `config/local/<area>.yaml` (git-ignored)
4. `.env` (git-ignored) and environment variables, such as `AIR_POLICY__MAX_SINGLE_STOCK_WEIGHT=0.05`

API keys and passwords go only in `.env`. Any mistake stops every command with a message that says what to fix.

| Group | What it controls | Main defaults | Used today |
| --- | --- | --- | --- |
| `portfolio` | Your account, base currency, accepted currencies, default sleeve per instrument type | `DKK`; `[DKK, USD, EUR]`; empty account template—configure one matching account before the first command | Yes |
| `brokers` | The enabled broker mapping, import folders, file size limit, account hash key | `[nordnet]`; `data/imports`; 20 MB | Yes |
| `instrument_overrides` | Your fixes for instruments the exports leave incomplete: ISIN, exchange, type, provider symbols | none | Yes |
| `markets` | Research markets, trading calendars, time zone, benchmark per exchange ([how](watchlist-and-benchmarks.md)) | Copenhagen and the US exchanges; no benchmarks | Yes |
| `watchlist` | Instruments you follow but do not hold | empty, at most 40 | Yes |
| `providers` | Provider list per market, FX provider, rate limits, timeouts, cache lifetimes | Massive for the US, EODHD for Copenhagen; Frankfurter for FX | Yes |
| `policy` | Position caps, opportunity sleeve cap, review basis/threshold, limit scope and data freshness | 7% per stock; no broad ETF cap; 15% narrow ETF and opportunity sleeve; data at most 1 trading day old | Yes |
| `database` | PostgreSQL address, database name per profile, timeouts | `127.0.0.1:5432` | Yes |
| `logging` | Log level, allowed log fields, tracing | `INFO`; tracing off | Yes |
| `retention` | How long imported files, reports and backups are kept | Imported files and reports 365 days; backups 14 | Imported files |
| `technicals` | Price history length and technical indicators | 260 trading days; SMA, EMA, MACD, RSI, ATR | History and indicators; triggers planned |
| `analytics` | Cost-basis method, risk window, return periods | average cost; 252 days | Cost basis, reconciliation, concentration, return periods and risk measures |
| `rules` | Events that make a holding worth a look, and the filing types fetched | 5% daily move; 8-K, 10-Q, 10-K | Filing types; event triggers planned |
| `evidence` | Limits for fetched filings, announcements and news, and which feed adapters may send requests | 200,000 characters per filing; announcement and news adapters off | Yes |
| `research_tools` | Size limits of the six research tools and the five assessor tools | 120 price bars, 10 documents, 50 holdings | Yes |
| `models` | Azure AI Foundry models per agent, limits, sign-in, prices | `gpt-5-mini` for research | Model client, research, critic and assessor, `health`, Foundry setup |
| `privacy` | Which relative position data models may see (can only be narrowed) | all allowed fields | Yes, in the allowlist |
| `guardrails` | Content filters and prompt-attack protection | medium severity; attacks blocked | Foundry setup and model client |
| `evaluation` | Quality checks of the AI output | groundedness, relevance, coherence | Foundry setup (judge model); the golden set path and smoke size for the recorded-response evaluations; live evaluations planned |
| `budget` | Monthly cost caps for models and data | 50 DKK each | Model cap and alert; data cap planned |
| `track_record` | How past recommendations are scored | 5, 20 and 60 trading days | Planned |
| `reports` | Report folder and formats | `data/reports`; Markdown and HTML | Planned |

- [Configuration guide](configuration.md): profiles, precedence and how to write values.
- [Configuration reference](../../config/README.md): every setting with its description and default.

## Data sources

| Source | Used for | API key | Free-plan limit | Status |
| --- | --- | --- | --- | --- |
| Your broker's exports | Holdings, transactions, and prices of instruments outside the routed markets (such as Euronext) | — | As fresh as your last export | Works (Nordnet mapping ships) |
| [Massive](https://massive.com/) | End-of-day prices, about 2 years of history and split lists for the US exchanges, symbol lookup by CUSIP | Yes | 5 requests a minute | Works |
| [EODHD](https://eodhd.com/) | End-of-day prices and price history for Copenhagen (and the US markets if you route them to it), split lists, symbol search | Yes | 20 requests a day, 1 year of history | Works |
| [Frankfurter](https://frankfurter.dev/) | Daily ECB FX rates | No | No published quota | Works |
| [Twelve Data](https://twelvedata.com/) | End-of-day prices for a market you route to it | Yes | Free plan forbids display, so nothing is routed to it by default | Optional |
| SEC EDGAR | US filings and reported fundamentals | A contact address (`AIR_PROVIDERS__SEC_EDGAR_CONTACT`) | 5 requests a second | Works once the contact is set |
| Nasdaq Nordic RSS | Copenhagen exchange notices, not the companies' own reports | No | 1 request a minute | Works, off until listed in `evidence.enabled_providers` |
| [Finnhub](https://finnhub.io/) | Company news, US companies only on the free plan | Yes | 30 requests a minute; about 250 newest items | Works, off until listed in `evidence.enabled_providers` |
| Danish annual reports | Reported figures for Copenhagen companies | | | Planned, optional (Phase 3, slice 10) |

Market data is for your personal use only: don't share, publish or show others the prices or anything derived from them. [Market data](market-data.md) has each provider's terms, how many instruments fit the free plans, and how to fix symbols. The research behind the choices is in [data sources](../brd/05-data-sources.md).

## Paid providers and other models

The defaults are chosen to cost little or nothing: free data plans, and models in Microsoft Azure AI Foundry, within a budget of 50 DKK a month (`budget.model_monthly_cap`).

**Data providers.** Every provider sits behind an adapter, and the setting `providers.prices.routing` chooses an ordered list per market.

| You want | What it takes |
| --- | --- |
| A paid EODHD plan | Your key as today, and a higher `providers.eodhd.rate_limit` in `config/local/providers.yaml`. It covers the US too: route the US markets to `eodhd` in `providers.prices.routing`, and Massive becomes optional |
| A paid Massive plan | Your key as today, and a higher `providers.massive.rate_limit` in `config/local/providers.yaml` |
| A paid Twelve Data plan | Its key in `.env`, and the market routed to `twelvedata` in `providers.prices.routing`. Its adapter exists already |
| Another provider | A new adapter in the code first, then the same routing setting |

**Models.** For now, models run only through Azure AI Foundry deployments in your own Azure subscription ([why](../decisions/ADR-0002-local-runtime-foundry-models.md)). The model for each agent is a setting (`models.agents.<agent>.model`), but the endpoint is not. Support for other model providers, such as Anthropic or OpenRouter with your own API key through [LiteLLM](https://github.com/BerriAI/litellm), is being considered. It needs a decision first, because it changes how models are signed in to, guarded and kept private.

## Security and privacy

- **Local only.** The app, the database and your data stay on your machine. The database accepts connections only from it.
- **No account numbers.** They are replaced by a keyed hash the moment an export is read, and are never stored, logged or shown.
- **Logs are safe to share.** They hold no amounts, holdings, account numbers or error messages.
- **Models see percentages, not money.** A model sees your weights and gains in %, never quantities, values or account details.
- **Secrets only in `.env`.** Commands never print one, and `config show` masks them.
- **No real data in git.** `data/`, `config/local/` and `.env` are git-ignored, and a git hook and CI refuse any file that looks like a real broker export.

[Security and privacy](security-and-privacy.md) has the details and what to do if a secret leaks.
