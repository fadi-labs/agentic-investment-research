# Data Model: Shared Update Step

No table or column changes. Migration `0012` widens the check on `fetch_attempts.subject` to allow `announcements:<instrument id>` (research R9).

## New values

**UpdatePeriod** (`domain/update.py`): `first: date`, `last: date`, `unchecked: FeedGap | None`. `last` is today in UTC; `first <= last`; `unchecked` ends the day before `first`.

**EvidenceSummary** (`application/evidence_update.py`): `filings`, `announcements`, `news` (the existing result types, or none), `failed: frozenset` of the kinds that stopped unexpectedly, and `nothing_to_fetch: bool`.

## Changed values

- `InstrumentSettings.ticker` and `ListedInstrument.ticker`: optional text, none by default (research R10). Benchmarks have none.
- `ImportSummary.evidence: EvidenceSummary | None`.
- `FilingsFetchResult`, `NewsResult`, `AnnouncementsProviderResult`: `period: UpdatePeriod | None`, none when nothing was due to be asked. For announcements it is the provider's period, from the earliest day any instrument needs.
- `AnnouncementsProviderResult`: its gaps are kept with the number of instruments each one applies to. A look-back gap is each instrument's own unchecked range, and instruments with the same dates are counted together. A gap in the feed's reach is cut to each instrument's own period, so an instrument already checked on those days is not counted. Ranges of one instrument that overlap or touch are joined.
- `FilingsConfig`: `max_lookback_days`.

## Ports

- `FilingsStore.last_success(source, section) -> Mapping[int, datetime]`, by instrument id.
- `FeedStore.last_success(kind, source) -> Mapping[int, datetime]`, `kind` being `news` or `announcements`.

## Attempt states

Unchanged: the last success moves on `fetched` and `unchanged`, and stays on `failed` and `not_fetched`.
