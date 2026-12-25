"""The evidence part of the update step: filings, announcements and news of the held and
watchlist instruments (spec 037, research R5).

It reads no file and prints nothing. Benchmarks-only and sold instruments are left out.
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum

from agentic_investment_research.application.evidence.announcements_update import (
    AnnouncementsUpdate,
)
from agentic_investment_research.application.evidence.feeds import (
    AnnouncementsResult,
    FeedInstrument,
    NewsResult,
)
from agentic_investment_research.application.evidence.filings import (
    FilingsFetchResult,
    FilingsInstrument,
)
from agentic_investment_research.application.evidence.filings_update import (
    FilingsUpdate,
)
from agentic_investment_research.application.evidence.news_update import NewsUpdate
from agentic_investment_research.application.log_fields import Event
from agentic_investment_research.application.market.market_data import TargetInput
from agentic_investment_research.domain.evidence.update import update_order

_logger = logging.getLogger(__name__)
_UNEXPECTED_ERROR: Event = "unexpected_error"


class EvidenceKind(StrEnum):
    FILINGS = "filings"
    ANNOUNCEMENTS = "announcements"
    NEWS = "news"


@dataclass(frozen=True)
class EvidenceSummary:
    """The result of each kind, none when it did not run."""

    filings: tuple[FilingsFetchResult, ...] | None = None
    announcements: AnnouncementsResult | None = None
    news: tuple[NewsResult, ...] | None = None
    failed: frozenset[EvidenceKind] = frozenset()  # stopped unexpectedly
    nothing_to_fetch: bool = False  # no held or watchlist instrument


def evidence_instruments(targets: Sequence[TargetInput]) -> dict[int, TargetInput]:
    """The instruments whose evidence is fetched and shown: held or on the watchlist,
    each once, by id."""
    return {
        each.instrument_id: each for each in targets if each.held or each.on_watchlist
    }


def filing_instrument(each: TargetInput) -> FilingsInstrument:
    return FilingsInstrument(
        each.instrument_id, each.isin, each.mic, each.ticker, each.type
    )


def feed_instrument(each: TargetInput) -> FeedInstrument:
    return FeedInstrument(each.instrument_id, each.mic, each.ticker, each.name)


def update_evidence(
    targets: Callable[[], Sequence[TargetInput]],
    *,
    filings: FilingsUpdate,
    announcements: AnnouncementsUpdate,
    news: NewsUpdate,
) -> EvidenceSummary:
    """Fetch the filings, announcements and news of holdings and watchlist instruments,
    holdings first within each kind. Each kind has its own failure boundary: one that
    stops unexpectedly is marked failed, and the others still run."""
    failed: set[EvidenceKind] = set()
    try:
        selected = evidence_instruments(targets())
    except Exception as error:
        _log(error)
        return EvidenceSummary(failed=frozenset(EvidenceKind))
    if not selected:
        return EvidenceSummary(nothing_to_fetch=True)
    holdings = [key for key, each in selected.items() if each.held]
    watchlist = [key for key, each in selected.items() if not each.held]

    def filing_instruments() -> list[FilingsInstrument]:
        return [
            filing_instrument(selected[key])
            for key in update_order(holdings, watchlist, filings.last_success())
        ]

    def feed_instruments(order: Sequence[int]) -> list[FeedInstrument]:
        return [feed_instrument(selected[key]) for key in order]

    def guarded[T](kind: EvidenceKind, run: Callable[[], T]) -> T | None:
        try:
            return run()
        except Exception as error:
            failed.add(kind)
            _log(error)
            return None

    found_filings = guarded(
        EvidenceKind.FILINGS, lambda: filings.run(filing_instruments())
    )
    # One feed serves every instrument, so their order does not matter
    found_announcements = guarded(
        EvidenceKind.ANNOUNCEMENTS,
        lambda: announcements.run(feed_instruments(list(selected))),
    )
    found_news = guarded(
        EvidenceKind.NEWS,
        lambda: news.run(
            feed_instruments(update_order(holdings, watchlist, news.last_success()))
        ),
    )
    return EvidenceSummary(
        found_filings, found_announcements, found_news, frozenset(failed)
    )


def _log(error: Exception) -> None:
    """The formatter writes only the type and the place of the error."""
    _logger.error(_UNEXPECTED_ERROR, exc_info=error)
