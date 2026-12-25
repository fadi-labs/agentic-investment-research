"""Technical indicators and the history they are computed from (spec 013).

Plain values and pure functions on `Decimal`: no I/O, no clock, no float. Every period,
lookback and switch comes in as a parameter of an `IndicatorSpec`, so nothing here is a
business value. The formulas are those of spec REQ-012; the working precision is the one
technical constant.
"""

import hashlib
import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import (
    ROUND_HALF_EVEN,
    Context,
    Decimal,
    DivisionByZero,
    InvalidOperation,
    Overflow,
    localcontext,
)
from enum import StrEnum
from typing import Literal, get_args

from agentic_investment_research.domain.market.market_data import PricePoint

# Exact decimal arithmetic at a fixed precision, rounded half to even (research R8). Values
# are stored unrounded at this precision and rounded only when shown
_PRECISION = 34  # not a setting: decimal digits of the arithmetic (research R8)
CONTEXT = Context(
    prec=_PRECISION,
    rounding=ROUND_HALF_EVEN,
    traps=[InvalidOperation, DivisionByZero, Overflow],
)
# Wide enough to write any number that a provider gives, so that a canonical form never
# rounds
_EXACT = Context(prec=100)  # not a setting: exact for the ratios of splits

IndicatorName = Literal[
    "sma",
    "ema",
    "macd",
    "rsi",
    "atr",
    "range_52w",
    "volume_ratio",
    "relative_strength",
]
INDICATOR_NAMES: tuple[str, ...] = get_args(IndicatorName)
Component = Literal["", "line", "signal", "histogram", "from_high", "from_low"]
Status = Literal["ok", "unavailable"]
type Parameters = tuple[tuple[str, int], ...]


class Unavailable(StrEnum):
    """Why an indicator has no value (REQ-014). Stored as text."""

    INSUFFICIENT_HISTORY = "insufficient_history"
    NO_HISTORY = "no_history"
    SPLITS_PENDING = "splits_pending"
    NO_BENCHMARK = "no_benchmark"
    BENCHMARK_HISTORY = "benchmark_history"
    OWN_BENCHMARK = "own_benchmark"
    MISSING_VOLUME = "missing_volume"
    NO_VOLUME = "no_volume"
    MISSING_HIGH_LOW = "missing_high_low"
    NO_PRICE_CHANGE = "no_price_change"


class HistoryState(StrEnum):
    """How complete the history of an instrument is, as `status` shows it."""

    COMPLETE = "complete"
    LIMITED = "limited"
    PENDING = "pending"
    FAILED = "failed"
    NO_SOURCE = "no_source"


@dataclass(frozen=True)
class Bar:
    """One session of a worked-out series. Never stored (data-model.md)."""

    as_of: date
    close: Decimal
    high: Decimal | None = None
    low: Decimal | None = None
    volume: Decimal | None = None


@dataclass(frozen=True)
class SplitEvent:
    """One split: the shares after it over the shares before it, kept as two exact
    numbers so that 2-for-3 loses nothing to a repeating decimal."""

    ex_date: date
    new: Decimal
    old: Decimal

    def __post_init__(self) -> None:
        for number in (self.new, self.old):
            if not number.is_finite() or number <= 0:
                raise ValueError("a split ratio needs two finite numbers above 0")


def _sorted_parameters(parameters: Iterable[tuple[str, int]]) -> Parameters:
    return tuple(sorted(parameters))


@dataclass(frozen=True)
class IndicatorSpec:
    """One configured indicator with its parameters (one per configured period)."""

    name: str
    parameters: Parameters = ()

    def __post_init__(self) -> None:
        if self.name not in INDICATOR_NAMES:
            raise ValueError(f"unknown indicator {self.name}")
        object.__setattr__(self, "parameters", _sorted_parameters(self.parameters))

    def value(self, parameter: str) -> int:
        return dict(self.parameters)[parameter]


@dataclass(frozen=True)
class IndicatorResult:
    """One indicator value, or the reason there is none (REQ-014).

    A result is `ok` with a value and no reason, or `unavailable` with a reason and no
    value. Nothing is estimated, carried forward or filled in.
    """

    name: str
    parameters: Parameters = ()
    component: str = ""
    value: Decimal | None = None
    reason: Unavailable | None = None
    needed: int | None = None
    available: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "parameters", _sorted_parameters(self.parameters))
        if self.value is not None and self.reason is not None:
            raise ValueError("an unavailable result has a reason and no value")
        if self.value is None and self.reason is None:
            raise ValueError("a result needs a value or a reason")
        if self.value is not None and not self.value.is_finite():
            raise ValueError("a value must be finite")
        counted = self.reason in (
            Unavailable.INSUFFICIENT_HISTORY,
            Unavailable.BENCHMARK_HISTORY,
        )
        if (self.needed is None) != (self.available is None) or (
            self.needed is not None and not counted
        ):
            raise ValueError(
                "needed and available go together, with a history that is too short"
            )
        if self.reason is Unavailable.INSUFFICIENT_HISTORY and self.needed is None:
            raise ValueError("a short history says how many sessions it needed")

    @property
    def status(self) -> Status:
        return "ok" if self.value is not None else "unavailable"


def needs(spec: IndicatorSpec) -> int | None:
    """The fewest bars that give an `ok` value (spec REQ-012). None for the 52-week
    range, which needs a span of dates and not a count."""
    match spec.name:
        case "sma" | "ema":
            return spec.value("period")
        case "macd":
            return spec.value("slow") + spec.value("signal") - 1
        case "rsi" | "atr" | "volume_ratio":
            return spec.value("period") + 1
        case "relative_strength":
            return spec.value("lookback_days") + 1
        case _:
            return None


# The series (REQ-005, REQ-009)


def _product(numbers: Iterable[Decimal]) -> Decimal:
    found = Decimal(1)
    for number in numbers:
        found *= number
    return found


def split_adjust(
    points: Sequence[PricePoint],
    splits: Iterable[SplitEvent],
    *,
    volume_adjusted: bool | None = None,
) -> tuple[Bar, ...]:
    """The split-adjusted series, oldest first. Dividends are not adjusted.

    Each price of a bar dated before an ex-date is divided by the ratio of that split
    (new over old), for every split after the bar, and its volume multiplied by the
    same factor, unless the provider already adjusted the volume. `volume_adjusted`
    says so for the whole series; left out, each bar's own flag decides. The bars are
    never changed: the adjusted series is worked out each time and never stored.
    """
    ordered = sorted(points, key=lambda each: each.as_of)
    if len({each.as_of for each in ordered}) != len(ordered):
        raise ValueError("a series has one bar for each date")
    events = tuple(splits)
    found = []
    with localcontext(CONTEXT):
        for each in ordered:
            later = [event for event in events if each.as_of < event.ex_date]
            new = _product(event.new for event in later)
            old = _product(event.old for event in later)
            volume = None if each.volume is None else Decimal(each.volume)
            adjusted_volume = (
                volume_adjusted if volume_adjusted is not None else each.volume_adjusted
            )
            if not later:
                found.append(Bar(each.as_of, each.close, each.high, each.low, volume))
                continue
            found.append(
                Bar(
                    as_of=each.as_of,
                    close=each.close * old / new,
                    high=_scaled(each.high, old, new),
                    low=_scaled(each.low, old, new),
                    volume=volume if adjusted_volume else _scaled(volume, new, old),
                )
            )
    return tuple(found)


def _scaled(
    value: Decimal | None, numerator: Decimal, denominator: Decimal
) -> Decimal | None:
    return None if value is None else value * numerator / denominator


def history_window(bars: Iterable[Bar], history_days: int) -> tuple[Bar, ...]:
    """The newest `history_days` bars, oldest first."""
    ordered = sorted(bars, key=lambda each: each.as_of)
    return tuple(ordered[-history_days:])


def canonical_number(value: Decimal | None) -> str | None:
    """A number written the same way whatever its scale or exponent."""
    if value is None:
        return None
    return format(value.normalize(_EXACT), "f")


def _canonical_bars(bars: Iterable[Bar]) -> list[list[str | None]]:
    return [
        [
            each.as_of.isoformat(),
            canonical_number(each.close),
            canonical_number(each.high),
            canonical_number(each.low),
            canonical_number(each.volume),
        ]
        for each in sorted(bars, key=lambda each: each.as_of)
    ]


def series_key(
    window: Iterable[Bar],
    splits: Iterable[SplitEvent],
    benchmark_window: Iterable[Bar] | None = None,
    *,
    adjustment: str = "split",
) -> str:
    """A SHA-256 of the inputs of an indicator value: the bars used, the split events
    applied and, for relative strength, the benchmark's bars. Equal inputs give equal
    keys whatever their order (REQ-016); the key is what makes a value stored once."""
    document = {
        "adjustment": adjustment,
        "bars": _canonical_bars(window),
        "splits": sorted(
            [
                event.ex_date.isoformat(),
                canonical_number(event.new),
                canonical_number(event.old),
            ]
            for event in splits
        ),
        "benchmark": (
            None if benchmark_window is None else _canonical_bars(benchmark_window)
        ),
    }
    text = json.dumps(document, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def parameters_key(parameters: Parameters) -> str:
    """The parameters of an indicator as canonical JSON, for its unique key."""
    return json.dumps(dict(parameters), sort_keys=True, separators=(",", ":"))


def split_list_key(events: Iterable[SplitEvent]) -> str:
    """A SHA-256 of a split list: the same events in any order give the same key, and an
    empty list has a key too (data-model.md, `split_lists`)."""
    document = sorted(
        [
            event.ex_date.isoformat(),
            canonical_number(event.new),
            canonical_number(event.old),
        ]
        for event in events
    )
    text = json.dumps(document, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def history_state(
    *,
    has_source: bool,
    sessions: int,
    history_days: int,
    oldest: date | None,
    asked_from: date | None,
    failed: bool,
    waiting: bool,
    splits_pending: bool,
) -> HistoryState:
    """How complete a history is (data-model.md, "State transitions of a history").

    `waiting` is a history that no request was left for (budget). A history is `limited`
    when it has fewer sessions than asked for and its oldest bar is after the first
    session that was asked for: the provider has no older ones. A provider that skipped
    a session inside the window does not make it limited.
    """
    if not has_source:
        return HistoryState.NO_SOURCE
    if failed:
        return HistoryState.FAILED
    if sessions == 0 or waiting or splits_pending:
        return HistoryState.PENDING
    if sessions >= history_days:
        return HistoryState.COMPLETE
    if asked_from is not None and oldest is not None and oldest <= asked_from:
        return HistoryState.COMPLETE
    return HistoryState.LIMITED


# The indicators (REQ-012 to REQ-014). Each takes the window, oldest first, already
# split-adjusted when the settings say so, and returns results that are `ok` or say why
# there is no value. Nothing is estimated, carried forward or filled in.

_PERCENT = Decimal(100)  # not a setting: a percentage is a ratio times 100
_SMOOTHING = Decimal(2)  # not a setting: the 2 of alpha = 2 / (period + 1)
_RANGE_DAYS = 364  # not a setting: 52 weeks of 7 days, the definition of the range


def _short(
    name: str,
    parameters: Parameters,
    component: str,
    needed: int,
    available: int,
) -> IndicatorResult:
    return IndicatorResult(
        name,
        parameters,
        component,
        reason=Unavailable.INSUFFICIENT_HISTORY,
        needed=needed,
        available=available,
    )


def _gone(
    name: str, parameters: Parameters, component: str, reason: Unavailable
) -> IndicatorResult:
    return IndicatorResult(name, parameters, component, reason=reason)


def _ok(
    name: str, parameters: Parameters, component: str, value: Decimal
) -> IndicatorResult:
    return IndicatorResult(name, parameters, component, value=value)


def _mean(values: Sequence[Decimal]) -> Decimal:
    return sum(values, Decimal(0)) / len(values)


def sma(bars: Sequence[Bar], period: int) -> IndicatorResult:
    """The mean of the last `period` closes."""
    parameters: Parameters = (("period", period),)
    if len(bars) < period:
        return _short("sma", parameters, "", period, len(bars))
    with localcontext(CONTEXT):
        return _ok("sma", parameters, "", _mean([b.close for b in bars[-period:]]))


def _ema_series(values: Sequence[Decimal], period: int) -> list[Decimal]:
    """The EMA after each value from the `period`-th on, seeded with the mean of the
    first `period` values. The caller has checked there are enough values."""
    alpha = _SMOOTHING / (period + 1)
    found = [_mean(values[:period])]
    for each in values[period:]:
        found.append(found[-1] + alpha * (each - found[-1]))
    return found


def ema(bars: Sequence[Bar], period: int) -> IndicatorResult:
    """Seeded with the mean of the window's first `period` closes, then
    `ema = ema_prev + alpha (close - ema_prev)`, `alpha = 2 / (period + 1)`."""
    parameters: Parameters = (("period", period),)
    if len(bars) < period:
        return _short("ema", parameters, "", period, len(bars))
    with localcontext(CONTEXT):
        return _ok(
            "ema", parameters, "", _ema_series([b.close for b in bars], period)[-1]
        )


def macd(
    bars: Sequence[Bar], fast: int, slow: int, signal: int
) -> tuple[IndicatorResult, IndicatorResult, IndicatorResult]:
    """Line, signal and histogram. Both EMAs start at the window's `slow`-th session,
    each seeded with the mean of its own last `fast` or `slow` closes there."""
    parameters: Parameters = (("fast", fast), ("signal", signal), ("slow", slow))
    need = slow + signal - 1
    if len(bars) < need:
        return tuple(  # type: ignore[return-value]
            _short("macd", parameters, component, need, len(bars))
            for component in ("line", "signal", "histogram")
        )
    with localcontext(CONTEXT):
        closes = [b.close for b in bars]
        fast_ema = _mean(closes[slow - fast : slow])
        slow_ema = _mean(closes[:slow])
        fast_alpha = _SMOOTHING / (fast + 1)
        slow_alpha = _SMOOTHING / (slow + 1)
        line = [fast_ema - slow_ema]
        for each in closes[slow:]:
            fast_ema += fast_alpha * (each - fast_ema)
            slow_ema += slow_alpha * (each - slow_ema)
            line.append(fast_ema - slow_ema)
        signal_value = _ema_series(line, signal)[-1]
        return (
            _ok("macd", parameters, "line", line[-1]),
            _ok("macd", parameters, "signal", signal_value),
            _ok("macd", parameters, "histogram", line[-1] - signal_value),
        )


def _wilder(values: Sequence[Decimal], period: int) -> Decimal:
    """The first average is the mean of the first `period` values, then
    `avg = (avg_prev x (period - 1) + x) / period`."""
    average = _mean(values[:period])
    for each in values[period:]:
        average = (average * (period - 1) + each) / period
    return average


def rsi(bars: Sequence[Bar], period: int) -> IndicatorResult:
    """Wilder's RSI of the close-to-close changes: 100 when there is no loss."""
    parameters: Parameters = (("period", period),)
    if len(bars) < period + 1:
        return _short("rsi", parameters, "", period + 1, len(bars))
    with localcontext(CONTEXT):
        changes = [b.close - a.close for a, b in zip(bars, bars[1:], strict=False)]
        gain = _wilder([max(change, Decimal(0)) for change in changes], period)
        loss = _wilder([max(-change, Decimal(0)) for change in changes], period)
        if gain == 0 and loss == 0:
            return _gone("rsi", parameters, "", Unavailable.NO_PRICE_CHANGE)
        if loss == 0:
            return _ok("rsi", parameters, "", _PERCENT)
        return _ok("rsi", parameters, "", _PERCENT - _PERCENT / (1 + gain / loss))


def true_range(before: Bar, bar: Bar) -> Decimal:
    """The true range of `bar`: the largest of its high - low and the distances of its
    high and of its low from the close of the session `before`. Both the ATR here and
    the rejection of a zone (spec 032) use it. `bar` needs its high and low."""
    assert bar.high is not None and bar.low is not None
    with localcontext(CONTEXT):
        return max(
            bar.high - bar.low,
            abs(bar.high - before.close),
            abs(bar.low - before.close),
        )


def atr(bars: Sequence[Bar], period: int) -> IndicatorResult:
    """Wilder's average of the true ranges, from the second bar. Every bar of the window
    needs its high and low, because the smoothing carries every bar."""
    parameters: Parameters = (("period", period),)
    if len(bars) < period + 1:
        return _short("atr", parameters, "", period + 1, len(bars))
    if any(b.high is None or b.low is None for b in bars[1:]):
        return _gone("atr", parameters, "", Unavailable.MISSING_HIGH_LOW)
    with localcontext(CONTEXT):
        ranges = [
            true_range(before, each)
            for before, each in zip(bars, bars[1:], strict=False)
        ]
        return _ok("atr", parameters, "", _wilder(ranges, period))


def range_52w(bars: Sequence[Bar]) -> tuple[IndicatorResult, IndicatorResult]:
    """The distance of the close from the highest high and the lowest low of the bars
    dated within 52 weeks (364 days) of the newest, in percent. It needs a bar dated on
    or before the start of those weeks; `needed` and `available` are then in days."""
    names = (("from_high", "high"), ("from_low", "low"))
    if not bars:
        return tuple(  # type: ignore[return-value]
            _short("range_52w", (), component, _RANGE_DAYS, 0) for component, _ in names
        )
    newest = bars[-1]
    start = date.fromordinal(newest.as_of.toordinal() - _RANGE_DAYS)
    if bars[0].as_of > start:
        reach = (newest.as_of - bars[0].as_of).days
        return tuple(  # type: ignore[return-value]
            _short("range_52w", (), component, _RANGE_DAYS, reach)
            for component, _ in names
        )
    inside = [b for b in bars if b.as_of >= start]
    if any(b.high is None or b.low is None for b in inside):
        return tuple(  # type: ignore[return-value]
            _gone("range_52w", (), component, Unavailable.MISSING_HIGH_LOW)
            for component, _ in names
        )
    with localcontext(CONTEXT):
        highest = max(b.high for b in inside if b.high is not None)
        lowest = min(b.low for b in inside if b.low is not None)
        return (
            _ok("range_52w", (), "from_high", (newest.close / highest - 1) * _PERCENT),
            _ok("range_52w", (), "from_low", (newest.close / lowest - 1) * _PERCENT),
        )


def volume_ratio(bars: Sequence[Bar], period: int) -> IndicatorResult:
    """The volume of the newest session over the mean volume of the `period` before."""
    parameters: Parameters = (("period", period),)
    if len(bars) < period + 1:
        return _short("volume_ratio", parameters, "", period + 1, len(bars))
    used = bars[-(period + 1) :]
    volumes = [b.volume for b in used]
    if any(volume is None for volume in volumes):
        return _gone("volume_ratio", parameters, "", Unavailable.MISSING_VOLUME)
    known = [volume for volume in volumes if volume is not None]
    with localcontext(CONTEXT):
        average = _mean(known[:-1])
        if average == 0:
            return _gone("volume_ratio", parameters, "", Unavailable.NO_VOLUME)
        return _ok("volume_ratio", parameters, "", known[-1] / average)


def relative_strength(
    bars: Sequence[Bar], benchmark: Sequence[Bar] | None, lookback: int
) -> IndicatorResult:
    """`((1 + r_i) / (1 + r_b) - 1) x 100` over `lookback` sessions, with the benchmark's
    bars on or before the newest session of the instrument. A benchmark whose newest
    such bar is older than the instrument's previous session is not used."""
    parameters: Parameters = (("lookback_days", lookback),)
    need = lookback + 1
    if benchmark is None:
        return _gone("relative_strength", parameters, "", Unavailable.NO_BENCHMARK)
    if len(bars) < need:
        return _short("relative_strength", parameters, "", need, len(bars))
    newest = bars[-1].as_of
    usable = [b for b in benchmark if b.as_of <= newest]
    previous = bars[-1 - 1].as_of  # the session before the newest
    if len(usable) < need or usable[-1].as_of < previous:
        return IndicatorResult(
            "relative_strength",
            parameters,
            reason=Unavailable.BENCHMARK_HISTORY,
            needed=need,
            available=len(usable),
        )
    with localcontext(CONTEXT):
        own = bars[-1].close / bars[-need].close
        other = usable[-1].close / usable[-need].close
        return _ok("relative_strength", parameters, "", (own / other - 1) * _PERCENT)


# All the configured indicators of one instrument (REQ-009)

_COMPONENTS: dict[str, tuple[str, ...]] = {
    "macd": ("line", "signal", "histogram"),
    "range_52w": ("from_high", "from_low"),
}


def _components(spec: IndicatorSpec) -> tuple[str, ...]:
    return _COMPONENTS.get(spec.name, ("",))


def result_keys(specs: Iterable[IndicatorSpec]) -> list[tuple[str, str]]:
    """The name and component of every result of the specs, in order."""
    return [(spec.name, each) for spec in specs for each in _components(spec)]


def compute_indicators(
    specs: Iterable[IndicatorSpec],
    bars: Sequence[Bar],
    benchmark: Sequence[Bar] | None,
    *,
    splits_pending: bool = False,
    own_benchmark: bool = False,
) -> tuple[IndicatorResult, ...]:
    """One result for each component of each spec, in order, for the window `bars`
    (oldest first, adjusted as the settings say). With no bars every indicator is
    `no_history`; with splits that cannot be applied yet, `splits_pending`. The
    benchmark's own relative strength is always `own_benchmark`, and a market with no
    benchmark has `no_benchmark` (`benchmark` is None)."""
    found: list[IndicatorResult] = []
    for spec in specs:
        if spec.name == "relative_strength" and own_benchmark:
            found.append(
                _gone(spec.name, spec.parameters, "", Unavailable.OWN_BENCHMARK)
            )
        elif splits_pending or not bars:
            reason = (
                Unavailable.SPLITS_PENDING if splits_pending else Unavailable.NO_HISTORY
            )
            found += [
                _gone(spec.name, spec.parameters, each, reason)
                for each in _components(spec)
            ]
        else:
            found += _one(spec, bars, benchmark)
    return tuple(found)


def _one(
    spec: IndicatorSpec, bars: Sequence[Bar], benchmark: Sequence[Bar] | None
) -> list[IndicatorResult]:
    match spec.name:
        case "sma":
            return [sma(bars, spec.value("period"))]
        case "ema":
            return [ema(bars, spec.value("period"))]
        case "macd":
            return list(
                macd(bars, spec.value("fast"), spec.value("slow"), spec.value("signal"))
            )
        case "rsi":
            return [rsi(bars, spec.value("period"))]
        case "atr":
            return [atr(bars, spec.value("period"))]
        case "range_52w":
            return list(range_52w(bars))
        case "volume_ratio":
            return [volume_ratio(bars, spec.value("period"))]
        case _:
            return [relative_strength(bars, benchmark, spec.value("lookback_days"))]
