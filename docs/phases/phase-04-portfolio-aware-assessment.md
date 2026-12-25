# Phase 4: Portfolio-aware assessment

Source: the Phase 4 brief in [roadmap.md](../roadmap.md). Depends on Phase 3, which is not complete: see [Before this phase starts](#before-this-phase-starts). Slices proposed 2026-12-22, awaiting the maintainer's approval.

## Goal

Turn research into a policy-aware recommendation, and answer the cash and selling questions.

## Non-goals

The `run` workflow, the paper log and the track record. This also leaves out:

- event detection (FR-030 to FR-035), so nothing feeds the triage agent from real data yet
- storing recommendations with price and benchmark level (FR-074), scoring and the scorecard (Phase 5). A recommendation given in Phase 4 never appears in the track record
- full report files per run, terminal run summaries, the `report` command and the stale-portfolio warning (FR-063, FR-066, Phase 5)
- paper-trade entry, target and stop (FR-070, FR-073). The assessment schema gets no `paper_trade` field before Phase 5
- resuming an interrupted run (FR-086), demo mode and backups (Phase 5)
- specialist agents and caching (E1), documents and RAG (E2), chat (E3)

## Before this phase starts

| Phase 3 slice | Status | Effect on Phase 4 |
| --- | --- | --- |
| 9, live evaluations and model comparison (optional) | in progress | Blocks slice 9. Until it runs, no agent has been measured on a live model |
| 10, Danish annual reports (optional) | in progress | None. Danish fundamentals show as unavailable without it |

## Roadmap notes

- **The table and the brief list different FRs.** The table has FR-040, FR-043, FR-045, FR-050, FR-051, FR-055 to FR-059 and FR-085. The brief adds FR-009 (the update step), FR-023 (sales) and FR-028. This file covers both lists.
- The brief names no FR for the schema check or the commands. FR-044 (schema validation), FR-048 (blocked items in the item report) and the `allocate` and `sell-check` part of FR-081 are covered here too.
- **Triage is built and measured, but not wired to a command.** `allocate` and `sell-check` have no triggers and skip it (architecture/agents.md). `run` is Phase 5.
- **Agents on request.** ADR-0004 says agents run only for rule-triggered items. `allocate` and `sell-check` run research because the user asked (FR-050, FR-058). See open question 3.
- **Exchange-rate history.** Returns and risk in the base currency need daily rates. Slice 1 adds them from the same FX provider; before it, only the latest rate was fetched.
- **Benchmarks are unset by default** (`markets.benchmark_per_market`). Until the user sets one, beta and every benchmark comparison are "unavailable".
- **History is short.** Free price history is about 1 to 2 years. A period that starts before the stored history, often `since_start`, is "unavailable".
- **Budget.** brd/06 leaves about 2 DKK a month for `allocate` and `sell-check`, so reuse of research matters.
- **No backup yet.** ADR-0018 and NFR-023 back up the database before the first update of a day. The brief places backups in Phase 5, so the Phase 4 update step runs without one.
- **New instructions merge before they are measured live.** NFR-052 asks for a live evaluation before a prompt change is merged. Slices 5 and 8 add instructions and are only measured in slice 9, so until then they are checked on recordings only.

## Slices

| # | Name | FRs | Depends on | Status | Spec |
| --- | --- | --- | --- | --- | --- |
| 1 | Exchange-rate history and returns | FR-055 | Phase 3 slices 1 to 8 | done | [034](../../specs/034-fx-history-returns/) |
| 2 | Risk measures and sale simulation | FR-056, FR-023 (sales) | 1 | done | [035](../../specs/035-risk-sale-simulation/) |
| 3 | Assessor tools in percent | FR-057, FR-028 | 2 | done | [036](../../specs/036-assessor-percent-tools/) |
| 4 | Shared update step | FR-085, FR-009 (update step) | Phase 3 slices 3, 4, 11 | done | [037](../../specs/037-shared-update-step/) |
| 5 | Portfolio assessor and item report | FR-043, FR-044, FR-045, FR-048 | 3 | done | [039](../../specs/039-portfolio-assessor/) |
| 6 | `sell-check` | FR-058, FR-059, FR-081 | 4, 5 | planned | |
| 7 | `allocate` | FR-050, FR-051, FR-059, FR-081 | 6 | planned | |
| 8 | Triage agent | FR-040, FR-044 | 5 | planned | |
| 9 | Live evaluation of triage and assessor | FR-040, FR-043 (measured live) | 7, 8, Phase 3 slice 9 | planned | |
| 10 | News, filings and announcements in `status` | FR-087, FR-085, FR-012 | 4 | done | [038](../../specs/038-status-evidence-section/) |

There are 9 planned slices rather than 8 so that each stays near 25 tasks: returns, risk and the tools in one or two slices would be far larger. Slice 10 was added on 2026-12-25, after the first real run of slice 4.

## Slice 1: Exchange-rate history and returns

**Delivers:** `status` shows time-weighted return for the portfolio and each holding, and money-weighted return for the portfolio, over the configured periods and beside the benchmark.

**Refs:** FR-055, FR-011, FR-012, FR-014, NFR-030, NFR-031, ADR-0005, ADR-0006, ADR-0013

**Acceptance criteria**

1. Daily exchange rates are backfilled from the FX provider for the period the returns need, with source and timestamps. Fetching again stores nothing twice.
2. Time-weighted return (portfolio and each holding) and money-weighted return (XIRR, portfolio) are computed in code from the ledger, stored prices and rates, for each period in `analytics.return_periods`.
3. The spec fixes how deposits, withdrawals, dividends, fees, splits, transfers and rows the rebuild did not apply count, and whether benchmark returns include dividends. The output states the basis.
4. Results match independent reference values on fixtures, and unit and property tests cover missing prices and rates.
5. A period without enough history, or with a benchmark that is not set, is "unavailable" with its reason, never estimated or shortened silently.
6. The same stored data gives the same numbers.

**Non-goals:** risk (slice 2), agent tools (slice 3), storing results for the track record.

```text
/speckit-specify Phase 4, slice 1 "Exchange-rate history and returns" from docs/phases/phase-04-portfolio-aware-assessment.md. Backfill daily exchange rates from the existing FX provider, and compute time-weighted return for the portfolio and each holding and money-weighted return (XIRR) for the portfolio over analytics.return_periods, against the market benchmark, in deterministic code over the ledger and stored prices. Show them in status, with "unavailable" and a reason where history is too short. Check against reference values on fixtures. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-055, FR-011, FR-012, FR-014, NFR-030, NFR-031, ADR-0005, ADR-0013.
```

## Slice 2: Risk measures and sale simulation

**Delivers:** `status` shows risk for the portfolio and each holding. A purchase or a sale can be simulated with risk and concentration before and after.

**Refs:** FR-056, FR-023, FR-022, NFR-030, NFR-031, ADR-0005

**Acceptance criteria**

1. Volatility, maximum drawdown, beta against the benchmark, the correlation matrix of holdings and each holding's correlation to the rest of the portfolio are computed from daily returns over `analytics.risk_window_days`.
2. Below `analytics.min_history_days`, or without a benchmark for beta, the measure is "unavailable" with its reason.
3. The measures match independent reference values on fixtures. The spec fixes how days with different exchange calendars line up.
4. Simulating the sale of part or all of a holding gives the policy results before and after.
5. Simulating a purchase or a sale also gives volatility, top-5 weight, effective number of holdings and the instrument's correlation to the portfolio, before and after.
6. Simulating a purchase of a highly correlated candidate raises portfolio volatility on the fixture.
7. A simulation changes nothing stored, and the same inputs give the same numbers.

**Non-goals:** agent tools (slice 3), fees, taxes or orders for a sale.

```text
/speckit-specify Phase 4, slice 2 "Risk measures and sale simulation" from docs/phases/phase-04-portfolio-aware-assessment.md. Compute volatility, maximum drawdown, beta, correlations and correlation to the rest of the portfolio from daily returns over analytics.risk_window_days, show them in status, add sale simulation beside the purchase simulation, and give risk and concentration before and after both. All deterministic code, "unavailable" below analytics.min_history_days, checked against reference values. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-056, FR-023, FR-022, NFR-030, NFR-031, ADR-0005.
```

## Slice 3: Assessor tools in percent

**Delivers:** the five read-only portfolio tools an agent may call, with nothing but percentages, ratios and policy results in or out.

**Refs:** FR-057, FR-028, NFR-011, NFR-014, NFR-015, ADR-0005, ADR-0014, threats T2 and T3, brd/09

**Acceptance criteria**

1. The tools are `check_policy`, `get_exposure`, `get_risk`, `simulate_purchase` and `simulate_sale`, over slice 2's services. They only read.
2. Inputs and outputs are in % of portfolio or ratios. Code converts to and from currency. No tool takes or returns an amount, a value or a quantity.
3. Every result passes the allowlist of `domain/allowlist.py`, and `privacy.share_with_models` can only narrow it.
4. Tool definitions are strict, and bad arguments give a tool error, never an exception.
5. Missing and stale data are marked, and every value has an as-of date.
6. Tests seed an account number, quantities, values, cost totals and cash, and assert that none appears in any tool result.

**Non-goals:** the assessor agent (slice 5).

```text
/speckit-specify Phase 4, slice 3 "Assessor tools in percent" from docs/phases/phase-04-portfolio-aware-assessment.md. Add the strict read-only tools check_policy, get_exposure, get_risk, simulate_purchase and simulate_sale over the policy and risk services, taking and returning only percentages of portfolio, ratios and policy results, through the existing data allowlist. Test with seeded sensitive values. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-057, FR-028, NFR-011, NFR-014, NFR-015, ADR-0005, ADR-0014.
```

## Slice 4: Shared update step

**Delivers:** one use case that brings the stored data up to date and says which period it checked. `import` shows it until the two new commands use it.

**Refs:** FR-085, FR-009, FR-012, FR-014, FR-026, NFR-020, ADR-0013, ADR-0018

**Acceptance criteria**

1. The step imports new broker files, then fetches prices up to each market's last close, FX rates, filings, announcements and news since each source was last fetched successfully, at most `rules.max_lookback_days` back.
2. The last successful fetch is kept per source. A failed source does not move it.
3. Running the step again with nothing new stores nothing twice, and a cached price is not reused once a newer close is available.
4. A gap longer than `rules.max_lookback_days` is named in the output, and so is the period checked.
5. When a rate limit binds, holdings come first, then buy candidates.
6. One source failing has its own failure boundary: it says so and does not hide the others.

**Non-goals:** event detection, run step state and resuming (FR-086), backups (Phase 5). The spec decides what `import` itself shows.

```text
/speckit-specify Phase 4, slice 4 "Shared update step" from docs/phases/phase-04-portfolio-aware-assessment.md. Add the one update use case that allocate, sell-check and later run start with: import new broker files, then fetch prices, FX, filings, announcements and news since each source was last fetched successfully, at most rules.max_lookback_days back, holdings first when a rate limit binds, storing nothing twice and reporting the period checked and any gap. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-085, FR-009, FR-012, FR-014, FR-026, NFR-020, ADR-0013, ADR-0018.
```

## Slice 5: Portfolio assessor and item report

**Delivers:** research that the critic accepted becomes a recommendation category that respects the policy, rendered as a report for one item.

**Refs:** FR-043, FR-044, FR-045, FR-048, FR-022, NFR-004, NFR-032, NFR-040, ADR-0004, ADR-0005, ADR-0014, ADR-0021, threats T3 and T7, brd/02

**Acceptance criteria**

1. `agents/portfolio_assessor/` holds the agent, versioned instructions and the strict `Assessment` schema of architecture/agents.md, without `paper_trade`. It passes the strict-mode contract test.
2. It gets the accepted research result and an exposure summary, and uses slice 3's tools. Numbers, and `policy_results`, come from the tools and are checked in code.
3. One function in `domain` applies the category rules of brd/02: the minimum evidence per category, the downgrade to "Watch" under `policy.limit_scope`, stale data, and no recommendation on technicals alone. It overrides the model's category and shows the reason.
4. A new position that would start above a cap is downgraded with the reason. A top-up of a holding above a cap is not, under `new_positions`.
5. "No action" and "Insufficient evidence" are reachable and tested. A refusal, a block, a filtered output or the budget cap end the item as Phase 3 does, keeping its facts and links.
6. The research workflow runs the assessor after an accepted critique, and the trace has its spans with no sensitive value.
7. The item report shows the category, reasons, sources with as-of times, the instrument view and portfolio fit apart, policy results, unknowns, invalidation conditions and the disclaimer. A blocked item shows as "Blocked by safety filter".
8. Golden-set cases for the assessor pass in layer 1, and the end-to-end test extends through the assessor.

**Non-goals:** the commands (slices 6 and 7), storing recommendations, live calls.

```text
/speckit-specify Phase 4, slice 5 "Portfolio assessor and item report" from docs/phases/phase-04-portfolio-aware-assessment.md. Add the portfolio assessor agent with its strict Assessment schema and the percent-only tools, run it in the research workflow after an accepted critique, apply the category and downgrade rules of docs/brd/02-investment-policy.md in one domain function, and add a report renderer for one item. Extend the golden set with assessor cases and the end-to-end test through the assessor, all on recorded responses. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-043, FR-044, FR-045, FR-048, NFR-032, NFR-040, ADR-0004, ADR-0005, ADR-0014, ADR-0021.
```

## Slice 6: `sell-check`

**Delivers:** `sell-check <holding> [share]` answers what selling would mean, from current data.

**Refs:** FR-058, FR-059, FR-081, FR-085, FR-028, NFR-015, ADR-0018, brd/06 (cost)

**Acceptance criteria**

1. The command starts with slice 4's update step, then takes one holding and, optionally, the share of it to sell.
2. It reports recent events with sources, the case for and against keeping it, the policy results, and weight, concentration and risk before and after the sale.
3. The result is a category of brd/02 other than "Consider buying". It can be "No action" and never suggests buying, which is checked in code.
4. The share reaches agents only as % of the holding and of the portfolio.
5. Accepted research is stored and reused when it is at most `rules.max_lookback_days` old and no new event on the instrument has been stored since (open question 2). The output says when research was reused, with its date.
6. It places no trade and calculates no tax, and says so.
7. It still shows the deterministic figures when the research or the assessor cannot run, and says why.
8. The end-to-end test covers `sell-check` on recorded data.

**Non-goals:** `allocate`, storing recommendations, report files.

```text
/speckit-specify Phase 4, slice 6 "sell-check" from docs/phases/phase-04-portfolio-aware-assessment.md. Add sell-check <holding> with an optional share to sell: run the shared update step, research or reuse stored research, assess, and show events with sources, the case for and against, policy results and weight, concentration and risk before and after the sale. Never "Consider buying", no trade, no tax, the share reaches agents only as %. Follow open questions 2 and 3 in the phase file. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-058, FR-059, FR-081, FR-028, NFR-015, ADR-0018.
```

## Slice 7: `allocate`

**Delivers:** `allocate <amount>` ranks what the cash could do, including nothing.

**Refs:** FR-050, FR-051, FR-059, FR-081, FR-085, FR-028, NFR-001, NFR-004, NFR-015, brd/06 (cost)

**Acceptance criteria**

1. The command starts with the update step and takes an amount in the base currency. Agents and tool results see it only as % of the portfolio.
2. Candidates are top-ups and watchlist instruments. Code ranks them against policy and diversification gaps by a documented rule, with every weight or threshold in settings (open question 1).
3. At most `models.run.max_research_items` candidates are researched and assessed. Stored research is reused, and the output says which candidates were left out.
4. "Do nothing yet" is always an option, with its reasoning, also when there is no candidate or no model budget.
5. A new position that would start above a cap with this amount is downgraded with the reason. A top-up above a cap is not.
6. A candidate with stale data cannot get "Consider buying".
7. The same inputs give the same numbers and the same candidate order. The end-to-end test covers `allocate`.

**Non-goals:** opportunity ideas from a market screen, orders, splitting the amount optimally over several instruments.

```text
/speckit-specify Phase 4, slice 7 "allocate" from docs/phases/phase-04-portfolio-aware-assessment.md. Add allocate <amount>: run the shared update step, rank top-ups and watchlist candidates in code against policy and diversification gaps, research and assess at most models.run.max_research_items of them reusing stored research, and always include "do nothing yet" with reasoning. The amount reaches agents only as % of the portfolio. Follow open question 1 in the phase file. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-050, FR-051, FR-059, FR-081, FR-028, NFR-001, NFR-004, NFR-015.
```

## Slice 8: Triage agent

**Delivers:** given a list of triggers, the triage agent selects what is worth research, measured on a labelled set.

**Refs:** FR-040, FR-044, FR-045, FR-048, NFR-004, NFR-017, NFR-050, ADR-0004, ADR-0010, ADR-0012, ADR-0014, threat T3

**Acceptance criteria**

1. `agents/triage/` holds the agent, versioned instructions and the strict `TriageResult` schema. It has no tools.
2. Code enforces that every trigger is selected or dropped once, at most `models.run.max_research_items` are selected, holdings come before the watchlist and duplicates are merged.
3. Headlines are passed as marked, escaped documents. A planted instruction does not change the selection rules.
4. A labelled set of 50 synthetic triggers from public events is added, and code computes precision and recall.
5. Recorded responses cover normal, empty, over-limit, injection and blocked cases in layer 1, and triage runs before research in the end-to-end test.

**Non-goals:** event detection and the `Trigger` store (Phase 5), live measurement (slice 9).

```text
/speckit-specify Phase 4, slice 8 "Triage agent" from docs/phases/phase-04-portfolio-aware-assessment.md. Add the triage agent with its strict TriageResult schema and versioned instructions, enforce the selection limit, holdings-first order and duplicate merging in code, add a labelled set of 50 synthetic triggers with a precision and recall scorer, and test on recorded responses, including the end-to-end test. Do not wire it to a command. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-040, FR-044, FR-048, NFR-017, ADR-0004, ADR-0010, ADR-0012, ADR-0014.
```

## Slice 9: Live evaluation of triage and assessor

**Delivers:** `evals live` scores triage and the assessor, and a new baseline is stored.

**Refs:** FR-040, FR-043, NFR-005, NFR-006, NFR-017, NFR-052, NFR-053, ADR-0010, ADR-0012, brd/06

**Acceptance criteria**

1. `evals live` includes the triage and assessor cases, and reports triage precision and recall on the labelled set.
2. The rubric scores recommendation fit, and `evaluation.agent_evaluators` applies to the assessor and triage as set.
3. The maintainer runs it, accepts the result as the new baseline and records scores and cost, without ids.
4. A full run stays under 10 DKK, or brd/06 and the settings change with the maintainer's approval.

**Non-goals:** safety evaluators and red teaming (E7), any production data in Foundry.

```text
/speckit-specify Phase 4, slice 9 "Live evaluation of triage and assessor" from docs/phases/phase-04-portfolio-aware-assessment.md. Extend evals live and its rubric to the triage and assessor cases, report triage precision and recall, check the run stays within cost, and have the maintainer refresh the baseline. Depends on Phase 3 slice 9. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-040, FR-043, NFR-006, NFR-017, NFR-052, NFR-053, ADR-0010.
```

## Slice 10: News, filings and announcements in `status`

**Delivers:** `status` and `status --report` show, per instrument, what is stored for filings, announcements and news, and why something is missing. Added after the first real run of slice 4.

**Refs:** FR-087, FR-085, FR-012, ADR-0013

**Acceptance criteria:** in [spec 038](../../specs/038-status-evidence-section/spec.md).

**Non-goals:** fetching from `status`, the "Not checked" date ranges, item titles or text.

## Coverage

| FR | Slice |
| --- | --- |
| FR-009 (update step) | 4 |
| FR-023 (sales) | 2 |
| FR-028 | 3 (tools), 6 (share to sell), 7 (amount) |
| FR-040 | 8 (built), 9 (measured live) |
| FR-043 | 5, 9 (live) |
| FR-044 | 5 (assessor), 8 (triage) |
| FR-045 | 5, 6, 7 |
| FR-048 | 5 (item report), 8 (triage) |
| FR-050, FR-051 | 7 |
| FR-055 | 1 |
| FR-056 | 2 |
| FR-057 | 3 |
| FR-058 | 6 |
| FR-059 | 6 (store and reuse), 7 (reuse) |
| FR-081 (`sell-check`, `allocate`) | 6, 7 |
| FR-085 | 4 |
| FR-087 | 10 |

| Acceptance criterion in the brief | Slice |
| --- | --- |
| Returns and risk match reference values; too little history gives "unavailable" | 1, 2 |
| `simulate_purchase` shows a correlated candidate raising volatility | 2 (service), 3 (tool) |
| A new position above a cap is downgraded with the reason; a top-up is not | 5, 7 |
| Same inputs give the same deterministic numbers | 1, 2, 7 |
| "No action" and "Insufficient evidence" reachable and tested | 5, 6 |
| `allocate` always includes "do nothing yet" | 7 |
| `sell-check` shows before and after, can say "No action", never suggests buying | 6 |
| A second update stores nothing twice; a long gap is named | 4 |
| Assessor tools take and return % only; amount and part to sell reach agents as % | 3, 6, 7 |
| Triage precision and recall measured on a labelled set | 8 (set and scorer), 9 (live figures) |
| Golden set extended with triage and assessor cases, live baseline refreshed | 5, 8 (cases), 9 (baseline) |
| The end-to-end test extends through triage and assessor | 5 (assessor), 6, 7 (commands), 8 (triage) |

| Other scope in the brief | Slice |
| --- | --- |
| Report renderer for one item | 5 |
| Shared update step | 4 |
| Reuse of recent research | 6, 7 |

## Open questions

1. **Who ranks `allocate` candidates?** (slice 7) Proposed: code ranks them by a documented rule over policy headroom and diversification (correlation, sector, currency), and the assessor only judges and explains each one. FR-050 does not say.
2. **May accepted research be stored in the database?** (slices 6 and 7) FR-059 needs it. Today only call metadata is stored (spec 023). Proposed: store the validated `ResearchResult` and its source references, never prompts or document text, and add a decision-log row.
3. **Agents on request.** (slice 6) Proposed: research may also run for `allocate` and `sell-check`, with a new ADR or a plain correction line on ADR-0004, which says "only for rule-triggered items".

## Completion record

The phase is not done yet.

### Slice 1: exchange-rate history and returns (2026-12-23)

- `status` shows time-weighted and money-weighted returns per period beside each market's benchmark, or `unavailable` with the reason. Exchange-rate history is fetched by `import`.
- Changed during review: split lists are fetched for holdings, benchmarks and sold instruments, and Massive lists are refetched by age (`providers.prices.split_list_max_age_days`).
- A holding with no split list (Twelve Data, or priced only from the holdings export) makes the portfolio return unavailable.
- Split cases that are not caught are listed under the current limitations in [reference.md](../guide/reference.md#current-limitations).
- Not shown by these runs: the Docker tests run in CI only.

### Slice 2: risk measures and sale simulation (2026-12-23)

- `status` shows volatility, maximum drawdown, beta and correlations for the portfolio and each holding, or `unavailable` with the reason. Purchase and sale simulations give policy results, concentration and risk before and after; they have no command.
- Changed during review: each price series ends at the risk window, so a gap older than it is never bridged; markets with different holidays therefore share fewer returns than the window.
- Portfolio risk covers only the holdings with a usable series and shows the weight left out.

### Slice 4: shared update step (2026-12-25)

- `import` also fetches filings and fundamentals, announcements and news for holdings and watchlist instruments, since each source's last successful fetch, and names the period checked and any gap.
- The first filings fetch of an instrument covers `evidence.lookback_days`; FR-085 and the decision log say so.
- Added during the build: a watchlist entry takes an optional `ticker`, without which a US instrument that is only watched gets no filings or news; migration `0012` allows the per-instrument announcement record.
- Danish instruments get exchange notices only: no news and no filings.
- Periods are whole days, so the day of the last success can be listed as not checked when it was.
- Not shown by these runs: no live provider was called, and the Docker tests run in CI only.

### Slice 5: portfolio assessor and item report (2026-12-25)

- An accepted research result is assessed, `decide_category` decides the final category from the policy results, and one renderer turns an item into report lines. No command prints the report yet; slices 6 and 7 add the first.
- Changed during review: the report names the caps that blocked a proposal and dates stale data, and a note flags a fired review drop when "Consider buying" stands. The golden set may hold up to 40 cases (ADR-0025).
- Not shown by these runs: no live model was called, the assessor's cost is not measured, and the Docker tests run in CI only.

### Slice 10: news, filings and announcements in status (2026-12-25)

- `status` and `status --report` show one table each for filings, announcements and news: source, state, last fetch, stored history and reason. They use stored data only.
- Changed during the build: one table per kind instead of one table with a kind column, and no company filings for an instrument marked as an ETF.
- The research tools still report an ETF's filings as never fetched, and documents stored before an instrument was marked as an ETF stay available to them.
- A new `type: etf` shows in `status` after the next `import`. An instrument without an exchange has no row.
- Not shown by these runs: the Docker tests run in CI only.
