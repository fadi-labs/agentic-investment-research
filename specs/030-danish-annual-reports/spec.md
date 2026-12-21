# Feature Specification: Danish annual and interim reports and reported figures

**Feature Branch**: `feat/spec-030-danish-annual-reports`

**Created**: 2026-12-21

**Status**: Approved <!-- set to Approved only when the maintainer approves -->

**Source**: Phase 3, slice 10 (optional) in `docs/phases/phase-03-first-agents.md` | **BRD**: FR-012, FR-013, FR-014, NFR-019, NFR-020, NFR-055, threat T11 | **ADRs**: ADR-0006, ADR-0013

**Input**: User description: "Slice 10 (optional): Danish annual reports and reported figures. For a Copenhagen instrument, annual reports and a short set of reported figures are fetched from a free official source and stored as evidence, in the same form as US filings. Decide the source first; take the slice only if a free source allows private storage and use in its terms, and say so in brd/05. Likely shape: a second adapter behind the FilingsProvider port of slice 3, with filings.dk in providers.yaml, a match by CVR number or ISIN, the same append-only evidence store and the same fundamentals list. The port and tables are not changed. Non-goals: full report text search (E2), interim reports unless the source gives them in the same form, and any non-Danish market."

**Testing**: Tests are explicitly requested. Every acceptance scenario gets an automated test, written in the same task as its code. High-risk behaviour (constitution, principle II) is test-first: the company match (never a guess), the choice of reported figures (consolidated, period, currency, scale and sign), `published_at`, the append-only store and its idempotence. Contract tests run on recorded, made-up responses with no network. Adapter and store tests run against a throwaway PostgreSQL container (NFR-055). The only live steps are the maintainer's: the terms check and the smoke check.

## User Scenarios & Testing *(mandatory)*

The user is the maintainer, who also runs the installation. No new user command is added. Terms from spec 024 keep their meaning: **filings provider**, **company match**, **filing**, **period**, **evidence item**, **fundamental**, **fundamentals list**. New here:

- A **Copenhagen instrument** is one whose market is routed to `filings.dk` (`XCSE`).
- The **CVR number** is the company's number in the Danish business register.
- An **annual report** is one published submission of a company's yearly accounts, in a machine-readable form, a readable document, or both. An **interim report** is the same for a quarter or half year. Both are in scope (interim reports added 2026-12-21).

### User Story 1 - Decide the source and record its terms (Priority: P1)

Before any adapter is built, the maintainer reads the terms of the chosen source and of GLEIF and records them. If they do not allow private storage and use, the slice stops here.

**Why this priority**: It is the slice's condition (phase file, ADR-0006, T11).

**Independent Test**: Read `docs/brd/05-data-sources.md`.

**Acceptance Scenarios**:

1. **Given** the maintainer's reading of the terms, **When** brd/05 is read, **Then** it records the date, the terms and their version, the licence, whether private storage, derived figures and display are allowed, any attribution, credentials and rate limit, and the decision to take or drop the slice.
2. **Given** terms that do not allow private storage and use, **When** the decision is recorded, **Then** no adapter or setting is added, the Danish fundamentals gap stays open in brd/05, and the slice is closed as not taken.

*This story is verified by reading the document; it has no automated test.*

---

### User Story 2 - Match a Copenhagen instrument to its company, or say why not (Priority: P1)

**Why this priority**: A wrong match would store another company's accounts as evidence (FR-014).

**Independent Test**: Run the match on made-up instruments that match, do not match and match more than once.

**Acceptance Scenarios**:

1. **Given** a Copenhagen instrument with exactly one company found by the documented identifier route, **When** it is matched, **Then** the result holds the CVR number, the company name and the basis of the match.
2. **Given** an instrument with no company on that route, **When** it is matched, **Then** there is no CVR number, the reason is `company_not_found`, and no guess from name or ticker is made.
3. **Given** more than one company on that route, **When** it is matched, **Then** the reason is `ambiguous_company`.
4. **Given** a Copenhagen instrument whose ISIN does not begin with `DK` (a foreign company listed in Copenhagen), **When** the use case runs, **Then** it is skipped with `no_filings_source` and no request is sent.
5. **Given** a company matched earlier, **When** the use case runs again within `providers.cache_ttl.reference_data_days`, **Then** the match stored in the database is used and GLEIF is not asked.

---

### User Story 3 - Store annual and interim reports as evidence (Priority: P1)

**Why this priority**: It is the slice's deliverable.

**Independent Test**: Run the use case twice on recorded responses and read the evidence items.

**Acceptance Scenarios**:

1. **Given** a company with an annual report and an interim report published in the period, **When** filings are fetched, **Then** both are stored, each with its own type.
2. **Given** a stored report, **When** it is read, **Then** it holds the same fields as a US filing: instrument, source, URL, title with type and company name, `published_at` (when the source made it public, in UTC), `retrieved_at`, the source's report id, type, content hash, and text up to the size limit with `truncated` and original size.
3. **Given** a report with no publication time from the source, **When** it is stored, **Then** `published_at` is unavailable with its reason, and the accounting period end is never used in its place.
4. **Given** a corrected report published later for the same year, **When** it is fetched, **Then** it is a separate item and the original is unchanged.
5. **Given** the same period fetched again, **When** the use case runs, **Then** nothing is added or changed.
6. **Given** a report published only as a document with no readable text (for example a scanned image), **When** it is stored, **Then** the item is kept without text, with `text_unavailable`.

---

### User Story 4 - Reported figures from the report, never invented (Priority: P1)

**Why this priority**: The figures are why research on a Danish holding needs this slice.

**Independent Test**: Run on a made-up report with consolidated and parent-company figures, a comparative year and a missing figure.

**Acceptance Scenarios**:

1. **Given** a machine-readable report, **When** its figures are read, **Then** each figure of the fundamentals list that it reports is stored with its value as a decimal, its reporting currency as the unit, period, period type (`annual` or `quarterly`), the report id and the report's `published_at`.
2. **Given** a report with both consolidated (group) and parent-company figures, **When** figures are read, **Then** only the consolidated ones are stored. A company with no group accounts has its own figures stored.
3. **Given** a figure the report does not tag, **When** it is read, **Then** it is `unavailable` with `not_reported`. It is never taken from a similar concept or computed from other figures.
4. **Given** figures tagged with a scale (thousands or millions) or a sign, **When** they are read, **Then** the stored value is the full signed amount.
5. **Given** a report in DKK, EUR or USD, **When** figures are stored, **Then** they keep that currency and are not converted.
6. **Given** a later report that restates the comparative year, **When** figures are read as of a time before it, **Then** the earlier value is returned (ADR-0013).
7. **Given** a report with no machine-readable form, or one that cannot be read, **When** it is processed, **Then** the report is still stored as evidence and the fundamentals section says why no figures were read.
8. **Given** an interim report with three-month and year-to-date figures, **When** its figures are read, **Then** only the three-month ones are stored, as `quarterly`, with balance sheet figures at the interim period end. A year-to-date figure is never stored as a quarter or turned into one by subtraction.
9. **Given** stored Danish figures, **When** research reads the fundamentals summary, **Then** they appear as US figures do, with their currency, and a company without them shows them as unavailable.

---

### Edge Cases

- A company with several share classes: each instrument matches the same company and stores its own items, as in spec 024.
- A financial year that is not the calendar year, or longer or shorter than 12 months: the period dates are stored as reported.
- A bank or insurer that does not report revenue or operating income as such: those figures are `not_reported`.
- A report far larger than expected, or a package that expands far beyond its size: refused at a size limit, with a reason, and nothing from it is opened or run.
- A report that names a CVR number other than the matched company: not stored.
- A source that is unavailable, slow, over its limit or answering with malformed data: the Phase 2 failure states and reasons; one company never hides another.
- A report published before the look-back period: not stored by a default run.

## Requirements *(mandatory)*

### Functional Requirements

- **REQ-001** (T11, ADR-0006): The maintainer MUST read the terms of the source and of GLEIF and record them and the take-or-drop decision in `docs/brd/05-data-sources.md` before the adapter is built. The slice MUST NOT be taken unless a free official source allows private storage and use. The source is the Danish Business Authority's public annual-report distribution, through its system-to-system access only (decided 2026-12-21); collecting from the CVR web pages is not allowed.
- **REQ-002** (FR-013, ADR-0006): The system MUST add the source as a second filings provider, selected by `filings.dk` in `providers.yaml`, without changing the stored tables, except that a migration lets a company match record the ISIN as its basis (today only the ticker is accepted). The filings port MAY be widened where this source needs it, such as figures read from one file per report and a lookup for one instrument (decided 2026-12-21); US behaviour MUST NOT change.
- **REQ-003** (FR-014): The system MUST match a Copenhagen instrument to one CVR number by looking up its ISIN in the free GLEIF register, which gives the company's Danish registration number (decided 2026-12-21), record the basis, and otherwise give a reason. It MUST NOT match on name, ticker or similarity.
- **REQ-004** (FR-014): The system MUST skip an instrument whose ISIN does not begin with `DK` with `no_filings_source`, and MUST store a match in the database and reuse it in later runs for `providers.cache_ttl.reference_data_days`.
- **REQ-005** (FR-012): The system MUST store annual and interim (quarterly and half-year) reports, including corrected ones, published in the period as evidence items in the same form as US filings. An interim report without tagged figures is stored as evidence without figures. Other report types are not stored.
- **REQ-006** (FR-012, ADR-0013): `published_at` MUST be the time the source made the report public, never the period end, approval date or retrieval time.
- **REQ-007** (FR-012, NFR-019): The system MUST keep the report's readable text up to the existing text size limit, with a content hash of the file as received.
- **REQ-008** (FR-014): The system MUST read only the concepts of the existing fundamentals list, from the report's tagged data, preferring consolidated figures, with scale and sign applied, in the reported currency, as decimals. A concept not tagged reads `unavailable`. No figure is read from untagged text or a PDF.
- **REQ-009** (ADR-0013): The system MUST keep restated values as separate rows and read figures as of a time from reports published at or before it.
- **REQ-010** (FR-014, NFR-020): The system MUST send every request through the existing request path (persisted rate limit, timeout, bounded retries, no redirects, explicit failure states) with its own section failure boundaries per company.
- **REQ-011** (T11): The system MUST treat report content as untrusted data: size-limited before and after decompression, never executed, no external reference inside a file followed, and never read as instructions.
- **REQ-012** (NFR-055): Contract tests MUST run on recorded, made-up responses with no network, including a missing and an ambiguous company, a corrected report, a report without tagged data, a malformed file, a rate limit and an unreported figure.
- **REQ-013** (T11): `scripts/smoke_providers.py` MUST gain a check, run only by the maintainer on a fixed public company, and brd/05 MUST record its result: match, formats, history depth and rate used.
- **REQ-014** (FR-013): The system MUST add any setting the source needs (its limits, and a contact or credential as environment-only) to the settings catalogue, brd/08 and `.env.example`, and MUST NOT log or store a credential or contact.
- **REQ-015** (supporting): The guide pages and brd/05 MUST say what is now available for Danish companies and what is not.

### Key Entities *(include if feature involves data)*

No new entity or table; the only schema change is the new match basis (REQ-002). `CompanyMatch`, `EvidenceItem` (kind `filing`) and `Fundamental` of spec 024 are used; for this source the company identifier is the CVR number.

**GLEIF** is a second external provider, used only for the match. It gets its own rate limit, timeout and retries, its requests go through the existing request path, and it is covered by the contract tests and the smoke check.

## Non-goals *(mandatory)*

- Full report text search and RAG (extension E2). Only the text up to the size limit is kept.
- Quarterly figures derived from year-to-date figures, including a fourth quarter taken from the annual report.
- Any non-Danish market, and Copenhagen-listed companies without a Danish ISIN.
- Reading figures from PDFs or scanned pages, and filling gaps with a model.
- Changing the evidence or fundamentals tables (beyond the new match basis) or the fundamentals list, or changing how US filings behave.
- Currency conversion of reported figures.
- Fetching on `import` or in the shared update step (Phase 4). Triggers from reports (Phase 5).
- Third-party paid readers (ADR-0006).

## Data, Privacy and Cost *(mandatory)*

- **Sensitive data**: None of the user's. Requests carry public identifiers only (ISIN, LEI or CVR number), never a quantity, value or account. Sending the ISIN of a holding to a public register shows that register someone is interested in it, as for the existing price providers. Fixtures are made up.
- **Sent to models**: No new fields. Report text and figures reach models only as US filings do, within `docs/brd/09-data-sent-to-models.md`.
- **Provenance**: Source, URL, `published_at`, `retrieved_at`, report id and content hash on every item and figure.
- **Settings**: `filings.dk`, the rate limit, timeout and retries of the new source and of GLEIF, `providers.cache_ttl.reference_data_days`, the existing text size limit and look-back. Any more are fixed in the plan (REQ-014).
- **Running cost**: None. The source must be free.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: brd/05 records the terms reading and the decision before any adapter code exists.
- **SC-002**: Every made-up match case gives the expected CVR number or reason, and none is a guess.
- **SC-003**: Fetching a period twice stores each report once; the second run adds and changes 0 rows.
- **SC-004**: In every made-up report, 100% of the listed figures it tags are stored with the exact full signed value and currency, and every other listed figure reads `unavailable` with a reason.
- **SC-005**: Research on a Danish holding with a stored report shows its figures; without one it shows them as unavailable.
- **SC-006**: The existing filings tests for US companies pass unchanged, the tables are unchanged apart from the new match basis, and all checks in CLAUDE.md pass with no network.

## Assumptions

- The Business Authority's distribution gives, for a CVR number, each report's publication time and links to tagged (XBRL or ESEF) and PDF files. This is not yet verified against the official service; the plan checks it, including that listed companies' consolidated reports are in it.
- Listed companies' consolidated statements are tagged with the international (IFRS) concepts; parent-only and older reports may use Danish ones. The plan fixes the mapping. Company-specific extension concepts are not read.
- The existing look-back (400 days) is long enough to reach the latest annual report.
- Report text may be Danish or English; it is stored as published.
- This slice is optional: dropping it after the terms reading leaves Phase 3 complete.
