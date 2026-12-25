"""Finnhub company news, as a news adapter (spec 025, `contracts/finnhub.md`).

A provider fact table and pure parsers. The adapter builds requests and parses answers; it
never sends, and the key is added by the transport, so it is in no request, record, log or
stored address. Every fact below is from Finnhub's published documentation and is
confirmed by the maintainer's smoke check before the adapter is turned on. Everything in
an answer is data: nothing in it is followed, requested or run, and the `related` symbols
never create an item for another instrument.
"""

import json
from datetime import UTC, date, datetime
from urllib.parse import urlsplit

from agentic_investment_research.application.evidence.feeds import (
    FeedInstrument,
    FeedLimits,
    FeedsDescriptor,
    ParsedNews,
    news_region_of,
)
from agentic_investment_research.application.settings.settings_models import (
    ProviderSettings,
)
from agentic_investment_research.application.transport import ProviderRequest, Response
from agentic_investment_research.domain.evidence.feeds import (
    Coverage,
    CoverageStatus,
    FeedItem,
    FeedReason,
    FeedWindow,
    Language,
)
from agentic_investment_research.domain.evidence.filings import in_period
from agentic_investment_research.domain.market.market_data import Reason
from agentic_investment_research.infrastructure.feeds.common import (
    canonical_hash,
    limited,
    plain,
)

NAME = "finnhub"
# Provider facts to confirm with the smoke check, not settings
REGIONS = frozenset(
    {"us"}
)  # not a setting: the free plan serves North America [confirm]
HISTORY_DAYS = 365  # not a setting: how far back an answer goes [confirm]
# not a setting: the most items one answer held in the live check of 2026-12-19, which
# gave the same 249 for 30 and for 400 days [confirm]
MAX_ITEMS = 249
_PATH = "/company-news"  # not a setting: where company news is
_LANGUAGE = Language.EN  # not a setting: Finnhub sends no language, its news is English
# HTTP statuses that this adapter reads as more than the Phase 2 reason
_UNAUTHORISED = 401  # not a setting: HTTP status code
_FORBIDDEN = 403  # not a setting: HTTP status code
_NOT_FOUND = 404  # not a setting: HTTP status code
_TOO_MANY = 429  # not a setting: HTTP status code
_OK_FIRST, _OK_LAST = 200, 299  # not a setting: HTTP status classes


class FinnhubNews:
    def __init__(self, settings: ProviderSettings) -> None:
        self._descriptor = FeedsDescriptor(
            name=NAME,
            regions=REGIONS,
            needs_key=True,
            rate_limit=settings.rate_limit,
            history_days=HISTORY_DAYS,
            max_items=MAX_ITEMS,
        )

    @property
    def descriptor(self) -> FeedsDescriptor:
        return self._descriptor

    def covers(self, instrument: FeedInstrument) -> Coverage | None:
        """None when the adapter can serve the instrument. A market that the plan does not
        serve comes before a missing ticker. Never sends."""
        if news_region_of(instrument.market) not in REGIONS:
            return Coverage(CoverageStatus.NOT_COVERED, FeedReason.MARKET_NOT_SERVED)
        if _symbol(instrument.ticker) is None:
            return Coverage(CoverageStatus.NOT_FETCHED, FeedReason.NO_TICKER)
        return None

    def news(
        self, instrument: FeedInstrument, first: date, last: date
    ) -> ProviderRequest:
        symbol = _symbol(instrument.ticker)
        if symbol is None:
            raise ValueError("an instrument without a ticker has no news request")
        return ProviderRequest(
            NAME,
            "GET",
            _PATH,
            {"symbol": symbol, "from": first.isoformat(), "to": last.isoformat()},
        )

    def parse_news(
        self, response: Response, first: date, last: date, limits: FeedLimits
    ) -> ParsedNews:
        if response.cut:
            # Never parsed: a part of a document is not a document
            return ParsedNews(reason=Reason.INVALID_RESPONSE)
        status = _status_reason(response.status)
        if status is not None:
            return ParsedNews(reason=status)
        try:
            body = json.loads(response.body)
        except ValueError:
            return ParsedNews(reason=Reason.INVALID_RESPONSE)
        if not isinstance(body, list):
            return ParsedNews(reason=Reason.INVALID_RESPONSE)
        every: list[FeedItem] = []
        seen: set[str] = set()
        malformed = 0
        for each in body:
            item = _item(each, limits)
            if item is None:
                malformed += 1
            elif item.provider_item_id not in seen:
                seen.add(item.provider_item_id)
                every.append(item)
        kept = tuple(
            item
            for item in every
            if item.published_at is None or in_period(item.published_at, first, last)
        )
        return ParsedNews(kept, malformed, _window(every))


def _symbol(ticker: str | None) -> str | None:
    symbol = (ticker or "").strip().upper()
    return symbol or None


def _status_reason(status: int) -> Reason | FeedReason | None:
    """The reason of a status that is not an answer, or none for one that is."""
    if _OK_FIRST <= status <= _OK_LAST:
        return None
    if status == _UNAUTHORISED:
        return Reason.UNAUTHORISED
    if status == _FORBIDDEN:
        return FeedReason.PLAN_NOT_COVERED
    if status == _TOO_MANY:
        return Reason.RATE_LIMIT
    if status == _NOT_FOUND:
        return Reason.NOT_FOUND
    return Reason.HTTP_ERROR


def _item(value: object, limits: FeedLimits) -> FeedItem | None:
    """One item, or none if it is malformed: not an object, no integer id, no headline or
    one over its limit, or an address that is not `https`."""
    if not isinstance(value, dict):
        return None
    item_id = value.get("id")
    headline = value.get("headline")
    url = value.get("url")
    if (
        not isinstance(item_id, int)
        or isinstance(item_id, bool)
        or not isinstance(headline, str)
        or not isinstance(url, str)
        or not _https(url)
    ):
        return None
    title = plain(headline)
    if not title or len(title) > limits.title_limit_chars:
        return None
    published = _published(value.get("datetime"))
    summary = value.get("summary")
    body = plain(summary) if isinstance(summary, str) else ""
    text, truncated, original = (
        limited(body, limits.text_limit_chars) if body else (None, None, None)
    )
    return FeedItem(
        provider_item_id=str(item_id),
        title=title,
        url=url,
        published_at=published,
        published_reason=None if published else FeedReason.NO_PUBLICATION_TIME,
        text=text,
        truncated=truncated,
        original_size=original,
        language=_LANGUAGE,
        content_hash=canonical_hash(value),
    )


def _https(address: str) -> bool:
    try:
        parts = urlsplit(address)
        return parts.scheme == "https" and bool(parts.hostname)
    except ValueError:
        return False


def _published(value: object) -> datetime | None:
    """Unix seconds as the time in UTC, or none for a value that is not a positive
    whole number or is out of range."""
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value, UTC)
    except (OverflowError, ValueError, OSError):
        return None


def _window(items: list[FeedItem]) -> FeedWindow:
    times = [each.published_at for each in items if each.published_at is not None]
    if not times:
        return FeedWindow(None, None)
    return FeedWindow(min(times), max(times))
