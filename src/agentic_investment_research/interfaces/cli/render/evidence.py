"""The filings, announcements and news block of `import` (spec 037, contracts/cli.md).

Counts, periods, provider names and reasons only: never a name, ticker, title, address
or key.
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import date

from agentic_investment_research.application.evidence.evidence_update import (
    EvidenceKind,
    EvidenceSummary,
)
from agentic_investment_research.application.evidence.feeds import (
    AnnouncementsResult,
    NewsResult,
)
from agentic_investment_research.application.evidence.filings import (
    AnyReason as FilingsAnyReason,
)
from agentic_investment_research.application.evidence.filings import (
    FilingsFetchResult,
    Section,
)
from agentic_investment_research.domain.evidence.feeds import (
    CoverageStatus,
    FeedGap,
    FeedReason,
)
from agentic_investment_research.domain.evidence.filings import FilingsReason
from agentic_investment_research.domain.evidence.update import UpdatePeriod
from agentic_investment_research.domain.market.market_data import FetchState, Reason
from agentic_investment_research.interfaces.cli import formatting as fmt

type _Skip = tuple[FetchState, FilingsAnyReason | FeedReason | Reason | None]
# Kind, provider and dates, with the instruments they were not checked for
type _Gaps = dict[tuple[EvidenceKind, str, date, date], int]

_DONE = (FetchState.FETCHED, FetchState.UNCHANGED)


def evidence_lines(summary: EvidenceSummary) -> list[str]:
    """One line per kind and provider, then the gaps."""
    if summary.nothing_to_fetch:
        return ["Filings, announcements and news: nothing to fetch."]
    lines: list[str] = []
    gaps: _Gaps = {}
    for kind in EvidenceKind:
        if kind in summary.failed:
            lines.append(f"{_title(kind)} could not be updated.")
        elif kind is EvidenceKind.FILINGS and summary.filings is not None:
            lines += _filings(summary.filings, gaps)
        elif kind is EvidenceKind.ANNOUNCEMENTS and summary.announcements:
            lines += _announcements(summary.announcements, gaps)
        elif kind is EvidenceKind.NEWS and summary.news is not None:
            lines += _news(summary.news, gaps)
    if gaps:
        lines.append("Not checked:")
        order = list(EvidenceKind)
        for (kind, provider, first, last), count in sorted(
            gaps.items(), key=lambda item: (order.index(item[0][0]), item[0][1:])
        ):
            lines.append(
                f"  {kind.value} ({fmt.text(provider)}): {first} to {last}, "
                f"{fmt.plural(count, 'instrument')}"
            )
    return lines


def _title(kind: EvidenceKind) -> str:
    return kind.value.capitalize()


def _line(
    kind: EvidenceKind,
    provider: str | None,
    periods: Iterable[UpdatePeriod | None],
    counts: Sequence[str],
) -> str:
    name = _title(kind)
    if provider is not None:
        name += f" ({fmt.text(provider)})"
    found = [each for each in periods if each is not None]
    parts = []
    if found:
        first = min(each.first for each in found)
        parts.append(f"{first} to {max(each.last for each in found)}.")
    parts.append(f"{'; '.join(counts) or 'nothing new'}.")
    return f"{name}: {' '.join(parts)}"


def _off(kind: EvidenceKind, provider: str) -> str:
    return f"{_title(kind)} ({fmt.text(provider)}): off (evidence.enabled_providers)."


def _stored(stored: int, unchanged: int) -> list[str]:
    """`12 stored, 4 already current`, without zeros."""
    parts = [
        f"{count} {word}"
        for count, word in ((stored, "stored"), (unchanged, "already current"))
        if count
    ]
    return [", ".join(parts)] if parts else []


def reason_words(reason: str) -> str:
    """A stored reason as `import` and `status` say it."""
    if reason == FilingsReason.FUND:
        return "funds have no company filings"
    return reason.replace("_", " ")


def _skips(found: Iterable[_Skip]) -> list[str]:
    """`1 not fetched (rate limit), 2 failed (timeout)`."""
    parts = []
    for (state, reason), count in Counter(found).items():
        word = "failed" if state is FetchState.FAILED else "not fetched"
        why = "" if reason is None else f" ({reason_words(reason.value)})"
        parts.append(f"{count} {word}{why}")
    return [", ".join(parts)] if parts else []


def _gap(
    gaps: _Gaps,
    kind: EvidenceKind,
    provider: str,
    gap: FeedGap | None,
    count: int = 1,
) -> None:
    if gap is not None:
        key = (kind, provider, gap.first, gap.last)
        gaps[key] = gaps.get(key, 0) + count


def _filings(results: Sequence[FilingsFetchResult], gaps: _Gaps) -> list[str]:
    kind = EvidenceKind.FILINGS
    lines = []
    for provider in dict.fromkeys(each.source for each in results):
        mine = [each for each in results if each.source == provider]
        filings = [each for each in mine if each.section is Section.FILINGS]
        figures = sum(
            each.stored for each in mine if each.section is Section.FUNDAMENTALS
        )
        counts = _stored(
            sum(each.stored for each in filings),
            sum(each.unchanged for each in filings),
        )
        if figures:
            counts.append(f"{figures} figures stored")
        # Once per instrument and reason, whatever the number of its sections
        skips = dict.fromkeys(
            (each.instrument_id, each.state, each.reason)
            for each in mine
            if each.state not in _DONE
        )
        counts += _skips((state, reason) for _, state, reason in skips)
        lines.append(_line(kind, provider, (each.period for each in mine), counts))
        if provider is None:
            continue
        # An instrument's two sections with one range are one instrument
        unchecked = {
            (each.instrument_id, each.period.unchecked)
            for each in mine
            if each.period is not None and each.period.unchecked is not None
        }
        for _, gap in unchecked:
            _gap(gaps, kind, provider, gap)
    return lines


def _announcements(result: AnnouncementsResult, gaps: _Gaps) -> list[str]:
    kind = EvidenceKind.ANNOUNCEMENTS
    lines = []
    for each in result.providers:
        if each.coverage.status is CoverageStatus.DISABLED:
            lines.append(_off(kind, each.provider))
            continue
        counts = _stored(each.stored, each.unchanged)
        counts += _skips(
            (feed.state, feed.reason) for feed in each.feeds if feed.state not in _DONE
        )
        lines.append(_line(kind, each.provider, (each.period,), counts))
        for gap, count in each.not_checked:
            _gap(gaps, kind, each.provider, gap, count)
    if result.skipped:
        counts = _skips((each.state, each.reason) for each in result.skipped)
        lines.append(_line(kind, None, (), counts))
    return lines


def _news(results: Sequence[NewsResult], gaps: _Gaps) -> list[str]:
    kind = EvidenceKind.NEWS
    lines = []
    for provider in dict.fromkeys(each.source for each in results):
        mine = [each for each in results if each.source == provider]
        if any(
            each.coverage is not None
            and each.coverage.status is CoverageStatus.DISABLED
            for each in mine
        ):
            lines.append(_off(kind, provider or ""))
            continue
        counts = _stored(
            sum(each.stored for each in mine), sum(each.unchanged for each in mine)
        )
        counts += _skips(
            (each.state, each.reason) for each in mine if each.state not in _DONE
        )
        lines.append(_line(kind, provider, (each.period for each in mine), counts))
        for each in mine:
            if provider is None or each.period is None:
                continue
            _gap(gaps, kind, provider, each.period.unchecked)
            _gap(gaps, kind, provider, each.gap)
    return lines
