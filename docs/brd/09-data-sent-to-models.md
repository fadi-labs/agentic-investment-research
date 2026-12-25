# 09 Data sent to models

The language model needs to know **which instrument**, its **public market data** and the user's **position in relative terms**. It never needs to know how much the user owns in money or shares, or anything that identifies the user or their account. This page is the contract; the prompt builder and the agent tools enforce it in code (NFR-014, NFR-015, FR-028).

## Allowed

| Category | Fields |
| --- | --- |
| Instrument identity | name, ticker, ISIN, exchange, instrument type, sector, country, trading currency |
| Public market data | prices and price history, technical indicators, deterministic market-structure labels and support/resistance zones derived from public prices, filings, company announcements, news (as untrusted evidence) |
| Position, per instrument | held or not, sleeve (core, core stock, opportunity), weight as % of portfolio, unrealised gain/loss %, average purchase price per share, days held |
| Portfolio context | exposure by currency, sector and region in %, policy limits and policy results in %, simulated before/after weights |
| Portfolio analytics | returns in % (time-weighted, money-weighted), volatility, maximum drawdown, beta, correlations, top-5 weight and effective number of holdings, before/after values of these for a simulated purchase or sale |
| Journey B | amount to invest expressed as % of current portfolio value |
| Journey C | part to sell expressed as % of the holding and of current portfolio value |

Average purchase price per share is allowed because it can be derived from gain % and the public price, and it reveals nothing about position size.

A result may also say when and how far its figures hold. This result metadata says nothing about size or identity: dates (`as_of`, the `first` and `last` date of a window), marks (`stale`, `incomplete`, `failed`), reason codes (`reason`, `unavailable`, `status`), counts (`omitted_count`, `returns_used`, `window_asked`, `shortened`) and the listings the figures leave out (`left_out`).

The assessor tools (spec 036) are narrower than the table: they return no price per share and no days held.

The portfolio assessor (spec 039) is also given the research result that the critic accepted, as escaped, marked evidence. It was written from public data and the trigger only. The assessor's other input is built by code from the percent-only fields above and passes the same allowlist.

## Never sent

| Category | Examples |
| --- | --- |
| Identity | account numbers or ids, broker account labels, user name or email, API credentials |
| Size | quantities, market values, any amount in currency, total portfolio value |
| Money flows | cost basis totals, realised gains, cash balance, dividend amounts, fees |
| Raw data | transaction rows, broker export rows or files, contract note numbers, lot details (dates, quantities, prices per lot) |

## How it is enforced

- **Allowlist in code:** prompt builders and tool serializers emit only fields on the allowlist above. Any other field fails a unit test. The allowlist is a security control in code (`src/agentic_investment_research/domain/allowlist.py`, spec 026); the setting `privacy.share_with_models` can only narrow it (for example, turn off purchase price or days held), never widen it. In the results of the assessor tools (spec 036) and in the research trigger (spec 027) the setting also covers a figure that repeats a turned-off one under another name: with `weights` off, no holding, exposure, before or after, top-N or left-out weight, no policy value that is a weight and no part of a holding to sell is returned (rule, status, reason and the configured limit are); with `unrealised_gain_pct` off, neither the gain nor the review drop is.
- **Percentages, not amounts:** amounts in currency are converted to % of portfolio in code before any agent or tool result sees them (for example, `allocate 20000` becomes "about 6% of portfolio").
- **Tests:** unit tests seed a fake account number, quantities and amounts and assert none appears in any prompt or tool result; the end-to-end workflow test inspects every captured prompt.
- **Run records:** prompts are stored only as hashes in `AgentCall`; full prompts are kept only in local debug mode and never contain disallowed fields anyway.

## Where the model runs

- Inference only through Microsoft Foundry deployments in the **user's own Azure subscription** (NFR-016). No other model endpoint is called.
- The default deployment type is Global Standard: prompts and completions may be processed in **any Azure region, also outside the EU**. `models.deployment_type: eu_data_zone` keeps processing in the EU data zone (ADR-0017). With both, data at rest stays in the geography of the Foundry resource, which is in the EU.
- According to [Microsoft's data-privacy documentation for Foundry models sold by Azure](https://learn.microsoft.com/en-us/azure/foundry/responsible-ai/openai/data-privacy) (checked 2026-12-08): prompts and completions are not used to train the base models and are not available to OpenAI or other customers; abuse monitoring may store flagged samples in the resource's geography, with human reviewers located in the EEA for EEA deployments. Microsoft does not say whether that covers Global deployments.
- Agents use the Responses API with storage turned off (`models.store_responses: false`, ADR-0014), so prompts and completions are not kept on the service as stored responses.
- Because only the allowed fields above are sent, any stored sample contains no account identity or position size.
- Every deployment has a Foundry guardrail (content filters and Prompt Shields, ADR-0012). It checks the same prompts and completions inside the deployment; it sees nothing beyond the allowed fields above.
- Live evaluations log their results to the user's Foundry project (ADR-0010). Only golden-set data is logged there: public company events and a synthetic portfolio, never production runs or real holdings (NFR-017).
