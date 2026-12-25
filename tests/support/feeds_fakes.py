"""In-memory fakes of the announcements and news ports, shared by the unit tests (spec 025).

They keep what they were asked. Nothing here sleeps or reads the network.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

import httpx
from pydantic import SecretStr

from agentic_investment_research.application.evidence.announcements_update import (
    AnnouncementsUpdate,
)
from agentic_investment_research.application.evidence.feeds import (
    AnnouncementsProvider,
    FeedAttempt,
    FeedConfig,
    FeedInstrument,
    FeedLimits,
    FeedRequest,
    FeedsDescriptor,
    NewsProvider,
    ParsedFeed,
    ParsedNews,
)
from agentic_investment_research.application.evidence.news_update import NewsUpdate
from agentic_investment_research.application.market.market_data import ProviderRules
from agentic_investment_research.application.settings.settings_models import (
    ProviderSettings,
    ProvidersSettings,
    RateLimit,
)
from agentic_investment_research.application.transport import ProviderRequest, Response
from agentic_investment_research.domain.evidence.feeds import (
    Coverage,
    FeedItem,
    FeedReason,
    Language,
    normalise_name,
)
from agentic_investment_research.domain.evidence.filings import EvidenceItem
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.market_data.http import (
    HttpProviderTransport,
)
from agentic_investment_research.infrastructure.replay import ReplayProviderTransport
from tests.support.market_data_fakes import FakeBudget, RecordingSleeper


class FakeFeedStore:
    """A `FeedStore` in memory, with the key of the real one."""

    def __init__(self) -> None:
        self.items: dict[tuple[int, str, str], EvidenceItem] = {}
        self.attempts: list[FeedAttempt] = []

    def add_item(self, item: EvidenceItem) -> bool:
        key = (item.instrument_id, item.source, item.provider_item_id)
        if key in self.items:
            return False
        self.items[key] = item
        return True

    def item_hashes(self, instrument_id: int, source: str) -> Mapping[str, str]:
        return {
            key[2]: item.content_hash
            for key, item in self.items.items()
            if key[:2] == (instrument_id, source)
        }

    def save_attempt(self, attempt: FeedAttempt) -> None:
        self.attempts.append(attempt)

    def last_success(self, kind: str, source: str) -> Mapping[int, datetime]:
        found: dict[int, datetime] = {}
        for attempt in self.attempts:
            subject_kind, _, number = attempt.subject.partition(":")
            if (
                subject_kind == kind
                and number.isdigit()
                and attempt.source == source
                and attempt.retrieved_at is not None
            ):
                found[int(number)] = attempt.retrieved_at
        return found

    def latest_attempt(self, subject: str) -> FeedAttempt | None:
        found = [a for a in self.attempts if a.subject == subject]
        return found[-1] if found else None


class FakeAnnouncementsProvider:
    """A provider with no source: it answers what it is told. For the rules of the use
    case that do not depend on an adapter."""

    def __init__(
        self,
        *,
        name: str = "fake_announcements",
        regions: frozenset[str] = frozenset({"dk"}),
        feeds: tuple[str, ...] = ("main",),
        entities: frozenset[str] = frozenset({normalise_name("Fake Exchange A/S")}),
    ) -> None:
        self._descriptor = FeedsDescriptor(
            name=name,
            regions=regions,
            needs_key=False,
            rate_limit=RateLimit(requests=100, per="second"),
            feeds=feeds,
            entities=entities,
        )
        self.parsed: dict[str, ParsedFeed] = {feed: ParsedFeed() for feed in feeds}

    @property
    def descriptor(self) -> FeedsDescriptor:
        return self._descriptor

    def feeds(self) -> Sequence[FeedRequest]:
        return [
            FeedRequest(feed, ProviderRequest(self._descriptor.name, "GET", f"/{feed}"))
            for feed in self._descriptor.feeds
        ]

    def parse_feed(
        self, feed: str, response: Response, limits: FeedLimits
    ) -> ParsedFeed:
        return self.parsed[feed]


class FakeNewsProvider:
    def __init__(
        self,
        *,
        name: str = "fake_news",
        regions: frozenset[str] = frozenset({"us"}),
        needs_key: bool = True,
        history_days: int | None = 365,
        max_items: int | None = None,
    ) -> None:
        self._descriptor = FeedsDescriptor(
            name=name,
            regions=regions,
            needs_key=needs_key,
            rate_limit=RateLimit(requests=100, per="second"),
            history_days=history_days,
            max_items=max_items,
        )
        self.coverage: Coverage | None = None
        self.parsed = ParsedNews()

    @property
    def descriptor(self) -> FeedsDescriptor:
        return self._descriptor

    def covers(self, instrument: FeedInstrument) -> Coverage | None:
        return self.coverage

    def news(
        self, instrument: FeedInstrument, first: date, last: date
    ) -> ProviderRequest:
        return ProviderRequest(self._descriptor.name, "GET", f"/news/{instrument.id}")

    def parse_news(
        self, response: Response, first: date, last: date, limits: FeedLimits
    ) -> ParsedNews:
        return self.parsed


# A use case over a fake or recorded transport, with the fakes of the rest

NOW = datetime(2026, 12, 18, 8, 0, tzinfo=UTC)
ENTITY = "Fake Exchange A/S"


def feed_item(
    item_id: str,
    title: str,
    published: datetime | None = datetime(2026, 12, 17, 7, 30, tzinfo=UTC),
    *,
    entity: str | None = ENTITY,
    text: str | None = None,
    content_hash: str | None = None,
    language: Language = Language.EN,
) -> FeedItem:
    body = title if text is None else text
    return FeedItem(
        provider_item_id=item_id,
        title=title,
        url=f"https://view.example.test/view?id={item_id}",
        published_at=published,
        published_reason=None if published else FeedReason.NO_PUBLICATION_TIME,
        text=body,
        truncated=False,
        original_size=len(body),
        language=language,
        content_hash=content_hash or (item_id.encode().hex() + "0" * 64)[:64],
        category_entity=entity,
    )


class FakeTransport:
    """A transport that answers every request with one response, or as told."""

    def __init__(self, answer: Response | Exception | None = None) -> None:
        self.answer: Response | Exception = answer or Response(200, {}, "")
        self.answers: dict[str, list[Response | Exception]] = {}
        self.sent: list[ProviderRequest] = []

    def send(self, request: ProviderRequest) -> Response:
        self.sent.append(request)
        queue = self.answers.get(request.path)
        answer = queue.pop(0) if queue else self.answer
        if isinstance(answer, Exception):
            raise answer
        return answer

    @property
    def received(self) -> tuple[ProviderRequest, ...]:
        return tuple(self.sent)


def feed_config(
    *,
    announcements: str = "fake_announcements",
    news: str = "fake_news",
    enabled: Iterable[str] | None = None,
    has_key: bool = True,
    max_retries: int = 3,
    rate_limit: RateLimit | None = None,
    text_limit_chars: int = 200000,
    title_limit_chars: int = 300,
    max_response_bytes: int = 1048576,
    lookback_days: int = 14,
) -> FeedConfig:
    names = {announcements, news}
    return FeedConfig(
        announcements={"dk": announcements},
        news=news,
        rules={
            name: ProviderRules(
                rate_limit=rate_limit or RateLimit(requests=1000, per="day"),
                timeout_seconds=15,
                max_retries=max_retries,
                has_key=has_key or name != news,
            )
            for name in names
        },
        enabled=frozenset(names if enabled is None else enabled),
        limits=FeedLimits(text_limit_chars, title_limit_chars, max_response_bytes),
        lookback_days=lookback_days,
    )


@dataclass
class BuiltAnnouncements:
    update: AnnouncementsUpdate
    store: Any
    transport: Any
    budget: FakeBudget
    sleeper: RecordingSleeper
    clock: FrozenClock


def build_announcements(
    transport: Any = None,
    *,
    store: Any = None,
    providers: Mapping[str, AnnouncementsProvider] | None = None,
    config: FeedConfig | None = None,
    clock: FrozenClock | None = None,
    **options: Any,
) -> BuiltAnnouncements:
    """An `AnnouncementsUpdate` over the transport and the fakes."""
    clock = clock or FrozenClock(NOW)
    sleeper = RecordingSleeper(clock)
    store = store or FakeFeedStore()
    budget = FakeBudget()
    transport = transport or FakeTransport()
    update = AnnouncementsUpdate(
        store=store,
        transport=transport,
        budget=budget,
        sleeper=sleeper,
        clock=clock,
        config=config or feed_config(**options),
        providers=(
            {"fake_announcements": FakeAnnouncementsProvider()}
            if providers is None
            else providers
        ),
    )
    return BuiltAnnouncements(update, store, transport, budget, sleeper, clock)


@dataclass
class BuiltNews:
    update: NewsUpdate
    store: Any
    transport: Any
    budget: FakeBudget
    sleeper: RecordingSleeper
    clock: FrozenClock


def build_news(
    transport: Any = None,
    *,
    store: Any = None,
    providers: Mapping[str, NewsProvider] | None = None,
    config: FeedConfig | None = None,
    clock: FrozenClock | None = None,
    **options: Any,
) -> BuiltNews:
    """A `NewsUpdate` over the transport and the fakes."""
    clock = clock or FrozenClock(NOW)
    sleeper = RecordingSleeper(clock)
    store = store or FakeFeedStore()
    budget = FakeBudget()
    transport = transport or FakeTransport()
    update = NewsUpdate(
        store=store,
        transport=transport,
        budget=budget,
        sleeper=sleeper,
        clock=clock,
        config=config or feed_config(**options),
        providers=(
            {"fake_news": FakeNewsProvider()} if providers is None else providers
        ),
    )
    return BuiltNews(update, store, transport, budget, sleeper, clock)


class FeedsOverTheWire:
    """The real `HttpProviderTransport` over an `httpx` mock that answers from a replay.

    Each request is kept as the library saw it, so that a test can show where a key is
    sent and that it is nowhere else. The key is removed before the replay is asked,
    because a recording never holds one."""

    _PROVIDERS = {
        "finnhub.io": ("finnhub", "/api/v1"),
        "api.news.eu.nasdaq.com": ("nasdaq_nordic_rss", ""),
    }

    def __init__(self, replay: ReplayProviderTransport, key: str | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self._replay = replay
        each = ProviderSettings(
            rate_limit=RateLimit(requests=1000, per="day"),
            timeout_seconds=15,
            max_retries=3,
        )
        providers = ProvidersSettings.model_construct(
            finnhub=each,
            nasdaq_nordic_rss=each,
            finnhub_api_key=None if key is None else SecretStr(key),
        )
        self.transport = HttpProviderTransport(
            providers, httpx.MockTransport(self._answer)
        )

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        provider, prefix = self._PROVIDERS[request.url.host]
        parameters = {
            name: value for name, value in request.url.params.items() if name != "token"
        }
        answer = self._replay.send(
            ProviderRequest(
                provider, "GET", request.url.path.removeprefix(prefix), parameters
            )
        )
        return httpx.Response(
            answer.status, headers=dict(answer.headers), content=answer.body.encode()
        )

    def send(self, request: ProviderRequest) -> Response:
        return self.transport.send(request)

    @property
    def received(self) -> tuple[ProviderRequest, ...]:
        return self._replay.received
