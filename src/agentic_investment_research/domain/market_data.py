"""Prices, exchange rates and the rules around them (spec 012, data-model.md).

Plain values and pure functions. Nothing here reads a calendar or the clock: callers
pass the session closes as values. A value is never computed from other values and never
moved to another date.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from enum import IntEnum, StrEnum
from typing import Protocol


class FetchState(StrEnum):
    FETCHED = "fetched"
    # The provider gave a value that is stored already, or the target was not due
    UNCHANGED = "unchanged"
    FAILED = "failed"
    NOT_FETCHED = "not_fetched"


class Reason(StrEnum):
    """Why a target is `failed` or `not_fetched`."""

    TIMEOUT = "timeout"
    HTTP_ERROR = "http_error"
    RATE_LIMIT = "rate_limit"
    UNAUTHORISED = "unauthorised"
    NOT_FOUND = "not_found"
    INVALID_RESPONSE = "invalid_response"
    CURRENCY_MISMATCH = "currency_mismatch"
    NO_API_KEY = "no_api_key"
    NO_SOURCE = "no_source"
    SYMBOL_NOT_FOUND = "symbol_not_found"
    AMBIGUOUS_SYMBOL = "ambiguous_symbol"


class Note(StrEnum):
    """Informational, stored with a price."""

    NOT_A_SESSION = "not_a_session"
    CURRENCY_FROM_OVERRIDE = "currency_from_override"


class Group(IntEnum):
    """The fetch order of the groups (REQ-017)."""

    HOLDING = 0
    BENCHMARK = 1
    WATCHLIST = 2  # not a setting: the priority order of a group


class Freshness(StrEnum):
    FRESH = "fresh"
    STALE = "stale"
    MISSING = "missing"
    # Only `status` uses these two
    NOT_CHOSEN = "not_chosen"
    NO_RATE_CONFIGURED = "no_rate_configured"


def _aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} has no timezone")


def _positive(value: Decimal, name: str) -> None:
    if not value.is_finite() or value <= 0:
        raise ValueError(f"{name} must be a finite number above 0")


@dataclass(frozen=True, kw_only=True)
class PricePoint:
    """One end-of-day price of one instrument. `published_at` is the market close of
    `as_of`, the time it became public (REQ-007).

    A bar of a history also has the day's `high` and `low`, as the provider gave them
    (spec 013, REQ-008), and `volume_adjusted`: whether the provider already adjusted the
    volume for splits. The prices of a bar are never adjusted here.
    """

    instrument_id: int
    as_of: date
    close: Decimal
    volume: int | None
    currency: str
    adjusted: bool
    source: str
    retrieved_at: datetime
    published_at: datetime
    note: Note | None = None
    high: Decimal | None = None
    low: Decimal | None = None
    volume_adjusted: bool = False

    def __post_init__(self) -> None:
        _positive(self.close, "close")
        _aware(self.retrieved_at, "retrieved_at")
        _aware(self.published_at, "published_at")
        if self.high is not None:
            _positive(self.high, "high")
            if self.close > self.high:
                raise ValueError("close must not be above high")
        if self.low is not None:
            _positive(self.low, "low")
            if self.close < self.low:
                raise ValueError("close must not be below low")
        if self.high is not None and self.low is not None and self.high < self.low:
            raise ValueError("high must not be below low")


@dataclass(frozen=True, kw_only=True)
class FxRate:
    """One daily rate: one `base` is worth `rate` of `quote`."""

    base: str
    quote: str
    as_of: date
    rate: Decimal
    source: str
    retrieved_at: datetime
    published_at: datetime

    def __post_init__(self) -> None:
        _positive(self.rate, "rate")
        if self.base == self.quote:
            raise ValueError("base and quote must be different currencies")
        _aware(self.retrieved_at, "retrieved_at")
        _aware(self.published_at, "published_at")


@dataclass(frozen=True, kw_only=True)
class Target:
    """One instrument to price in one update. Never logged: it names an instrument.

    `routes` is the ordered list of the providers that may serve it (spec 028).
    `source` is the provider that holds its current data: the one that served it in this
    update, or else the one with the newest stored price (`current_source`)."""

    instrument_id: int
    isin: str
    group: Group
    market: str
    currency: str
    source: str
    current_as_of: date | None  # of the stored current value, None when missing
    routes: tuple[str, ...] = ()
    # The latest stored price date of each source
    as_of_by_source: Mapping[str, date] = field(default_factory=dict)
    # The symbol that the overrides give for each provider that has one
    symbol_overrides: Mapping[str, str] = field(default_factory=dict)
    # The providers for which two overrides give different symbols
    override_conflicts: frozenset[str] = frozenset()
    # The benchmark of a market, whether or not it is also held: its split list is
    # fetched even with adjusted prices off (spec 034, REQ-014)
    benchmark: bool = False
    # The last date of an instrument sold inside a configured period (or a later one of
    # its transactions): it gets a split list and no price (spec 034, REQ-014)
    sold_on: date | None = None

    def as_of_of(self, source: str) -> date | None:
        """The latest stored price date of a source."""
        return self.as_of_by_source.get(source)

    def override_for(self, provider: str) -> str | None:
        return self.symbol_overrides.get(provider)

    def conflicts_for(self, provider: str) -> bool:
        return provider in self.override_conflicts

    def served_by(self, source: str) -> "Target":
        """The same target, once `source` has served it."""
        return replace(self, source=source)


def freshness(closes_after: Sequence[datetime], max_age: int) -> Freshness:
    """`stale` when more than `max_age` sessions have closed since the value's own.

    `closes_after` holds the closes of the sessions after the as-of date's, up to now,
    which the caller reads from the market's calendar (research R5).
    """
    return Freshness.STALE if len(closes_after) > max_age else Freshness.FRESH


def newer_close_due(last_retrieved_at: datetime, closes: Sequence[datetime]) -> bool:
    """Whether a session has closed after the last retrieval (research R5)."""
    return any(close > last_retrieved_at for close in closes)


def fetch_order(targets: Iterable[Target]) -> tuple[Target, ...]:
    """Holdings, then benchmarks, then the watchlist. Within a group, a missing value
    first, then the oldest, then by id, so a limited budget rotates (research R9)."""

    def key(target: Target) -> tuple[int, int, date, int]:
        as_of = target.current_as_of
        return (
            target.group,
            0 if as_of is None else 1,
            date.min if as_of is None else as_of,
            target.instrument_id,
        )

    return tuple(sorted(targets, key=key))


class _Dated(Protocol):
    @property
    def as_of(self) -> date: ...
    @property
    def source(self) -> str: ...
    @property
    def retrieved_at(self) -> datetime: ...


def current_value[V: _Dated](points: Iterable[V], routed_source: str) -> V | None:
    """The latest as-of date; on a tie the routed source, then the latest retrieval
    (REQ-011). No value is ever carried to a later date."""
    best: V | None = None
    best_key: tuple[date, bool, datetime] | None = None
    for each in points:
        key = (each.as_of, each.source == routed_source, each.retrieved_at)
        if best_key is None or key > best_key:
            best, best_key = each, key
    return best


def same_value(a: PricePoint | FxRate, b: PricePoint | FxRate) -> bool:
    """Whether two values are the same fact, whatever the time they were retrieved.

    This is the unique key of the stored tables (REQ-010).
    """
    if isinstance(a, PricePoint) and isinstance(b, PricePoint):
        return (
            a.instrument_id,
            a.as_of,
            a.source,
            a.close,
            a.volume,
            a.currency,
            a.adjusted,
            a.high,
            a.low,
            a.volume_adjusted,
        ) == (
            b.instrument_id,
            b.as_of,
            b.source,
            b.close,
            b.volume,
            b.currency,
            b.adjusted,
            b.high,
            b.low,
            b.volume_adjusted,
        )
    if isinstance(a, FxRate) and isinstance(b, FxRate):
        return (a.base, a.quote, a.as_of, a.source, a.rate) == (
            b.base,
            b.quote,
            b.as_of,
            b.source,
            b.rate,
        )
    return False
