# Feature Specification: SEC filings and fundamentals

**Feature Branch**: `feat/spec-024-sec-filings-fundamentals`

**Created**: 2026-12-19

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 3, slice 3 in `docs/phases/phase-03-first-agents.md` | **BRD**: FR-031 (adapter), FR-012 (filings), FR-013, FR-014, NFR-020, NFR-055, threat T11 | **ADRs**: ADR-0006, ADR-0013

**Input**: User description: "Phase 3, slice 3 "SEC filings and fundamentals" from docs/phases/phase-03-first-agents.md. Add a filings port with a SEC EDGAR adapter that matches US instruments to SEC companies, fetches filings of the configured types for a period, and stores them as append-only evidence items with published_at, retrieval time, source URL, content hash and size-limited text, plus a short list of reported fundamentals from company facts. Reuse the Phase 2 rate limits, retries and failure states. Make the SEC contact an environment-only setting and record the terms check in docs/brd/05-data-sources.md. Contract tests use recorded synthetic responses. Cover the slice's acceptance criteria and respect its non-goals. Refs: FR-031, FR-012, FR-013, FR-014, NFR-020, ADR-0006, ADR-0013."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: the company match (never a guess), the append-only store and its idempotence, `published_at` from the acceptance time, the text size limit, the fundamentals list and "unavailable", and the no-contact rule (nothing is requested). Contract tests run on recorded, made-up responses with no network. Adapter and store tests run against a throwaway PostgreSQL container (NFR-055). The only live steps are the maintainer's: the smoke check and the terms check (US 6).

## User Scenarios & Testing *(mandatory)*

The user is the maintainer, who also runs the installation. No new user command exists in this slice (phase file, Non-goals): later slices call the filings use case, and the maintainer sees it through tests and one hand-run script. Terms from specs 010 to 012 keep their meaning: **instrument**, **market**, **provider**, **rate limit**, **request budget**, **failure state**. New here:

- A **filings provider** serves the instruments of one region, chosen by the `filings` key of `providers.yaml` (`filings.us` today, `sec_edgar`). The port and the stored records are market-neutral; only an adapter knows its source. This slice delivers one adapter, SEC EDGAR, for **US instruments** (instruments whose market is routed to `filings.us`).
- A **company match** is the link from an instrument to one company identifier at its provider (for SEC EDGAR, the company number, CIK). It has a **basis** (how it was found) or a **reason** why there is none.
- A **filing** is one regulatory submission of a type the provider is configured for (for SEC EDGAR, a form type in `rules.filing_types_us`, default 8-K, 10-Q, 10-K). An **amendment** is a filing that changes an earlier one (for example 10-K/A); it is its own filing. A filing is not an **announcement**: company announcements and news are other kinds of evidence item (slice 4).
- A **period** is a start date and an end date, inclusive, in UTC calendar days of the acceptance time.
- An **evidence item** (`EvidenceItem`, kind `filing`) is the stored record of one filing: the first evidence table of the product. Slice 4 adds announcements and news to the same store, as other kinds.
- A **fundamental** is one reported figure of a company for one reporting period, taken from the SEC company facts. The **fundamentals list** is fixed below (REQ-017).
- The **SEC contact** is the contact detail the SEC requires in the User-Agent of every request. It is an environment-only setting.

### User Story 1 - Match a US instrument to its SEC company, or say why not (Priority: P1)

For a US instrument the filings use case finds the SEC company number in a documented way. If there is no match or more than one, the result names the reason and nothing else is fetched for that instrument.

**Why this priority**: Every other story needs a correct company. A wrong match would store another company's filings as evidence (FR-031, FR-014).

**Independent Test**: Run the matcher on a recorded, made-up company list with instruments that match, do not match and match more than once.

**Acceptance Scenarios**:

1. **Given** a US instrument whose ticker appears once in the SEC company list, **When** it is matched, **Then** the result holds that company number, the SEC's company name and the basis `ticker`.
2. **Given** a ticker that is not in the list, **When** it is matched, **Then** the result has no company number and the reason `company_not_found`. No guess from the name is made.
3. **Given** a ticker that the list gives to more than one company, or an instrument with no ticker, **When** it is matched, **Then** the result has no company number and the reason `ambiguous_company` or `no_ticker`.
4. **Given** an instrument whose market has no filings provider in `providers.yaml` (for example a Copenhagen listing today), or, for SEC EDGAR, one whose ISIN does not begin with `US`, **When** the use case runs, **Then** it is skipped with the reason `no_filings_source` and no request is sent.
5. **Given** a company that was matched earlier, **When** the use case runs again within `providers.cache_ttl.reference_data_days`, **Then** the stored match is used and the company list is not requested again.

---

### User Story 2 - Store the filings of a period as append-only evidence (Priority: P1)

For a matched company and a period, the filings of the configured types are fetched and stored once each, with the time they became public.

**Why this priority**: It is the slice's deliverable (FR-031, FR-012, ADR-0013). Slice 5's research tools and Phase 5's event detection read these items.

**Independent Test**: Run the use case on recorded responses twice and read the evidence tables.

**Acceptance Scenarios**:

1. **Given** a company with a 10-K, a 10-Q, an 8-K and a Form 4 in the period, **When** filings are fetched, **Then** three evidence items are stored (the types in `rules.filing_types_us`) and the Form 4 is not.
2. **Given** a stored filing, **When** its record is read, **Then** it holds the instrument, the source (`sec_edgar`), the filing URL, a title with filing type and company name, `published_at` as the time the filing became public (for the SEC, the acceptance time) in UTC, `retrieved_at` from the clock, the provider's filing id (for the SEC, the accession number), the filing type and a content hash.
3. **Given** the same period fetched again, **When** the use case runs, **Then** no evidence item is added or changed, and the result counts them as `unchanged`.
4. **Given** a filing that is an amendment of one already stored, **When** it is fetched, **Then** it is stored as a separate evidence item with its own `published_at`, and the original is untouched.
5. **Given** a filing whose acceptance time is outside the period, **When** the period is fetched, **Then** it is not stored.
6. **Given** a company with no filing of the types in the period, **When** filings are fetched, **Then** the result is "none in period" with the fetch time, not a failure.
7. **Given** stored items, **When** any code path tries to change or delete one, **Then** the database refuses it (append-only, as for the Phase 1 ledger).

---

### User Story 3 - Keep the main document's text, up to a limit (Priority: P1)

Each stored filing carries the text of its main document so that later slices can mark it as an untrusted document (FR-047), cut at a size set in the settings.

**Why this priority**: Without the text the evidence is only a link. The limit keeps the database and later prompts small (NFR-019).

**Independent Test**: Fetch a recorded long document and a short one, with a small limit.

**Acceptance Scenarios**:

1. **Given** a main document shorter than the limit, **When** it is stored, **Then** the whole text is kept as plain text, with markup removed, and the flag `truncated` is false.
2. **Given** a main document longer than the limit, **When** it is stored, **Then** the text is cut at the limit on a character boundary, `truncated` is true and the original size is kept.
3. **Given** any document, **When** the content hash is computed, **Then** it is the hash of the full document as received, so two fetches of unchanged content have the same hash whatever the limit is.
4. **Given** a document that cannot be read (empty, not text, or a malformed answer), **When** it is fetched, **Then** the filing is stored without text and with the reason `text_unavailable`, because the filing itself is still public evidence.
5. **Given** text in a filing that looks like an instruction, **When** it is stored, **Then** it is stored as it is and never acted on (rule 5 of CLAUDE.md).

---

### User Story 4 - Reported fundamentals, never invented (Priority: P2)

For a matched company, a short list of reported figures is stored from the SEC company facts, each with its period, unit, the filing it came from and the time that filing became public.

**Why this priority**: The research agent needs a few reported facts (`get_fundamentals_summary`, phase file Roadmap notes). Filings come first, so this is P2.

**Independent Test**: Run on a recorded company facts answer that reports some figures, restates one and omits one.

**Acceptance Scenarios**:

1. **Given** company facts that report the listed figures, **When** fundamentals are fetched, **Then** each is stored with its value as a decimal, unit, period end, period type (annual or quarterly), the provider's filing id of the filing that reported it and that filing's `published_at`.
2. **Given** a figure the company does not report, **When** fundamentals are read, **Then** it is `unavailable` with the reason `not_reported`. It is never zero, never taken from a similar concept and never estimated.
3. **Given** a figure reported twice for one period, once restated by a later filing, **When** fundamentals are read as of a given time, **Then** the value is the one from the latest filing published at or before that time (point-in-time, ADR-0013).
4. **Given** stored figures, **When** a change or a ratio is wanted, **Then** it is computed in deterministic code from the stored values, with `unavailable` when an input is. No figure that is a change or a ratio is read from the SEC.
5. **Given** the same facts fetched again, **When** the use case runs, **Then** nothing already stored is added or changed.
6. **Given** a figure reported in a unit that is not a currency or share count the list expects, **When** it is read, **Then** it is `unavailable` with the reason `unit_mismatch`.

---

### User Story 5 - Respect the SEC's rules, and say when nothing was requested (Priority: P1)

Every request carries the SEC contact. Without it, nothing is requested and the result says why. Requests share the Phase 2 rate limit, retries and failure states.

**Why this priority**: Fair access is a SEC condition and threat T11. An unidentified client can be blocked.

**Independent Test**: Run the use case with no contact, then with one and with recorded 429, 5xx and malformed answers.

**Acceptance Scenarios**:

1. **Given** no SEC contact is set, **When** the use case runs, **Then** no request is sent, no match or filing is stored and the status is `not_fetched` with the reason `no_contact`.
2. **Given** a contact is set, **When** a request is sent, **Then** its User-Agent holds the product name and the contact, and no request is sent without it. The contact appears in no log, trace, error, stored record or `config show` output.
3. **Given** `providers.sec_edgar.rate_limit`, **When** requests are made across commands, **Then** the persisted request budget of Phase 2 limits them, and a request that would exceed it is not sent and ends `not_fetched` with `rate_limit`.
4. **Given** a timeout, HTTP 429 or 5xx, **When** a request is made, **Then** a timeout or 5xx is retried up to `providers.sec_edgar.max_retries` times with backoff, a 429 is not retried and ends `rate_limit` (the Phase 2 path does not read `Retry-After`; the rate-limit window holds the next request), and never past `providers.sec_edgar.timeout_seconds` per attempt.
5. **Given** a failure that outlasts the retries, HTTP 403 or 404, a redirect or a malformed answer, **When** it ends, **Then** the result is `failed` with a Phase 2 reason (`timeout`, `http_error`, `rate_limit`, `unauthorised`, `not_found`, `invalid_response`), and one company's failure never hides another's result.
6. **Given** a failure after some filings were stored, **When** the use case ends, **Then** the stored items stay, and the result lists which companies and sections (match, filings, fundamentals) failed or were skipped.

---

### User Story 6 - Record the terms check (Priority: P2)

The maintainer reads the SEC's fair-access policy and a live smoke check confirms the limit and the depth of history, and `docs/brd/05-data-sources.md` records them.

**Why this priority**: No provider is production-ready until its terms are read (brd/05, T11).

**Independent Test**: Read the document, and run the smoke script on a fixed public listing without a contact (it must refuse), then with one.

**Acceptance Scenarios**:

1. **Given** the maintainer's check, **When** brd/05 is read, **Then** it records the date, the policy read, the confirmed request rate (kept at 5 a second unless the check says otherwise), the required User-Agent form, the use stored and shown (private, single user), and how far back filings and company facts go.
2. **Given** `scripts/smoke_providers.py`, **When** it runs with `--live` and the SEC contact in the environment, **Then** it matches one fixed public company, fetches its recent filings and facts through the real transport and the adapter's own parsers, and prints a Markdown block for brd/05 with no holding, watchlist entry or setting deciding what is asked.
3. **Given** the same script without the contact, **When** it runs, **Then** it skips the SEC with a note and sends nothing.
4. **Given** CI or pytest, **When** they run, **Then** the smoke script is never run.

### Edge Cases

- A ticker that changed owner, or an instrument whose ticker the SEC list spells differently (class shares such as `BRK.B`): matched only by an exact, documented normalisation; otherwise `company_not_found`.
- A company with several share classes and one company number: the instruments match the same company, and each filing is stored once per instrument that asks for it, with the same hash.
- A filing accepted after 16:00 New York time or on a weekend: `published_at` is the acceptance time as given, converted to UTC, never the filing date.
- A filing with no acceptance time in the answer: stored with `published_at` unavailable and the reason `no_acceptance_time`, and never given the filing date as a stand-in. It is excluded from point-in-time reads.
- A very large filing list (older filings in a second file of the submissions answer): fetched only when the period reaches back into it, within the request budget.
- A period in the future or an end before the start: refused before any request, with an input error.
- A response that redirects, or whose host is not the configured SEC host: not followed (the same rule as the Phase 2 transport).
- A filing's text that holds characters the database refuses (NUL): removed before storing, and the hash still covers the document as received.
- A clock that moves backwards or a retrieval time earlier than `published_at`: stored as read, and flagged `clock_anomaly` in the result, not in the record.
- Two runs at the same time: the unique key makes the second a no-op for items the first stored.

## Requirements *(mandatory)*

- **REQ-001** (FR-013): The system MUST define `FilingsProvider` as a market-neutral port in `application`: no SEC name, form code or identifier format in the port, the use case or the stored records. The SEC EDGAR adapter lives in `infrastructure/filings/`. The use case picks the provider for an instrument from the `filings` key of `providers.yaml`. A provider name with no adapter is a start-up error naming the setting, and a second adapter (for another region) needs no change outside the adapter, its settings and `providers.yaml`.
- **REQ-002** (FR-031): The SEC adapter MUST match a US instrument to one SEC company number by its ticker against the SEC company list, with an exact documented normalisation, and MUST record the basis. With no match or more than one it MUST return the reason (`company_not_found`, `ambiguous_company`, `no_ticker`) and MUST NOT match on name, partial ticker or similarity.
- **REQ-003** (FR-014): The system MUST skip an instrument whose market has no filings provider with the reason `no_filings_source`, without a request.
- **REQ-004** (FR-014): The system MUST cache a stored company match and the SEC company list for `providers.cache_ttl.reference_data_days`, and MUST NOT request them again within it.
- **REQ-005** (FR-031): The system MUST fetch, for a company and a period, the filings whose type is in the provider's configured types (for the SEC, `rules.filing_types_us`), including amendments of those types, and MUST NOT store any other type.
- **REQ-006** (FR-012, ADR-0013): The system MUST store each filing as an `EvidenceItem` of kind `filing` with: instrument, source, URL of the filing, title, `published_at` (the time it became public in UTC; for the SEC, the acceptance time), `retrieved_at`, the provider's filing id, filing type, content hash and the main document's text with its `truncated` flag and original size. `published_at` MUST NOT be replaced by the filing date or the retrieval time.
- **REQ-007** (FR-012): The system MUST add the evidence tables through a migration. Items are append-only: the database MUST refuse an update or a delete of a stored item, and a second fetch of a stored filing MUST add nothing and change nothing. The key is the instrument, the source and the provider's filing id.
- **REQ-008** (FR-012): The system MUST treat an amendment as a separate evidence item.
- **REQ-009** (FR-012, NFR-019): The system MUST keep the main document's text as plain text up to a size limit set in the settings, cut on a character boundary, with `truncated` and the original size recorded. The content hash MUST cover the document as received.
- **REQ-010** (NFR-020): The system MUST store a filing whose text cannot be read without text and with the reason `text_unavailable`.
- **REQ-011** (FR-014): The system MUST fetch, store and read only these fundamentals, for annual and quarterly periods: revenue, net income, operating income, diluted earnings per share, total assets, total liabilities, stockholders' equity, operating cash flow and shares outstanding.
- **REQ-012** (FR-012, FR-014): The system MUST store each fundamental with its value as a decimal, unit, period start and end, period type, fiscal year and period, the provider's filing id and the `published_at` of the filing that reported it. A figure not reported MUST read as `unavailable` with a reason (`not_reported`, `unit_mismatch`, `no_acceptance_time`), never zero or an estimate.
- **REQ-013** (ADR-0013): The system MUST return the fundamentals as of a given time using only filings published at or before it, and MUST keep restated values as separate rows.
- **REQ-014** (rule 2 of CLAUDE.md): The system MUST compute every change and ratio of fundamentals in deterministic code from stored values, with `unavailable` when an input is, and MUST NOT read one from the SEC.
- **REQ-015** (T11): The system MUST add the setting `providers.sec_edgar_contact` as an environment-only setting (`AIR_PROVIDERS__SEC_EDGAR_CONTACT`), null when not set, masked in `config show` and left out of the settings hash, listed in `.env.example` and brd/08. The contact MUST NOT appear in any log, trace, error or stored record.
- **REQ-016** (T11): The system MUST NOT send any request to the SEC when the contact is not set, and MUST report `not_fetched` with the reason `no_contact`. When it is set, every request MUST carry a User-Agent with the product name and the contact.
- **REQ-017** (NFR-020): The system MUST send every SEC request through the Phase 2 request path: the persisted rate limit and request budget of `providers.sec_edgar.rate_limit`, `timeout_seconds`, `max_retries` with backoff (a 429 is not retried early), no redirects, and the Phase 2 failure states and reasons. The system MUST NOT add a second retry or limit mechanism.
- **REQ-018** (NFR-020): The system MUST give each section (match, filings, fundamentals) its own failure boundary per company, and MUST report a failure of one without hiding the result of another.
- **REQ-019** (FR-012): The system MUST add the settings the slice needs, in the settings catalogue with defaults: the text size limit, and the period the use case fetches when the caller gives none (the length of the look-back). Both come from settings, not code. The settings version rises by one.
- **REQ-020** (NFR-055): The system MUST run contract tests on recorded, made-up responses that include a missing company, an ambiguous company, an amendment, a malformed answer, a rate limit (HTTP 429) and a company with an unreported figure. The tests use no network and the fixtures hold no real portfolio data.
- **REQ-021** (T11): The system MUST extend `scripts/smoke_providers.py` with a SEC check that the maintainer runs. It uses a fixed public company, needs the contact in the environment, and is never run by pytest or CI.
- **REQ-022** (T11, ADR-0006): The system MUST record in `docs/brd/05-data-sources.md` the date the SEC fair-access policy was read, the confirmed rate limit, the User-Agent form, the storage and display use, and how far back filings and company facts go, and MUST update `config/providers.yaml` if the limit differs from 5 a second.
- **REQ-023** (rule 5 of CLAUDE.md): The system MUST treat filing text as untrusted content: it is stored and later passed only as a marked document, never parsed for instructions, and the adapter reads answers as data only.
- **REQ-024** (supporting): The system MUST count results with no sensitive field in logs: the log fields are counts and fixed reasons (companies matched, filings stored, unchanged, failed), never a ticker, company number, URL, contact or text.

### Key Entities *(include if feature involves data)*

- **`EvidenceItem`** (domain-model.md): id, kind (`filing` here), instrument_id, source, url, title, published_at, retrieved_at, content_hash, plus for a filing the provider's filing id (for the SEC, the accession number), filing type, text, `truncated` and original size. Market-neutral: no column is SEC-specific. Append-only, unique on instrument, source and filing id.
- **`CompanyMatch`**: instrument_id, source, company identifier (for the SEC, the CIK), company name, basis, matched_at; or instrument_id and a reason.
- **`Fundamental`**: instrument_id, concept (from the fixed list), value, unit, period start and end, period type, fiscal year and period, the provider's filing id, `published_at`, `retrieved_at`. Append-only; a restatement is a new row.
- **`FilingsFetchResult`**: per instrument and per section, a state and reason from the Phase 2 lists, with counts of stored and unchanged items.
- **`FilingsProvider`**: the port: match company, list filings for a period, read a filing's main document, read company facts.

## Non-goals *(mandatory)*

- Turning a filing into a trigger or an event (FR-030 to FR-035, Phase 5).
- Fetching on every `import` or in the shared update step (FR-085, Phase 4). This slice adds the use case and no command that calls it.
- Full-document search, annual report parsing and RAG (extension E2). Only the main document's text, up to the limit.
- A Danish or other non-US filings adapter, and fundamentals for Danish companies (a known gap in brd/05). The port, the stored records and the use case are market-neutral so that an adapter can be added later, but none is built here. Danish company disclosures are announcements, not filings: they arrive in slice 4 (Nasdaq Nordic RSS, FR-032) as evidence items of kind `announcement`. Danish annual and interim reports need the annual-report work of extension E2.
- Fundamentals beyond the fixed list, derived series stored in the database, and any figure from a source other than the SEC.
- Announcements and news (slice 4), and the research tools and data allowlist that read evidence (slice 5, including `get_fundamentals_summary` as an agent tool: this slice stores the data it reads).
- Sending filing text to a model (slices 5 and 6). Nothing in this slice calls a model.
- Matching by name, ISIN lookup services, or any paid identifier service.
- Merging filings and announcements into one kind: they stay separate kinds in one store.

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: None of the user's. Requests carry a public ticker and company number, never a quantity, value, account or the user's name. The SEC contact is a personal detail: environment-only, masked, never logged, stored or committed. Fixtures are made up.
- **Sent to models**: None in this slice. Later slices pass filing text only as marked documents (FR-047) and only fields allowed by `docs/brd/09-data-sent-to-models.md`.
- **Provenance**: Source (`sec_edgar`), URL, the time it became public (`published_at`; the acceptance time for the SEC), `retrieved_at`, the provider's filing id and content hash on every item and fundamental (FR-012, ADR-0013).
- **Settings**: Uses `filings.us`, `rules.filing_types_us`, `providers.sec_edgar.*` (rate limit, timeout, retries) and `providers.cache_ttl.reference_data_days`. Adds `providers.sec_edgar_contact` (environment-only), a text size limit and a look-back length (REQ-019), with defaults in `docs/brd/08-configuration.md`.
- **Running cost**: None: the SEC API is free. The rate limit and request budget cap the number of requests, and the text limit caps storage per filing.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: For every made-up instrument in the contract tests (match, no match, several matches, no ticker, no filings source) the result is the expected company number or the expected reason, and no result is a guess.
- **SC-002**: Fetching the same period twice stores every filing exactly once: the second run adds 0 rows and changes 0 rows, and a direct update or delete of a stored item is refused by the database.
- **SC-003**: Every stored filing has `published_at` equal to the recorded acceptance time in UTC in 100% of the contract cases, including after-hours, weekend and missing-time cases.
- **SC-004**: With a text limit of N, no stored text is longer than N, `truncated` is correct in every case, and the hash is identical for two limits.
- **SC-005**: Of the nine listed fundamentals, each is stored with its period, unit, filing and publication time or reads `unavailable` with a reason. A restated figure read as of a time before the restatement returns the earlier value.
- **SC-006**: With no contact set, 0 requests are sent and the status is `no_contact`. With a contact set, 100% of requests carry it, and it appears in 0 logs, errors, records and `config show` outputs.
- **SC-007**: Recorded 429, 5xx, timeout, redirect and malformed answers end in the Phase 2 failure states and reasons, within `max_retries`, and one company's failure leaves the others' results stored.
- **SC-008**: `docs/brd/05-data-sources.md` records the fair-access policy check, the confirmed rate limit and the history depth, and the SEC row's "Verified" column no longer says "re-check".
- **SC-009**: All checks in CLAUDE.md pass, and the tests need no network and no Azure sign-in.

## Assumptions

- The SEC offers a company list by ticker, a submissions answer per company (with acceptance time, form type, accession number and main document name), the filing documents, and company facts per company, all free and without a key. The plan checks the exact addresses and fields against the SEC's current documentation and against the recordings.
- The SEC adapter matches on the ticker only, because the SEC offers no ISIN lookup. An ISIN that begins with `US` is a precondition for the SEC adapter, not a lookup key. Another adapter defines its own match.
- Market-neutral means the port, the use case and the tables. A future adapter maps its own source concepts to the fundamentals list. The existing `filings.us` and `rules.filing_types_us` settings keep their names, because renaming them would change the settings version for no gain here.
- The fundamentals list in REQ-011 is fixed by this spec as the "short list" of the phase file, and is a list of concepts, not a business value. Adding a concept is a spec change.
- The default text size limit and look-back length are decided in the plan and entered in the settings catalogue; the text is a plain-text conversion of the main document.
- The Phase 2 request path (`market_requests`, persisted request budget, `Reason` and `FetchState`) is reused by generalising its names where they say "price" or "FX", without changing its behaviour for the existing providers.
- The SEC accepts one contact in the User-Agent, and the maintainer fills it in `.env`. A fixed name for the product comes from the existing app name, not a new setting.
- Evidence tables are created for filings and fundamentals now; slice 4 extends the same store without changing these rows.
