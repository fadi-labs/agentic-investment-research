---
description: "Tasks for Danish annual and interim reports and reported figures"
---

# Tasks: Danish annual and interim reports and reported figures

**Status**: Approved <!-- set to Approved only when the maintainer approves the plan and tasks -->

**Input**: Design documents from `specs/030-danish-annual-reports/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/filings-provider.md`, `quickstart.md`. Spec 024 is on `main`.

**Tests**: MANDATORY. Each behaviour is one task that covers its code and its tests. `TEST-FIRST` tasks write the test first and see it fail. Made-up data only; no test uses a network.

## Format: `[ID] [P?] [Story] Description`

**Rules for every task**: `.claude/rules/data-access.md` applies, and no task calls a provider. Recordings are written by hand in the shape of `research.md`, with made-up companies, ISINs and CVR numbers. Run single integration test files by path only, never the folder.

Paths below are under `src/agentic_investment_research/` unless they start with `tests/`, `config/`, `docs/` or `scripts/`.

---

## Phase 1: The gate (User Story 1, Priority: P1)

**Goal**: the source and GLEIF may be used, or the slice stops here.

- [ ] T001 [US1] **MAINTAINER**: read the terms of the Business Authority's report distribution and of GLEIF, and record in `docs/brd/05-data-sources.md` the date, versions, licence, storage, derived figures, display, attribution, credentials, rate limit, the plain-HTTP fact and the take-or-drop decision (US1-AS1, US1-AS2, REQ-001, SC-001). If dropped: keep the gap row open, mark the slice not taken in `docs/phases/phase-03-first-agents.md`, and do no other task

**Checkpoint**: the decision is "take". No agent starts T002 without it.

---

## Phase 2: Foundational

- [ ] T002 [P] Add the settings of data-model.md "Settings": `providers.filings.dk`, `providers.virk`, `providers.gleif`, `rules.filing_types_dk`, `evidence.filing_document_max_mb`, `evidence.filing_data_max_mb` in `application/settings_models.py`, `config/providers.yaml`, `config/rules.yaml`, `config/evidence.yaml` and `docs/brd/08-configuration.md`, and raise `SETTINGS_VERSION` to 21 in `application/settings.py` (REQ-014). Add `virk` to `FilingsProviderName`; GLEIF is not a filings provider. Tests in `tests/unit/test_settings.py` and `tests/unit/test_settings_loader.py`: defaults, a missing value, an unknown name, the new version
- [ ] T003 TEST-FIRST [P] Add `MatchBasis.ISIN` in `domain/filings.py` and migration `infrastructure/database/migrations/versions/0011_isin_match_basis.py` per data-model.md "Migration 0011" (REQ-002). Test in `tests/integration/test_evidence_store.py`: an `isin` match is stored and read back, another basis is refused, downgrade and upgrade work
- [ ] T004 Add `InstrumentLookup` and `FactsPerFiling` to `application/filings.py` per `contracts/filings-provider.md`, `Filing.facts_name: str | None = None` in `domain/filings.py`, and in `application/filings_update.py` make `_send` take rules and the blocked state from `request.provider` (research R7, REQ-010). Tests in `tests/unit/test_filings_update.py` with `tests/filings_fakes.py`: a rate limit of one provider does not stop another; existing US tests pass unchanged (SC-006)
- [ ] T005 [P] Move the plain-text conversion from `infrastructure/filings/sec_edgar.py` to `infrastructure/filings/plain_text.py` with a public name, and make the DTD-refusing XML parser of `infrastructure/feeds/safe_xml.py` usable by filings without changing its behaviour. Verify: `tests/contract/test_sec_edgar.py` and `tests/contract/test_safe_xml.py` pass unchanged
- [ ] T006 TEST-FIRST Add the `virk` (areas `search`, `files`, over `http`) and `gleif` (`https`) addresses in `infrastructure/filings/registry.py` and `infrastructure/market_data/http.py` (research R2). Tests in `tests/unit/test_http_transport.py`: only the two Virk hosts are asked over HTTP; no key, contact, cookie or redirect; every other provider stays HTTPS

**Checkpoint**: all unit and contract tests pass.

---

## Phase 3: User Story 2 - Match a Copenhagen instrument (Priority: P1)

**Goal**: one CVR number from the ISIN, or a reason.

**Independent Test**: the use case with a fake lookup on made-up instruments.

- [ ] T007 TEST-FIRST [P] [US2] Implement `infrastructure/filings/gleif.py` (lookup request and parse per research R3; `CompanyMatch.company_id`, `.company_name`, `.basis` as in data-model.md) (US2-AS1, US2-AS2, US2-AS3, REQ-003). Tests in `tests/contract/test_gleif.py`: one, none, several, a non-DK register, a number that is not 8 digits, malformed, HTTP 429
- [ ] T008 TEST-FIRST [US2] In `application/filings_update.py` match through `InstrumentLookup`, store it, and reuse an `isin` match within `providers.cache_ttl.reference_data_days` with or without a ticker (US2-AS4, US2-AS5, REQ-004). Tests in `tests/unit/test_filings_update.py`: a non-DK ISIN sends nothing; a second run does not ask; after the TTL it asks; a ticker match behaves as before

**Checkpoint**: User Story 2 works on its own.

---

## Phase 4: User Story 3 - Store annual and interim reports (Priority: P1)

**Goal**: each report is one append-only evidence item.

**Independent Test**: two runs on recorded responses.

- [ ] T009 TEST-FIRST [US3] Implement the report list in `infrastructure/filings/virk.py`: the search request (research R1), classification (research R4), `EvidenceItem.provider_item_id`, `.filing_type`, `.url`, `.title`, `published_at` (data-model.md), and the XBRL path in `Filing.facts_name` (US3-AS1, US3-AS2, US3-AS3, US3-AS4, REQ-005, REQ-006). Tests in `tests/contract/test_virk.py`: annual, half-year, quarter, correction, a 2021-style interim with `AARSRAPPORT_ESEF`, no publication time, another CVR number (not stored), outside the period, more hits than returned (reported as a failure, never silently cut), a document on another host (refused)
- [ ] T010 [US3] Implement the document in `infrastructure/filings/virk.py`: XHTML as plain text up to `evidence.text_limit_chars`, gzip, cut at `evidence.filing_document_max_mb` (larger: no text), PDF or TIFF only: no request and no text (US3-AS6, REQ-007, REQ-011, research R6). Tests in `tests/contract/test_virk.py`: hash, `truncated`, original size, over the limit, PDF only, instruction-like text stored as is
- [ ] T011 TEST-FIRST [US3] Register `virk` in `infrastructure/filings/registry.py` and wire it where the SEC adapter is built, so `filings.dk` selects it (REQ-002). Tests in `tests/unit/test_filings_port.py` and `tests/unit/test_filings_update.py`: a second run adds nothing (US3-AS5, SC-003); one company's failure never hides another's (REQ-010). Store check in `tests/integration/test_evidence_store.py`

**Checkpoint**: User Stories 2 and 3 work.

---

## Phase 5: User Story 4 - Reported figures (Priority: P1)

**Goal**: the fundamentals list from the tagged file, annual and quarterly.

**Independent Test**: made-up XBRL files.

- [ ] T012 TEST-FIRST [US4] Implement the figures in `infrastructure/filings/virk.py` per research R5 (tags, consolidated choice, units, nil, `Fundamental.source_tag`) for annual files (US4-AS1 to US4-AS5, REQ-008, REQ-011). Tests in `tests/contract/test_virk.py`: consolidated beats solo, solo only, comparative years, missing concept (`not_reported`), negative value, full amounts, DKK, EUR and USD kept, `fsa` file, DTD refused, over `evidence.filing_data_max_mb`, entity of another company in a `dcca` file
- [ ] T013 TEST-FIRST [US4] Add the interim period rules of research R5 to `infrastructure/filings/virk.py`: `Fundamental.period_type` and `.fiscal_period` per data-model.md (US4-AS8). Tests in `tests/contract/test_virk.py`: three-month and year-to-date columns, only year-to-date (no quarterly value), instants at the interim end only, a half-year file
- [ ] T014 [US4] In `application/filings_update.py` request figures through `FactsPerFiling` only for reports without stored figures; add `fundamental_filing_ids` to the store port in `application/filings.py` and `infrastructure/database/evidence.py` (research R7). No XBRL file: `not_reported`; unreadable: `invalid_response` (US4-AS7). Tests in `tests/unit/test_filings_update.py`: second run requests nothing and keeps the recorded reasons; a failed file is retried next run
- [ ] T015 TEST-FIRST [US4] Restated figures and research reads (US4-AS6, US4-AS9, REQ-009, SC-005). Tests in `tests/integration/test_evidence_store.py` (as of a time before the restatement gives the earlier value) and `tests/unit/test_research_tool_evidence.py` (`virk` figures with `DKK` and `DKK/shares`, and a `source_ref` whose item id holds colons, pass the checks; none stored reads unavailable)

**Checkpoint**: a made-up Danish company shows annual and quarterly figures.

---

## Phase 6: Polish

- [ ] T016 Add the `virk` and `gleif` check to `scripts/smoke_providers.py` per quickstart.md: one fixed public company, never a holding, watchlist entry or setting; it also reports whether the half-year file has three-month columns, and whether `fsa:Revenue` and `fsa:CashFlowsFromUsedInOperatingActivities` appear (REQ-013, research R5, R9). Test in `tests/unit/test_smoke_script.py`
- [ ] T017 [P] Update `docs/guide/reference.md`, `docs/guide/security-and-privacy.md`, `docs/architecture/threat-model.md` (plain HTTP to two hosts, untrusted XBRL and XHTML) and the `docs/brd/05-data-sources.md` shortlist: what is and is not available for Danish companies (REQ-015). Verify: no document still says Danish fundamentals are wholly unavailable
- [ ] T018 Run every check listed in `CLAUDE.md` and the automated part of `quickstart.md`; add any new log field or constant exception the checks require (SC-006)
- [ ] T019 **MAINTAINER**: run the smoke check and record its block, date and rate in `docs/brd/05-data-sources.md` (REQ-013)

---

## Dependencies & Execution Order

- T001 blocks everything. Then T002 to T006, then US2, US3, US4, Polish.
- Parallel: T002, T003 and T005; T007 with T009 and T010 once T004 is done. T012 and T013 share a file, in order.
- **Smallest useful increment**: up to Phase 4 (reports as evidence, no figures).

## Coverage

| Scenario or requirement | Task | Proved by |
| --- | --- | --- |
| US1-AS1, US1-AS2, REQ-001, SC-001 | T001 | reading `docs/brd/05-data-sources.md` |
| US2-AS1 to AS3, REQ-003, SC-002 | T007 | tests/contract/test_gleif.py |
| US2-AS4, US2-AS5, REQ-004 | T008 | tests/unit/test_filings_update.py |
| US3-AS1 to AS4, REQ-005, REQ-006 | T009 | tests/contract/test_virk.py |
| US3-AS6, REQ-007 | T010 | tests/contract/test_virk.py |
| US3-AS5, REQ-002, SC-003 | T003, T004, T011 | tests/unit/test_filings_update.py, tests/integration/test_evidence_store.py |
| US4-AS1 to AS5, REQ-008, SC-004 | T012 | tests/contract/test_virk.py |
| US4-AS6, US4-AS9, REQ-009, SC-005 | T015 | tests/integration/test_evidence_store.py, tests/unit/test_research_tool_evidence.py |
| US4-AS7 | T014 | tests/unit/test_filings_update.py |
| US4-AS8 | T013 | tests/contract/test_virk.py |
| REQ-010 | T004, T006, T011 | tests/unit/test_filings_update.py |
| REQ-011 | T005, T010, T012 | tests/contract/test_virk.py |
| REQ-012 | T007, T009, T012 | contract tests on made-up recordings |
| REQ-013 | T016, T019 | tests/unit/test_smoke_script.py |
| REQ-014 | T002 | tests/unit/test_settings.py |
| REQ-015 | T017 | verify: read the updated pages |
| SC-006 | T018 | the checks in CLAUDE.md |
