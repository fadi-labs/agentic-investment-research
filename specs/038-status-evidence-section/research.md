# Research: News, Filings and Announcements in Status

## R1. One rule for "can this be fetched"

**Decision**: each of the three update use cases gets a public `standing(instrument)` that returns the source and, if nothing would be sent, the state and reason. `run()` uses it, and so does `status`.

**Rationale**: `.claude/rules/architecture.md` asks for one function per rule. A second copy would drift from what `import` does.

**Alternatives considered**: reading only the stored attempts, which would show yesterday's settings and nothing for an instrument added since.

## R2. Today's settings come first

**Decision**: a blocked standing wins over any stored attempt, including a stored "plan not covered". Where today's standing allows the fetch, a stored attempt whose reason came from a setting or listing of then (provider off, no contact, no key, no ticker, market not served, no filings, announcements or news source) is ignored.

**Rationale**: spec edge case "the row follows today's settings".

## R3. Which attempts make a row

**Decision**:

- News: `news:<id>`.
- Announcements: the instrument's `announcements:<id>` success and the provider's `announcements:<provider>:feed` attempt. A feed problem newer than the success is the row's state.
- Filings: the sections `match`, `filings` and `fundamentals` of the instrument. A `match` problem at least as new as the filings attempt wins, then a filings problem, then a fundamentals problem. The date is the filings section's last success.

**Rationale**: a failed match leaves the older section attempts in place, and a stored match is not recorded again.

## R4. History

**Decision**: one grouped query over `evidence_items`: count, oldest and newest `published_at` per instrument and kind, across sources.

**Alternatives considered**: loading items, which reads titles and texts for no use.

## R5. No new log event or field

**Decision**: only the existing `unexpected_error` on a failed section.

**Rationale**: a new field needs a settings version and nothing needs the counts.

## R6. Layout

**Decision**: one table per kind, without a kind column, in the terminal and in `status.md`.

**Rationale**: the maintainer's choice of 2026-12-25: narrower, and one kind can be scanned at once.

**Alternatives considered**: one flat table with a kind column, built first.

## R7. ETFs have no company filings

**Decision**: the filings standing blocks an instrument whose type is `etf`, before the source, contact or ticker checks. The source shows as none.

**Rationale**: the SEC company list leaves funds out, so the lookup only ever ends in "company not found".

**Alternatives considered**: changing only the `status` wording, which would disagree with `import`; guessing from the name, which the settings forbid.
