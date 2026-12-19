# Contract: the SEC EDGAR adapter

`infrastructure/filings/sec_edgar.py`. Submissions and company facts (`data` area) were checked against a real answer on 2026-12-19; the company list and the document address (`archives` area, `www.sec.gov`) are still **[confirm]** (research, header). The adapter's tests use recordings written to these shapes; the maintainer's smoke check proves them.

| Purpose | Area | Path | Answer |
| --- | --- | --- | --- |
| Company list | `archives` (`www.sec.gov`) | `/files/company_tickers.json` | Object of `{cik_str, ticker, title}` |
| Filings of a company | `data` (`data.sec.gov`) | `/submissions/CIK<10 digits>.json` | `filings.recent` arrays and `filings.files` |
| Older filings | `data` | `/submissions/<name from filings.files>` | Same arrays at the top level |
| Main document | `archives` | `/Archives/edgar/data/<company number>/<accession without dashes>/<document>` | HTML or text |
| Company facts | `data` | `/api/xbrl/companyfacts/CIK<10 digits>.json` | `facts.<taxonomy>.<tag>.units.<unit>[]` |

## Request rules

- Every request is a `GET` with `provider = sec_edgar`; parameters none. The real transport adds `User-Agent: agentic-investment-research <contact>` and `Accept-Encoding`. It refuses to send when the contact is none, and it never follows a redirect or accepts a response from another host (the Phase 2 rule). A 301 is `http_error` (not retried).
- The company number is padded to 10 digits in the two JSON paths and unpadded in the archive path. A document name is accepted only as segments of `[A-Za-z0-9._-]` joined by single `/`, with no `..` and no leading `/` (the real `primaryDocument` can hold a folder); otherwise the filing is stored without text and `text_unavailable`.
- Budget: `providers.sec_edgar.rate_limit`, `timeout_seconds`, `max_retries`. Order of requests per run: company list (when due), then per instrument submissions, documents of new filings, facts and any older submissions file the facts need.

## Parsing rules

- JSON is loaded with `parse_float=Decimal`; a number is never a `float`.
- `acceptanceDateTime` is parsed as an aware UTC time. Missing, empty or not a time: `no_acceptance_time`.
- `form` matches a configured type exactly, or the type plus `/A`. Anything else is skipped, not counted as failed.
- A body that is not JSON, or whose top-level shape is wrong, is `invalid_response`; a field of the wrong type in one entry skips that entry and counts it, never the whole answer.

## Fundamentals

The concept map and period rules are in research R5. The adapter returns, per concept and period, a value with its tag, unit and accession, or an unavailable reason; the use case stores the values.

## Tests (`tests/contract/test_sec_edgar.py`)

Run on the recordings listed in research R11 with the network guard on: match, no match, several matches, no ticker, class-share normalisation; the filing list including an amendment, an after-hours and a weekend acceptance, an out-of-period filing and a Form 4; no filing in period; a missing acceptance time; short, long and unreadable documents; the nine figures, a restated one, a missing one and a wrong unit; 429, 5xx, timeout, redirect and malformed answers through `send_with_retries`.
