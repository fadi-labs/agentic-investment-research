# Data Model: News, Filings and Announcements in Status

No table or column changes. Nothing is written.

## New values

**Standing**: `source: str | None`, `blocked: (state, reason) | None`.

**Changed**: `FilingsInstrument` carries the instrument's type, and `FilingsReason` gains `fund` ("funds have no company filings"). A skipped instrument stores no attempt, as today, so no migration is needed.

**EvidenceState** (`domain/evidence_status.py`): `fetched`, `old`, `not_fetched`, `failed`, `never_fetched`, `off`, `not_covered`.

**ItemSummary**: `count: int` (1 or more), `oldest: date | None`, `newest: date | None`, both none only when no item has a publication time. Days in UTC.

**EvidenceRow**: `instrument_id`, `name`, `held`, `kind` (`EvidenceKind`), `source: str | None`, `state: EvidenceState`, `reason: str | None` (none exactly when `fetched`), `last_success: date | None`, `history: ItemSummary | None`.

**EvidenceStatus**: `rows: tuple[EvidenceRow, ...]`, `failed: bool`. Added to `StatusReport.evidence`.

## State rule, first match wins

| Condition | State |
| --- | --- |
| Standing: a fund (filings only), no source, or market not served | `not_covered` |
| Standing: provider off, no contact, no key | `off` |
| Standing: no ticker | `not_fetched` |
| Latest relevant attempt says plan not covered | `not_covered` |
| Latest relevant attempt failed | `failed` |
| Latest relevant attempt was not fetched | `not_fetched` |
| No last success | `never_fetched` |
| Last success more than `rules.max_lookback_days` days before today | `old` |
| Otherwise | `fetched` |

A stored attempt whose reason is one a standing gives (provider off, no contact, no key, no ticker, market not served, no source) is not a relevant attempt: it is ignored.

## Ports

`EvidenceStatusReader`: `attempts()` returns every `fetch_attempts` row of the subjects in research R3; `item_summaries()` returns an `ItemSummary` per instrument and kind.

## Order

Three tables: filings, announcements, news. In each, held instruments then watchlist, each by name then id.
