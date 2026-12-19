# Implementation Plan: Announcements and news

**Branch**: `feat/spec-025-announcements-and-news` | **Date**: 2026-12-19 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/025-announcements-and-news/spec.md`

## Summary

Two market-neutral ports, `AnnouncementsProvider` and `NewsProvider`, sit in `application` beside slice 3's `FilingsProvider` and follow its shape: an adapter builds requests and parses responses, and a use case sends them through the one Phase 2 path (`send_with_retries`). The Nasdaq Nordic adapter reads two exchange notice feeds with a parser that rejects any document type; the Finnhub adapter reads company news per ticker for markets its plan serves. One pure domain rule matches a notice to an instrument (an exact normalised name as a whole run of words in the title, never similarity); everything unmatched or ambiguous is counted and left out. Items are stored as `EvidenceItem`s of kind `announcement` and `news` in slice 3's append-only table. Migration 0010 adds a `language` column and widens three constraints and nothing else. Explicit coverage statuses (`covered`, `not_covered`, `disabled`, `not_fetched`) keep "no news found" separate from "not served". A feed window that starts inside the period is reported as a gap. Three settings are added and both adapters are off until the maintainer's terms check.

**A finding that shaped the plan.** The Nasdaq feeds carry exchange notices, not issuer announcements, with no ISIN, ticker or issuer field ([research.md](research.md) R1). The maintainer chose to proceed with notices only and exact-name matching. This slice will store few items, by design, and says so in brd/05.

## Technical Context

**Language/Version**: Python 3.13, `uv`

**Primary Dependencies**: none new. Existing: `httpx`, `sqlalchemy`, `alembic`, `pydantic`; the standard library's `xml.etree.ElementTree`, `html.parser`, `hashlib`, `json`, `unicodedata`, `email.utils` (RFC 822 times)

**Storage**: PostgreSQL, migration `0010`: one column and three widened checks on `evidence_items`, two widened checks on `fetch_attempts`. No new table

**Testing**: pytest. Pure rules test-first. Adapter contract tests on made-up recordings with the network guard on. Store and use-case tests on the throwaway PostgreSQL container. No test reaches a provider; `scripts/smoke_providers.py` is run only by the maintainer

**Target Platform**: the maintainer's Windows 11 host; `ubuntu-24.04` in CI

**Project Type**: CLI application, single project

**Performance Goals**: none. Requests are bounded by the persisted rate limit, `max_retries` and the response size cap; storage per item by `evidence.text_limit_chars`

**Constraints**: no request when a provider is disabled or a key is missing; the Finnhub key appears nowhere; no redirect followed; no link requested; append-only evidence; feed text is untrusted data; sync ports like the price and filings providers

**Scale/Scope**: 1 domain module, 3 application modules, 5 infrastructure modules, 1 migration, 3 settings, 1 script change, about 9 test files and 24 recording folders

**Unresolved facts**: every Finnhub fact (coverage of the free plan, depth, rate, error codes) is **[confirm]**, because no key was available. The Nasdaq terms are not read. The maintainer's smoke check and terms check settle them before the slice is done. No `NEEDS CLARIFICATION` remains that blocks design.

## Constitution Check

*GATE: passed before research and again after design.*

| Principle | Result |
| --- | --- |
| I. Deterministic finance | Pass. No money or number a model could produce; no model is called. Matching, gaps and statuses are pure functions |
| II. Tested behaviour | Pass. Every scenario has a test below. Test-first: the match (never a guess), the append-only store and idempotence, `published_at` in UTC, safe parsing (document type, size, markup, links), coverage and gap statuses, and planted instructions staying inert |
| III. Private by default | Pass. Requests carry a public ticker, a period and the Finnhub key, never a quantity, value or account. The announcements request carries nothing about the user. The key is environment-only and masked. Instrument names are used in memory for matching and are never sent, logged or put in a result. Fixtures are made up |
| IV. Configuration over constants | Pass. Rates, timeouts, retries, text limit and look-back are existing settings; the three new ones are in the catalogue. The constants left are provider facts (addresses, feed names, the Copenhagen entity, history depth) and carry `# not a setting:` |
| V. Layered modular monolith | Pass. `application` imports no `httpx`, provider name or feed field; `infrastructure/feeds/` holds them and only `interfaces/composition.py` imports it. The market-to-region table for announcements exists once; news reuses slice 3's |
| VI. Evidence with provenance | Pass. Every item has source, URL, `published_at`, `retrieved_at`, id and hash. A missing time is visible (`no_publication_time`), never filled in; a gap and a coverage status are never hidden |
| VII. Untrusted input | Pass. Feed text is parsed as data only, stored as published, never used to build a request or follow a link. Documents with a document type are refused |
| VIII. Bounded and idempotent | Pass. Phase 2 limit, timeout and retries; a response size cap; a rerun adds 0 rows (unique key, `on conflict do nothing`); two runs at once are safe for the same reason |
| IX. One slice at a time | Pass. No trigger, no update step, no command, no tool, no model call, no extra source |

ADR-0006 (free, replaceable data) and ADR-0013 (point-in-time) are followed. No ADR is contradicted. The adapters being off by default is what ADR-0006 and brd/05's rule ("no provider is production-ready until its terms are read") ask for.

## Design

### Parts

| File | Change |
| --- | --- |
| `domain/feeds.py` (new) | Types of [data-model.md](data-model.md); `normalise_name`, `match_notice`, `feed_window`, `feed_gap`, `finnhub_gap`, `changed_upstream` |
| `domain/filings.py` | `EvidenceItem` gains `language`, `filing_type` becomes optional, per-kind validation; `MatchBasis` gains `name_in_title`. Slice 3's behaviour for filings is unchanged |
| `application/feeds.py` (new) | The two ports, descriptor, requests, parsed results, `FeedStore`, `FeedConfig`, result types, `ANNOUNCEMENT_REGIONS` ([contracts/feeds-provider.md](contracts/feeds-provider.md)) |
| `application/announcements_update.py`, `application/news_update.py` (new) | The two use cases. Shared sending and attempt recording live in `application/feeds.py` as public helpers, not copied |
| `application/transport.py` | `ProviderRequest.max_bytes` and `Response.cut`, both `compare=False` (research R6) |
| `application/settings_models.py`, `settings.py`, `config/evidence.yaml`, `config/README.md`, `docs/brd/08-configuration.md` | `evidence.enabled_providers`, `feed_max_response_bytes`, `feed_title_limit_chars`; `SETTINGS_VERSION` 17 ([contracts/settings.md](contracts/settings.md)) |
| `application/log_fields.py`, `config/logging.yaml` | Events `announcements_update` and `news_update` and their count fields |
| `infrastructure/feeds/nasdaq_nordic_rss.py` (new) | The announcements adapter ([contracts/nasdaq-nordic-rss.md](contracts/nasdaq-nordic-rss.md)) |
| `infrastructure/feeds/finnhub.py` (new) | The news adapter ([contracts/finnhub.md](contracts/finnhub.md)) |
| `infrastructure/feeds/safe_xml.py` (new) | Document-type refusal and parse (research R2) |
| `infrastructure/feeds/registry.py` (new) | `ANNOUNCEMENT_ADAPTERS` and `NEWS_ADAPTERS`: name to base address, key parameter, descriptor and factory |
| `infrastructure/plain_text.py` (moved from `infrastructure/filings/plain_text.py`) | Public home of `to_plain_text`; slice 3's import updated (research R10) |
| `infrastructure/market_data/http.py` | Bases and Finnhub's key parameter from the feed registry; stream and cap the body at `max_bytes`, setting `Response.cut` |
| `infrastructure/database/tables.py`, `migrations/versions/0010_feed_evidence.py` (new), `infrastructure/database/evidence.py` | The `language` column, the widened checks, `PostgresFeedStore` |
| `interfaces/composition.py` | Builds both use cases; refuses an adapter name with no adapter or a name in `evidence.enabled_providers` that is unknown |
| `scripts/smoke_providers.py` | The Nasdaq and Finnhub checks ([contracts/smoke-check.md](contracts/smoke-check.md)) |
| `docs/brd/05-data-sources.md`, `config/providers.yaml`, `config/evidence.yaml` | The terms and coverage records, confirmed rates, `enabled_providers` (maintainer, last) |
| `docs/architecture/domain-model.md`, `docs/architecture/context.md` | `EvidenceItem.language`; the new files |
| `docs/phases/phase-03-first-agents.md` | Slice 4 status and spec link, as `docs/development-workflow.md` says |
| `tests/fixtures/synthetic/recordings/providers/nasdaq_nordic_rss/`, `finnhub/` | Recordings of research R11 |

### Behaviour

- **Start**: for each provider the use case checks `evidence.enabled_providers`, then the key (Finnhub), then the instrument's source and coverage. A failed check ends that instrument or provider with its status and no request, and never changes another's result.
- **Announcements**: instruments whose market is in `ANNOUNCEMENT_REGIONS` with a provider are the candidates; others are `no_announcements_source`. Each feed is sent through `send_with_retries` and parsed. Items whose exchange entity is not Copenhagen are counted `other_market`. The rest go to `match_notice` against the candidates' names. A match is compared with the stored hash for `(instrument, source, id)`: unstored items are added, equal hashes are `unchanged`, a different hash is `changed_upstream`. Unmatched and ambiguous items are counted by reason only. The gap comes from the feed window and the period.
- **News**: per instrument, `covers` first; then one request; parse; keep items in the period; store as above; gap from `history_days`. A 403 is `not_covered`; a 401 is `failed`/`unauthorised`; a 429 blocks the rest of the run (`not_fetched`/`rate_limit`, no request), as in slice 3.
- **Result**: counts and statuses only. `none_in_period` is true only for a covered, successful, empty answer.
- **Attempt**: one `fetch_attempts` row per subject (`announcements:<provider>:feed`, `news:<instrument id>`), no body, address, title or key.
- **Clock**: `retrieved_at` from the injected clock; a `retrieved_at` before `published_at` is flagged `clock_anomaly` in the result, not in the record (slice 3's function).

### Spec amendments (the spec is Draft; amended in this step)

1. **US 2 and REQ-004**: the feed gives no identifier, so the match has one basis, `name_in_title`, with a Copenhagen-entity filter. "Equals the instrument's name" became "appears as a whole run of words in the title" (research R3). Scenario 1 (identifier match) is removed; scenario 2 is rewritten.
2. **Terminology**: an "announcement" here is an exchange notice about a company. The spec's definition says so, and brd/05 will.
3. **US 5 and REQ-009**: no feed in this slice gives a shared reference or a second language, so the reference scenarios become "no link is made from text, title or time" and the recorded pair test uses two items with different ids. Language comes from the channel's `language` or the adapter's documented constant. `no_time_zone` is dropped: the feeds always give a zone.
4. **REQ-021**: the look-back is the existing `rules.max_lookback_days`; the new settings are the three of [contracts/settings.md](contracts/settings.md).
5. **Assumptions**: the Nasdaq facts of research R1 replace the guesses; the ISIN/ticker identifier assumption is removed.

## Tests (every scenario has one; test-first marked TF)

| Spec | Test file | What it proves |
| --- | --- | --- |
| US2, SC-001 (TF) | `tests/unit/test_feeds_domain.py` | `normalise_name` and `match_notice`: exact match, `A/S` punctuation variants, near-miss and partial names do not match, one name inside another is ambiguous, no name never matches, Danish letters survive |
| US6, SC-006 (TF) | same | `feed_window`, `feed_gap`, `finnhub_gap`: inside, before, after, empty, no times, boundary days |
| US4, SC-004 (TF) | `tests/contract/test_nasdaq_nordic_rss.py` | Recordings R11: document type and expansion refused, HTML reduced, oversized answer cut, bad item counted, planted instruction stored inert, link stored and never requested, time to UTC, hash stable |
| US3 | `tests/contract/test_finnhub.py` | Recordings R11: items, duplicates, same headline twice, 403 `not_covered`, empty covered, 401, 429, malformed, Unix time to UTC |
| US1, US3, SC-002 (TF) | `tests/integration/test_feeds_store.py` | Insert once, second run adds 0 and changes 0, update, delete and truncate refused, check constraints, concurrent inserts, migration 0010 upgrades over slice 3 data and runs twice |
| US1, US3, US6 | `tests/integration/test_feeds_update.py` | Both use cases on replay transports: disabled, no key, no source, not served, `changed_upstream`, one provider failing beside another, 429 blocking the rest, gap reporting, healing on a later run, results hold no name, title or key |
| SC-008 (TF) | `tests/unit/test_http_transport.py` | The key and no cookie are never in a request recording, a log record, an exception or a `repr`; body cap sets `cut`; no redirect |
| REQ-021 | `tests/unit/test_settings.py`, `test_settings_loader.py`, `test_env_example.py` | Defaults, refusals, version 17 |
| REQ-001 | `tests/unit/test_feeds_port.py`, `lint-imports` | No provider word in `application`; unknown adapter is a start-up error |
| US7, REQ-023 | `tests/unit/test_smoke_script.py` | The script refuses without `--live` and skips Finnhub without a key |

## Open points

- **Yield.** Exact-name matching on exchange notices will match few real items. The measured yield goes into brd/05; an alias list or an issuer-level source is a later decision, not this slice.
- **Feed cap.** Whether the Nasdaq feeds cap by count or by time is not known; the gap rule is conservative (research R9) and the smoke check reports the window.
- **Slice 3 in the branch.** This branch does not hold slice 3's code. The tasks assume the maintainer syncs `main` first; if `EvidenceItem` or the store differ from what research read, the first task adapts to the code as built.
