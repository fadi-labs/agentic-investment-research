# 01 Product vision

## One line

A self-hosted research assistant for self-directed investors: run on demand, it shows what changed since the last run, explains what matters for the investor's portfolio and why, and checks a possible purchase or sale against their own rules.

## Problem

- Self-directed investors rarely have time to follow news, filings and major events, or to work out how they affect their own portfolio.
- When they have new cash to invest, they lack a quick, portfolio-aware view of where it fits best.
- The same goes for selling: they lack a quick view of what reducing a holding would mean.
- A chat agent can help, but the investor has to supply the context each time, and its calculations, rule checks and past advice are not consistent or measured.
- Generic alerts and news feeds ignore the investor's actual holdings, concentration and rules.

## Goals

1. **Better-informed decisions**: fewer missed events, clear reasoning, explicit portfolio rules applied consistently.
2. **Transparent and trustworthy**: every conclusion traceable to sources, every number from deterministic code, behaviour tested and reproducible.
3. **Low cost to run**: operates within a small, configurable monthly budget for data and models.

## Product model and users

- **Self-hosted, single-user product.** Each installation serves one self-directed investor and runs on infrastructure they control (their own computer or server). Model inference uses the investor's own cloud model deployment.
- **Not a hosted service.** The product is never operated as a service that gives personalised recommendations to third parties; doing so would be regulated investment advice.
- **Persona:** a self-directed retail investor holding stocks and ETFs in the supported markets (initially Denmark and the US), with a broker that can export holdings and transactions (Nordnet first). One broker and one account; another broker is added by a mapping file and runs in its own copy of the app (brd/07).
- **Demo mode** with a synthetic portfolio lets anyone try, test or present the product without real data.

## User journeys

### Journey A (first): "What happened, and does it matter to me?"

1. After trading, the user exports holdings and transactions from their broker and saves them in the import folder. Overlapping exports are fine.
2. When reviewing their portfolio, typically daily, the user runs `run`. It first does the **update step**: import new files, then fetch end-of-day prices, FX rates, filings, announcements and news for holdings and watchlist since the last update.
3. Deterministic rules flag candidates (price move, new filing or announcement, concentration breach, drop from basis).
4. The agent pipeline triages, researches, critiques and assesses each flagged item against the user's portfolio and policy.
5. The terminal shows a short summary, or says that nothing needs attention. It warns when the last import is getting old, or when the gap since the last run was too long to check fully.
6. The summary links to a full report with sources, as-of times and run metadata.

Nothing runs in the background, and nothing is emailed (ADR-0018).

### Journey B (second, basic in the first release): "I have cash. Where should it go?"

1. The user runs `allocate` with an amount in their base currency. It starts with the same update step.
2. The system ranks top-ups of existing holdings and watchlist candidates against the user's policy and diversification gaps.
3. It returns a short report with reasoning, portfolio impact and the option "do nothing yet".

### Journey C (third, basic in the first release): "Should I sell some of this?"

1. The user runs `sell-check` with one holding. It starts with the same update step.
2. The system reviews recent events, the case for and against keeping the holding, and the user's policy.
3. It returns a short report with the portfolio before and after a sale and a suggestion, which can be "No action". It never places the sale and calculates no tax.

## In scope (first release, Phases 1 to 5)

- Markets: Denmark (Nasdaq Copenhagen) and the US (Nasdaq, NYSE Arca) by default; markets are configuration. Holdings listed elsewhere (for example UCITS ETFs on Xetra) are tracked but not researched.
- Instruments: stocks and ETFs.
- Broker import: holdings and transactions exports through broker mapping files, Nordnet first; another broker through a mapping file.
- Deterministic portfolio calculations and a configurable investment policy, with portfolio analytics rebuilt from transactions: lots and average cost, returns, risk, correlation, concentration and currency exposure.
- 4-agent sequential pipeline (triage, research, critic, portfolio assessor).
- On-demand commands `run`, `allocate` and `sell-check`, with a summary in the terminal and a full report.
- Paper log for the opportunity sleeve.
- Track record: every recommendation scored against what the price did next and against the market benchmark, with a monthly scorecard.
- Demo mode with a synthetic portfolio.

## Out of scope (first release)

- Trade execution of any kind.
- Scheduled runs, email and alerts (ADR-0018).
- Tax calculations and tax reporting. Lots and average cost are computed for analytics only and labelled "not a tax calculation".
- Real-time or intraday data.
- Historical backtesting (extension E8; point-in-time data is captured from the start so it can be added later).
- Optional extensions (see roadmap): parallel specialist agents, knowledge base, chat interface, interoperability (MCP, A2A), safety and quality hardening, backtesting.
- A hosted multi-user service, or advice to third parties.
- Several brokers or accounts in one installation.

## Success criteria (measured over an 8 to 12 week validation period of daily use)

| # | Criterion | Target |
| --- | --- | --- |
| S1 | Material events on holdings that a `run` report covered | At least 80% of those the user later notices |
| S2 | Noise: researched items the user judges not worth reading | Under 30% |
| S3 | Running cost | Within the configured monthly budget (default under 100 DKK total) |
| S4 | Run reliability | 95% of runs produce a report or an explicit failure message |
| S5 | Opportunity-sleeve paper log | Every idea logged with entry, target, stop and outcome; hit rate and average return vs benchmark reported |
| S6 | Onboarding | Runs end to end in demo mode from a clean clone with documented steps |
| S7 | Track record | Every recommendation scored at each horizon; a monthly scorecard compares categories, rules and agent versions with the rules-only baseline and the benchmark |

The baseline to beat is a cloud chat agent given the same information for the same decisions. If, after the validation period, the system does not lead to better-informed or more consistent decisions than that baseline, E1 to E3 are not built. E4 can still connect the chat agent to the rules and calculations.
