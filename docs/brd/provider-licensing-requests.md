# Provider licensing requests

Drafts of the written questions to send to Finnhub and Nasdaq, so that each provider's answer can be saved with the assessment in [05-data-sources.md](05-data-sources.md#nasdaq-nordic-and-finnhub-terms-assessment-2026-12-21). Fill in the placeholders in square brackets before sending. These are questions, not a legal opinion, and no answer counts until it is saved in writing with its date, the agreement version and the plan.

Both drafts use the same six questions, so that the answers are comparable. Do not send any real holdings, account details or API keys.

## To Finnhub

Subject: Personal-use question about storing Finnhub company news and sending it to an LLM

Hello,

I run a private research application on my own computer. I am the only user. I use the [free / name of plan] plan with my own API key. The application:

- fetches company news through your API,
- stores it in a local database on my machine,
- shows it only to me,
- calculates figures from it, and
- may send selected news text to a large language model API, only to produce a summary for me. The model provider does not train on it, and nothing is shared, published or redistributed.

Before I enable this, could you confirm in writing, for my plan and user category:

1. Is use in a private, single-user personal investment research application permitted?
2. May I store and cache the data locally? For how long?
3. Must I delete stored data when my subscription ends or I change plan, including data I stored while it was active?
4. May I calculate indicators, summaries and other derived figures from the data for my own use?
5. May selected news text, or summaries of it, be sent to an external LLM API solely for inference, with no training by the model provider and no redistribution?
6. Does any of this need an extra licence, fee, attribution or agreement?

Please also tell me which version of the terms your answer refers to.

Thank you,
[Your name]
[Contact address]

## To Nasdaq (European data policies)

Subject: Personal-use question about Nasdaq Nordic exchange news releases and the Nasdaq European Markets Data Policies

Hello,

I am a private individual and run a research application on my own computer. I am the only user. The application reads the public RSS feed of Nasdaq Nordic exchange news releases (`subscribe.news.eu.nasdaq.com/rss`, main market and First North notices for Copenhagen). It stores the items locally, shows them only to me, and may send selected text to a large language model API, only to produce a summary for me. The model provider does not train on it, and nothing is shared, published or redistributed. I do not use Nasdaq prices, quotes or market depth.

I have read the Nasdaq European Markets Data Policies, version 2.0 (September 2026). Could you confirm in writing:

1. Does the policy apply to the news-release RSS feed at all, or only to Nasdaq's market-data products? If it applies, which product and user category covers my use?
2. Is use in a private, single-user personal research application permitted, and under which licence or terms?
3. May I store the items locally? For how long, and must I delete them under any condition?
4. May I derive figures or summaries from them for my own use, and which outputs count as derived data under the policy?
5. May selected items, or summaries of them, be sent to an external LLM API solely for inference, with no training by the model provider and no redistribution?
6. Does any of this need an extra licence, fee, attribution or agreement?

Please also tell me which version of the terms your answer refers to.

Thank you,
[Your name]
[Contact address]

## When an answer arrives

1. Save the answer, its date, the agreement version and the plan in 05-data-sources.md, under the provider's assessment.
2. Tick the checklist items it settles. Keep an activity unapproved unless the answer covers it.
3. Only when storage is confirmed may the adapter be enabled (`evidence.enabled_providers`). Sending text to a model needs its own confirmation, and until the per-activity licensing gate exists, enabling a provider also lets its text reach the model. So enable a provider only when both are confirmed.
