"""Filings, company matches and reported fundamentals (spec 024, data-model.md).

Plain values and pure functions. Nothing here reads the clock, a provider or a setting,
and nothing names a provider: its words are values that adapters give. Figures are
`Decimal`, never `float`, and a figure that is not known is `Unavailable`, never zero.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum


class FilingsReason(StrEnum):
    """Why filings data is missing. Used beside the Phase 2 `Reason` and `FetchState`."""

    NO_CONTACT = "no_contact"
    NO_FILINGS_SOURCE = "no_filings_source"
    NO_TICKER = "no_ticker"
    FUND = "fund"  # funds have no company filings
    COMPANY_NOT_FOUND = "company_not_found"
    AMBIGUOUS_COMPANY = "ambiguous_company"
    TEXT_UNAVAILABLE = "text_unavailable"
    NOT_REPORTED = "not_reported"
    UNIT_MISMATCH = "unit_mismatch"
    NO_ACCEPTANCE_TIME = "no_acceptance_time"


class FeedReason(StrEnum):
    """Why announcements or news are missing (spec 025). Used beside the Phase 2 `Reason`
    and `FetchState`. Here, not in `feeds`, because `EvidenceItem` holds it and `feeds`
    imports this module."""

    NO_ANNOUNCEMENTS_SOURCE = "no_announcements_source"
    NO_NEWS_SOURCE = "no_news_source"
    NO_TICKER = "no_ticker"
    MARKET_NOT_SERVED = "market_not_served"
    PLAN_NOT_COVERED = "plan_not_covered"
    DISABLED = "disabled"
    NO_PUBLICATION_TIME = "no_publication_time"


class Language(StrEnum):
    """The language of an announcement or news item: the feed's own, or `unknown`.
    Never detected from text."""

    DA = "da"
    EN = "en"
    UNKNOWN = "unknown"


MATCH_REASONS = (
    FilingsReason.NO_TICKER,
    FilingsReason.COMPANY_NOT_FOUND,
    FilingsReason.AMBIGUOUS_COMPANY,
)


class MatchBasis(StrEnum):
    TICKER = "ticker"
    NAME_IN_TITLE = "name_in_title"  # spec 025: an announcement to an instrument


class Concept(StrEnum):
    """The fixed list of reported figures (REQ-011). Adding one is a spec change."""

    REVENUE = "revenue"
    NET_INCOME = "net_income"
    OPERATING_INCOME = "operating_income"
    DILUTED_EPS = "diluted_eps"
    TOTAL_ASSETS = "total_assets"
    TOTAL_LIABILITIES = "total_liabilities"
    STOCKHOLDERS_EQUITY = "stockholders_equity"
    OPERATING_CASH_FLOW = "operating_cash_flow"
    SHARES_OUTSTANDING = "shares_outstanding"


class PeriodType(StrEnum):
    ANNUAL = "annual"
    QUARTERLY = "quarterly"


def require_aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} has no timezone")


@dataclass(frozen=True, kw_only=True)
class CompanyMatch:
    """The link from an instrument to one company at a provider, with its basis; or the
    reason there is none."""

    instrument_id: int
    source: str
    company_id: str | None = None
    company_name: str | None = None
    basis: MatchBasis | None = None
    matched_at: datetime | None = None
    reason: FilingsReason | None = None
    # The ticker the instrument had when it was matched, as the app held it. A match made
    # for another ticker is made again; none (matches stored before this was kept) too
    ticker: str | None = None

    def __post_init__(self) -> None:
        found = self.company_id is not None
        if found:
            if (
                not self.company_id
                or self.company_name is None
                or self.basis is None
                or self.matched_at is None
                or self.reason is not None
            ):
                raise ValueError("a match needs a name, a basis and a time, no reason")
            require_aware(self.matched_at, "matched_at")
        elif self.reason not in MATCH_REASONS or any(
            (self.company_name, self.basis, self.matched_at)
        ):
            raise ValueError("no match needs one of the match reasons and no company")


@dataclass(frozen=True)
class Unavailable:
    """A figure that cannot be known, with why. Never a number with a flag."""

    reason: FilingsReason | None = None


@dataclass(frozen=True, kw_only=True)
class Fundamental:
    """One reported figure of a company for one reporting period (REQ-012)."""

    instrument_id: int
    source: str
    concept: Concept
    value: Decimal
    unit: str
    source_tag: str
    period_start: date | None  # none for an instant
    period_end: date
    period_type: PeriodType
    fiscal_year: int | None
    fiscal_period: str | None
    provider_item_id: str
    published_at: datetime | None
    published_reason: FilingsReason | None
    retrieved_at: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.value, Decimal) or not self.value.is_finite():
            raise ValueError("value must be a finite Decimal")
        require_aware(self.retrieved_at, "retrieved_at")
        if self.published_at is None:
            if self.published_reason is not FilingsReason.NO_ACCEPTANCE_TIME:
                raise ValueError("published_at may be none only with its reason")
        else:
            require_aware(self.published_at, "published_at")
            if self.published_reason is not None:
                raise ValueError("published_reason is set only without published_at")


_FILING = "filing"  # not a setting: the kind of evidence of a filing
_FEED_KINDS = ("announcement", "news")  # not a setting: the kinds of spec 025


@dataclass(frozen=True, kw_only=True)
class EvidenceItem:
    """The stored record of one filing, announcement or news item (data-model.md).

    A filing has a `filing_type` and no language; an announcement or news item has a
    language and no `filing_type`."""

    kind: str
    instrument_id: int
    source: str
    provider_item_id: str
    url: str
    title: str
    published_at: datetime | None
    published_reason: FilingsReason | FeedReason | None
    retrieved_at: datetime
    content_hash: str
    text: str | None
    text_reason: FilingsReason | None
    truncated: bool | None
    original_size: int | None
    filing_type: str | None = None
    language: Language | None = None

    def __post_init__(self) -> None:
        require_aware(self.retrieved_at, "retrieved_at")
        if self.kind == _FILING:
            if not self.filing_type or self.language is not None:
                raise ValueError("a filing has a filing_type and no language")
            expected: FilingsReason | FeedReason = FilingsReason.NO_ACCEPTANCE_TIME
        elif self.kind in _FEED_KINDS:
            if self.filing_type is not None or self.language is None:
                raise ValueError("a feed item has a language and no filing_type")
            expected = FeedReason.NO_PUBLICATION_TIME
        else:
            raise ValueError("kind must be filing, announcement or news")
        if (self.published_at is None) != (self.published_reason is not None):
            raise ValueError("published_at is none exactly when it has a reason")
        if self.published_reason is not None and self.published_reason is not expected:
            raise ValueError("published_reason does not fit the kind")
        if self.published_at is not None:
            require_aware(self.published_at, "published_at")
        if (self.text is None) != (self.text_reason is not None):
            raise ValueError("text is none exactly when it has a reason")
        if self.text is None and (
            self.truncated is not None or self.original_size is not None
        ):
            raise ValueError("an item without text has no size or cut flag")


type FundamentalValue = Fundamental | Unavailable

type FundamentalKey = tuple[Concept, PeriodType, date]


@dataclass(frozen=True, kw_only=True)
class Filing:
    """One filing as an adapter lists it, before it is stored."""

    provider_item_id: str
    filing_type: str
    url: str
    title: str
    published_at: datetime | None
    filing_date: date | None
    document_name: str | None


@dataclass(frozen=True)
class FilingText:
    """The main document: its text, cut at the limit, and the hash of what was received."""

    text: str | None
    truncated: bool | None
    original_size: int | None
    content_hash: str
    reason: FilingsReason | None = None


def cut_text(text: str, limit: int) -> tuple[str, bool, int]:
    """Cut at `limit` characters, which is always a character boundary. The text, whether
    it was cut, and its size before the cut."""
    if limit < 1:
        raise ValueError("limit must be 1 or more")
    original = len(text)
    return text[:limit], original > limit, original


def in_period(published_at: datetime, first: date, last: date) -> bool:
    """Whether the UTC day of the time is in the period, both ends inclusive."""
    require_aware(published_at, "published_at")
    return first <= published_at.astimezone(UTC).date() <= last


def fundamentals_as_of(
    rows: Iterable[Fundamental], as_of: datetime
) -> dict[FundamentalKey, Fundamental]:
    """Per concept, period type and period end, the row of the latest filing published at
    or before `as_of` (ADR-0013). A row with no publication time never counts. A tie on
    the time goes to the later retrieval."""
    require_aware(as_of, "as_of")
    found: dict[FundamentalKey, Fundamental] = {}
    for row in rows:
        if row.published_at is None or row.published_at > as_of:
            continue
        key = (row.concept, row.period_type, row.period_end)
        best = found.get(key)
        if best is None or _rank(row) > _rank(best):
            found[key] = row
    return found


def fundamental_value(
    rows: Iterable[Fundamental],
    recorded: FilingsReason | None,
    concept: Concept,
    period_type: PeriodType,
    period_end: date,
    as_of: datetime,
) -> FundamentalValue:
    """One figure as a read gives it: the row of the as-of read, or `Unavailable` with
    why (REQ-012). `rows` are every stored row of the concept of the company, whether
    or not it can be read as of the time, and `recorded` is the reason the last fetch
    gave for the concept, if it found no figure. Never a zero or an estimate."""
    mine = [row for row in rows if row.concept is concept]
    found = fundamentals_as_of(mine, as_of).get((concept, period_type, period_end))
    if found is not None:
        return found
    if any(
        row.period_type is period_type
        and row.period_end == period_end
        and row.published_at is None
        for row in mine
    ):
        return Unavailable(FilingsReason.NO_ACCEPTANCE_TIME)
    if recorded is not None:
        return Unavailable(recorded)
    if mine:
        return Unavailable(FilingsReason.NOT_REPORTED)
    return Unavailable()


def _rank(row: Fundamental) -> tuple[datetime, datetime]:
    assert row.published_at is not None
    return row.published_at, row.retrieved_at


def change(
    current: Decimal | Unavailable, earlier: Decimal | Unavailable
) -> Decimal | Unavailable:
    """The change from `earlier` to `current`, or the reason of an input that is not
    available."""
    for each in (current, earlier):
        if isinstance(each, Unavailable):
            return each
    assert isinstance(current, Decimal) and isinstance(earlier, Decimal)
    return current - earlier


def ratio(
    numerator: Decimal | Unavailable, denominator: Decimal | Unavailable
) -> Decimal | Unavailable:
    """The numerator over the denominator, unavailable when an input is or the
    denominator is zero."""
    for each in (numerator, denominator):
        if isinstance(each, Unavailable):
            return each
    assert isinstance(numerator, Decimal) and isinstance(denominator, Decimal)
    if denominator == 0:
        return Unavailable()
    return numerator / denominator


def clock_anomaly(published_at: datetime | None, retrieved_at: datetime) -> bool:
    """Whether the filing was retrieved before it was published. The result flags it;
    the record never does."""
    return published_at is not None and retrieved_at < published_at
