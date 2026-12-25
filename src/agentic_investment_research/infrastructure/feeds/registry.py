"""The announcements and news providers: what the app needs to know to reach each one.

A new adapter is a module here and an entry in `ANNOUNCEMENT_ADAPTERS` or
`NEWS_ADAPTERS`, after its name in `application/settings/settings_models.py` (spec 025,
`contracts/feeds-provider.md`).
"""

from collections.abc import Callable
from dataclasses import dataclass

from agentic_investment_research.application.evidence.feeds import (
    AnnouncementsProvider,
    NewsProvider,
)
from agentic_investment_research.application.settings.settings_models import (
    AnnouncementsProviderName,
    FeedProviderName,
    NewsProviderName,
    ProviderSettings,
)
from agentic_investment_research.infrastructure.feeds.finnhub import FinnhubNews
from agentic_investment_research.infrastructure.feeds.nasdaq_nordic_rss import (
    NasdaqNordicRss,
)


@dataclass(frozen=True)
class FeedProviderFacts:
    base_url: str
    key_parameter: (
        str | None
    )  # the query parameter that takes the key, if one is needed


# Provider facts, not settings: where each provider answers, and how it takes its key
FEED_PROVIDER_FACTS: dict[FeedProviderName, FeedProviderFacts] = {
    "nasdaq_nordic_rss": FeedProviderFacts(
        "https://api.news.eu.nasdaq.com",  # not a setting: the provider's address
        None,
    ),
    "finnhub": FeedProviderFacts(
        "https://finnhub.io/api/v1",  # not a setting: the provider's address
        "token",  # not a setting: how the provider takes its key
    ),
}


@dataclass(frozen=True)
class AnnouncementsAdapter:
    create: Callable[[ProviderSettings], AnnouncementsProvider]


# Provider facts, not settings
ANNOUNCEMENT_ADAPTERS: dict[AnnouncementsProviderName, AnnouncementsAdapter] = {
    "nasdaq_nordic_rss": AnnouncementsAdapter(NasdaqNordicRss),
}


@dataclass(frozen=True)
class NewsAdapter:
    create: Callable[[ProviderSettings], NewsProvider]


NEWS_ADAPTERS: dict[NewsProviderName, NewsAdapter] = {
    "finnhub": NewsAdapter(FinnhubNews),
}
