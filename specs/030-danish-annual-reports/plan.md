# Implementation Plan: Danish annual and interim reports and reported figures

**Branch**: `feat/spec-030-danish-annual-reports` (not created yet) | **Date**: 2026-12-21 | **Spec**: [spec.md](spec.md)

## Summary

Add a second filings provider, `virk`, for `filings.dk`. A Danish ISIN is looked up in GLEIF to get the CVR number. The Business Authority's search index lists that company's reports. Each annual or interim report gives a readable XHTML (or PDF) document, stored as evidence, and an XBRL XML file, read for the fundamentals. The port gains two optional capabilities; the SEC adapter does not change. Findings behind each choice are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.13 (`uv`)

**Primary Dependencies**: none new. `httpx` (existing transport), standard library XML and HTML parsing

**Storage**: PostgreSQL, existing evidence tables. Migration `0011`: the match basis accepts `isin`

**Testing**: pytest; recorded made-up responses; throwaway PostgreSQL for store tests (CI)

**Target Platform**: the existing CLI and Compose stack

**Project Type**: single project, layered modular monolith

**Performance Goals**: none. A first run downloads about four reports per company (400-day look-back). Annual reports in the three checked were 22 to 148 MB of XHTML and 4 to 11 MB of XBRL; interim sizes were not measured

**Constraints**: documents cut off and refused above a size setting; the source is reachable over plain HTTP only

**Scale/Scope**: the Danish instruments of one user (about 40 at most)

## Constitution Check

| Principle | Result |
| --- | --- |
| I Deterministic finance | Pass: figures are parsed by code into `Decimal`; no model |
| II Tested behaviour | Pass: test-first for match, figure choice, `published_at`, idempotence |
| III Private by default | **Pass with a risk to accept**: ISINs go to GLEIF, CVR numbers go to the source over plain HTTP, so someone on the network can see which companies are asked about. No quantity, value, account, key or contact is sent |
| IV Configuration | Pass: limits, sizes and report types are settings |
| V Layering | Pass: port in `application`, adapter in `infrastructure` |
| VI Provenance | Pass. A document over the size limit is hashed over the part received only |
| VII Untrusted input | Pass: DTD refused, size limits, no links inside files followed, zips never downloaded |
| VIII Bounded | Pass: existing request path; a rate limit now blocks only its own provider |
| IX One slice | Pass |

Re-checked after design: unchanged.

## Decisions for the maintainer at plan approval

1. **Plain HTTP** (research R2): accepted by the maintainer, 2026-12-21.
2. **Coverage is partial** (R8). Danske Bank has no 2025 annual report in the source.
3. **Interim reports included** (R9): decided by the maintainer, 2026-12-21. Year-to-date figures are not stored.

## Project Structure

Documentation: `research.md`, `data-model.md`, `contracts/filings-provider.md`, `quickstart.md`; `tasks.md` comes from `/speckit-tasks`.

```text
src/agentic_investment_research/
  application/filings.py              two optional protocols; Filing gains facts_name
  application/filings_update.py       lookup match, figures per report, block per provider
  application/settings_models.py      filings.dk, virk, gleif, filing_types_dk, size limits
  domain/filings.py                   MatchBasis.ISIN
  infrastructure/filings/virk.py      new: list, document, figures
  infrastructure/filings/gleif.py     new: ISIN to CVR number
  infrastructure/filings/plain_text.py  moved from sec_edgar.py, shared
  infrastructure/filings/registry.py  virk entry
  infrastructure/market_data/http.py  virk and gleif addresses
  infrastructure/database/            migration 0011, one read method
config/                               providers.yaml, rules.yaml, evidence.yaml
scripts/smoke_providers.py            virk and gleif check
tests/contract/                       test_virk.py, test_gleif.py, made-up recordings
docs/                                 brd/05, brd/08, threat-model, guide pages
```

**Order**: (1) terms in brd/05, the gate; (2) settings and migration; (3) match; (4) list and documents; (5) figures; (6) smoke check and docs.

## Complexity Tracking

No constitution violations to justify.
