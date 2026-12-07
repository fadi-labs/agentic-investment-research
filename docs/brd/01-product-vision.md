# 01 Product vision

## One line

A self-hosted research assistant for self-directed investors: every trading day it checks the investor's holdings and watchlist for news and events, explains what matters for their portfolio and why, and notifies them; it stays quiet when nothing does.

## Problem

- Self-directed investors rarely have time to follow news, filings and major events, or to work out how they affect their own portfolio.
- When they have new cash to invest, they lack a quick, portfolio-aware view of where it fits best.
- Generic alerts and news feeds ignore the investor's actual holdings, concentration and rules.

## Goals

1. **Better-informed decisions**: fewer missed events, clear reasoning, explicit portfolio rules applied consistently.
2. **Transparent and trustworthy**: every conclusion traceable to sources, every number from deterministic code, behaviour tested and reproducible.
3. **Low cost to run**: operates within a small, configurable monthly budget for data and models.

## Product model and users

- **Self-hosted, single-user product.** Each installation serves one self-directed investor and runs on infrastructure they control (their own computer or server). Model inference uses the investor's own cloud model deployment.
- **Not a hosted service.** The product is never operated as a service that gives personalised recommendations to third parties; doing so would be regulated investment advice.
- **Persona:** a self-directed retail investor holding stocks and ETFs in the supported markets (initially Denmark and the US), with a broker that can export holdings and transactions (Nordnet first). One or more accounts; further brokers are added with a mapping file (brd/07).
- **Demo mode** with a synthetic portfolio lets anyone try, test or present the product without real data.

## User journeys

### Journey A (first): "What happened, and does it matter to me?"

1. After trading, the user exports holdings and transactions from their broker and saves them in the import folder. The next scheduled run picks them up (or the optional watcher imports them right away, or the user runs the import command). Overlapping exports are fine, and the digest warns when the last import is getting old.
2. At the configured time after market close, a scheduled run fetches end-of-day prices, FX rates, filings, announcements and news for holdings and watchlist.
3. Deterministic rules flag candidates (price move, new filing or announcement, concentration breach, drop from basis).
4. The agent pipeline triages, researches, critiques and assesses each flagged item against the user's portfolio and policy.
5. The user receives one daily digest. A major event on a holding also triggers an immediate alert.
6. Each notification links to a full report with sources, as-of times and run metadata.

### Journey B (second, basic in the first release): "I have cash. Where should it go?"

1. The user runs a command with an amount in their base currency.
2. The system ranks top-ups of existing holdings and watchlist candidates against the user's policy and diversification gaps.
3. It returns a short report with reasoning, portfolio impact and the option "do nothing yet".

## In scope (first release, Phases 1 to 5)

- Markets: Denmark (Nasdaq Copenhagen) and the US (NYSE, Nasdaq) by default; markets are configuration. Holdings listed elsewhere (for example UCITS ETFs on Xetra) are tracked but not researched.
- Instruments: stocks and ETFs.
- Broker import: holdings and transactions exports through broker mapping files, Nordnet first; more brokers without code changes.
- Deterministic portfolio calculations and a configurable investment policy, with portfolio analytics rebuilt from transactions: lots and average cost, returns, risk, correlation, concentration and currency exposure.
- 4-agent sequential pipeline (triage, research, critic, portfolio assessor).
- Daily digest and immediate alert by email.
- Paper log for the opportunity sleeve.
- Track record: every recommendation scored against what the price did next and against the market benchmark, with a monthly scorecard.
- Demo mode with a synthetic portfolio.

## Out of scope (first release)

- Trade execution of any kind.
- Tax calculations and tax reporting. Lots and average cost are computed for analytics only and labelled "not a tax calculation".
- Real-time or intraday data.
- Historical backtesting (extension E8; point-in-time data is captured from the start so it can be added later).
- Optional extensions (see roadmap): parallel specialist agents, knowledge base, chat interface, interoperability (MCP, A2A), safety and quality hardening, backtesting.
- A hosted multi-user service, or advice to third parties.

## Success criteria (measured over an 8 to 12 week validation period of daily use)

| # | Criterion | Target |
| --- | --- | --- |
| S1 | Material events on holdings that the user learns about from the system first | At least 80% of those the user later notices |
| S2 | Noise: alerts the user judges not worth reading | Under 30% |
| S3 | Running cost | Within the configured monthly budget (default under 100 DKK total) |
| S4 | Daily run reliability | 95% of trading days produce a digest or an explicit failure notice |
| S5 | Opportunity-sleeve paper log | Every idea logged with entry, target, stop and outcome; hit rate and average return vs benchmark reported |
| S6 | Onboarding | Runs end to end in demo mode from a clean clone with documented steps |
| S7 | Track record | Every recommendation scored at each horizon; a monthly scorecard compares categories, rules and agent versions with the rules-only baseline and the benchmark |

The baseline to beat is a plain watchlist with price alerts. If, after the validation period, the system does not change any decision compared with that baseline, the extensions are not built.
