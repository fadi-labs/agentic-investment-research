"""Announcements and news: the ports of the two providers, their values and the store
(spec 025).

Market-neutral: nothing here names a provider, a feed field or an identifier format.
Like a price or filings adapter, an announcements or news adapter builds requests and
parses responses and never sends. The use cases send them through `send_with_retries`,
the one retry, rate-limit and failure mechanism of the providers, with the helpers below.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Protocol

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.evidence.filings import region_of
from agentic_investment_research.application.market.market_data import (
    ProviderRules,
    RequestBudget,
    Sleeper,
    key_is_set,
)
from agentic_investment_research.application.market.market_requests import (
    RequestObserver,
    SendResult,
    send_with_retries,
)
from agentic_investment_research.application.settings.settings_models import (
    RateLimit,
    Settings,
)
from agentic_investment_research.application.transport import (
    ProviderRequest,
    ProviderTransport,
    Response,
)
from agentic_investment_research.domain.evidence.feeds import (
    Coverage,
    FeedGap,
    FeedItem,
    FeedReason,
    FeedWindow,
)
from agentic_investment_research.domain.evidence.filings import (
    EvidenceItem,
    FilingsReason,
)
from agentic_investment_research.domain.evidence.update import UpdatePeriod
from agentic_investment_research.domain.market.market_data import FetchState, Reason

# The region of each market for announcements, once. A provider serves one or more
# regions, chosen by the `announcements` key of `providers.yaml`. Another market has no
# announcements provider. News uses the region table of filings (`region_of`), so the set
# of US markets is still listed once
ANNOUNCEMENT_REGIONS: Mapping[str, str] = {
    "XCSE": "dk",  # not a setting: the region of a market
}

type AnyReason = Reason | FeedReason


def announcement_region_of(market: str) -> str | None:
    return ANNOUNCEMENT_REGIONS.get(market)


def news_region_of(market: str) -> str | None:
    return region_of(market)


@dataclass(frozen=True)
class FeedsDescriptor:
    """What an adapter declares about itself (REQ-001)."""

    name: str  # as in `providers.yaml`
    regions: frozenset[str]
    needs_key: bool
    rate_limit: RateLimit
    history_days: int | None = None  # how far back the source answers, if it says
    # The most items one answer holds, if it says. An answer of that many is taken as
    # cut: the oldest items may be missing, and the period before them is a gap
    max_items: int | None = None
    feeds: tuple[str, ...] = ()  # the names of the feeds it reads, for announcements
    # The exchange entities, as `normalise_name` writes them, whose items belong to the
    # market that the provider serves. An item of another entity is counted
    # `other_market`. Empty: no filter
    entities: frozenset[str] = frozenset()


@dataclass(frozen=True)
class FeedInstrument:
    """What an adapter or a use case may know of an instrument: a public listing name
    and identifiers, never a quantity, a value or an account. The name is used in memory
    for matching and is never sent, logged or put in a result."""

    id: int
    market: str
    ticker: str | None
    name: str | None


@dataclass(frozen=True)
class FeedLimits:
    """The size limits of the settings, as values."""

    text_limit_chars: int
    title_limit_chars: int
    max_response_bytes: int


@dataclass(frozen=True)
class FeedRequest:
    """One feed an announcements provider reads: a name that the result shows, and the
    request."""

    feed: str
    request: ProviderRequest


@dataclass(frozen=True)
class ParsedFeed:
    """What an announcements feed held: the well-formed items (every one, in the period
    or not), the count of the others, and the window of all of them."""

    items: tuple[FeedItem, ...] = ()
    malformed: int = 0
    window: FeedWindow = field(default_factory=lambda: FeedWindow(None, None))
    reason: AnyReason | None = (
        None  # `invalid_response` for an unreadable or cut answer
    )


@dataclass(frozen=True)
class ParsedNews:
    """The news of one instrument for a period: the items of the period, the count of
    the malformed ones, and the window of the answer."""

    items: tuple[FeedItem, ...] = ()
    malformed: int = 0
    window: FeedWindow = field(default_factory=lambda: FeedWindow(None, None))
    reason: AnyReason | None = None  # for example `unauthorised`, `plan_not_covered`


class AnnouncementsProvider(Protocol):
    @property
    def descriptor(self) -> FeedsDescriptor: ...

    def feeds(self) -> Sequence[FeedRequest]:
        """One request per feed the provider reads. Feeds are shared by all instruments."""
        ...

    def parse_feed(
        self, feed: str, response: Response, limits: FeedLimits
    ) -> ParsedFeed: ...


class NewsProvider(Protocol):
    @property
    def descriptor(self) -> FeedsDescriptor: ...

    def covers(self, instrument: FeedInstrument) -> Coverage | None:
        """None when the adapter can serve the instrument, else the coverage to report.
        Never sends."""
        ...

    def news(
        self, instrument: FeedInstrument, first: date, last: date
    ) -> ProviderRequest: ...

    def parse_news(
        self, response: Response, first: date, last: date, limits: FeedLimits
    ) -> ParsedNews: ...


@dataclass(frozen=True)
class FeedAttempt:
    """The latest attempt of one subject: `announcements:<provider>:feed` or
    `news:<instrument id>`. No body, address, title or key."""

    subject: str
    source: str
    attempted_at: datetime
    state: FetchState
    reason: AnyReason | None = None
    retrieved_at: datetime | None = None


class FeedStore(Protocol):
    def add_item(self, item: EvidenceItem) -> bool:
        """Whether the item was added. A stored item is never changed."""
        ...

    def item_hashes(self, instrument_id: int, source: str) -> Mapping[str, str]:
        """The content hash of each stored item of the instrument and source, by the
        provider's item id."""
        ...

    def save_attempt(self, attempt: FeedAttempt) -> None: ...

    def last_success(self, kind: str, source: str) -> Mapping[int, datetime]:
        """The time of the last answered fetch by instrument id, `kind` being `news`
        or `announcements`. A failed or skipped attempt does not move it."""
        ...


@dataclass(frozen=True)
class FeedConfig:
    """The settings that the use cases read, as values."""

    announcements: Mapping[str, str]  # region to provider name
    news: str  # the news provider's name
    rules: Mapping[str, ProviderRules]  # provider name to its limit, timeout, retries
    enabled: frozenset[str]  # `evidence.enabled_providers`
    limits: FeedLimits
    lookback_days: int

    @classmethod
    def from_settings(cls, settings: Settings) -> "FeedConfig":
        providers = settings.providers
        announcements = {region: name for region, name in providers.announcements}
        names = {*announcements.values(), providers.news}
        rules: dict[str, ProviderRules] = {}
        for name in names:
            each = getattr(providers, name)
            key = getattr(providers, f"{name}_api_key", None)
            rules[name] = ProviderRules(
                rate_limit=each.rate_limit,
                timeout_seconds=each.timeout_seconds,
                max_retries=each.max_retries,
                # A provider that needs no key has no `<name>_api_key` and always has one
                has_key=key_is_set(key)
                if hasattr(providers, f"{name}_api_key")
                else True,
            )
        return cls(
            announcements=announcements,
            news=providers.news,
            rules=rules,
            enabled=frozenset(settings.evidence.enabled_providers),
            limits=FeedLimits(
                text_limit_chars=settings.evidence.text_limit_chars,
                title_limit_chars=settings.evidence.feed_title_limit_chars,
                max_response_bytes=settings.evidence.feed_max_response_bytes,
            ),
            lookback_days=settings.rules.max_lookback_days,
        )


# What the use cases share: sending, and the state of a failure


@dataclass
class SendState:
    """What one run shares: whether a provider said or showed that its limit is used up."""

    blocked: bool = False
    sent: int = 0


class FeedSender:
    """Sends a request through the one request path, with the limits of its provider."""

    def __init__(
        self,
        *,
        transport: ProviderTransport,
        budget: RequestBudget,
        sleeper: Sleeper,
        clock: Clock,
        config: FeedConfig,
        observer: RequestObserver | None = None,
        on_wait: Callable[[str, int], None] | None = None,
    ) -> None:
        self._transport = transport
        self._budget = budget
        self._sleeper = sleeper
        self._clock = clock
        self._config = config
        self._observer = observer
        self._on_wait = on_wait

    def send(
        self, state: SendState, request: ProviderRequest, source: str
    ) -> SendResult | None:
        """Send. None when a limit was reached before in this run, so nothing is sent.
        The answer is read only up to `max_response_bytes`."""
        if state.blocked:
            return None
        rules = self._config.rules[source]
        if request.max_bytes is None:
            request = replace(request, max_bytes=self._config.limits.max_response_bytes)
        sent = send_with_retries(
            transport=self._transport,
            request=request,
            budget=self._budget,
            sleeper=self._sleeper,
            clock=self._clock,
            limit=rules.rate_limit,
            max_retries=rules.max_retries,
            timeout_seconds=rules.timeout_seconds,
            observer=self._observer,
            on_wait=self._on_wait,
        )
        state.sent += sent.attempts
        if sent.reason is Reason.RATE_LIMIT:
            state.blocked = True
        return sent


def failure_state(reason: AnyReason | None) -> tuple[FetchState, AnyReason]:
    """A rate limit is a skip, and any other reason a failure (Phase 2)."""
    reason = reason or Reason.INVALID_RESPONSE
    if reason is Reason.RATE_LIMIT:
        return FetchState.NOT_FETCHED, reason
    return FetchState.FAILED, reason


def record_attempt(
    store: FeedStore,
    *,
    subject: str,
    source: str,
    at: datetime,
    state: FetchState,
    reason: AnyReason | None = None,
) -> None:
    """Save the attempt. A fetched or unchanged one also sets the time of the answer."""
    answered = state in (FetchState.FETCHED, FetchState.UNCHANGED)
    store.save_attempt(
        FeedAttempt(subject, source, at, state, reason, at if answered else None)
    )


# The results: counts and statuses only. No name, title, address, text or key


@dataclass(frozen=True)
class FeedOutcome:
    """One feed of an announcements provider."""

    feed: str
    state: FetchState
    reason: AnyReason | None = None
    gap: FeedGap | None = None


@dataclass(frozen=True)
class InstrumentCounts:
    instrument_id: int
    stored: int = 0
    unchanged: int = 0


@dataclass(frozen=True)
class AnnouncementsProviderResult:
    """One announcements provider over all of its feeds."""

    provider: str
    coverage: Coverage
    feeds: tuple[FeedOutcome, ...] = ()
    stored: int = 0
    unchanged: int = 0
    unmatched: int = 0  # `no_instrument`
    ambiguous: int = 0  # `ambiguous_instrument`
    other_market: int = 0
    malformed: int = 0
    changed_upstream: int = 0
    # True only when every feed answered and no well-formed item fell in the period
    none_in_period: bool = False
    clock_anomaly: bool = False  # flagged here, never in the stored record
    instruments: tuple[InstrumentCounts, ...] = ()
    # From the earliest first day of its instruments; none when nothing was due to be
    # asked
    period: UpdatePeriod | None = None
    # Each range of days with the number of instruments not checked on it (REQ-010)
    not_checked: tuple[tuple[FeedGap, int], ...] = ()

    @property
    def gaps(self) -> tuple[FeedGap, ...]:
        return tuple(each.gap for each in self.feeds if each.gap is not None)


@dataclass(frozen=True)
class SkippedInstrument:
    instrument_id: int
    state: FetchState
    reason: AnyReason


@dataclass(frozen=True)
class AnnouncementsResult:
    providers: tuple[AnnouncementsProviderResult, ...] = ()
    skipped: tuple[SkippedInstrument, ...] = ()  # `no_announcements_source`
    retrieved_at: datetime | None = None


@dataclass(frozen=True)
class NewsResult:
    """The news of one instrument."""

    instrument_id: int
    state: FetchState
    reason: AnyReason | None = None
    coverage: Coverage | None = None
    stored: int = 0
    unchanged: int = 0
    malformed: int = 0
    changed_upstream: int = 0
    none_in_period: bool = False  # true only for a covered, successful, empty answer
    gap: FeedGap | None = None
    clock_anomaly: bool = False
    retrieved_at: datetime | None = None
    source: str | None = None  # the news provider
    period: UpdatePeriod | None = None  # none when nothing was due to be asked


def evidence_item(
    kind: str, instrument_id: int, source: str, item: FeedItem, retrieved_at: datetime
) -> EvidenceItem:
    """The record of one item for one instrument. An item with no text keeps the reason
    `text_unavailable`; one with no time keeps `no_publication_time`, never the time of
    the retrieval."""
    return EvidenceItem(
        kind=kind,
        instrument_id=instrument_id,
        source=source,
        provider_item_id=item.provider_item_id,
        url=item.url,
        title=item.title,
        published_at=item.published_at,
        published_reason=item.published_reason,
        retrieved_at=retrieved_at,
        content_hash=item.content_hash,
        language=item.language,
        text=item.text,
        text_reason=FilingsReason.TEXT_UNAVAILABLE if item.text is None else None,
        truncated=item.truncated,
        original_size=item.original_size,
    )
