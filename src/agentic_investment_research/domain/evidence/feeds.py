"""Announcements and news: the pure rules and values (spec 025, data-model.md).

Plain values and pure functions. Nothing here reads the clock, a provider or a setting,
and nothing names a provider: its words are values that adapters give. No number here is
money, so there is no `Decimal`.
"""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum

from agentic_investment_research.domain.evidence.filings import (
    FeedReason,
    Language,
    MatchBasis,
    require_aware,
)
from agentic_investment_research.domain.market.market_data import Reason

__all__ = [
    "Coverage",
    "CoverageStatus",
    "FeedGap",
    "FeedItem",
    "FeedReason",
    "FeedWindow",
    "Language",
    "MatchReason",
    "NoticeMatch",
    "changed_upstream",
    "match_notice",
    "normalise_name",
]

_HASH = re.compile(r"[0-9a-f]{64}")  # not a setting: a SHA-256 in hex


class MatchReason(StrEnum):
    """Why a notice has no instrument. Counted, never stored."""

    NO_INSTRUMENT = "no_instrument"
    AMBIGUOUS_INSTRUMENT = "ambiguous_instrument"


class CoverageStatus(StrEnum):
    COVERED = "covered"
    NOT_COVERED = "not_covered"
    DISABLED = "disabled"
    NOT_FETCHED = "not_fetched"


_NOT_COVERED_REASONS = (FeedReason.MARKET_NOT_SERVED, FeedReason.PLAN_NOT_COVERED)
# The feed reasons that say why nothing was fetched, beside the Phase 2 reasons
_NOT_FETCHED_FEED_REASONS = (
    FeedReason.NO_TICKER,
    FeedReason.NO_ANNOUNCEMENTS_SOURCE,
    FeedReason.NO_NEWS_SOURCE,
)


@dataclass(frozen=True)
class Coverage:
    """Whether a provider serves an instrument. Never "none in period" (REQ-008)."""

    status: CoverageStatus
    reason: FeedReason | Reason | None = None

    def __post_init__(self) -> None:
        status, reason = self.status, self.reason
        if status is CoverageStatus.COVERED:
            if reason is not None:
                raise ValueError("covered has no reason")
        elif status is CoverageStatus.NOT_COVERED:
            if reason not in _NOT_COVERED_REASONS:
                raise ValueError(
                    "not_covered needs market_not_served or plan_not_covered"
                )
        elif status is CoverageStatus.DISABLED:
            if reason is not FeedReason.DISABLED:
                raise ValueError("disabled has the reason disabled")
        elif not (
            isinstance(reason, Reason) or reason in _NOT_FETCHED_FEED_REASONS  # noqa: PLR6201
        ):
            raise ValueError("not_fetched needs a reason that says why")


@dataclass(frozen=True, kw_only=True)
class FeedItem:
    """One item as an adapter read it, already limited, cleaned and hashed, before the
    instrument and the retrieval time are added."""

    provider_item_id: str
    title: str
    url: str
    published_at: datetime | None
    published_reason: FeedReason | None
    text: str | None
    truncated: bool | None
    original_size: int | None
    language: Language
    content_hash: str
    # Announcements only: the exchange entity, used for the market filter and never stored
    category_entity: str | None = None

    def __post_init__(self) -> None:
        if (self.published_at is None) != (self.published_reason is not None):
            raise ValueError("published_at is none exactly when it has a reason")
        if self.published_reason not in (None, FeedReason.NO_PUBLICATION_TIME):
            raise ValueError("published_reason must be no_publication_time")
        if self.published_at is not None:
            require_aware(self.published_at, "published_at")
        if (self.text is None) != (self.truncated is None) or (self.text is None) != (
            self.original_size is None
        ):
            raise ValueError(
                "a text has its cut flag and size, and no text has neither"
            )
        if not _HASH.fullmatch(self.content_hash):
            raise ValueError("content_hash must be 64 hex characters")


@dataclass(frozen=True, kw_only=True)
class NoticeMatch:
    """The one instrument of a notice and the basis, or why there is none."""

    instrument_id: int | None = None
    basis: MatchBasis | None = None
    reason: MatchReason | None = None

    def __post_init__(self) -> None:
        if self.instrument_id is not None:
            if self.basis is not MatchBasis.NAME_IN_TITLE or self.reason is not None:
                raise ValueError("a match has an instrument and a basis, no reason")
        elif self.basis is not None or self.reason is None:
            raise ValueError("no match has a reason and no basis")


@dataclass(frozen=True)
class FeedGap:
    """The part of a period that the source did not hold, both ends inclusive."""

    first: date
    last: date

    def __post_init__(self) -> None:
        if self.last < self.first:
            raise ValueError("a gap ends on or after its start")


@dataclass(frozen=True)
class FeedWindow:
    """The span of publication times that one answer holds, or none if no item had a
    time."""

    oldest: datetime | None
    newest: datetime | None

    def __post_init__(self) -> None:
        if (self.oldest is None) != (self.newest is None):
            raise ValueError("a window has both ends or none")
        if self.oldest is not None and self.newest is not None:
            require_aware(self.oldest, "oldest")
            require_aware(self.newest, "newest")
            if self.newest < self.oldest:
                raise ValueError("a window ends after it starts")


def feed_window(items: Iterable[FeedItem]) -> FeedWindow:
    """The span of publication times of the items, over all of them whatever their
    instrument. Items with no time give no window (research R9)."""
    times = [each.published_at for each in items if each.published_at is not None]
    if not times:
        return FeedWindow(None, None)
    return FeedWindow(min(times), max(times))


def feed_gap(first: date, last: date, window: FeedWindow) -> FeedGap | None:
    """The part of the period `[first, last]` that a feed did not hold, both ends
    inclusive, in UTC days.

    No window gives the whole period: a feed with nothing to show cannot tell "no
    announcements" from "no history". A feed does not say whether it was cut by count, so
    the day of its oldest item is counted as only partly covered. A feed that reaches back
    before the period start has no gap."""
    if window.oldest is None:
        return FeedGap(first, last)
    oldest = window.oldest.astimezone(UTC).date()
    if first > oldest:
        return None
    return FeedGap(first, min(oldest, last))


def history_gap(
    first: date, last: date, today: date, history_days: int
) -> FeedGap | None:
    """The part of the period that is older than the depth that the provider serves,
    `today - history_days` (research R9). None when the period starts inside the depth."""
    oldest = today - timedelta(days=history_days)
    if first >= oldest:
        return None
    return FeedGap(first, min(last, oldest - timedelta(days=1)))


def full_answer_gap(
    first: date, last: date, oldest_item: date | None, full: bool
) -> FeedGap | None:
    """The part of the period that a full answer did not reach. A source that stops at a
    fixed number of items gives the newest ones: when the answer is full, the days
    before its oldest item may hold more. No gap when the answer is not full."""
    if not full:
        return None
    if oldest_item is None:
        return FeedGap(first, last)
    if oldest_item <= first:
        return None
    return FeedGap(first, min(last, oldest_item - timedelta(days=1)))


def widest_gap(one: FeedGap | None, other: FeedGap | None) -> FeedGap | None:
    """Two gaps of one period, which both start at its start, as one: the longer."""
    if one is None or other is None:
        return one or other
    return one if one.last >= other.last else other


def finnhub_gap(
    first: date, last: date, today: date, history_days: int
) -> FeedGap | None:
    """`history_gap` for Finnhub (research R9): the part of the period older than `today -
    history_days`. The use case calls the provider-neutral name."""
    return history_gap(first, last, today, history_days)


def changed_upstream(stored_hash: str, new_hash: str) -> bool:
    """Whether a provider gave other content under an id that is stored (never stored
    again: a correction is a new item only when the provider gives it a new id)."""
    return stored_hash != new_hash


def normalise_name(text: str) -> str:
    """The form in which names are compared (research R3): Unicode NFKC, `casefold`,
    every character that is not a letter or a digit as one space, runs of spaces
    collapsed, the ends trimmed. So `A/S`, `a s` and `A S` are equal, and `Novo-Nordisk`
    and `Novo Nordisk`. Nothing else is folded: no legal form, no translation, no
    abbreviation."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    return " ".join("".join(char if char.isalnum() else " " for char in folded).split())


def match_notice(
    title: str, instruments: Iterable[tuple[int, str | None]]
) -> NoticeMatch:
    """The one instrument whose name is a whole run of whole words in the title, after
    `normalise_name` on both sides (research R3). One distinct instrument is a match
    with the basis `name_in_title`. None is `no_instrument`. More than one (two share
    classes with one name, or one name inside another) is `ambiguous_instrument`, and
    nothing is chosen. Never similarity, a partial word or a translation. An instrument
    with no name, or a name that normalises to nothing, never matches."""
    padded = f" {normalise_name(title)} "
    matched: set[int] = set()
    for instrument_id, name in instruments:
        words = normalise_name(name or "")
        if words and f" {words} " in padded:
            matched.add(instrument_id)
    if not matched:
        return NoticeMatch(reason=MatchReason.NO_INSTRUMENT)
    if len(matched) > 1:
        return NoticeMatch(reason=MatchReason.AMBIGUOUS_INSTRUMENT)
    return NoticeMatch(instrument_id=matched.pop(), basis=MatchBasis.NAME_IN_TITLE)
