"""The filings, announcements and news of each held and watched instrument, from stored
data and today's settings (spec 038).

It reads and derives only: nothing is sent or written.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Protocol

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.evidence.evidence_update import (
    EvidenceKind,
    evidence_instruments,
    feed_instrument,
    filing_instrument,
)
from agentic_investment_research.application.evidence.feeds import FeedInstrument
from agentic_investment_research.application.evidence.filings import (
    FilingsInstrument,
    Section,
)
from agentic_investment_research.application.market.market_data import TargetInput
from agentic_investment_research.domain.evidence.evidence_status import (
    Attempt,
    EvidenceState,
    Standing,
    evidence_state,
    is_problem,
)
from agentic_investment_research.domain.market.market_data import FetchState


@dataclass(frozen=True)
class StoredAttempt:
    """The latest attempt of one subject and source, as stored."""

    subject: str
    source: str
    attempted_at: datetime
    state: FetchState
    reason: str | None = None
    retrieved_at: datetime | None = None  # of the last answered fetch


@dataclass(frozen=True)
class ItemSummary:
    """The stored items of one instrument and kind. The days are in UTC, and both are
    none only when no item has a publication time."""

    count: int
    oldest: date | None = None
    newest: date | None = None


class EvidenceStatusReader(Protocol):
    def attempts(self) -> Sequence[StoredAttempt]:
        """Every attempt of filings, announcements and news, of every source."""
        ...

    def item_summaries(self) -> Mapping[tuple[int, EvidenceKind], ItemSummary]:
        """The stored items by instrument and kind, across sources."""
        ...


@dataclass(frozen=True)
class EvidenceSources:
    """The stored data and, for each kind, what today's settings allow."""

    reader: EvidenceStatusReader
    filings: Callable[[FilingsInstrument], Standing]
    announcements: Callable[[FeedInstrument], Standing]
    news: Callable[[FeedInstrument], Standing]


@dataclass(frozen=True)
class EvidenceRow:
    """One instrument and kind. Derived when shown, never stored."""

    instrument_id: int
    name: str  # the ISIN where the instrument has no name
    held: bool
    kind: EvidenceKind
    source: str | None
    state: EvidenceState
    reason: str | None  # none exactly when `fetched`
    last_success: date | None
    history: ItemSummary | None = None


@dataclass(frozen=True)
class EvidenceStatus:
    """The section of `status`: the rows of each kind together, and in each kind
    holdings first, then the watchlist."""

    rows: tuple[EvidenceRow, ...]
    failed: bool = False


type _Attempts = Mapping[tuple[str, str], StoredAttempt]  # by subject and source
# The attempt that decides the state, and the time of the last successful fetch
type _Found = tuple[StoredAttempt | None, datetime | None]


def evidence_status(
    sources: EvidenceSources,
    targets: Sequence[TargetInput],
    clock: Clock,
    max_age_days: int,
) -> EvidenceStatus:
    """A row per held or watched instrument and kind, by kind: in each, holdings first,
    each group by name. `max_age_days` is `rules.max_lookback_days`."""
    today = clock.now().astimezone(UTC).date()
    histories = sources.reader.item_summaries()
    attempts = {(each.subject, each.source): each for each in sources.reader.attempts()}
    instruments = sorted(
        evidence_instruments(targets).values(),
        key=lambda each: (
            not each.held,
            (each.name or each.isin).casefold(),
            each.instrument_id,
        ),
    )
    rows: list[EvidenceRow] = []
    for target in instruments:
        key = target.instrument_id
        standings = {
            EvidenceKind.FILINGS: sources.filings(filing_instrument(target)),
            EvidenceKind.ANNOUNCEMENTS: sources.announcements(feed_instrument(target)),
            EvidenceKind.NEWS: sources.news(feed_instrument(target)),
        }
        for kind, standing in standings.items():
            attempt, success = _found(attempts, kind, key, standing.source)
            last = None if success is None else success.astimezone(UTC).date()
            state, reason = evidence_state(
                standing,
                None if attempt is None else _said(attempt),
                last,
                today,
                max_age_days,
            )
            rows.append(
                EvidenceRow(
                    instrument_id=key,
                    name=target.name or target.isin,
                    held=target.held,
                    kind=kind,
                    source=standing.source,
                    state=state,
                    reason=reason,
                    last_success=last,
                    history=histories.get((key, kind)),
                )
            )
    # The sort is stable, so each kind keeps the order of the instruments
    order = list(EvidenceKind)
    return EvidenceStatus(tuple(sorted(rows, key=lambda row: order.index(row.kind))))


def _said(attempt: StoredAttempt) -> Attempt:
    return Attempt(attempt.state, attempt.reason)


def _problem(attempt: StoredAttempt | None) -> bool:
    return attempt is not None and is_problem(_said(attempt))


def _found(
    attempts: _Attempts, kind: EvidenceKind, key: int, source: str | None
) -> _Found:
    """The relevant attempt and last success of one instrument and kind, of today's
    source only (research R3)."""
    if source is None:
        return None, None
    if kind is EvidenceKind.FILINGS:
        return _filings(attempts, key, source)
    own = attempts.get((f"{kind.value}:{key}", source))
    success = None if own is None else own.retrieved_at
    if kind is EvidenceKind.NEWS:
        return own, success
    # One feed serves every instrument: its problem counts when it is the newer
    feed = attempts.get((f"{kind.value}:{source}:feed", source))
    if feed is None or (success is not None and feed.attempted_at <= success):
        return None, success
    return feed, success


def _filings(attempts: _Attempts, key: int, source: str) -> _Found:
    match, filings, figures = (
        attempts.get((f"{EvidenceKind.FILINGS.value}:{key}:{each.value}", source))
        for each in (Section.MATCH, Section.FILINGS, Section.FUNDAMENTALS)
    )
    success = None if filings is None else filings.retrieved_at
    # A failed match leaves the older attempts of the other sections in place
    if _problem(match):
        assert match is not None
        if filings is None or match.attempted_at >= filings.attempted_at:
            return match, success
    return next((each for each in (filings, figures) if _problem(each)), None), success
