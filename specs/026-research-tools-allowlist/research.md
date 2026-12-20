# Research: Research tools and data allowlist

## R1. Where the allowlist lives

**Decision**: `domain/allowlist.py`, plain Python, a nested mapping of field names to either a leaf marker or a child mapping (lists share their element's mapping). `allowed_for(narrowing)` returns a narrowed copy. `enforce` walks a payload and raises on the first path not in the mapping.
**Rationale**: brd/09 calls the allowlist a security control in code. It must be importable by tools and by slice 6's prompt builders without a layer problem, and it has no I/O. Raising (not dropping) makes an unexpected field fail a test rather than vanish.
**Alternatives**: a Pydantic model per tool with `extra="forbid"` (checks shape per tool, but there would be six lists, against REQ-013); dropping unknown fields silently (hides leaks); a denylist of sensitive names (cannot be complete).

## R2. Narrowing

**Decision**: `Narrowing` holds the four booleans of `privacy.share_with_models` as values; the domain never reads settings. `allowed_for` removes `purchase_price_per_share`, `unrealised_gain_pct`, `days_held` and `weights` leaves when false and never adds a leaf.
**Rationale**: matches brd/09 ("can only narrow"). A test over all 16 combinations shows the result is always a subset of the full tree.

## R3. Marked, escaped documents

**Decision**: each text is wrapped as `<untrusted_document kind=".." source_ref=".." published_at="..">` ... `</untrusted_document>`, with `&`, `<` and `>` escaped in the text, the title and every attribute. The wrapper is one function. Control characters other than newline and tab are removed.
**Rationale**: with every `<` escaped, no text can contain the closing marker, so it cannot end its document (REQ-007). It is deterministic and testable.
**Open**: the Azure documentation on Prompt Shields document attack detection should be read to confirm what the platform recognises as a document (a delimiter in the user turn, or a separate message part). I could not confirm it in this step. If it differs, `wrap_document` changes and nothing else does.
**Alternatives**: base64 text (guardrail cannot read it, defeats the purpose); a random per-call marker (not reproducible in tests, and escaping already suffices); spotlighting (non-goal).

## R4. Instrument argument

**Decision**: the only instrument argument is an ISIN, validated by its format and checked digit, resolved through the reader. No URL, ticker search or free text.
**Rationale**: ISIN is the stored key of the app (spec 010/011), is in the allowed identity fields, and cannot carry an address. An unknown ISIN is a tool error, never a lookup at a provider.

## R5. Reading evidence

**Decision**: a new `ResearchReader` port with a read-only Postgres implementation. It returns evidence items by instrument, kind and publication window, newest first, plus the latest attempt status for the subject of the kind.
**Rationale**: the existing stores have write-oriented ports (`filing_times`, `filing_ids`). A narrow read port keeps tools unable to call a write method, which a test can assert on the type.
**Alternatives**: reuse `FilingsStore` (carries add methods, breaks "no write path" by type).

## R6. Size limits

**Decision**: settings `research_tools.max_price_bars` (default 120, about six months of trading days; deliberately independent of `technicals.history_days`, because stored depth differs by market and provider, for example about 2 years for US instruments if the optional Massive adapter of slice 11 is added, and the limit is about result size, not history), `max_documents` (default 10), `max_fundamental_periods` (default 8, the newest periods per concept and period type, so two years of quarters), `max_document_chars` (default 4000), `max_period_days` (default 90). `days` arguments above the limit are a tool error naming the limit; a result over a limit is cut and says so.
**Rationale**: AC 8. The values keep a tool result small, and `get_technicals` already carries the trend, structure and zones, so the agent does not need every bar; they are settings so the maintainer can change them. Defaults are a judgement, to be tuned against slice 8's golden set.

## R7. Freshness

**Decision**: reuse `value_freshness` and `technicals`/`market` `max_age_days`. Filings, announcements and news are not "stale" by date; they carry `published_at` and the age is the agent's to judge. A fundamentals figure is marked with the filing's publication time.
**Rationale**: no new stale rule (spec assumption). Fresh/stale for evidence would be a business value without a source.

## R8. Errors

**Decision**: `ToolError {code, message, argument?}` with codes `invalid_arguments`, `unknown_tool`, `unknown_instrument`, `limit_exceeded`, `read_failed`, `blocked_by_allowlist`. The message names the argument and never echoes a value over 100 characters or any stored text.
**Rationale**: AC 6. A model can correct its next call from the message; logs stay free of data.
