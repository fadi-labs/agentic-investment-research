# Data Model: Shared Update Step

No table or column changes.

## New values

**UpdatePeriod** (`domain/update.py`): `first: date`, `last: date`, `unchecked: FeedGap | None`. `last` is today in UTC; `first <= last`; `unchecked` ends the day before `first`.

**EvidenceSummary** (`application/evidence_update.py`): `filings`, `announcements`, `news` (the existing result types, or none), `failed: frozenset` of the kinds that stopped unexpectedly, and `nothing_to_fetch: bool`.

## Changed values

- `ImportSummary.evidence: EvidenceSummary | None`.
- `FilingsFetchResult`, `NewsResult`, `AnnouncementsProviderResult`: `period: UpdatePeriod | None`, none when nothing was due to be asked. For announcements it is the provider's period, with the longest unchecked range of its instruments.
- `FilingsConfig`: `max_lookback_days`.

## Ports

- `FilingsStore.last_success(source, section) -> Mapping[int, datetime]`, by instrument id.
- `FeedStore.last_success(kind, source) -> Mapping[int, datetime]`, `kind` being `news` or `announcements`.

## Attempt states

Unchanged: the last success moves on `fetched` and `unchanged`, and stays on `failed` and `not_fetched`.
