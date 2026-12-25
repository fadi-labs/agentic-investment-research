"""Prices and FX: the ports and the values that the market data use cases share (spec
012, research R1).

Adapters turn requests into values and responses into values. `market_requests` sends,
retries and counts every request, `market_update` runs the update and `market_status`
shows what is stored.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Literal, Protocol
from zoneinfo import ZoneInfo

from agentic_investment_research.application.settings.settings_models import (
    PRICE_PROVIDERS,
    RateLimit,
    Settings,
)
from agentic_investment_research.application.transport import ProviderRequest, Response
from agentic_investment_research.domain.market.market_data import (
    FetchState,
    Freshness,
    FxRate,
    Group,
    Note,
    PricePoint,
    Reason,
    Target,
    freshness,
)
from agentic_investment_research.domain.market.price_routing import (
    HOLDINGS_EXPORT as HOLDINGS_EXPORT,  # the price source that makes no provider call
)
from agentic_investment_research.domain.market.price_routing import current_source
from agentic_investment_research.domain.market.structure import StructureParameters
from agentic_investment_research.domain.market.technicals import (
    IndicatorSpec,
    SplitEvent,
)
from agentic_investment_research.domain.performance.returns import period_start
from agentic_investment_research.domain.portfolio.instruments import match_text

SPLITS_FROM = date(1990, 1, 1)  # not a setting: the split list is asked for whole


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


@dataclass(frozen=True)
class RateSeriesResult:
    """The rates of one pair by date, oldest first, or the reason there are none."""

    rates: tuple[tuple[date, Decimal], ...] = ()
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

    def history(
        self, currency: str, base: str, first: date, last: date
    ) -> ProviderRequest:
        """The daily rates of `currency` in the base currency from `first` to `last`
        (spec 034). The request carries the two codes and the range only."""
        ...

    def parse_history(
        self,
        response: Response,
        currency: str,
        base: str,
        first: date,
        last: date,
        today: date,
    ) -> RateSeriesResult:
        """All or nothing: one bad row refuses the whole answer."""
        ...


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

    def remaining(self, provider: str, limit: RateLimit, now: datetime) -> int:
        """Requests left in the current window. 0 when it is full."""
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
    type: str | None = None  # `stock` or `etf`, where known
    # The trade date of the last transaction, given by `past_inputs` only
    last_moved: date | None = None


@dataclass(frozen=True)
class HoldingsPrice:
    """The last price of an instrument in the latest snapshot that holds it."""

    close: Decimal
    currency: str
    as_of: date
    retrieved_at: datetime


@dataclass(frozen=True, kw_only=True)
class HistoryFetch:
    """One answered range request for the rates of a pair over a calendar year (spec
    034, `fx_history_fetches`). `base` is the foreign currency, as in `FxRate`."""

    base: str
    quote: str
    source: str
    year: int
    last_as_of: date  # the newest publication date in the answer
    complete: bool  # the year had ended when it was answered
    fetched_at: datetime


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

    def history_fetches(self, source: str) -> tuple[HistoryFetch, ...]:
        """Every answered range request of the source."""
        ...

    def first_transaction_date(self) -> date | None:
        """The trade date of the oldest stored transaction of any account."""
        ...

    def add_rate_history(self, rates: Sequence[FxRate], fetch: HistoryFetch) -> int:
        """Store the rates of one answer and its fetch row in one transaction, adding
        no rate twice (spec 034, REQ-002). How many rates were added."""
        ...

    def past_inputs(self) -> tuple[TargetInput, ...]:
        """The instruments with a market and a transaction that are neither held in a
        current snapshot nor a benchmark, each with `last_moved`. They get no price;
        their split list is for the returns (spec 034, REQ-014)."""
        ...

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
    # Market or `fallback` to the price sources asked in turn (spec 028)
    routing: Mapping[str, tuple[str, ...]]
    max_wait_seconds: int  # providers.prices.max_wait_seconds
    split_list_max_age_days: int  # providers.prices.split_list_max_age_days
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
    return_periods: tuple[str, ...] = ()  # analytics.return_periods (spec 034)
    # analytics.risk_window_days: how far back the exchange-rate history must reach for
    # the risk measures (spec 035, REQ-004)
    risk_window_days: int = 0
    benchmark_markets_unset: tuple[str, ...] = ()
    watchlist_markets: frozenset[str] = frozenset()

    @classmethod
    def from_settings(cls, settings: Settings) -> "MarketDataConfig":
        providers = settings.providers
        rules: dict[str, ProviderRules] = {
            name: ProviderRules(
                rate_limit=each.rate_limit,
                timeout_seconds=each.timeout_seconds,
                max_retries=each.max_retries,
                has_key=has_key,
            )
            for name, each, has_key in (
                *(
                    (
                        name,
                        getattr(providers, name),
                        key_is_set(getattr(providers, f"{name}_api_key")),
                    )
                    for name in PRICE_PROVIDERS
                ),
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
            routing={
                market: tuple(names)
                for market, names in providers.prices.routing.items()
            },
            max_wait_seconds=providers.prices.max_wait_seconds,
            split_list_max_age_days=providers.prices.split_list_max_age_days,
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
            return_periods=tuple(settings.analytics.return_periods),
            risk_window_days=settings.analytics.risk_window_days,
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

    def routes(self, market: str) -> tuple[str, ...]:
        """The price sources of a market in the order they are asked: its entry, else
        `fallback` (REQ-003)."""
        return self.routing.get(market, self.routing["fallback"])

    def primary(self, market: str) -> str:
        """The first source of a market, for the readers that only break a tie."""
        return self.routes(market)[0]


def key_is_set(secret: object) -> bool:
    value = getattr(secret, "get_secret_value", None)
    return value is not None and bool(value().strip())


# Targets


def _symbol_overrides(
    each: TargetInput, providers: Sequence[str], overrides: Sequence[SymbolOverride]
) -> tuple[dict[str, str], frozenset[str]]:
    """The symbol that the overrides give for each provider, and the providers for which
    they disagree."""
    keys = {
        "isin": each.isin,
        "name": None if each.name is None else match_text(each.name),
        "ticker": None if each.ticker is None else match_text(each.ticker),
    }
    symbols: dict[str, str] = {}
    conflicts: set[str] = set()
    for provider in providers:
        found = {
            o.symbols[provider]
            for o in overrides
            if provider in o.symbols and keys[o.match_on] == o.key
        }
        if len(found) > 1:
            conflicts.add(provider)
        elif found:
            symbols[provider] = found.pop()
    return symbols, frozenset(conflicts)


def build_targets(
    inputs: Sequence[TargetInput], config: MarketDataConfig
) -> tuple[Target, ...]:
    """The instruments to price, each once, in the group of its first use: held, then
    benchmark, then watchlist (REQ-022). Past instruments are not here: they get no
    price (see `sold_targets`)."""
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
        targets.append(_target(each, group, config))
    return tuple(targets)


def sold_targets(
    past: Sequence[TargetInput],
    config: MarketDataConfig,
    today: date,
    first_transaction: date | None,
) -> tuple[Target, ...]:
    """The instruments of `past_inputs` that were held during a configured period, for
    their split lists only (spec 034, REQ-014)."""
    if first_transaction is None or not config.return_periods:
        return ()
    start = min(
        period_start(each, today, first_transaction) for each in config.return_periods
    )
    return tuple(
        _target(each, Group.HOLDING, config, sold_on=each.last_moved)
        for each in past
        if each.last_moved is not None and each.last_moved > start
    )


def _target(
    each: TargetInput,
    group: Group,
    config: MarketDataConfig,
    *,
    sold_on: date | None = None,
) -> Target:
    routes = config.routes(each.mic)
    symbols, conflicts = _symbol_overrides(each, routes, config.overrides)
    return Target(
        instrument_id=each.instrument_id,
        isin=each.isin,
        group=group,
        market=each.mic,
        currency=each.currency,
        source=current_source(routes, each.as_of_by_source),
        current_as_of=each.current_as_of,
        routes=routes,
        as_of_by_source=dict(each.as_of_by_source),
        symbol_overrides=symbols,
        override_conflicts=conflicts,
        benchmark=bool(each.benchmark_markets),
        sold_on=sold_on,
    )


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
class RateHistory:
    """What one update did for the rate history of one currency (spec 034): the
    calendar years fetched, and whether a year failed."""

    currency: str
    years: int = 0
    failed: bool = False
    reason: Reason | None = None  # None for an unexpected error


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
    # Seconds that the run waited for per-second and per-minute windows (spec 028), the
    # most it could, and whether a wait was refused because it did not fit
    waited_seconds: int = 0
    wait_cap_seconds: int = 0
    wait_refused: bool = False
    # Spec 034: the currencies that had a year of rates due. A failure here does not ask
    # for `status`, which shows no request and states the reason per figure
    rate_history: tuple[RateHistory, ...] = ()
    rate_history_failed: bool = False

    @property
    def needs_attention(self) -> bool:
        return any(each.needs_attention for each in self.sources.values()) or any(
            each.needs_attention for each in self.history.values()
        )


# Waits of failed attempts, sessions and freshness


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


def end_of_day(day: date) -> datetime:
    return datetime.combine(day, _DAY_END, tzinfo=UTC)


def today_of(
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
    today = today_of(calendars, now, config, calendar)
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


def _sessions_since(
    calendars: MarketCalendars, calendar: str | None, as_of: date, now: datetime
) -> tuple[datetime, ...] | None:
    """The closes after the as-of date's own, up to now. None when the market has no
    calendar, so that its age cannot be judged."""
    if calendar is None or not calendars.known(calendar):
        return None
    return calendars.closes_between(calendar, end_of_day(as_of), now)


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
