# Research: SEC filings and fundamentals

What the codebase does today was read on 2026-12-19 (`application/market_requests.py`, `application/transport.py`, `infrastructure/market_data/http.py`, `infrastructure/replay/`, the Phase 2 tables and the settings catalogue).

**SEC facts.** On 2026-12-19 the submissions answer (`data.sec.gov/submissions/CIK##########.json`) and the company facts answer (`data.sec.gov/api/xbrl/companyfacts/CIK##########.json`) were read once for one large public company, and their keys and the nine concepts checked (**confirmed**, R3 and R5). The same session was refused by `www.sec.gov` (HTTP 403, "Request Rate Threshold Exceeded", probably the shared egress address, and no contact was sent), so the company list (R2) and the document address (R4) are still written from the SEC's published documentation and marked **[confirm]**. The recordings are written to these shapes (contract tests prove the adapter parses what is recorded, not that the SEC sends it), and the maintainer's smoke check (US 6) reads the real answers once and corrects any difference before the slice is done.

## R1. Reuse the Phase 2 request path as it is

**Decision.** The adapter builds a `ProviderRequest` and parses a `Response`, exactly like the price adapters. `send_with_retries` (the only retry, backoff, `Retry-After`-free rate-limit and budget mechanism) sends it, through the existing `ProviderTransport`, `RequestBudget`, `Sleeper` and `RequestObserver`. No retry loop, limiter or failure state is added. Only two small changes to shared code:

1. `ProviderRequest` gets `area: str | None = None`, `compare=False`. The SEC answers on two hosts (`www.sec.gov` for the company list and the filing documents, `data.sec.gov` for submissions and company facts), and one request has no place to say which. The adapter names the area, the real transport maps `(provider, area)` to a base address. The area is not part of recording matching, because the paths already differ (`/files/...`, `/Archives/...`, `/submissions/...`, `/api/xbrl/...`), so recordings format 1 does not change.
2. `HttpProviderTransport` gets the SEC base addresses and a contact. It adds `User-Agent: <product name> <contact>` to every SEC request, refuses with `TransportFailed` when the contact is not set (a second guard behind the use case's check), follows no redirect, and checks that the response comes from the configured host.

**Why.** REQ-017 forbids a second mechanism. The spec says "generalise names that say price or FX": `RequestBudget`, `Sleeper`, `RequestObserver`, `SendResult` and `send_with_retries` already carry no such word, so nothing is renamed. `SourceSummary` and `LoggingRequestObserver` (event `market_data_request`) stay as they are; the filings use case logs its own counts event (R10).

**Alternatives.** A separate SEC HTTP client: duplicates the redirect, timeout and error rules. One base address and a path prefix for the second host: the path would then hide a host.

**`Retry-After`.** The spec (US5-4) says backoff "honours `Retry-After`". `send_with_retries` today ends a 429 as `rate_limit` after filling the window, and does not read `Retry-After`. Decision: leave it. A 429 is `failed`/`not_fetched` with `rate_limit`, the window is full, and the next command waits. This is the Phase 2 behaviour that REQ-017 requires, so the plan reads "honours `Retry-After`" as "never retries a 429 sooner than the window allows". **Decided by the maintainer 2026-12-19: keep as is.**

## R2. Company list and the match (confirmed by the maintainer's live run, 2026-12-19)

**Decision.** `GET https://www.sec.gov/files/company_tickers.json` returns an object of `{"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}, ...}`. The adapter parses each entry into `(ticker, company number, name)`, the company number as a ten-digit zero-padded text. Matching, in `infrastructure/filings/sec_edgar.py` as a pure function:

- The instrument's `ticker` (from the broker export, `instruments.ticker`) and each list ticker are both normalised the same way: upper case, surrounding spaces removed, one separator character (`.`, `-`, `/` or a space) between letters treated as `-`. So `BRK.B`, `BRK-B` and `BRK B` match the SEC's `BRK-B`. Nothing else is fuzzy (REQ-002, edge case).
- No ticker (empty after normalising) gives `no_ticker`; no entry gives `company_not_found`; entries with more than one distinct company number give `ambiguous_company`; several tickers of one company number are not ambiguity (share classes).
- The basis is `ticker`.

**Cache.** The parsed list is stored in `company_directory` (R7) with its fetch time, replaced as a whole in one transaction after a successful parse, and not requested again within `providers.cache_ttl.reference_data_days` (REQ-004). A failed refresh keeps the old list (and the match still works from it) and reports `failed` for the `match` section only when there is no usable list. A found match is stored in `company_matches` and used within the same TTL without reading the list.

**Why a table and not a file.** The list is about 10,000 rows of public data; the database already holds every other fetched fact and the throwaway test container covers it. `fetch_attempts` records the attempt (subject `sec_edgar:company_list`).

**Alternatives.** Query a list per ticker: the SEC offers none. Match by name or ISIN: forbidden (REQ-002, non-goals).

## R3. Filings list and the acceptance time (confirmed on `data.sec.gov`)

**Decision.** `GET https://data.sec.gov/submissions/CIK##########.json`. `filings.recent` holds parallel arrays: `accessionNumber`, `filingDate`, `reportDate`, `acceptanceDateTime` (an ISO time with `Z`, such as `2026-12-17T23:33:55.000Z`), `form`, `primaryDocument` (it can hold a folder, such as `xslF345X06/form4.xml`), and other keys the adapter ignores. `filings.files` entries have `name`, `filingFrom` and `filingTo`. `filings.files` lists older files (`CIK##########-submissions-001.json`, with `filingFrom` and `filingTo`), fetched from the same host only when the period starts before the oldest `recent` entry and the file's range overlaps the period, within the budget (edge case).

- A filing is kept when `form` is in `rules.filing_types_us` or is an amendment of one (`<type>/A`). Anything else is dropped before any text request (REQ-005).
- `published_at` is `acceptanceDateTime` parsed as an aware UTC time. The period is in UTC calendar days of that time, both ends inclusive (spec definition, US2-5). A missing or unparsable `acceptanceDateTime` gives a filing with `published_at` none and the reason `no_acceptance_time`; it is stored (it is public evidence) and the filing date is never used instead. It cannot be placed in a period, so it is kept only when its `filingDate` falls in the period, and is never returned by a point-in-time read.
- The filing URL is `https://www.sec.gov/Archives/edgar/data/<company number without zeros>/<accession without dashes>/<primaryDocument>`; the provider's filing id is the accession number with dashes.
- The adapter returns the list for the period; the use case compares with what is stored (R7) and fetches the text only for filings not stored.

## R4. Main document text (confirmed by the maintainer's live run, 2026-12-19)

**Decision.** One request per new filing for its `primaryDocument` (HTML or text). The adapter's `parse_document` returns plain text, the original size in characters of the text as received, and the hash.

- **Hash**: SHA-256 of the response body bytes as received, hex (REQ-009, US3-3). The hash is computed before any cleaning or cutting, so two limits give the same hash.
- **Plain text**: `html.parser.HTMLParser` from the standard library, no new dependency. It drops `script`, `style` and comment content, turns block ends into line breaks, collapses runs of white space, and unescapes entities. A body with no tags is used as it is. NUL characters are removed from the text (edge case); the hash still covers the original.
- **Size limit**: the text is cut at `evidence.text_limit_chars` characters (R8), by Python string slicing, which is a character boundary. `truncated` is true when text was cut; `original_size` is the length of the plain text before the cut. (`original_size` therefore means characters of plain text, not bytes of the file.)
- **Unreadable** (empty body, a non-text content type such as PDF, a body that is not valid text, or one that yields no text): stored without text, with `text_reason = text_unavailable`. A transport failure or non-2xx answer for the document is **not** this case: it ends that filing's text as `failed` with the Phase 2 reason, and the filing is **not** stored (so the next run tries again). This keeps "stored without text" for documents that were fetched and cannot be read, and avoids storing a filing that a later run could complete, because items are append-only.
- **Instructions in text** (US3-5, REQ-023): the parser only reads text; nothing in the text is executed, followed or used to build a request. The use case builds every request from its own fields (company number, accession, document name), and a document name is checked against a strict pattern before it enters a path: segments of letters, digits, `-`, `_` and `.` joined by single `/`, no empty segment, no `..`, no leading `/`.

## R5. Company facts and the nine fundamentals (confirmed on `data.sec.gov`)

**Decision.** `GET https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json` returns `facts.<taxonomy>.<tag>.units.<unit>[]` with `start`, `end`, `val`, `accn`, `fy`, `fp`, `form`, `filed`. The adapter holds a fixed map from each of the nine concepts to an ordered list of `(taxonomy, tag, expected unit)`:

| Concept | Tags, in order | Unit |
| --- | --- | --- |
| revenue | `RevenueFromContractWithCustomerExcludingAssessedTax`, `Revenues`, `SalesRevenueNet` | `USD` |
| net income | `NetIncomeLoss` | `USD` |
| operating income | `OperatingIncomeLoss` | `USD` |
| diluted EPS | `EarningsPerShareDiluted` | `USD/shares` |
| total assets | `Assets` | `USD` |
| total liabilities | `Liabilities` | `USD` |
| stockholders' equity | `StockholdersEquity` | `USD` |
| operating cash flow | `NetCashProvidedByUsedInOperatingActivities` | `USD` |
| shares outstanding | `dei:EntityCommonStockSharesOutstanding` | `shares` |

- This map is a **definition of the concept** (the taxonomy's own alternative names for one figure, such as revenue before and after the 2018 standard), not a business value, so it lives in the adapter as a documented constant with `# not a setting:`. It does not read "a similar concept": a tag not in the list is never used (US4-2). Per period, the first tag in the list that reports it wins; the tag is stored on the row.
- **Checked on the real answer:** all nine tags exist for a large filer; money is `USD`, EPS `USD/shares`, shares `shares`; EPS values are JSON decimals (so `parse_float=Decimal` matters); the revenue tags differ by era (`SalesRevenueNet` to 2018, `Revenues` around 2018, the contract tag since), which is why the ordered list exists; `fy` and `fp` describe the **filing** that reported the fact, not the period (a 10-K carries its prior-year comparatives and its fourth quarter with `fp` `FY`), and the same value reappears under later accession numbers.
- **Periods.** Duration facts are kept when their length fits one period type: annual 350 to 380 days with `fp` `FY`; quarterly 80 to 100 days with `fp` `Q1` to `Q3`. A quarter-length fact that a 10-K reports with `fp` `FY` (the fourth quarter) fits neither rule and is dropped, not derived (no estimate); `fiscal_year` and `fiscal_period` are stored as the reporting filing gave them. Operating cash flow of a 10-Q is year to date (6 and 9 months), so only its first quarter fits; the others read `unavailable` with `not_reported`. Instant facts (balance sheet, shares) use `end` only; `start` is none. The bounds are technical definitions of a year and a quarter, marked `# not a setting:`.
- **Repeats.** The same value for the same period reappears in later filings as a comparative. A row is stored for the first report of a period and for any later report whose value differs from the latest stored one; an unchanged repeat adds nothing. A restatement is therefore a new row (REQ-013), and an as-of read is the same as if every repeat had been kept.
- **Which filings count.** Only facts whose `form` is a configured type or its amendment (`10-K`, `10-Q`, `/A`); an 8-K or other form that carries a figure is ignored. A fact reported by an amendment is a new row (restatement), kept beside the original (REQ-013).
- **`published_at` of a figure.** `companyfacts` gives `filed` (a date) but no acceptance time. The figure's `published_at` is the acceptance time of the filing with the same accession number, read from the submissions list (R3), and `no_acceptance_time` when that filing is not in the lists read (for example older than the period fetched), never `filed` (REQ-012, SC-003). To avoid hiding a figure for a lookup the use case did not run, the facts section always runs after the filings section and reads the submissions files that cover the accession numbers it needs, within the budget. A figure whose filing is a stored evidence item takes `published_at` from that item, so both always agree.
- **Units.** A concept reported under a unit other than the expected one is `unavailable` with `unit_mismatch` (US4-6). Values are parsed from the JSON number text into `Decimal` with no float step (`parse_float=Decimal` on the JSON load, so `1.5` is `Decimal("1.5")`).
- **Scope of periods fetched.** The facts answer holds all history in one request; the use case stores the periods that end within the look-back plus the filing history it fetched, not the whole history, so a first run is bounded by the look-back and a longer period by the caller. (Storage, not request count, is what this limits.) 

## R6. Rate limit, headers and the SEC's rules (recorded in brd/05, 2026-12-19; policy last updated 2026-11-20)

The `data.sec.gov` reads were answered with only a generic client name as User-Agent; whether the SEC accepts that, and the exact form it wants, is the maintainer's reading.

The SEC's fair-access guidance asks for a declared User-Agent with contact details and no more than 10 requests per second. The shipped default stays at 5 a second (cautious) until the maintainer's check confirms it (REQ-022). The product name in the User-Agent comes from the app name constant already in the package (`agentic-investment-research`), not a new setting. Format: `agentic-investment-research <contact>` (the SEC asks for a company or app name and an email; the exact form is recorded in brd/05 after the check).

## R7. Storage: one evidence table, one fundamentals table

**Decision.** Migration `0008_evidence.py` adds `evidence_items`, `fundamentals`, `company_directory`, `company_matches` (columns in [data-model.md](data-model.md)).

- `evidence_items` and `fundamentals` are append-only with the same trigger pattern as `price_points` (`before update or delete` and `before truncate` raise). The function is new (`evidence_append_only`), not a reuse of `market_data_append_only`, so the name says what it guards and the two never share a drop order. Unique keys: `(instrument_id, source, provider_item_id)` for evidence and `(instrument_id, concept, period_type, period_end, provider_item_id)` for fundamentals (`provider_item_id` is the accession number), so a restatement (a later accession) is a new row and a repeat adds nothing (`insert ... on conflict do nothing`, with the count of inserted rows as the result).
- `company_directory` is replaced whole in a transaction. `company_matches` holds the latest match per `(instrument_id, source)` and is replaced when its basis changes; neither is evidence.
- Nothing in the table names the SEC: `source` holds `sec_edgar`, `provider_item_id` the accession number, `filing_type` the form code, `company_id` the company number. A second adapter adds rows with its own values (REQ-001).

**Why not a table per kind.** Slice 4 adds announcements and news "as other kinds" in the same store; one table with a `kind` column and nullable filing columns is what `domain-model.md` already describes.

## R8. Settings added (settings version 15 to 16)

- `evidence.text_limit_chars` (positive integer). Default **200000** characters. A 10-K's main document is often 300,000 to 1,000,000 characters of text; 200,000 keeps the business and risk sections of most filings and bounds one row at about 200 KB, so 30 filings stay near 6 MB. The value is only a default; the maintainer can change it.
- `evidence.lookback_days` (positive integer). Default **400** calendar days (decided by the maintainer 2026-12-19), so a first run covers a full year of filings and the figures they report, plus margin for a late filer. It is separate from `rules.max_lookback_days` (14), which is for event detection in later phases and is too short for fundamentals. Cost: a first run asks for the document of every new filing in the window, so many requests for a busy company; the persisted rate limit and request budget bound the rate, and a run that reaches the budget ends `not_fetched`/`rate_limit` with what it stored kept, and the next run continues (stored filings are skipped).
- `providers.sec_edgar_contact`: `EnvironmentOnly` (`SecretStr | None`), default none, masked by the existing masking, left out of the settings hash like the API keys, listed in `.env.example`, brd/08 and `config/README.md` (REQ-015). Environment variable `AIR_PROVIDERS__SEC_EDGAR_CONTACT`.
- So the added settings are `evidence.text_limit_chars`, `evidence.lookback_days` and `providers.sec_edgar_contact`. `config/providers.yaml` changes only if the maintainer's check differs from 5 a second.

## R9. Where the use case lives and its failure boundaries

**Decision.** `application/filings_update.py` holds `FilingsUpdate.run(period, instruments)`: for each instrument, in order, three sections, each in its own `try`-free result path (the Phase 2 pattern: adapters return results, the use case never catches to hide):

1. `match`: skip with `no_filings_source` (REQ-003), `not_fetched`/`no_contact` (REQ-016) before any request; read the stored match; else use the stored list; else request and store the list; match.
2. `filings`: only if match gave a company. Request the list, filter, fetch the text of each new filing, store each filing as soon as its text is read (so a later failure keeps earlier items, US5-6).
3. `fundamentals`: only if match gave a company. Request facts, read the submissions that cover the accession numbers, store the rows.

One company's failure never stops the next company. Each section's result is `fetched`, `unchanged`, `failed`, `not_fetched` with a reason, and counts of stored and unchanged items (`FilingsFetchResult`). "None in period" is `unchanged` with zero stored and a flag `none_in_period`, with the fetch time (US2-6).

The company-number check and the contact check run once at the start of a run, before the first request. The provider for an instrument comes from `providers.filings.<region>` where the region is derived from the instrument's market (`XNYS`, `XNAS`, `ARCX`, `XASE` are `us`; any other MIC has no entry), through one table in `application/filings.py` (`FILINGS_REGIONS`) so the list of regions exists once. The SEC adapter also requires an ISIN starting `US` (spec), declared by the adapter's descriptor as `isin_prefixes`. No command calls the use case (non-goal); tests and the smoke script do.

## R10. Logging and privacy

Log fields are counts and fixed reasons only (REQ-024). One new event `filings_update` with `companies_matched`, `filings_stored`, `filings_unchanged`, `failed` and `not_fetched` counts; these field names are added to `config/logging.yaml` `allowed_fields` if not present. The existing per-request observer logs provider, attempt, outcome, reason and duration, with no address. The contact never reaches an exception message: `TransportFailed` messages name the provider only (the existing rule), and a test seeds a fake contact and scans logs, errors, tables and `config show` (as the model slice does with `tests/secrets.py`).

## R11. Contract tests and recordings

Hand-written, made-up recordings under `tests/fixtures/synthetic/recordings/providers/sec_edgar/<scenario>/`, one folder per scenario because the same request has different answers (format `recordings.md`): `company-list` (one company, one company with two share classes, an ambiguous ticker), `submissions-ok` (10-K, 10-Q, 8-K, Form 4, a 10-K/A, an after-hours and a weekend acceptance, one outside the period), `submissions-empty`, `submissions-no-acceptance`, `document-short`, `document-long`, `document-binary`, `facts-ok` (all nine, one restated, one in the wrong unit), `facts-missing-concept`, `rate-limited` (429), `server-error`, `malformed` (not JSON), `redirect` (status 301). Company names, tickers and numbers are invented. The recording loader needs no change (R1).
