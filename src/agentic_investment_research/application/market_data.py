"""Prices and FX: the ports, the retry helper and the use cases (spec 012, research R1).

Adapters turn requests into values and responses into values. This module sends, retries
and counts every request, so each provider gets the same timeout, retry and budget rules.
Logs hold counts, provider names, states and durations: never a name, ISIN, symbol, price
or address.
"""

import hashlib
import json
import logging
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from time import perf_counter
from typing import TYPE_CHECKING, Literal, Protocol
from zoneinfo import ZoneInfo

from agentic_investment_research.application.clock import Clock
from agentic_investment_research.application.log_fields import Event
from agentic_investment_research.application.settings_models import (
    RateLimit,
    Settings,
)
from agentic_investment_research.application.transport import (
    ProviderRequest,
    ProviderTransport,
    Response,
    TransportFailed,
    TransportTimeout,
)
from agentic_investment_research.domain.instruments import match_text
from agentic_investment_research.domain.market_data import (
    FetchState,
    Freshness,
    FxRate,
    Group,
    Note,
    PricePoint,
    Reason,
    Target,
    fetch_order,
    freshness,
    newer_close_due,
)
from agentic_investment_research.domain.structure import StructureParameters
from agentic_investment_research.domain.technicals import IndicatorSpec, SplitEvent

if TYPE_CHECKING:
    from agentic_investment_research.application.price_history import (
        PriceHistoryStore,
        StoredHistory,
    )
    from agentic_investment_research.application.structure import StructureStore

_logger = logging.getLogger(__name__)
_UPDATED: Event = "market_data_updated"
_UNEXPECTED_ERROR: Event = "unexpected_error"
_HISTORY_UPDATED: Event = "price_history_updated"
_INDICATORS_COMPUTED: Event = "indicators_computed"
_STRUCTURE_COMPUTED: Event = "structure_computed"
_MILLISECONDS = 1000  # not a setting: seconds to milliseconds
_BACKOFF_BASE = 2  # not a setting: the retry wait doubles
SPLITS_FROM = date(1990, 1, 1)  # not a setting: the split list is asked for whole
HOLDINGS_EXPORT = "holdings_export"  # the price source that makes no provider call  # not a setting: the name of a source that is not a provider


@dataclass(frozen=True)
class ProviderDescriptor:
    """What an adapter declares about itself (REQ-001)."""

    name: str
    markets: frozenset[str]  # the markets it serves
    freshness: Literal["end_of_day"]
    rate_limit: RateLimit
    # Spec 013: whether the provider already adjusts its volume for splits, so that a
    # changed volume of a stored session signals a split (R5), and whether it has a list
    # of an instrument's splits
    volume_split_adjusted: bool = False
    has_split_list: bool = False


@dataclass(frozen=True)
class InstrumentRef:
    """What an adapter may know of an instrument: never its name or quantity."""

    isin: str
    market: str
    currency: str


@dataclass(frozen=True)
class SymbolResult:
    """The answer of a symbol search: one listing, or the reason there is none."""

    symbol: str | None = None
    listing_currency: str | None = None
    reason: Reason | None = None


@dataclass(frozen=True)
class ParsedBar:
    """One session of a history answer, as the provider gave it (spec 013, REQ-008)."""

    as_of: date
    close: Decimal
    high: Decimal | None = None
    low: Decimal | None = None
    volume: int | None = None


@dataclass(frozen=True)
class PriceResult:
    """A parsed end-of-day price, or the reason there is none. `bars` holds every valid
    session of the answer up to the closed day, the newest of which is the price."""

    as_of: date | None = None
    close: Decimal | None = None
    volume: int | None = None
    currency: str | None = None
    adjusted: bool = False
    note: Note | None = None
    reason: Reason | None = None
    bars: tuple[ParsedBar, ...] = ()


@dataclass(frozen=True)
class SplitsResult:
    """The parsed split list of an instrument, or the reason there is none. An empty list
    is an answer: the instrument has no split."""

    events: tuple[SplitEvent, ...] = ()
    reason: Reason | None = None


@dataclass(frozen=True)
class RateResult:
    as_of: date | None = None
    rate: Decimal | None = None
    reason: Reason | None = None


class PriceProvider(Protocol):
    @property
    def descriptor(self) -> ProviderDescriptor: ...

    def search(self, isin: str) -> ProviderRequest: ...

    def parse_search(
        self, response: Response, instrument: InstrumentRef
    ) -> SymbolResult: ...

    def latest(
        self, symbol: str, instrument: InstrumentRef, today: date, first: date
    ) -> ProviderRequest:
        """The price and the history of the symbol from the session `first` on: one
        request whatever its length (spec 013, REQ-002)."""
        ...

    def parse_latest(
        self,
        response: Response,
        instrument: InstrumentRef,
        listing_currency: str | None,
        today: date,
    ) -> PriceResult:
        """`listing_currency` is the currency found by the search, None for an override
        symbol."""
        ...

    def splits(self, symbol: str, first: date) -> ProviderRequest:
        """The split events from `first` on (the use case passes a fixed early date, so the list is whole). Only called when the descriptor says that
        the provider has a split list."""
        ...

    def parse_splits(self, response: Response) -> SplitsResult: ...


class FxProvider(Protocol):
    @property
    def descriptor(self) -> ProviderDescriptor: ...

    def latest(self, base: str, quote: str) -> ProviderRequest: ...

    def parse_latest(
        self, response: Response, base: str, quote: str, today: date
    ) -> RateResult: ...


class MarketCalendars(Protocol):
    def known(self, name: str) -> bool: ...

    def is_session(self, name: str, day: date) -> bool: ...

    def close(self, name: str, day: date) -> datetime | None:
        """The close of the session of the day in UTC, None when it is no session."""
        ...

    def closes_between(
        self, name: str, after: datetime, until: datetime
    ) -> tuple[datetime, ...]:
        """The closes `c` with `after < c <= until`, oldest first, in UTC."""
        ...

    def today(self, name: str, now: datetime) -> date:
        """The date at `now` in the calendar's time zone."""
        ...

    def session_back(self, name: str, last: date, count: int) -> date | None:
        """The `count`-th session counting back from `last`, which counts as the first
        when it is a session (otherwise the newest session before it does). None when the
        calendar's data does not reach back that far."""
        ...

    def sessions_between(self, name: str, first: date, last: date) -> tuple[date, ...]:
        """The sessions from `first` to `last`, both included, oldest first."""
        ...


class RequestBudget(Protocol):
    """Requests sent per provider and window, kept across commands (research R8)."""

    def take(self, provider: str, limit: RateLimit, now: datetime) -> bool:
        """Count one request in the current window, unless it is full."""
        ...

    def exhaust(self, provider: str, limit: RateLimit, now: datetime) -> None:
        """Fill the current window, after the provider said it is used up."""
        ...

    def next_window(self, limit: RateLimit, now: datetime) -> datetime:
        """When the window after the current one starts."""
        ...

    def prune(self, now: datetime) -> None:
        """Forget windows that ended long ago."""
        ...


class Sleeper(Protocol):
    def sleep(self, seconds: float) -> None: ...


@dataclass(frozen=True)
class FetchAttempt:
    """The latest attempt for a subject and a source. No body, address or value."""

    subject: str  # instrument:<id> or fx:<base>/<quote>
    source: str
    attempted_at: datetime
    state: FetchState
    reason: Reason | None = None
    # The last answer that was received. A failed or skipped attempt keeps the old one
    retrieved_at: datetime | None = None
    overrides_hash: str | None = None


@dataclass(frozen=True)
class StoredSymbol:
    symbol: str
    listing_currency: str | None
    origin: Literal["search", "override"]
    found_at: datetime


@dataclass(frozen=True, kw_only=True)
class TargetInput:
    """A stored instrument that may need a price, with how it is used."""

    instrument_id: int
    isin: str
    mic: str
    currency: str
    name: str | None
    ticker: str | None
    held: bool
    benchmark_markets: tuple[str, ...]
    on_watchlist: bool
    current_as_of: date | None  # of the latest stored price, whatever its source
    # The latest stored as-of date per source, for the cache rule (REQ-019)
    as_of_by_source: Mapping[str, date] = field(default_factory=dict)


@dataclass(frozen=True)
class HoldingsPrice:
    """The last price of an instrument in the latest snapshot that holds it."""

    close: Decimal
    currency: str
    as_of: date
    retrieved_at: datetime


class MarketDataStore(Protocol):
    def target_inputs(self) -> tuple[TargetInput, ...]:
        """Held, benchmark and watchlist instruments that have an exchange."""
        ...

    def symbol(self, instrument_id: int, provider: str) -> StoredSymbol | None: ...

    def save_symbol(
        self,
        instrument_id: int,
        provider: str,
        symbol: str,
        listing_currency: str | None,
        origin: Literal["search", "override"],
        found_at: datetime,
    ) -> None: ...

    def attempts(self) -> dict[tuple[str, str], FetchAttempt]:
        """Every stored attempt, by subject and source."""
        ...

    def save_attempt(self, attempt: FetchAttempt) -> None:
        """Insert or replace. A `failed` or `not_fetched` attempt keeps the stored
        retrieval time."""
        ...

    def add_price(self, point: PricePoint) -> bool:
        """Store the point unless the same value is stored. Whether a row was added."""
        ...

    def add_bars(self, points: Sequence[PricePoint]) -> int:
        """Store each bar unless the same value is stored (spec 013, REQ-008). How many
        rows were added. A changed bar is a new row beside the old one."""
        ...

    def bars(
        self, instrument_id: int, source: str, since: date | None
    ) -> tuple[PricePoint, ...]:
        """The bars of the source from `since` on, oldest first: per date the one with
        the latest retrieval. Rows of `holdings_export` never count (research R7)."""
        ...

    def add_rate(self, rate: FxRate) -> bool: ...

    def holdings_export_price(self, instrument_id: int) -> HoldingsPrice | None: ...

    def current_prices(self, routed: Mapping[int, str]) -> dict[int, PricePoint]:
        """The current value of each instrument that has one (REQ-011), given the
        routed source of each."""
        ...

    def current_rates(self, routed: str) -> dict[tuple[str, str], FxRate]:
        """The current rate of each pair that has one, by (base, quote)."""
        ...


def subject_of_instrument(instrument_id: int) -> str:
    return f"instrument:{instrument_id}"


def subject_of_pair(base: str, quote: str) -> str:
    return f"fx:{base}/{quote}"


_WINDOW = {
    "second": timedelta(seconds=1),
    "minute": timedelta(minutes=1),
    "day": timedelta(days=1),
}


def window_start(limit: RateLimit, now: datetime) -> datetime:
    """The start of the window that `now` is in: a whole UTC second, minute or day."""
    utc = now.astimezone(UTC)
    if limit.per == "second":
        return utc.replace(microsecond=0)
    if limit.per == "minute":
        return utc.replace(second=0, microsecond=0)
    return utc.replace(hour=0, minute=0, second=0, microsecond=0)


def window_end(limit: RateLimit, now: datetime) -> datetime:
    """When the window after the current one starts."""
    return window_start(limit, now) + _WINDOW[limit.per]


# Sending (research R7)

_FIRST_WAIT_SECONDS = 1  # not a setting: the wait before the first retry; it doubles
_OK_FIRST = 200  # not a setting: HTTP status classes
_OK_LAST = 299  # not a setting: HTTP status classes
_UNAUTHORISED = (401, 403)  # not a setting: HTTP status codes
_NOT_FOUND = 404  # not a setting: HTTP status codes
_TOO_MANY = 429  # not a setting: HTTP status codes
_SERVER_ERROR = 500  # not a setting: HTTP status codes


class RequestObserver(Protocol):
    """Told of each request that was sent, with no content (research R16)."""

    def request_finished(
        self,
        provider: str,
        attempt: int,
        outcome: Literal["ok", "failed"],
        reason: Reason | None,
        duration_ms: int,
    ) -> None: ...


@dataclass(frozen=True)
class SendResult:
    """The answer of a send, or why there is none."""

    response: Response | None = None
    reason: Reason | None = None
    attempts: int = 0  # requests that were sent, each counted against the limit


def _failure_of(status: int) -> tuple[Reason, bool]:
    """The reason of a bad status, and whether it is worth another try."""
    if status in _UNAUTHORISED:
        return Reason.UNAUTHORISED, False
    if status == _NOT_FOUND:
        return Reason.NOT_FOUND, False
    return Reason.HTTP_ERROR, status >= _SERVER_ERROR


def send_with_retries(
    *,
    transport: ProviderTransport,
    request: ProviderRequest,
    budget: RequestBudget,
    sleeper: Sleeper,
    clock: Clock,
    limit: RateLimit,
    max_retries: int,
    timeout_seconds: int,
    observer: RequestObserver | None = None,
    on_wait: Callable[[str, int], None] | None = None,
) -> SendResult:
    """Send one request. Every attempt first takes a slot of the provider's budget.

    A timeout, a connection failure and a 5xx are tried again, up to `max_retries`
    times, after 1, 2, 4 seconds and so on, each capped at `timeout_seconds`. A 429
    fills the window and stops. Other bad statuses are not tried again.
    """
    provider = request.provider
    attempts = 0
    retries = 0
    while True:
        if not budget.take(provider, limit, clock.now()):
            if not _wait_for_window(provider, budget, sleeper, clock, limit, on_wait):
                return SendResult(reason=Reason.RATE_LIMIT, attempts=attempts)
        attempts += 1
        started = perf_counter()
        reason: Reason
        try:
            response = transport.send(request)
        except TransportTimeout:
            reason, retry = Reason.TIMEOUT, True
        except TransportFailed:
            reason, retry = Reason.HTTP_ERROR, True
        else:
            if _OK_FIRST <= response.status <= _OK_LAST:
                _observe(observer, provider, attempts, None, started)
                return SendResult(response=response, attempts=attempts)
            if response.status == _TOO_MANY:
                budget.exhaust(provider, limit, clock.now())
                _observe(observer, provider, attempts, Reason.RATE_LIMIT, started)
                return SendResult(reason=Reason.RATE_LIMIT, attempts=attempts)
            reason, retry = _failure_of(response.status)
        _observe(observer, provider, attempts, reason, started)
        if not retry or retries >= max_retries:
            return SendResult(reason=reason, attempts=attempts)
        sleeper.sleep(
            min(_FIRST_WAIT_SECONDS * _BACKOFF_BASE**retries, timeout_seconds)
        )  # not a setting: the doubling of the retry wait
        retries += 1


def _wait_for_window(
    provider: str,
    budget: RequestBudget,
    sleeper: Sleeper,
    clock: Clock,
    limit: RateLimit,
    on_wait: Callable[[str, int], None] | None,
) -> bool:
    """Wait for the next second or minute window and take a slot in it. A day window is
    never waited out (REQ-018). Whether a slot was taken."""
    if limit.per == "day":
        return False
    now = clock.now()
    seconds = max(0.0, (budget.next_window(limit, now) - now).total_seconds())
    if on_wait is not None:
        on_wait(provider, round(seconds))
    sleeper.sleep(seconds)
    return budget.take(provider, limit, clock.now())


def _observe(
    observer: RequestObserver | None,
    provider: str,
    attempt: int,
    reason: Reason | None,
    started: float,
) -> None:
    if observer is not None:
        observer.request_finished(
            provider,
            attempt,
            "ok" if reason is None else "failed",
            reason,
            round((perf_counter() - started) * _MILLISECONDS),
        )


# The settings that market data reads, as plain values

_DAY_END = time.max  # not a setting: the last moment of a date
# Days back that cover the longest run of days without a session
_SESSION_LOOKBACK_DAYS = 14  # not a setting: a fact of the calendars
# A market with no calendar: the sessions of a window are about 5 of every 7 days
_DAYS_PER_WEEK = 7  # not a setting: days in a week
_SESSIONS_PER_WEEK = 5  # not a setting: weekdays in a week


@dataclass(frozen=True)
class ProviderRules:
    rate_limit: RateLimit
    timeout_seconds: int
    max_retries: int
    has_key: bool  # a provider that needs no key always has one


@dataclass(frozen=True)
class SymbolOverride:
    """The `symbols` of one override entry and what it matches."""

    match_on: str  # name, ticker or isin
    key: str  # the matching text, as `InstrumentOverride.match_key` gives it
    symbols: Mapping[str, str]


@dataclass(frozen=True)
class MarketDataConfig:
    routing: Mapping[str, str]  # market or `fallback` to a price source
    base_currency: str
    currencies: tuple[str, ...]
    fx_source: str
    fx_calendar: str
    calendars: Mapping[str, str]  # market to calendar name
    providers: Mapping[str, ProviderRules]
    prices_hours: int
    reference_data_days: int
    max_age_days: int
    timezone: str
    history_days: int  # technicals.history_days (spec 013)
    use_adjusted_prices: bool  # technicals.use_adjusted_prices
    indicators: tuple[IndicatorSpec, ...]  # technicals.indicators, one per period
    structure: StructureParameters  # technicals.structure (spec 021)
    overrides: tuple[SymbolOverride, ...] = ()
    benchmark_markets_unset: tuple[str, ...] = ()
    watchlist_markets: frozenset[str] = frozenset()

    @classmethod
    def from_settings(cls, settings: Settings) -> "MarketDataConfig":
        providers = settings.providers
        rules = {
            name: ProviderRules(
                rate_limit=each.rate_limit,
                timeout_seconds=each.timeout_seconds,
                max_retries=each.max_retries,
                has_key=has_key,
            )
            for name, each, has_key in (
                (
                    "twelvedata",  # not a setting: the name of the adapter
                    providers.twelvedata,
                    _has_key(providers.twelvedata_api_key),
                ),
                (
                    "eodhd",  # not a setting: the name of the adapter
                    providers.eodhd,
                    _has_key(providers.eodhd_api_key),
                ),  # not a setting: the name of the adapter
                (providers.fx, providers.frankfurter, True),
            )
        }
        overrides = []
        for entry in settings.instrument_overrides.instruments:
            if entry.symbols is not None:
                match_on, key = entry.match_key()
                symbols = {str(name): text for name, text in entry.symbols.items()}
                overrides.append(SymbolOverride(match_on, key, symbols))
        markets = settings.markets
        return cls(
            routing=dict(providers.prices.routing),
            base_currency=settings.portfolio.base_currency,
            currencies=tuple(settings.portfolio.currencies),
            fx_source=providers.fx,
            fx_calendar=providers.fx_calendar,
            calendars=dict(markets.exchange_calendars),
            providers=rules,
            prices_hours=providers.cache_ttl.prices_hours,
            reference_data_days=providers.cache_ttl.reference_data_days,
            max_age_days=settings.policy.max_data_age_trading_days,
            timezone=markets.timezone,
            history_days=settings.technicals.history_days,
            use_adjusted_prices=settings.technicals.use_adjusted_prices,
            indicators=settings.technicals.indicator_specs(),
            structure=settings.technicals.structure.parameters(),
            overrides=tuple(overrides),
            benchmark_markets_unset=tuple(
                market
                for market, entry in markets.benchmark_per_market.items()
                if entry is None
            ),
        )

    @property
    def overrides_hash(self) -> str:
        """Identifies the `symbols` of the overrides: a failed search is made again
        when it changes (research R10). It holds no value that is ever shown."""
        text = json.dumps(
            [
                [o.match_on, o.key, sorted(o.symbols.items())]
                for o in sorted(self.overrides, key=lambda o: (o.match_on, o.key))
            ],
            separators=(",", ":"),
        )
        return hashlib.sha256(text.encode()).hexdigest()

    def route(self, market: str) -> str:
        """The price source of a market: its entry, else `fallback` (REQ-003)."""
        return self.routing.get(market, self.routing["fallback"])


def _has_key(secret: object) -> bool:
    value = getattr(secret, "get_secret_value", None)
    return value is not None and bool(value().strip())


# Targets


def _symbol_override(
    each: TargetInput, source: str, overrides: Sequence[SymbolOverride]
) -> tuple[str | None, bool]:
    """The symbol that the overrides give for the source, and whether they disagree."""
    keys = {
        "isin": each.isin,
        "name": None if each.name is None else match_text(each.name),
        "ticker": None if each.ticker is None else match_text(each.ticker),
    }
    found = {
        o.symbols[source]
        for o in overrides
        if source in o.symbols and keys[o.match_on] == o.key
    }
    if len(found) > 1:
        return None, True
    return (found.pop() if found else None), False


def build_targets(
    inputs: Sequence[TargetInput], config: MarketDataConfig
) -> tuple[Target, ...]:
    """The instruments to price, each once, in the group of its first use: held, then
    benchmark, then watchlist (REQ-022). Past instruments are not here (the store
    has no exchange for them)."""
    targets = []
    for each in inputs:
        group = (
            Group.HOLDING
            if each.held
            else Group.BENCHMARK
            if each.benchmark_markets
            else Group.WATCHLIST
            if each.on_watchlist
            else None
        )
        if group is None:
            continue
        source = config.route(each.mic)
        symbol, conflict = _symbol_override(each, source, config.overrides)
        targets.append(
            Target(
                instrument_id=each.instrument_id,
                isin=each.isin,
                group=group,
                market=each.mic,
                currency=each.currency,
                source=source,
                current_as_of=each.current_as_of,
                routed_as_of=each.as_of_by_source.get(source),
                symbol_override=symbol,
                override_conflict=conflict,
            )
        )
    return tuple(targets)


# The summary


@dataclass(frozen=True)
class SourceSummary:
    """What one update did for one source, as counts only."""

    fetched: int = 0
    unchanged: int = 0
    failed: int = 0
    not_fetched: Mapping[Reason, int] = field(default_factory=dict)
    requests: int = 0

    @property
    def needs_attention(self) -> bool:
        return bool(self.failed or self.not_fetched)


@dataclass(frozen=True)
class HistorySummary:
    """What one update did for the histories of the targets routed to one provider, as
    counts only (spec 013, REQ-017). `pending` and `failed` count the targets that are
    so when the update ends, whatever the day they became so."""

    backfilled: int = 0  # windows filled for the first time in this run
    extended: int = 0  # histories that gained sessions in this run
    pending: Mapping[Reason | None, int] = field(default_factory=dict)
    failed: int = 0
    split_lists: int = 0  # split list requests that were answered
    splits_signalled: int = 0  # split lists fetched after a split signal
    requests: int = 0  # history-only and split list requests sent

    @property
    def needs_attention(self) -> bool:
        return bool(self.failed or self.pending)


@dataclass(frozen=True)
class IndicatorSummary:
    """The indicator values of one update, as counts only (spec 013, REQ-017)."""

    computed: int = 0  # `ok` values added in this run
    unavailable: int = 0  # `unavailable` values added in this run
    already_stored: int = 0  # values whose inputs were stored already (REQ-016)


@dataclass(frozen=True)
class StructureSummary:
    """The structure results of one update, as counts only (spec 021, REQ-013)."""

    computed: int = 0  # `ok` results added in this run
    unavailable: int = 0  # `unavailable` results added in this run
    already_stored: int = 0  # results whose inputs were stored already
    failed: int = 0  # instruments that could not be computed


@dataclass(frozen=True)
class MarketDataSummary:
    """What an update did, per source: FX first, then the price providers, then the
    holdings export. Only sources that had a target appear. `history` and `indicators`
    have the providers that have a routed target (spec 013); `structure` has every
    source with a target (spec 021)."""

    sources: Mapping[str, SourceSummary] = field(default_factory=dict)
    history: Mapping[str, HistorySummary] = field(default_factory=dict)
    indicators: Mapping[str, IndicatorSummary] = field(default_factory=dict)
    # A failure of either step does not fail the update (REQ-017)
    history_failed: bool = False
    indicators_failed: bool = False
    structure: Mapping[str, StructureSummary] = field(default_factory=dict)
    structure_failed: bool = False

    @property
    def needs_attention(self) -> bool:
        return any(each.needs_attention for each in self.sources.values()) or any(
            each.needs_attention for each in self.history.values()
        )


class _Counts:
    def __init__(self) -> None:
        self.fetched = 0
        self.unchanged = 0
        self.failed = 0
        self.not_fetched: Counter[Reason] = Counter()
        self.requests = 0

    def freeze(self) -> SourceSummary:
        return SourceSummary(
            self.fetched,
            self.unchanged,
            self.failed,
            dict(self.not_fetched),
            self.requests,
        )


# The update (research R9, R10 and the plan's "Update flow")

_NEEDS_SEARCH_BACKOFF = (Reason.SYMBOL_NOT_FOUND, Reason.AMBIGUOUS_SYMBOL)


def failure_wait_ends(
    attempt: FetchAttempt | None,
    now: datetime,
    config: MarketDataConfig,
    *,
    with_override: bool,
) -> datetime | None:
    """When the wait of a failed attempt ends (REQ-016d), or None when it does not
    wait: a price that was not found, and a symbol that was not found, wait for the
    reference data TTL, unless the `symbols` entries changed since, and a symbol that
    was not found also unless there is an override now."""
    if attempt is None or attempt.state is not FetchState.FAILED:
        return None
    ends = attempt.attempted_at + timedelta(days=config.reference_data_days)
    if now >= ends:
        return None
    if attempt.reason is Reason.NOT_FOUND:
        # An instrument that gained a `symbols` entry changes the hash too
        return ends if attempt.overrides_hash == config.overrides_hash else None
    if (
        attempt.reason in _NEEDS_SEARCH_BACKOFF
        and not with_override
        and attempt.overrides_hash == config.overrides_hash
    ):
        return ends
    return None


def failure_is_waiting(
    attempt: FetchAttempt | None,
    now: datetime,
    config: MarketDataConfig,
    *,
    with_override: bool,
) -> bool:
    return (
        failure_wait_ends(attempt, now, config, with_override=with_override) is not None
    )


def _end_of_day(day: date) -> datetime:
    return datetime.combine(day, _DAY_END, tzinfo=UTC)


def _today(
    calendars: MarketCalendars,
    now: datetime,
    config: "MarketDataConfig",
    calendar: str | None,
) -> date:
    if calendar is not None:
        return calendars.today(calendar, now)
    return now.astimezone(ZoneInfo(config.timezone)).date()


def closed_day(
    calendars: MarketCalendars,
    now: datetime,
    config: "MarketDataConfig",
    calendar: str | None,
) -> date:
    """The newest as-of date a price may have: today once its session has closed,
    otherwise yesterday, so a bar of a session still open is never stored as its
    close (REQ-007). It may fall on a day with no session: it is only a bound."""
    today = _today(calendars, now, config, calendar)
    if calendar is None:
        return today - timedelta(days=1)  # the close of today cannot be known
    close = calendars.close(calendar, today)
    if close is not None and close > now:
        return today - timedelta(days=1)
    return today


def latest_session(
    calendars: MarketCalendars, now: datetime, config: "MarketDataConfig", calendar: str
) -> date | None:
    """The date of the newest session that has closed. None when there is none in
    the days looked at."""
    day = closed_day(calendars, now, config, calendar)
    for _ in range(_SESSION_LOOKBACK_DAYS):
        if calendars.is_session(calendar, day):
            return day
        day -= timedelta(days=1)
    return None


def first_session(
    calendars: MarketCalendars,
    now: datetime,
    config: "MarketDataConfig",
    calendar: str | None,
) -> date:
    """The first session of the history window: the `history_days`-th session of the
    market's calendar counting back from the latest closed one (spec 013, REQ-002).
    A market with no calendar, or one whose data does not reach so far, gets a count
    of days that is long enough."""
    days = config.history_days
    if calendar is not None and calendars.known(calendar):
        latest = latest_session(calendars, now, config, calendar)
        first = (
            None if latest is None else calendars.session_back(calendar, latest, days)
        )
        if first is not None:
            return first
    return closed_day(calendars, now, config, calendar) - timedelta(
        days=days * _DAYS_PER_WEEK // _SESSIONS_PER_WEEK + _SESSION_LOOKBACK_DAYS
    )


class _Update:
    """One run of `update_market_data`, with what it needs in one place."""

    def __init__(
        self,
        *,
        store: MarketDataStore,
        budget: RequestBudget,
        calendars: MarketCalendars,
        transport: ProviderTransport,
        sleeper: Sleeper,
        clock: Clock,
        config: MarketDataConfig,
        price_providers: Mapping[str, PriceProvider],
        fx_provider: FxProvider,
        observer: RequestObserver | None,
        on_wait: Callable[[str, int], None] | None,
        history_store: "PriceHistoryStore",
        structure_store: "StructureStore",
        retry_failed: bool = False,
    ) -> None:
        self.retry_failed = retry_failed
        self.store = store
        self.history_store = history_store
        self.structure_store = structure_store
        self.budget = budget
        self.calendars = calendars
        self.transport = transport
        self.sleeper = sleeper
        self.clock = clock
        self.config = config
        self.price_providers = price_providers
        self.fx = fx_provider
        self.observer = observer
        self.on_wait = on_wait
        self.now = clock.now()
        self.attempts = store.attempts()
        self.counts: dict[str, _Counts] = {}
        self.blocked: set[str] = set()  # providers that said or showed a limit is hit
        # Subject and source of the waiting failures that this run repeats
        self.kept: set[tuple[str, str]] = set()
        # Spec 013: the history of each target, as stored when the run began, and what
        # this run did for it. Instrument ids only: never logged
        self.histories: dict[tuple[int, str], StoredHistory] = (
            history_store.history_states()
        )
        self.signalled: set[int] = set()  # a split was signalled by the price answer
        self.price_requested: set[int] = set()  # a price request was sent for it
        self.price_current: set[int] = set()  # its price is current: none is due
        # The first session of the window that this run's answer covered
        self.asked_from: dict[int, date] = {}
        # The newest split list of a target and when it was fetched, if this run did
        self.split_ids: dict[int, int] = {}
        self.splits_checked: dict[int, datetime] = {}
        self.history_counts: dict[str, dict[str, int]] = {}
        self._first_sessions: dict[str | None, date] = {}

    # Bookkeeping

    def _count(self, source: str) -> _Counts:
        return self.counts.setdefault(source, _Counts())

    def _record(
        self,
        subject: str,
        source: str,
        state: FetchState,
        reason: Reason | None = None,
        *,
        hash_of_overrides: str | None = None,
        count: bool = True,
    ) -> None:
        """Count the outcome and save the attempt. A request that is not for a price
        (a history or a split list) is saved and not counted as one."""
        counts = self._count(source)
        if not count:
            pass
        elif state is FetchState.FETCHED:
            counts.fetched += 1
        elif state is FetchState.UNCHANGED:
            counts.unchanged += 1
        elif state is FetchState.FAILED:
            counts.failed += 1
        elif reason is not None:
            counts.not_fetched[reason] += 1
        answered = state in (FetchState.FETCHED, FetchState.UNCHANGED)
        self.store.save_attempt(
            FetchAttempt(
                subject=subject,
                source=source,
                attempted_at=self.now,
                state=state,
                reason=reason,
                retrieved_at=self.now if answered else None,
                overrides_hash=hash_of_overrides,
            )
        )

    def _skip(
        self,
        source: str,
        state: FetchState,
        reason: Reason | None,
        *,
        count: bool = True,
    ) -> None:
        """Count an outcome that leaves the stored attempt as it is."""
        counts = self._count(source)
        if not count:
            pass
        elif state is FetchState.UNCHANGED:
            counts.unchanged += 1
        elif state is FetchState.FAILED:
            counts.failed += 1
        elif reason is not None:
            counts.not_fetched[reason] += 1

    def _send(
        self, request: ProviderRequest, source: str, rules: ProviderRules
    ) -> SendResult:
        sent = send_with_retries(
            transport=self.transport,
            request=request,
            budget=self.budget,
            sleeper=self.sleeper,
            clock=self.clock,
            limit=rules.rate_limit,
            max_retries=rules.max_retries,
            timeout_seconds=rules.timeout_seconds,
            observer=self.observer,
            on_wait=self.on_wait,
        )
        self._count(source).requests += sent.attempts
        if sent.reason is Reason.RATE_LIMIT:
            self.blocked.add(source)
        return sent

    def closed_day(self, calendar: str | None) -> date:
        return closed_day(self.calendars, self.now, self.config, calendar)

    def latest_session(self, calendar: str) -> date | None:
        return latest_session(self.calendars, self.now, self.config, calendar)

    def first_session(self, calendar: str | None) -> date:
        found = self._first_sessions.get(calendar)
        if found is None:
            found = first_session(self.calendars, self.now, self.config, calendar)
            self._first_sessions[calendar] = found
        return found

    def window_filled(self, target: Target, first: date) -> bool:
        """Whether a window answer that reaches the first session of today's window was
        stored: a `limited` history is filled too, and is never asked for again."""
        stored = self.histories.get((target.instrument_id, target.source))
        return (
            stored is not None
            and stored.asked_from is not None
            and stored.asked_from <= first
        )

    def count_history(self, source: str, name: str, amount: int = 1) -> None:
        counts = self.history_counts.setdefault(source, {})
        counts[name] = counts.get(name, 0) + amount

    # The cache rule (research R10)

    def _answered_recently(
        self,
        attempt: FetchAttempt | None,
        calendar: str | None,
        newest_as_of: date | None,
    ) -> bool:
        """Whether the last answer is within the TTL, no session has closed since, and
        the newest stored date is that of the latest closed session. A provider that
        was late with the close leaves the price due until it is not (REQ-019)."""
        if attempt is None or attempt.retrieved_at is None:
            return False
        if self.now - attempt.retrieved_at >= timedelta(hours=self.config.prices_hours):
            return False
        if calendar is None:
            return True
        closes = self.calendars.closes_between(calendar, attempt.retrieved_at, self.now)
        if newer_close_due(attempt.retrieved_at, closes):
            return False
        latest = self.latest_session(calendar)
        return latest is None or (newest_as_of is not None and newest_as_of >= latest)

    def is_backing_off(
        self, attempt: FetchAttempt | None, *, with_override: bool
    ) -> bool:
        """Whether a failed attempt is not repeated yet (REQ-016d). A run for
        `--retry-failed` waits for nothing (REQ-016e)."""
        waiting = failure_is_waiting(
            attempt, self.now, self.config, with_override=with_override
        )
        if self.retry_failed:
            if waiting and attempt is not None:
                self.kept.add((attempt.subject, attempt.source))
            return False
        return waiting

    # FX

    def fx_rates(self) -> None:
        config = self.config
        source = self.fx.descriptor.name
        rules = config.providers[source]
        current = self.store.current_rates(source)
        for currency in config.currencies:
            if currency == config.base_currency:
                continue  # no pair of a currency with itself
            subject = subject_of_pair(currency, config.base_currency)
            attempt = self.attempts.get((subject, source))
            held = current.get((currency, config.base_currency))
            if self._answered_recently(
                attempt, config.fx_calendar, None if held is None else held.as_of
            ):
                self._skip(source, FetchState.UNCHANGED, None)
                continue
            if source in self.blocked:
                self._record(subject, source, FetchState.NOT_FETCHED, Reason.RATE_LIMIT)
                continue
            self._fetch_rate(currency, subject, source, rules)

    def _fetch_rate(
        self, currency: str, subject: str, source: str, rules: ProviderRules
    ) -> None:
        base = self.config.base_currency
        sent = self._send(self.fx.latest(currency, base), source, rules)
        if sent.response is None:
            self.fail(subject, source, sent.reason)
            return
        result = self.fx.parse_latest(
            sent.response,
            currency,
            base,
            _today(self.calendars, self.now, self.config, self.config.fx_calendar),
        )
        if result.as_of is None or result.rate is None:
            self.fail(subject, source, result.reason or Reason.INVALID_RESPONSE)
            return
        close = self.calendars.close(self.config.fx_calendar, result.as_of)
        added = self.store.add_rate(
            FxRate(
                base=currency,
                quote=base,
                as_of=result.as_of,
                rate=result.rate,
                source=source,
                retrieved_at=self.now,
                published_at=close or _end_of_day(result.as_of),
            )
        )
        self._record(
            subject, source, FetchState.FETCHED if added else FetchState.UNCHANGED
        )

    def fail(
        self, subject: str, source: str, reason: Reason | None, *, count: bool = True
    ) -> None:
        """A request ended without a usable answer: a rate limit is a skip, and any other
        reason a failure. Nothing is stored for the target."""
        reason = reason or Reason.INVALID_RESPONSE
        if reason is Reason.RATE_LIMIT:
            self.blocked.add(source)
            self.not_sent(subject, source, count=count)
        elif reason is Reason.NOT_FOUND:
            # It waits, unless the `symbols` entries change (REQ-016d)
            self._record(
                subject,
                source,
                FetchState.FAILED,
                reason,
                hash_of_overrides=self.config.overrides_hash,
                count=count,
            )
        else:
            self._record(subject, source, FetchState.FAILED, reason, count=count)

    def not_sent(self, subject: str, source: str, *, count: bool = True) -> None:
        """A target that no request was left for. A failure that waits and that this
        run only repeats for `--retry-failed` keeps its stored attempt (REQ-016e)."""
        if (subject, source) in self.kept:
            self._skip(source, FetchState.NOT_FETCHED, Reason.RATE_LIMIT, count=count)
        else:
            self._record(
                subject,
                source,
                FetchState.NOT_FETCHED,
                Reason.RATE_LIMIT,
                count=count,
            )

    # Prices

    def prices(self, targets: Sequence[Target]) -> None:
        by_source: dict[str, list[Target]] = {}
        for target in targets:  # already in the fetch order
            by_source.setdefault(target.source, []).append(target)
        for source in [*self.price_providers, HOLDINGS_EXPORT]:
            for target in by_source.pop(source, []):
                if source == HOLDINGS_EXPORT:
                    self._holdings_export(target)
                else:
                    self._provider_price(target, source)
        for source, rest in by_source.items():
            # Routed to a source that no adapter serves
            for target in rest:
                self._record(
                    subject_of_instrument(target.instrument_id),
                    source,
                    FetchState.NOT_FETCHED,
                    Reason.NO_SOURCE,
                )

    def _holdings_export(self, target: Target) -> None:
        subject = subject_of_instrument(target.instrument_id)
        source = HOLDINGS_EXPORT
        found = self.store.holdings_export_price(target.instrument_id)
        if found is None:
            self._record(subject, source, FetchState.NOT_FETCHED, Reason.NO_SOURCE)
            return
        if found.currency != target.currency:
            self._record(subject, source, FetchState.FAILED, Reason.CURRENCY_MISMATCH)
            return
        added = self._store_price(
            target,
            source,
            found.as_of,
            found.close,
            None,
            found.currency,
            None,
            retrieved_at=found.retrieved_at,
        )
        self._record(
            subject, source, FetchState.FETCHED if added else FetchState.UNCHANGED
        )

    def _store_price(
        self,
        target: Target,
        source: str,
        as_of: date,
        close: Decimal,
        volume: int | None,
        currency: str,
        note: Note | None,
        *,
        retrieved_at: datetime | None = None,
    ) -> bool:
        calendar = self.config.calendars.get(target.market)
        session_close = (
            None if calendar is None else self.calendars.close(calendar, as_of)
        )
        if calendar is not None and session_close is None:
            note = Note.NOT_A_SESSION
        return self.store.add_price(
            PricePoint(
                instrument_id=target.instrument_id,
                as_of=as_of,
                close=close,
                volume=volume,
                currency=currency,
                adjusted=False,
                source=source,
                retrieved_at=retrieved_at or self.now,
                published_at=session_close or _end_of_day(as_of),
                note=note,
            )
        )

    def _provider_price(self, target: Target, source: str) -> None:
        provider = self.price_providers[source]
        rules = self.config.providers[source]
        subject = subject_of_instrument(target.instrument_id)
        if not rules.has_key:
            self._record(subject, source, FetchState.NOT_FETCHED, Reason.NO_API_KEY)
            return
        if target.market not in provider.descriptor.markets:
            # A market that the provider cannot name: nothing to send, and no symbol
            # override can help, so another route is needed (REQ-021)
            self._record(subject, source, FetchState.NOT_FETCHED, Reason.NO_SOURCE)
            return
        has_override = target.symbol_override is not None or target.override_conflict
        attempt = self.attempts.get((subject, source))
        calendar = self.config.calendars.get(target.market)
        if self.is_backing_off(attempt, with_override=has_override):
            self._skip(source, FetchState.FAILED, None)
            return
        if self._answered_recently(attempt, calendar, target.routed_as_of):
            self._skip(source, FetchState.UNCHANGED, None)
            self.price_current.add(target.instrument_id)
            return
        if target.override_conflict:
            self._record(subject, source, FetchState.FAILED, Reason.AMBIGUOUS_SYMBOL)
            return
        if source in self.blocked:
            self.not_sent(subject, source)
            return
        self.window_request(target, source, subject, count=True)

    def window_request(
        self, target: Target, source: str, subject: str, *, count: bool
    ) -> bool:
        """Ask for the whole history window and store its bars. The price request of an
        instrument and the history-only request of one whose price is current are this
        one request; only the attempt's subject and what is counted differ (REQ-002).
        True when the window was answered."""
        provider = self.price_providers[source]
        rules = self.config.providers[source]
        calendar = self.config.calendars.get(target.market)
        reference = InstrumentRef(target.isin, target.market, target.currency)
        symbol, listing = self._symbol(target, provider, source, rules, reference)
        if symbol is None:
            return False
        first = self.first_session(calendar)
        sent = self._send(
            provider.latest(
                symbol,
                reference,
                _today(self.calendars, self.now, self.config, calendar),
                first,
            ),
            source,
            rules,
        )
        if count:
            self.price_requested.add(target.instrument_id)
        else:
            self.count_history(source, "requests", sent.attempts)
        if sent.response is None:
            self.fail(subject, source, sent.reason, count=count)
            return False
        result = provider.parse_latest(
            sent.response, reference, listing, self.closed_day(calendar)
        )
        if (
            result.reason is not None
            or result.as_of is None
            or result.close is None
            or result.currency is None
        ):
            if result.reason is Reason.RATE_LIMIT:
                self.budget.exhaust(source, rules.rate_limit, self.now)
            self.fail(subject, source, result.reason, count=count)
            return False
        points = self._bar_points(target, source, provider, result, first, calendar)
        if self._split_signalled(target, source, provider, points, first):
            self.signalled.add(target.instrument_id)
        filled = self.window_filled(target, first)
        added = self.store.add_bars(points)
        self.asked_from[target.instrument_id] = first
        if not filled:
            self.count_history(source, "backfilled")
        elif added:
            self.count_history(source, "extended")
        self._record(
            subject,
            source,
            FetchState.FETCHED if added else FetchState.UNCHANGED,
            count=count,
        )
        return True

    def split_request(self, target: Target, source: str, subject: str) -> bool:
        """Ask for the split list of an instrument and store it. True when answered."""
        provider = self.price_providers[source]
        rules = self.config.providers[source]
        reference = InstrumentRef(target.isin, target.market, target.currency)
        symbol, _ = self._symbol(target, provider, source, rules, reference)
        if symbol is None:
            return False
        sent = self._send(provider.splits(symbol, SPLITS_FROM), source, rules)
        self.count_history(source, "requests", sent.attempts)
        if sent.response is None:
            self.fail(subject, source, sent.reason, count=False)
            return False
        result = provider.parse_splits(sent.response)
        if result.reason is not None:
            if result.reason is Reason.RATE_LIMIT:
                self.budget.exhaust(source, rules.rate_limit, self.now)
            self.fail(subject, source, result.reason, count=False)
            return False
        list_id = self.history_store.add_split_list(
            target.instrument_id, source, result.events, self.now
        )
        self.split_ids[target.instrument_id] = list_id
        self.splits_checked[target.instrument_id] = self.now
        self.count_history(source, "split_lists")
        if target.instrument_id in self.signalled:
            self.count_history(source, "splits_signalled")
        self._record(subject, source, FetchState.FETCHED, count=False)
        return True

    def _bar_points(
        self,
        target: Target,
        source: str,
        provider: PriceProvider,
        result: PriceResult,
        first: date,
        calendar: str | None,
    ) -> list[PricePoint]:
        """A price point for each session of the answer from the first of the window,
        and for the newest whatever its date. Prices are as the provider gave them."""
        assert result.as_of is not None
        assert result.close is not None
        assert result.currency is not None
        bars = result.bars or (
            ParsedBar(result.as_of, result.close, None, None, result.volume),
        )
        points = []
        for bar in bars:
            if bar.as_of < first and bar.as_of != result.as_of:
                continue
            session_close = (
                None if calendar is None else self.calendars.close(calendar, bar.as_of)
            )
            note = result.note
            if calendar is not None and session_close is None:
                note = Note.NOT_A_SESSION
            points.append(
                PricePoint(
                    instrument_id=target.instrument_id,
                    as_of=bar.as_of,
                    close=bar.close,
                    volume=bar.volume,
                    currency=result.currency,
                    adjusted=False,
                    source=source,
                    retrieved_at=self.now,
                    published_at=session_close or _end_of_day(bar.as_of),
                    note=note,
                    high=bar.high,
                    low=bar.low,
                    volume_adjusted=provider.descriptor.volume_split_adjusted,
                )
            )
        return points

    def _split_signalled(
        self,
        target: Target,
        source: str,
        provider: PriceProvider,
        points: Sequence[PricePoint],
        first: date,
    ) -> bool:
        """Whether a field that the provider split-adjusts changed for a stored session:
        its volume, when it is non-zero (research R5). Checked before the bars are
        stored, against the stored bar of the same date and source."""
        if not provider.descriptor.volume_split_adjusted:
            return False
        stored = {
            each.as_of: each
            for each in self.store.bars(target.instrument_id, source, first)
        }
        for point in points:
            before = stored.get(point.as_of)
            if (
                before is not None
                and before.volume
                and point.volume is not None
                and point.volume != before.volume
            ):
                return True
        return False

    def _symbol(
        self,
        target: Target,
        provider: PriceProvider,
        source: str,
        rules: ProviderRules,
        reference: InstrumentRef,
    ) -> tuple[str | None, str | None]:
        """The symbol and the currency of its listing, from an override, from the store
        or from a search. None when the target ended here, with its outcome recorded."""
        if target.symbol_override is not None:
            return target.symbol_override, None
        subject = subject_of_instrument(target.instrument_id)
        stored = self.store.symbol(target.instrument_id, source)
        if stored is not None:
            return stored.symbol, stored.listing_currency
        sent = self._send(provider.search(target.isin), source, rules)
        if sent.response is None:
            self.fail(subject, source, sent.reason)
            return None, None
        found = provider.parse_search(sent.response, reference)
        if found.symbol is None:
            reason = found.reason or Reason.INVALID_RESPONSE
            if reason is Reason.RATE_LIMIT:
                self.budget.exhaust(source, rules.rate_limit, self.now)
                self.fail(subject, source, reason)
            else:
                self._record(
                    subject,
                    source,
                    FetchState.FAILED,
                    reason,
                    hash_of_overrides=self.config.overrides_hash,
                )
            return None, None
        self.store.save_symbol(
            target.instrument_id,
            source,
            found.symbol,
            found.listing_currency,
            "search",
            self.now,
        )
        self.kept.discard((subject, source))  # the symbol was found: nothing waits
        return found.symbol, found.listing_currency

    def summary(
        self,
        history: Mapping[str, HistorySummary] | None = None,
        indicators: Mapping[str, IndicatorSummary] | None = None,
        history_failed: bool = False,
        indicators_failed: bool = False,
        structure: Mapping[str, StructureSummary] | None = None,
        structure_failed: bool = False,
    ) -> MarketDataSummary:
        fx = self.fx.descriptor.name
        order = [fx, *self.price_providers, HOLDINGS_EXPORT]
        names = [name for name in order if name in self.counts]
        names += [name for name in self.counts if name not in names]
        return MarketDataSummary(
            {name: self.counts[name].freeze() for name in names},
            history or {},
            indicators or {},
            history_failed,
            indicators_failed,
            structure or {},
            structure_failed,
        )


def update_market_data(
    *,
    store: MarketDataStore,
    budget: RequestBudget,
    calendars: MarketCalendars,
    transport: ProviderTransport,
    sleeper: Sleeper,
    clock: Clock,
    config: MarketDataConfig,
    price_providers: Mapping[str, PriceProvider],
    fx_provider: FxProvider,
    history_store: "PriceHistoryStore",
    structure_store: "StructureStore",
    observer: RequestObserver | None = None,
    on_wait: Callable[[str, int], None] | None = None,
    retry_failed: bool = False,
) -> MarketDataSummary:
    """Fetch the FX rates and the end-of-day prices that are due, within the budgets.

    A price request asks for the whole history window, so the price and the history
    come from one request (spec 013, REQ-002); the history states are saved at the end.

    `retry_failed` ignores the waits of failed attempts for this run only (REQ-016e);
    the cache rule, the budgets, the order and the symbols stay as they are.

    FX first, then the prices in the fetch order: holdings, benchmarks, watchlist. A
    failure of one target never stops the others. Nothing is stored that a provider did
    not give, and no value is moved to another date.
    """
    started = perf_counter()
    budget.prune(clock.now())
    run = _Update(
        store=store,
        budget=budget,
        calendars=calendars,
        transport=transport,
        sleeper=sleeper,
        clock=clock,
        config=config,
        price_providers=price_providers,
        fx_provider=fx_provider,
        observer=observer,
        on_wait=on_wait,
        history_store=history_store,
        structure_store=structure_store,
        retry_failed=retry_failed,
    )
    # Not at the top: the history module reads this one
    from agentic_investment_research.application.price_history import (
        compute_and_store_indicators,
        finish_histories,
    )
    from agentic_investment_research.application.structure import (
        compute_and_store_structure,
    )

    inputs = store.target_inputs()
    targets = fetch_order(build_targets(inputs, config))
    benchmarks = {
        market: each.instrument_id
        for each in inputs
        for market in each.benchmark_markets
    }
    run.fx_rates()
    run.prices(targets)
    history: Mapping[str, HistorySummary] = {}
    indicators: Mapping[str, IndicatorSummary] = {}
    history_failed = indicators_failed = False
    try:
        history = finish_histories(run, targets)
    except Exception as error:
        # Only the type and place are logged: the prices are stored already
        _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
        history_failed = True
    try:
        indicators = compute_and_store_indicators(run, targets, benchmarks)
    except Exception as error:
        _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
        indicators_failed = True
    structure: Mapping[str, StructureSummary] = {}
    structure_failed = False
    try:
        # Stored bars and split events only: no request is sent (spec 021, REQ-013)
        structure = compute_and_store_structure(run, targets)
    except Exception as error:
        _logger.error(_UNEXPECTED_ERROR, exc_info=error.with_traceback(None))
        structure_failed = True
    summary = run.summary(
        history=history,
        indicators=indicators,
        history_failed=history_failed,
        indicators_failed=indicators_failed,
        structure=structure,
        structure_failed=structure_failed,
    )
    duration = round((perf_counter() - started) * _MILLISECONDS)
    for source, found in summary.sources.items():
        _logger.info(
            _UPDATED,
            extra={
                "provider": source,
                "fetched": found.fetched,
                "unchanged": found.unchanged,
                "not_fetched": sum(found.not_fetched.values()),
                "failed": found.failed,
                "requests": found.requests,
                "duration_ms": duration,
            },
        )
    for source, each in summary.history.items():
        _logger.info(
            _HISTORY_UPDATED,
            extra={
                "provider": source,
                "backfilled": each.backfilled,
                "extended": each.extended,
                "pending": sum(each.pending.values()),
                "failed": each.failed,
                "split_lists": each.split_lists,
                "splits_signalled": each.splits_signalled,
                "requests": each.requests,
                "duration_ms": duration,
            },
        )
    if summary.indicators:
        _logger.info(
            _INDICATORS_COMPUTED,
            extra={
                "computed": sum(each.computed for each in summary.indicators.values()),
                "unavailable": sum(
                    each.unavailable for each in summary.indicators.values()
                ),
                "already_stored": sum(
                    each.already_stored for each in summary.indicators.values()
                ),
                "duration_ms": duration,
            },
        )
    for source, computed in summary.structure.items():
        _logger.info(
            _STRUCTURE_COMPUTED,
            extra={
                "provider": source,
                "computed": computed.computed,
                "unavailable": computed.unavailable,
                "already_stored": computed.already_stored,
                "failed": computed.failed,
                "duration_ms": duration,
            },
        )
    return summary


# What `status` shows (REQ-025). Nothing here fetches or writes.

_ATTEMPT_SHOWN = (FetchState.FAILED, FetchState.NOT_FETCHED)


@dataclass(frozen=True)
class PriceRow:
    instrument_id: int
    name: str | None
    isin: str
    market: str
    group: Group
    benchmark_markets: tuple[str, ...]
    routed_source: str
    as_of: date | None
    source: str | None  # of the current value
    freshness: Freshness
    attempt_state: FetchState | None  # only a failed or not fetched last attempt
    attempt_reason: Reason | None
    retry_after: date | None = None  # the day a failure's wait ends, while it waits


@dataclass(frozen=True)
class FxRow:
    base: str
    quote: str
    as_of: date | None
    source: str | None
    freshness: Freshness
    attempt_state: FetchState | None
    attempt_reason: Reason | None


@dataclass(frozen=True)
class MissingKey:
    variable: str  # the environment variable that sets it
    instruments: int


@dataclass(frozen=True)
class MarketDataStatus:
    max_age_days: int
    prices: tuple[PriceRow, ...]
    fx: tuple[FxRow, ...]
    benchmarks_not_chosen: tuple[str, ...]
    currencies_without_rate: tuple[tuple[str, int], ...]  # currency, instruments
    missing_keys: tuple[MissingKey, ...]

    @property
    def empty(self) -> bool:
        """Nothing stored and no target: only pairs that never had a value or an attempt."""
        return not self.prices and all(
            row.freshness is Freshness.MISSING and row.attempt_state is None
            for row in self.fx
        )


def _sessions_since(
    calendars: MarketCalendars, calendar: str | None, as_of: date, now: datetime
) -> tuple[datetime, ...] | None:
    """The closes after the as-of date's own, up to now. None when the market has no
    calendar, so that its age cannot be judged."""
    if calendar is None or not calendars.known(calendar):
        return None
    return calendars.closes_between(calendar, _end_of_day(as_of), now)


def value_freshness(
    calendars: MarketCalendars,
    calendar: str | None,
    as_of: date,
    until: datetime,
    max_age: int,
) -> Freshness:
    """The freshness of a value dated `as_of`, judged at `until`: now, or the end of a
    trade date for a conversion at that date (spec 016, research R7). Prices and rates
    share this one rule."""
    closes = _sessions_since(calendars, calendar, as_of, until)
    if closes is None:
        return Freshness.STALE  # never shown as current when it cannot be judged
    return freshness(closes, max_age)


def _shown(attempt: FetchAttempt | None) -> tuple[FetchState | None, Reason | None]:
    if attempt is None or attempt.state not in _ATTEMPT_SHOWN:
        return None, None
    return attempt.state, attempt.reason


def _key_variable(provider: str) -> str:
    return f"AIR_PROVIDERS__{provider}_API_KEY".upper()


def market_data_status(
    *,
    store: MarketDataStore,
    calendars: MarketCalendars,
    clock: Clock,
    config: MarketDataConfig,
) -> MarketDataStatus:
    """The current value of each target and each configured currency pair, with its
    freshness at the time of the call and the last attempt when it did not answer."""
    now = clock.now()
    attempts = store.attempts()
    targets = build_targets(store.target_inputs(), config)
    inputs = {each.instrument_id: each for each in store.target_inputs()}
    current = store.current_prices({t.instrument_id: t.source for t in targets})
    rows = []
    for target in targets:
        value = current.get(target.instrument_id)
        each = inputs[target.instrument_id]
        subject = subject_of_instrument(target.instrument_id)
        last = attempts.get((subject, target.source))
        state, reason = _shown(last)
        ends = failure_wait_ends(
            last,
            now,
            config,
            with_override=target.symbol_override is not None
            or target.override_conflict,
        )
        rows.append(
            PriceRow(
                instrument_id=target.instrument_id,
                name=each.name,
                isin=target.isin,
                market=target.market,
                group=target.group,
                benchmark_markets=each.benchmark_markets,
                routed_source=target.source,
                as_of=None if value is None else value.as_of,
                source=None if value is None else value.source,
                freshness=(
                    Freshness.MISSING
                    if value is None
                    else value_freshness(
                        calendars,
                        config.calendars.get(target.market),
                        value.as_of,
                        now,
                        config.max_age_days,
                    )
                ),
                attempt_state=state,
                attempt_reason=reason,
                retry_after=(
                    None
                    if ends is None
                    else ends.astimezone(ZoneInfo(config.timezone)).date()
                ),
            )
        )
    rows.sort(key=lambda r: (r.group, (r.name or r.isin).casefold(), r.instrument_id))

    rates = store.current_rates(config.fx_source)
    pairs = []
    for currency in config.currencies:
        if currency == config.base_currency:
            continue
        found = rates.get((currency, config.base_currency))
        state, reason = _shown(
            attempts.get(
                (subject_of_pair(currency, config.base_currency), config.fx_source)
            )
        )
        pairs.append(
            FxRow(
                base=currency,
                quote=config.base_currency,
                as_of=None if found is None else found.as_of,
                source=None if found is None else found.source,
                freshness=(
                    Freshness.MISSING
                    if found is None
                    else value_freshness(
                        calendars,
                        config.fx_calendar,
                        found.as_of,
                        now,
                        config.max_age_days,
                    )
                ),
                attempt_state=state,
                attempt_reason=reason,
            )
        )

    configured = {config.base_currency, *config.currencies}
    unconfigured = Counter(t.currency for t in targets if t.currency not in configured)
    unkeyed = Counter(
        t.source
        for t in targets
        if t.source in config.providers
        and t.source != config.fx_source
        and not config.providers[t.source].has_key
    )
    return MarketDataStatus(
        max_age_days=config.max_age_days,
        prices=tuple(rows),
        fx=tuple(pairs),
        benchmarks_not_chosen=config.benchmark_markets_unset,
        currencies_without_rate=tuple(sorted(unconfigured.items())),
        missing_keys=tuple(
            MissingKey(_key_variable(name), count)
            for name, count in sorted(unkeyed.items())
        ),
    )
