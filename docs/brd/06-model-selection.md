# 06 Model selection and cost

Prices: Azure Foundry Global Standard, USD per 1M tokens, from [AzureSpeed's Foundry price list](https://www.azurespeed.com/AzureAiModelPricing), checked 2026-12-04. Global Standard is the default deployment type (ADR-0017). EU Data Zone deployments usually cost somewhat more, so update `models.prices_per_million_tokens` when switching. Confirm prices on the [official Azure OpenAI pricing page](https://azure.microsoft.com/en-us/pricing/details/azure-openai/) before deploying.

## Candidates

| Model | Input | Output | Fit |
| --- | --- | --- | --- |
| gpt-5-nano | 0.05 | 0.40 | Triage, classification |
| gpt-4.1-nano | 0.10 | 0.40 | Triage without reasoning tokens |
| gpt-5-mini | 0.25 | 2.00 | Research, critic, assessor |
| gpt-4.1-mini | 0.40 | 1.60 | Alternative without reasoning tokens |
| DeepSeek V4 Flash | 0.19 | 0.51 | Cheap alternative to benchmark |
| gpt-5.4-mini | 0.75 | 4.50 | Upgrade if quality is lacking |
| gpt-5 / gpt-5.1 | 1.25 | 10.00 | Too expensive for daily use |

## Recommendation

| Agent | Model | Why |
| --- | --- | --- |
| Triage | gpt-5-nano (low reasoning effort) | High volume, simple decisions |
| Research | gpt-5-mini | Needs reasoning and tool use |
| Critic | gpt-5-mini | Needs to find gaps; can be swapped for a different model family to diversify errors |
| Portfolio assessor | gpt-5-mini | Explains deterministic results; low token use |

| Evaluation judge | gpt-4.1-mini | Different model generation from the agents, which reduces self-preference bias; no reasoning tokens, so cheap and predictable |

Model names, reasoning effort, token limits and prices are settings per agent in `config/models.yaml`; the recommendation below is the default. The Phase 3 golden set compares gpt-5-mini, gpt-4.1-mini and DeepSeek V4 Flash on judge scores and cost before locking the choice (if gpt-4.1-mini wins as an agent model, switch the judge to another family).

## Cost estimate

Assumptions: one `run` on each of 22 trading days/month; 5 researched events/day on average; per event about 30k input and 10k output tokens across the 4 agents (output includes reasoning tokens); daily triage of 60 instruments about 20k input and 3k output; report summary about 10k input and 2k output.

| Item | Tokens/month (in / out) | Cost (USD) |
| --- | --- | --- |
| Research pipeline (110 events, gpt-5-mini) | 3.3M / 1.1M | 0.83 + 2.20 = 3.03 |
| Triage (gpt-5-nano) | 0.44M / 0.07M | 0.02 + 0.03 = 0.05 |
| Report summary (gpt-5-mini) | 0.22M / 0.04M | 0.06 + 0.09 = 0.15 |
| **Total production** | | **about 3.2 USD (about 21 DKK)** |

`allocate` and `sell-check` come on top: about 0.2 DKK for each item that needs new research, so about 1 DKK for an `allocate` that researches five. They reuse recent research (FR-059), because the headroom below is only about 2 DKK. Fewer runs or live evaluations free up more. The per-event figure includes the assessor: a run of one or two requests is estimated at about 0.02 USD at most, and each further request adds at most 0.008 USD of output (`max_output_tokens` 4000). This is not measured yet.

## Evaluation budget (ADR-0010)

| Item | Monthly |
| --- | --- |
| Production (above) | about 21 DKK |
| Live evaluations with Foundry evaluators, including agent evaluators on the research agent: up to 3 full runs at about 9 DKK | about 27 DKK |
| Headroom for `allocate`, `sell-check` and ad-hoc development calls | about 2 DKK |
| **Total** | **50 DKK cap** |

CI (layer 1) replays recorded responses and costs nothing. Built-in Foundry quality evaluators cost only judge-model tokens; turning off Relevance and Coherence saves about 0.5 DKK per run.

One full run of 25 cases (estimate of 2026-12-04, moved here from ADR-0010). The golden set has 35 cases since spec 039, so a full run over all of them costs about 40% more; this has not been estimated again:

| Item | Per full run |
| --- | --- |
| Pipeline (gpt-5-mini, about 40k in / 12k out per case) | about 0.85 USD |
| Custom rubric evaluator (gpt-4.1-mini, about 10k in / 1.2k out per case) | about 0.15 USD |
| Groundedness (about 9k in / 0.4k out per case) | about 0.11 USD |
| Relevance and Coherence (about 3k in / 0.3k out each per case) | about 0.08 USD |
| Agent evaluators on the research agent (about 11k in / 0.8k out per case) | about 0.13 USD |
| **Total** | **about 1.33 USD (about 9 DKK)** |

Agent evaluators on the portfolio assessor and triage would add about 0.12 USD (about 0.8 DKK) per run. Built-in quality evaluators have no Foundry surcharge ([Foundry observability pricing](https://azure.microsoft.com/en-us/pricing/details/foundryobservability/), checked 2026-12-04). A weekly schedule is only worth enabling if production spend proves lower than estimated.

## Region

Recommended Foundry resource region: **Sweden Central** (setting `models.resource_region`). It supports Global Standard and EU Data Zone deployments, every Foundry evaluator type and AI red teaming (needed for E7) in the EU ([evaluation regions](https://learn.microsoft.com/en-us/azure/foundry/concepts/evaluation-regions-limits-virtual-network), checked 2026-12-04). France Central is the fallback; it supports the quality and safety evaluators and red teaming, but not Groundedness Pro. Confirm model availability for the chosen region before deploying.

## Data handling

What the models may see, and how Microsoft handles prompts in the user's own Foundry resource, is defined in [09-data-sent-to-models.md](09-data-sent-to-models.md).

## Controls

- Monthly hard cap (default 50 DKK) tracked from token usage; runs degrade to a rules-only report when reached.
- Per-run caps: max researched events (default 8), max tokens per agent call, max critic rounds (1).
- Prompt caching friendly: stable system prompts first, variable data last.
