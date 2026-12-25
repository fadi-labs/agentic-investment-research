"""The Nasdaq Nordic notice feeds, as an announcements adapter (spec 025).

A provider fact table and pure parsers. The adapter builds requests and parses answers; it
never sends, knows no instrument and matches nothing. The feeds carry exchange notices
about companies, with a title, a link, a short description, a time and the exchange entity,
and no ISIN, ticker or issuer field (research R1). Everything in an answer is data:
nothing in it is followed, requested or run.
"""

import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, urlsplit

from agentic_investment_research.application.evidence.feeds import (
    FeedLimits,
    FeedRequest,
    FeedsDescriptor,
    ParsedFeed,
)
from agentic_investment_research.application.settings.settings_models import (
    ProviderSettings,
)
from agentic_investment_research.application.transport import ProviderRequest, Response
from agentic_investment_research.domain.evidence.feeds import (
    FeedItem,
    FeedReason,
    FeedWindow,
    Language,
    normalise_name,
)
from agentic_investment_research.domain.market.market_data import Reason
from agentic_investment_research.infrastructure.feeds.common import (
    canonical_hash,
    limited,
    plain,
)
from agentic_investment_research.infrastructure.feeds.safe_xml import InvalidFeed, parse

NAME = "nasdaq_nordic_rss"
# Provider facts, not settings: the feeds that are read, and the host of the pages
FEEDS = ("mainMarketNotices", "firstNorthNotices")  # not a setting: the feeds read
_PATH = "/news/rss/"  # not a setting: where the feeds are
LINK_HOST = "view.news.eu.nasdaq.com"  # not a setting: the host of a notice's own page
# The exchange entities of the served market, as `normalise_name` writes them
COPENHAGEN_ENTITIES = frozenset(
    {normalise_name("Nasdaq Copenhagen A/S")}  # not a setting: a provider fact
)
_ENTITY_DOMAIN = (
    "/company"  # not a setting: the category that names the exchange entity
)
_ID_PARAMETER = "id"  # not a setting: the query value of a notice's address
_LANGUAGES = {"da": Language.DA, "en": Language.EN}
_ID_MAX = 64  # not a setting: the longest item id, in characters
_HEX = frozenset("0123456789abcdefABCDEF")  # not a setting: the digits of an item id


class NasdaqNordicRss:
    def __init__(self, settings: ProviderSettings) -> None:
        self._descriptor = FeedsDescriptor(
            name=NAME,
            regions=frozenset({"dk"}),
            needs_key=False,
            rate_limit=settings.rate_limit,
            feeds=FEEDS,
            entities=COPENHAGEN_ENTITIES,
        )

    @property
    def descriptor(self) -> FeedsDescriptor:
        return self._descriptor

    def feeds(self) -> list[FeedRequest]:
        return [
            FeedRequest(feed, ProviderRequest(NAME, "GET", f"{_PATH}{feed}"))
            for feed in FEEDS
        ]

    def parse_feed(
        self, feed: str, response: Response, limits: FeedLimits
    ) -> ParsedFeed:
        if response.cut:
            # Never parsed: a part of a document is not a document
            return ParsedFeed(reason=Reason.INVALID_RESPONSE)
        try:
            root = parse(response.body)
        except InvalidFeed:
            return ParsedFeed(reason=Reason.INVALID_RESPONSE)
        channel = root.find("channel")
        if root.tag != "rss" or channel is None:
            return ParsedFeed(reason=Reason.INVALID_RESPONSE)
        language = _language(channel.findtext("language"))
        items: list[FeedItem] = []
        seen: set[str] = set()
        malformed = 0
        for element in channel.findall("item"):
            item = _item(element, language, limits)
            if item is None:
                malformed += 1
            elif item.provider_item_id not in seen:
                seen.add(item.provider_item_id)
                items.append(item)
        return ParsedFeed(tuple(items), malformed, _window(items))


def _language(value: str | None) -> Language:
    """The channel's language, as the feed gives it. Never detected from the text."""
    if value is None:
        return Language.UNKNOWN
    primary = value.strip().lower().split("-")[0]
    return _LANGUAGES.get(primary, Language.UNKNOWN)


def _item(
    element: ET.Element, language: Language, limits: FeedLimits
) -> FeedItem | None:
    """One item, or none if it is malformed: no title, a title over its limit, or no
    usable id."""
    raw_title = element.findtext("title")
    guid = (element.findtext("guid") or "").strip()
    item_id = _item_id(guid)
    title = plain(raw_title or "")
    if item_id is None or not title or len(title) > limits.title_limit_chars:
        return None
    link = (element.findtext("link") or "").strip()
    raw_description = element.findtext("description")
    description = plain(raw_description or "")
    raw_time = element.findtext("pubDate")
    published = _published(raw_time)
    categories = [
        [each.get("domain"), each.text] for each in element.findall("category")
    ]
    text, truncated, original = limited(
        f"{title}\n{description}" if description else title, limits.text_limit_chars
    )
    return FeedItem(
        provider_item_id=item_id,
        title=title,
        url=link if _on_host(link) else guid,
        published_at=published,
        published_reason=None if published else FeedReason.NO_PUBLICATION_TIME,
        text=text,
        truncated=truncated,
        original_size=original,
        language=language,
        content_hash=canonical_hash(
            {
                "title": raw_title,
                "link": element.findtext("link"),
                "description": raw_description,
                "categories": categories,
                "pubDate": raw_time,
                "guid": element.findtext("guid"),
            }
        ),
        category_entity=_entity(element),
    )


def _item_id(guid: str) -> str | None:
    """The `id` value of the notice's address: 1 to 64 hexadecimal characters."""
    try:
        values = parse_qs(urlsplit(guid).query).get(_ID_PARAMETER, [])
    except ValueError:
        return None
    if len(values) != 1:
        return None
    value = values[0]
    if not 1 <= len(value) <= _ID_MAX or not set(value) <= _HEX:
        return None
    return value


def _on_host(link: str) -> bool:
    """Whether the link is an `https` address on the host of the provider's pages. It is
    stored as text and never requested."""
    try:
        parts = urlsplit(link)
        return parts.scheme == "https" and parts.hostname == LINK_HOST
    except ValueError:
        return False


def _published(value: str | None) -> datetime | None:
    """The time in UTC, or none if it is missing, unreadable or has no time zone."""
    if not value or not value.strip():
        return None
    try:
        parsed = parsedate_to_datetime(value.strip())
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return parsed.astimezone(UTC)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None


def _entity(element: ET.Element) -> str | None:
    """The exchange entity of the notice, kept in memory for the market filter."""
    for category in element.findall("category"):
        if (category.get("domain") or "").rstrip("/").endswith(_ENTITY_DOMAIN):
            return plain(category.text or "") or None
    return None


def _window(items: list[FeedItem]) -> FeedWindow:
    times = [each.published_at for each in items if each.published_at is not None]
    if not times:
        return FeedWindow(None, None)
    return FeedWindow(min(times), max(times))
