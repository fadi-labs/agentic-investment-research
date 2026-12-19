# Research: Announcements and news

What the codebase does today was read on 2026-12-19 from `origin/main` (slice 3, spec 024, merged as #52): `application/filings.py`, `filings_update.py`, `market_requests.py`, `transport.py`, `infrastructure/market_data/http.py`, `infrastructure/filings/`, `infrastructure/database/evidence.py` and migrations 0008 and 0009. This branch does not hold slice 3 yet; the maintainer syncs it before implementation (the plan reads it, it does not merge it).

**Nasdaq facts (confirmed on 2026-12-19, structure only).** The four feeds on `https://subscribe.news.eu.nasdaq.com/rss` were fetched once each, without a key. The adapter's own sample answers are written to these shapes and made up. Nothing real is kept.

**Finnhub facts (from Finnhub's published API documentation, not yet run).** No key was available in this session, so every Finnhub fact is marked **[confirm]**. The maintainer's smoke check (US 7) settles each one before the slice is done.

## R1. The Nasdaq feeds carry exchange notices, not issuer announcements (decided by the maintainer 2026-12-19)

**Finding.** The page lists four feeds, all on `https://api.news.eu.nasdaq.com/news/rss/<name>`:

- `mainMarketNotices` and `firstNorthNotices`: exchange notices for Copenhagen, Stockholm, Helsinki and Iceland.
- `itNotices`: exchange and IT notices.
- `nasdaqNordicNews`: the exchange's own news releases (listings, reviews), 20 items covering about six weeks.

An item holds `title`, `link`, `description`, three `category` elements (domain ends in `market`, `company`, `category`), `pubDate` (RFC 822, GMT), `guid` and `dc:date`. The `link` and `guid` are the same address `https://view.news.eu.nasdaq.com/view?id=<hex>&lang=en&src=rss`. The channel has `language` (`en`). There is no ISIN, ticker or issuer field. The `company` category is the exchange entity (`Nasdaq Copenhagen A/S`, `Nasdaq Stockholm AB`) or `Derivatives`, never the issuer. The issuer appears only in the free-text title, for example "Lift of Suspension in <name> at XCSE". Each feed shows 20 items (main market: about two days; first north: hours). Answers are 16 to 17 KB, `Cache-Control: max-age=60`, the polling limit is 30 seconds, and the answer sets a cookie that the adapter ignores. No feed is language-split: `lang=da` appeared in no item.

**Decision (maintainer, 2026-12-19: "Notices only, exact name").** The adapter reads `mainMarketNotices` and `firstNorthNotices` only. It keeps an item when (1) its `company` category is a Copenhagen entity and (2) an instrument's name appears in the title under the one rule of R3. Everything else is counted and left out. The items stay evidence kind `announcement`; brd/05 states plainly that they are exchange notices about a company (suspensions, lifts, name changes, listings), not the company's own disclosures. `nasdaqNordicNews` and `itNotices` are not read: they name no Danish issuer.

**Consequence for the spec.** Three statements of spec 025 assumed more than the feed gives: an identifier match, a language pair, and a shared reference. The spec is amended (see "Spec amendments" in plan.md). Yield will be low; brd/05 records the measured yield, and a later slice may add an issuer-level source.

**Alternatives.** An issuer-level source (GlobeNewswire per-company feeds): outside the phase file and its non-goals, not approved. Switching the adapter off by default: done only if the terms check says so (R8).

## R2. Safe XML

**Decision.** `infrastructure/feeds/safe_xml.py` rejects any answer whose text contains `<!DOCTYPE` or `<!ENTITY` (case-insensitive), before parsing, as `invalid_response`. A feed needs neither. Then `xml.etree.ElementTree.fromstring` (standard library, no new dependency) parses the rest. With no document type there is no entity to declare, so there is no external entity and no expansion to limit. A processing instruction or an unknown built-in entity is a parse error, also `invalid_response`. Nothing is requested while parsing.

**Why reject instead of leave unresolved.** One rule, testable, and the real feed never has one. It decides the spec's open choice once for every feed.

**Size.** The transport stops reading at `evidence.feed_max_response_bytes` (R6). A cut answer is `invalid_response` and never parsed, so the parser never sees an unbounded body.

**Alternatives.** `defusedxml`: a new dependency for a rule this small; `lxml`: heavier and its own risk surface.

## R3. Matching a notice to an instrument (one rule, `domain/feeds.py`)

**Decision.** A function `match_notice(title, instruments)` over `(instrument_id, name)` pairs:

- **Normalise** both sides the same way: Unicode NFKC, `casefold`, every character that is not a letter or digit becomes one space, runs of spaces collapse, ends trimmed. So `A/S`, `a s` and `A S` are equal; `Novo Nordisk` and `Novo-Nordisk` are equal. Nothing else is folded: no legal-form removal, no translation, no abbreviation.
- **Match** when the normalised instrument name, as a whole run of whole tokens, appears in the normalised title (`" " + name + " "` is a substring of `" " + title + " "`). The basis is `name_in_title`.
- Instruments with no name, or a name that normalises to nothing, never match.
- Exactly one distinct instrument matched: that instrument. None: `no_instrument`. More than one distinct instrument (two share classes with one name, or one name inside another): `ambiguous_instrument`. Nothing is chosen between them.
- The same name for two listings of one company counts as more than one instrument.

**Known limits, recorded in brd/05.** The broker's name for an instrument often differs from the exchange's (`NOVO NORDISK B` against `Novo Nordisk A/S`), so many real notices will be `no_instrument`. That is the safe failure. A short name that is a whole-token prefix of another company's name could match a wrong company; the `company` category check (Copenhagen entity) and the ambiguity rule reduce it, and the contract tests include that case. An alias setting is out of scope.

**Why not a market code.** `at XCSE` is in some titles only; it is not used as a basis.

## R4. Item identity, time, text and hash (Nasdaq)

- **Provider item id**: the `id` query value of the `guid` (a hex string). No `guid`, or one with no `id`: the item is malformed.
- **Time**: `pubDate` parsed as RFC 822 with its zone, converted to UTC. `dc:date` is the cross-check, not a second source. A `pubDate` that does not parse: stored with `published_at` none and the reason `no_publication_time`, never the retrieval time (edge case). The feed always gives a zone; there is no zone-less case, so `no_time_zone` is dropped from the spec.
- **Title and text**: title and description reduced to plain text; text is `title`, a line break, `description`. The description of these feeds only repeats the category, so the text is short. The page behind the link is **not** requested in this slice: it is not needed for matching or for the notice's meaning, and not following links is the safest reading of REQ-013 (`link` stays stored text).
- **Hash**: SHA-256 of a canonical JSON of the item's raw fields (`title`, `link`, `description`, categories in order, `pubDate`, `guid`) before any cleaning. It is the hash "as received" for an item that is one piece of a document.
- **Language**: the channel's `language` (`en`), else `unknown`. Never detected.

## R5. Finnhub company news **[confirm]**

- **Request**: `GET https://finnhub.io/api/v1/company-news?symbol=<ticker>&from=<date>&to=<date>`; the key goes in the `token` query parameter, added by the transport like the price providers' keys, so it is never in a recording or a log (the transport already refuses to log addresses).
- **Answer**: a JSON array of `{category, datetime, headline, id, image, related, source, summary, url}`; `datetime` is Unix seconds, `id` an integer. Parsed with `Decimal`-free types (no number here is money); `id` read as text. Duplicate ids in one answer keep the first.
- **Coverage**: the free plan serves North American companies. Decision: `descriptor.regions = {"us"}`, and any market not in them is `not_covered` with `market_not_served` **without a request**. A 403 for a symbol (premium) is `not_covered` with `plan_not_covered`. An empty array for a covered symbol is `covered`, none in period. If the smoke check shows Copenhagen is served, `regions` gains `dk` and the market table gains the Finnhub symbol form (a one-line change, recorded in brd/05).
- **Depth**: documented as one year of history **[confirm]**. `descriptor.history_days = 365`; a period starting before today minus that is a gap for the older part.
- **Rate**: documented 60 a minute (30 a second hard cap) **[confirm]**; the setting stays 30 a minute (a cautious value already in `providers.yaml`). The smoke check reports; the maintainer decides.
- **Language**: `en`, a constant of the adapter (Finnhub sends no language field), documented. Not detected from text.
- **Symbol**: the instrument's `ticker`, upper-cased and trimmed; no ticker is `no_ticker`. No name search.
- **Same headline twice**: different ids are different items (spec US3-6).

## R6. Reuse the Phase 2 request path (REQ-017)

Same decision as spec 024 R1: adapters build `ProviderRequest`s and parse `Response`s; the use cases send through `send_with_retries`. Three small changes to shared code, all additive:

1. `ProviderRequest` gains `max_bytes: int | None = None` (`compare=False`). The real transport streams the body and stops at the cap; `Response` gains `cut: bool = False` (`compare=False`). A cut answer is `invalid_response` in the adapter, so it is neither retried nor parsed.
2. `HttpProviderTransport` learns the two new bases (`nasdaq_nordic_rss`: `https://api.news.eu.nasdaq.com`; `finnhub`: `https://finnhub.io/api/v1`) from `infrastructure/feeds/registry.py`, and Finnhub's key parameter (`token`) from the same table. It already follows no redirect.
3. A response from a host other than the configured base is refused; redirects are never followed (existing).

**Cookie.** The Nasdaq answer sets cookies. The transport keeps none (`httpx.Client` is created per transport with no persistence across providers; the adapter reads no header). A test asserts no `cookie` header is ever sent.

**Retry-After and 429.** As decided for slice 3: leave it; a 429 fills the window and ends `rate_limit`.

## R7. Storage (migration 0010; slice 3's rows are not touched)

`evidence_items` already allows the kinds `announcement` and `news`, a null `instrument_id`, and the key `(instrument_id, source, provider_item_id)`. What it lacks:

- A `language` column (`da`, `en`, `unknown`), null for filings.
- `published_reason` accepts only `no_acceptance_time`; it must accept `no_publication_time`.
- A check that an announcement or a news item has an instrument and a language, and no `filing_type`.
- `fetch_attempts.subject_form` and `reason_known` must accept the new subjects and reasons.

Migration 0010 adds the column and widens the three constraints; every statement can run twice. Append-only triggers are untouched. `FeedStore` is implemented in the same module as `PostgresFilingsStore` is today (`infrastructure/database/evidence.py`) as a second class sharing its connection helper: `add_item` (on conflict do nothing, returns whether added), `item_hashes(instrument_id, source)` (id to hash, for `changed_upstream`), `save_attempt` reused.

**Changed upstream.** A fetched item whose id is stored with another hash is counted `changed_upstream` and not stored. Nothing is updated.

## R8. Terms check and the enable setting (REQ-020, REQ-024)

`evidence.enabled_providers` is a list of adapter names, default `[]`. An adapter not in the list reports `disabled` and sends nothing. The default stays empty until the maintainer has read both providers' terms and written the outcome in brd/05; the last task then puts the names whose terms allow private, single-user storage and display into the default. If a provider's terms do not allow it, it stays out and brd/05 says why. Nothing here is enforced for "sending text to a model", because nothing in the slice calls a model: brd/05 records the answer and slice 5 reads it.

The Nasdaq terms are not yet read. Nasdaq Europe's RSS page states a 30-second polling limit and asks readers not to poll faster; the app's setting is 1 a minute, within it. The Finnhub terms and plan limits are read by the maintainer.

## R9. Gaps (REQ-016)

- **Feed window**: from the oldest `published_at` read to the newest, over all items of the feed (matched or not), in UTC. A feed does not tell whether it was cut by count, so the oldest item's day is counted as only partly covered.
- **Gap** (`domain.feeds.feed_gap`): for a period `[first, last]`, the days from `first` up to and including the oldest item's day, if `first` is on or before that day. No items at all: the whole period (spec US6-3). Never a gap when `first` is after the oldest item's day. Reported per provider, not per instrument, because the feed is shared.
- **Finnhub**: the window is the requested period cut at `history_days`; the gap is the part older than that.
- **Healing (US6-4)**: gaps are not stored. Each run computes its own from the answer in hand, so a later run that sees older items simply reports no gap, and stored items are untouched.

## R10. Plain text

`infrastructure/filings/plain_text.py` (`to_plain_text`) is the standard-library reducer slice 3 wrote. Both packages need it, and modules share code through public names only, so it moves to `infrastructure/plain_text.py` and slice 3's import is updated (one line, tests move with it). Behaviour is unchanged. It drops script and style content and comments, turns blocks into line breaks and unescapes entities; NUL is removed after.

## R11. Recordings (contract tests; one folder per scenario, as `docs/architecture/recordings.md` requires)

Under `tests/fixtures/synthetic/recordings/providers/nasdaq_nordic_rss/` and `finnhub/`, all made up (invented issuer names such as "Synthetic Dairy A/S"; no real company):

- Nasdaq: `notices-ok` (matched, unmatched, ambiguous, other-market and derivatives items), `notices-empty`, `notices-malformed` (not XML), `notices-bad-item` (one item without `guid`, one with bad `pubDate`), `notices-doctype` (external entity), `notices-expansion` (entity declarations), `notices-html` (markup and script in description), `notices-instruction` (planted instruction in a title), `notices-oversize` (cut answer), `notices-window-inside`, `notices-window-before`, `notices-rate-limited`, `notices-server-error`, `notices-redirect`.
- Finnhub: `news-ok`, `news-empty`, `news-duplicate-ids`, `news-same-headline`, `news-premium-403`, `news-malformed`, `news-unauthorised-401`, `news-rate-limited`, `news-html-summary`, `news-instruction`. The missing key needs no recording (nothing is sent).

All titles, links and text are invented; links use `example.test`-style hosts that the adapters' host checks refuse to follow.
