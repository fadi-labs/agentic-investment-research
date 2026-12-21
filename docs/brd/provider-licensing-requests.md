# Provider licensing requests

Drafts of written questions to send to Finnhub, Nasdaq and the Danish Business Authority (Erhvervsstyrelsen), so each provider's answer can be saved with the assessment in [05-data-sources.md](05-data-sources.md). Fill in the placeholders in square brackets before sending. These are questions, not a legal opinion, and no answer counts until it is saved in writing with its date, the agreement version and the plan.

The Finnhub and Nasdaq drafts use the same six questions, so that their answers are comparable. The Erhvervsstyrelsen draft asks about the specific annual-report distribution service. Do not send any real holdings, account details or API keys.

## To the Danish Business Authority (Erhvervsstyrelsen)

Subject: Terms for private use of the public annual-report distribution service

Hello,

I am a private individual and run a single-user investment research application on my own computer. I am considering using the public annual-report distribution service at:

- `http://distribution.virk.dk/offentliggoerelser/_search`
- `http://regnskaber.virk.dk/` (document URLs returned by the search service)

The application would search for public annual and interim reports by CVR number, download report documents and XBRL files, store them in a local database, extract reported figures, calculate derived figures, and display the results only to me. It does not publish or redistribute reports or results. Report text and figures may also be sent to a third-party language-model service solely for inference in my private research workflow; the model provider does not train on them, and they are not shared or published. The application does not submit reports or access non-public company information.

The endpoints I have identified use plain HTTP. I understand this can expose the queried CVR numbers to network observers and can allow report content to be altered in transit. I would not send credentials or personal account information in these requests.

Could you please confirm in writing:

1. Are these the official system-to-system endpoints for distributing public annual and interim reports, and which current terms, licence or other conditions govern this use? Please provide the document name, version and effective date.
2. Is this private, single-user, non-redistributive use permitted at no charge?
3. May I download and store the reports and XBRL files locally? Are there retention, deletion, caching or other storage conditions?
4. May I extract and store reported figures, calculate derived figures from the reports, and display those figures privately?
5. May report text or figures be sent to the third-party language-model service as described above, solely for inference, with no training or redistribution?
6. Is attribution required? Are credentials, registration, a separate agreement or any fee required?
7. What request-rate or fair-use limit applies to these endpoints? I found no published limit and would use a conservative rate unless you specify otherwise.
8. Is plain HTTP the intended supported access method? Is there an official HTTPS endpoint or other recommended secure access method?

If these questions should be directed to another team or service owner, please forward them or let me know the appropriate contact.

Thank you,
[Your name]
[Contact address]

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
