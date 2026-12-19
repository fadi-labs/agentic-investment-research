# Implementation Plan: SEC filings and fundamentals

**Branch**: `feat/spec-024-sec-filings-fundamentals` | **Date**: 2026-12-19 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/024-sec-filings-fundamentals/spec.md`

## Summary

A market-neutral `FilingsProvider` port in `application` builds requests and parses responses, like the Phase 2 price providers. A use case, `FilingsUpdate`, sends them through the existing `send_with_retries` (one retry, rate-limit and failure mechanism), so nothing new is added to the request path except a host selector and the SEC contact in the User-Agent. The SEC adapter in `infrastructure/filings/` matches a ticker to a company number from the SEC company list, reads the filing list (acceptance time becomes `published_at`), the main document (plain text, size-limited, hashed as received) and the company facts (nine fixed figures). A migration adds append-only `evidence_items` and `fundamentals`, plus the `company_directory` and `company_matches` caches. Two settings are added. No command calls the use case; tests and the maintainer's smoke check do.

Why this shape, the SEC facts used, and what is still unconfirmed are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13, `uv`

**Primary Dependencies**: none new. Existing: `httpx`, `sqlalchemy`, `alembic`, `pydantic`; the standard library's `html.parser`, `hashlib` and `json`

**Storage**: PostgreSQL, migration `0008`: `evidence_items`, `fundamentals` (append-only), `company_directory`, `company_matches`. The latest attempt per section goes in the existing `fetch_attempts`

**Testing**: pytest. Pure rules test-first. Adapter contract tests on made-up recordings with the network guard on. Store tests on the throwaway PostgreSQL container. No test reaches the SEC; `scripts/smoke_providers.py` is run only by the maintainer

**Target Platform**: the maintainer's Windows 11 host; `ubuntu-24.04` in CI

**Project Type**: CLI application, single project

**Performance Goals**: none. Requests are bounded by the persisted rate limit and `max_retries`; storage per filing by `evidence.text_limit_chars`

**Constraints**: nothing is requested without the SEC contact; the contact is environment-only and appears nowhere; no redirect is followed; append-only evidence; filing text is untrusted data; `Decimal` for every figure (JSON read with `parse_float=Decimal`); sync port like the price providers

**Scale/Scope**: 1 domain module, 2 application modules, 4 infrastructure modules, 1 migration, 3 settings, 1 script change, about 8 test files and 13 recording folders

**Unresolved facts**: the company list and the document address (`www.sec.gov`) are marked **[confirm]** in research because that host refused this session. The maintainer's smoke check settles them before the slice is done. No `NEEDS CLARIFICATION` remains that blocks design.

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. Fundamentals are `Decimal` read from JSON text; changes and ratios are domain functions with `unavailable` inputs; no model is involved |
| II. Tested behaviour | Pass. Every scenario has a test below. Test-first: the match (never a guess), the append-only store and idempotence, `published_at` from the acceptance time, the text limit, the fundamentals and "unavailable", and the no-contact rule. Only the live check is manual, and is recorded in brd/05 |
| III. Private by default | Pass. Requests carry a public ticker and company number only. The contact is environment-only, masked, left out of the hash, never logged or stored. Fixtures are made up. Nothing goes to a model |
| IV. Configuration over constants | Pass. The rate limit, timeout, retries, types, and TTL are existing settings; the text limit, look-back and contact are the three new ones. The constants left are the provider's own facts (addresses, tags, period lengths) and carry `# not a setting:` |
| V. Layered modular monolith | Pass. `application` imports no `httpx`, SEC name or form code; `infrastructure/filings/` holds them and only `interfaces/composition.py` imports it. The region table exists once (`FILINGS_REGIONS`) |
| VI. Evidence with provenance | Pass. Every item and figure has source, URL or accession, `published_at`, `retrieved_at` and hash. A missing time or figure is visible (`no_acceptance_time`, `not_reported`), never filled in |
| VII. Untrusted input | Pass. Text is parsed as data only, stored as is, never used to build a request; a document name is pattern-checked before it enters a path |
| VIII. Bounded and idempotent | Pass. The Phase 2 limit, timeout and retries; a rerun adds 0 rows (unique key, `on conflict do nothing`); two runs at once are safe for the same reason |
| IX. One slice at a time | Pass. No trigger, no fetch step in `import`, no command, no announcement, news, tool or model call |

ADR-0006 (free, replaceable data) and ADR-0013 (point-in-time) are followed. No ADR is contradicted. Two small points where the plan reads the spec narrowly are in Open points below. No violations to track.

## Design

### Parts

| File | Change |
| --- | --- |
| `domain/filings.py` (new) | Types of [data-model.md](data-model.md); `cut_text`, `in_period`, `fundamentals_as_of`, `change`, `ratio`, `clock_anomaly` |
| `application/filings.py` (new) | `FilingsProvider` port, `FilingsDescriptor`, `FilingsInstrument`, result types, `FilingsStore` port, `FilingsConfig`, `FILINGS_REGIONS` ([contracts/filings-provider.md](contracts/filings-provider.md)) |
| `application/filings_update.py` (new) | `FilingsUpdate`: sections per instrument, contact and region checks, caches, period, results with counts |
| `application/transport.py` | `ProviderRequest` gains `area: str \| None` (`compare=False`) |
| `application/settings_models.py`, `settings.py`, `config/evidence.yaml` (new), `config/README.md`, `docs/brd/08-configuration.md`, `.env.example` | `evidence.text_limit_chars`, `evidence.lookback_days`, `providers.sec_edgar_contact`; `SETTINGS_VERSION` 16; the adapter-name check ([contracts/settings.md](contracts/settings.md)) |
| `infrastructure/filings/sec_edgar.py` (new) | The adapter: requests, parsers, normalisation, concept map ([contracts/sec-edgar.md](contracts/sec-edgar.md)) |
| `infrastructure/filings/plain_text.py` (new) | HTML to plain text with the standard library |
| `infrastructure/filings/registry.py` (new) | `FILINGS_ADAPTERS`: name to base addresses and factory |
| `infrastructure/market_data/http.py` | Bases by `(provider, area)`, the `User-Agent` with the contact for the SEC, refusal without a contact |
| `infrastructure/database/tables.py`, `migrations/versions/0008_evidence.py` (new), `infrastructure/database/evidence.py` (new) | Tables, migration, `FilingsStore` |
| `interfaces/composition.py` | Builds `FilingsUpdate` and checks the adapter names at start-up |
| `config/logging.yaml`, `application/log_fields.py` | The `filings_update` event and its count fields, if not present |
| `scripts/smoke_providers.py` | The SEC check ([contracts/smoke-check.md](contracts/smoke-check.md)) |
| `docs/brd/05-data-sources.md`, `config/providers.yaml` | The terms check record and the confirmed rate (maintainer, last) |
| `docs/architecture/domain-model.md`, `docs/architecture/context.md` | `EvidenceItem` filing fields, `Fundamental`, `CompanyMatch`; the new files |
| `docs/phases/phase-03-first-agents.md` | Slice 3 status, as `docs/development-workflow.md` says |
| `tests/fixtures/synthetic/recordings/providers/sec_edgar/` | Recordings of research R11 |

### Behaviour

- **Start**: the use case checks the contact once. With none (and `needs_contact`), every section of every instrument is `not_fetched`/`no_contact` and nothing is sent or stored.
- **Match**: no provider for the instrument's region, or an ISIN prefix the adapter does not serve, gives `not_fetched`/`no_filings_source`. A stored match inside the TTL is used. Else the stored directory inside the TTL is used. Else the directory is requested, parsed and stored whole. The adapter's pure `match` decides; only `ticker` is used.
- **Filings**: request the list for the period; filter by configured types and amendments; for each filing not yet stored, request its main document, build the item (hash of the body as received, plain text cut at the limit) and store it at once. A failed document request leaves that filing unstored and the section `failed`, and the others continue. An unreadable document stores the filing with `text_unavailable`. A filing with no acceptance time is stored with `no_acceptance_time`.
- **Fundamentals**: request the facts; take the nine concepts by the fixed tag map; read the acceptance time of each accession from stored items, else from the submissions lists; store each figure as a new row unless the same key is stored.
- **Failure boundary**: match, filings and fundamentals each report their own state; one company's failure never stops the next; stored items stay (US5-6). The result lists what failed or was skipped.
- **Idempotence and races**: `insert ... on conflict do nothing` returns whether a row was added, so a rerun counts `unchanged` and two simultaneous runs add each row once.
- **Period**: from `evidence.lookback_days` (400) back to today in UTC days, or what the caller gives; a future end or an end before the start is refused before any request.
- **Logs**: one `filings_update` event with counts and fixed reasons; the existing observer logs each request without an address. Nothing logs a ticker, company number, URL, contact or text.

### Tests

| Scenario | Test |
| --- | --- |
| US1-1 to 3; SC-001 | `tests/contract/test_sec_edgar.py`: match, `company_not_found`, `ambiguous_company`, `no_ticker`, class-share normalisation, share classes of one company |
| US1-4 | `tests/unit/test_filings_update.py`: no provider for a market, non-`US` ISIN, no request sent |
| US1-5 | `test_filings_update.py` with the store fake: stored match and stored list inside and outside the TTL |
| US2-1, 2, 5, 6 | `test_sec_edgar.py` (filter, fields, period, none in period) and `test_filings_update.py` |
| US2-3, 4; SC-002 | `tests/integration/test_evidence_store.py`: second run adds 0 and changes 0; an amendment is its own row |
| US2-7 | `test_evidence_store.py`: update, delete and truncate refused by the trigger |
| US3-1 to 4; SC-004 | `tests/unit/test_filings_domain.py` (`cut_text`, test-first, `Hypothesis`) and `test_sec_edgar.py` (hash equal for two limits, binary document, NUL) |
| US3-5 | `test_sec_edgar.py`: text that looks like an instruction is stored as is and changes no request |
| US4-1, 2, 6; SC-005 | `test_sec_edgar.py`: nine figures, a missing one, a wrong unit, YTD cash flow |
| US4-3 | `test_filings_domain.py` and `test_evidence_store.py`: as-of read before and after a restatement |
| US4-4 | `test_filings_domain.py`: `change` and `ratio` with an unavailable input and a zero denominator |
| US4-5 | `test_evidence_store.py`: the second run of facts adds nothing |
| US5-1, 2; SC-006 | `test_filings_update.py` and `tests/unit/test_filings_privacy.py`: no contact means 0 requests; the User-Agent holds the product and the contact; a seeded contact is in no log, error, table or `config show` |
| US5-3 to 6; SC-007 | `test_sec_edgar.py` with the Phase 2 `fetch` helper and a fake sleeper: 429, 5xx, timeout, redirect, malformed; `test_filings_update.py`: a failed company leaves the others stored |
| US6-2 to 4 | `tests/unit/test_smoke_providers.py` (extended): refuses without `--live`, skips the SEC without a contact, prints no contact; the live part is manual |
| US6-1; SC-008 | Maintainer's check, recorded in brd/05 |
| Settings | `test_settings.py`, `test_env_example.py`: version 16, the three settings accepted and rejected, contact masked and out of the hash |
| Layering | `lint-imports` (no SEC name in `application`) and `tests/unit/test_hard_coded_values.py` (the few constants carry `# not a setting:`) |

### Order of work

1. Settings and their documentation (version 16).
2. `domain/filings.py` and its tests, test-first.
3. `ProviderRequest.area`, the transport changes and their tests.
4. Recordings and the SEC adapter's parsers and match, test-first on recordings.
5. Migration `0008` and the store; the append-only and idempotence tests.
6. `application/filings.py` and `filings_update.py` on the store fake, then on the real store.
7. Composition, log fields, architecture docs.
8. The smoke script's SEC step.
9. The maintainer's fair-access reading and live check: records brd/05, confirms every **[confirm]** item, updates `providers.yaml` if needed. The only step that needs the SEC.

## Open points for the maintainer

1. **Look-back setting (REQ-019), decided.** A separate `evidence.lookback_days`, default 400, as you chose. A first run asks for the document of every new filing in that year, so it can take many requests; the rate limit bounds it and the next run continues where the budget stopped.
2. **`Retry-After` (US5-4), decided.** Kept as in Phase 2, as you chose: `send_with_retries` does not read the header. A 429 fills the window and ends `rate_limit`, and the next command waits. The spec's "honours `Retry-After`" is read as "never retries a 429 early".
3. **Fundamentals' `published_at`.** The SEC facts give a filing date, not an acceptance time, so the plan takes the acceptance time from the filing's own record (research R5). This is what REQ-012 asks and costs at most one extra submissions request per older accession.
4. **SEC facts.** Submissions and company facts were checked on a real answer; the company list and the document address were not reachable from this session and stay **[confirm]** (research header). The smoke check settles them.

## Project Structure

### Documentation (this feature)

```text
specs/024-sec-filings-fundamentals/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── filings-provider.md
│   ├── sec-edgar.md
│   ├── settings.md
│   └── smoke-check.md
├── checklists/requirements.md
└── tasks.md             # /speckit-tasks, not created here
```

### Source Code (repository root)

```text
src/agentic_investment_research/
├── domain/filings.py
├── application/
│   ├── filings.py
│   ├── filings_update.py
│   ├── transport.py            # changed
│   ├── settings_models.py      # changed
│   └── settings.py             # changed
├── infrastructure/
│   ├── filings/
│   │   ├── __init__.py
│   │   ├── sec_edgar.py
│   │   ├── plain_text.py
│   │   └── registry.py
│   ├── market_data/http.py     # changed
│   └── database/
│       ├── evidence.py
│       ├── tables.py           # changed
│       └── migrations/versions/0008_evidence.py
└── interfaces/composition.py   # changed
config/evidence.yaml
scripts/smoke_providers.py      # changed
tests/
├── unit/                       # test_filings_domain.py, test_filings_update.py, test_filings_privacy.py
├── contract/test_sec_edgar.py
├── integration/test_evidence_store.py
└── fixtures/synthetic/recordings/providers/sec_edgar/   # one folder per scenario
```

**Structure Decision**: Single project. `httpx` and the SEC's names stay in `infrastructure/`, behind the existing import-linter contracts. Everything with behaviour worth a test is in `domain` or `application`.

## Complexity Tracking

None.
