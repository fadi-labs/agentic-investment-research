"""Risk measures over daily returns (spec 035, data-model.md, research R2 and R4 to R6).

Plain values and pure functions on `Decimal`: no I/O, no clock, no float, no logging.
The series come in as values in the base currency, chosen and judged by the application.
A figure that cannot be worked out is a `RiskGap` with its reason: nothing is estimated,
no window is shortened and no holding is given a stand-in series. Nothing is stored.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext
from enum import StrEnum

from agentic_investment_research.domain.performance.valuation import (
    Missing,
    concentration_of,
)
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.domain.portfolio.ledger import (
    CONTEXT,
    EXACT,
    identity_key,
)

_ZERO = Decimal(0)
_ONE = Decimal(1)
_MINUS_ONE = Decimal(-1)
_HUNDRED = Decimal(100)  # not a setting: a percentage is 100 times a ratio
# The annualisation convention of volatility
_TRADING_DAYS = Decimal(252)  # not a setting: trading days in a year
_SQRT_TRADING_DAYS = CONTEXT.sqrt(_TRADING_DAYS)
_MIN_VALUES = 2  # not a setting: a deviation or a covariance needs two values


class RiskReason(StrEnum):
    """Why a figure is unavailable. Declared in the order of precedence (data-model.md):
    when several apply, the first here wins."""

    INSUFFICIENT_HISTORY = "insufficient_history"
    HISTORY_INCOMPLETE = "history_incomplete"
    PRICE_MISSING = "price_missing"
    FX_RATE_MISSING = "fx_rate_missing"
    SPLITS_PENDING = "splits_pending"
    NO_BENCHMARK = "no_benchmark"
    BENCHMARK_HISTORY = "benchmark_history"
    NO_OTHER_HOLDINGS = "no_other_holdings"
    NO_VARIATION = "no_variation"
    NO_PORTFOLIO_VALUE = "no_portfolio_value"
    NO_COVERED_HOLDINGS = "no_covered_holdings"


_ORDER = {reason: position for position, reason in enumerate(RiskReason)}


@dataclass(frozen=True)
class RiskGap:
    """A figure that cannot be known, with what it concerns."""

    reason: RiskReason
    on: date | None = None
    pair: str | None = None


# A figure: a number, or the reason there is none. Never both
type Figure = Decimal | RiskGap


def first_gap(gaps: Iterable[RiskGap]) -> RiskGap:
    """The first reason in the order of precedence, then the earliest date."""
    return min(gaps, key=lambda g: (_ORDER[g.reason], g.on or date.max, g.pair or ""))


@dataclass(frozen=True)
class RiskSeries:
    """The daily values of one listing in the base currency, by date. `gap` says why
    the series cannot be used at all; `stale` marks the newest close as older than the
    freshness limit."""

    instrument: Identity
    values: Mapping[date, Decimal]
    gap: RiskGap | None = None
    stale: bool = False


@dataclass(frozen=True)
class RiskInput:
    """Everything the measures read, as values.

    `weights` are the values of the listings in the base currency, or None for a
    listing left out of the valuation, whose weight is unknown. `benchmarks` holds the
    series of the benchmark of each exchange that has one.
    """

    on: date
    window: int  # analytics.risk_window_days
    min_history: int  # analytics.min_history_days
    series: Mapping[Identity, RiskSeries]
    weights: Mapping[Identity, Decimal | None]
    benchmarks: Mapping[str, RiskSeries]
    incomplete: bool = False
    omitted_count: int = 0

    def __post_init__(self) -> None:
        if (
            min(self.window, self.min_history) < _MIN_VALUES
            or self.min_history > self.window
        ):
            raise ValueError(
                "the window and the minimum history must be 2 or more, "
                "and the minimum history must not be above the window"
            )


@dataclass(frozen=True)
class Window:
    """The returns behind a figure, and the dates they run between."""

    returns_used: int
    window_asked: int
    first: date | None
    last: date | None
    limited_by: Identity | None = None


@dataclass(frozen=True)
class BenchmarkBeta:
    """The beta of a holding or of the portfolio against one exchange's benchmark."""

    exchange: str | None
    beta: Figure
    window: Window | None


@dataclass(frozen=True)
class HoldingRisk:
    """The risk of one listing: its own measures and its correlation to the rest of the
    portfolio. `to_rest_window` is the window that correlation was computed on."""

    instrument: Identity
    window: Window | None
    volatility: Figure
    max_drawdown: Figure
    beta: BenchmarkBeta
    to_rest: Figure
    stale: bool
    to_rest_window: Window | None = None


@dataclass(frozen=True)
class LeftOut:
    """A listing the portfolio figures leave out, with why."""

    instrument: Identity
    reason: RiskReason


@dataclass(frozen=True)
class PortfolioCoverage:
    """The listings the portfolio figures use, at their weights rescaled to 1, and what
    they leave out (REQ-009, research R5)."""

    covered: tuple[Identity, ...]
    weights: Mapping[Identity, Decimal]
    left_out: tuple[LeftOut, ...]
    # The share of the valued portfolio held in the listings left out
    weight_left_out: Decimal
    # Why each listing that is not covered is not
    reasons: Mapping[Identity, RiskReason]


@dataclass(frozen=True)
class PortfolioRisk:
    """The risk of the portfolio as held today at today's weights."""

    window: Window | None
    volatility: Figure
    max_drawdown: Figure
    betas: tuple[BenchmarkBeta, ...]
    weight_left_out: Decimal
    left_out: tuple[LeftOut, ...]
    incomplete: bool
    omitted_count: int
    stale: bool


@dataclass(frozen=True)
class CorrelationCell:
    """The correlation of two listings, with the returns behind it."""

    figure: Figure
    returns_used: int
    limited_by: Identity | None = None
    first: date | None = None
    last: date | None = None


@dataclass(frozen=True)
class CorrelationMatrix:
    """The pairwise correlations of the listings, one row per listing, in a stable
    order. A cell is stored for both orders of a pair, and the diagonal is 1."""

    instruments: tuple[Identity, ...]
    cells: Mapping[tuple[Identity, Identity], CorrelationCell]
    window_asked: int  # the risk window of every pair


@dataclass(frozen=True)
class RiskResult:
    """Everything the risk of a portfolio shows."""

    portfolio: PortfolioRisk
    holdings: tuple[HoldingRisk, ...]
    matrix: CorrelationMatrix


@dataclass(frozen=True)
class TradeSide:
    """What the portfolio's risk and concentration are on one side of a trade."""

    volatility: Figure
    to_portfolio: Figure  # the traded listing against the whole portfolio of this side
    top_n_weight: Figure
    effective_holdings: Figure
    weight_left_out: Decimal
    # The valuation's marks, and whether a series of this side is stale
    incomplete: bool = False
    omitted_count: int = 0
    stale: bool = False


@dataclass(frozen=True)
class TradeEffect:
    """The risk and the concentration before and after a trade in one listing, on one
    set of dates (REQ-012, research R6)."""

    instrument: Identity
    window: Window | None
    before: TradeSide
    after: TradeSide


# The measures (research R2)


def _sum(values: Iterable[Decimal]) -> Decimal:
    """A sum with no rounding."""
    total = _ZERO
    for value in values:
        total = EXACT.add(total, value)
    return total


def daily_returns(values: Mapping[date, Decimal]) -> tuple[Decimal, ...]:
    """The change from one daily value to the next, oldest first: `v / v_before - 1`."""
    dates = sorted(values)
    with localcontext(CONTEXT):
        return tuple(
            values[after] / values[before] - _ONE
            for before, after in zip(dates, dates[1:], strict=False)
        )


def volatility(returns: Sequence[Decimal]) -> Figure:
    """The sample standard deviation of the daily returns times the square root of 252,
    in percent."""
    count = len(returns)
    if count < _MIN_VALUES:
        return RiskGap(RiskReason.INSUFFICIENT_HISTORY)
    with localcontext(CONTEXT):
        mean = _sum(returns) / count
        squares = _sum((each - mean) * (each - mean) for each in returns)
        deviation = CONTEXT.sqrt(squares / (count - 1))
        return deviation * _SQRT_TRADING_DAYS * _HUNDRED


def max_drawdown(returns: Sequence[Decimal]) -> Figure:
    """The largest fall from an earlier peak of the series chained from the daily
    returns, in percent and never below 0."""
    if not returns:
        return RiskGap(RiskReason.INSUFFICIENT_HISTORY)
    with localcontext(CONTEXT):
        level = _ONE
        peak = _ONE
        worst = _ZERO
        for each in returns:
            level = level * (_ONE + each)
            if level > peak:
                peak = level
                continue
            fall = (peak - level) / peak
            if fall > worst:
                worst = fall
        return worst * _HUNDRED


def beta(own: Sequence[Decimal], benchmark: Sequence[Decimal]) -> Figure:
    """The covariance with the benchmark's returns over the benchmark's variance."""
    count = len(own)
    if count < _MIN_VALUES or len(benchmark) != count:
        return RiskGap(RiskReason.INSUFFICIENT_HISTORY)
    with localcontext(CONTEXT):
        own_mean = _sum(own) / count
        benchmark_mean = _sum(benchmark) / count
        covariance = _sum(
            (first - own_mean) * (second - benchmark_mean)
            for first, second in zip(own, benchmark, strict=True)
        )
        variance = _sum(
            (second - benchmark_mean) * (second - benchmark_mean)
            for second in benchmark
        )
        if variance == 0:
            return RiskGap(RiskReason.NO_VARIATION)
        return covariance / variance


def correlation(first: Sequence[Decimal], second: Sequence[Decimal]) -> Figure:
    """The Pearson correlation of two return series, kept within -1 and 1 against
    last-digit rounding."""
    count = len(first)
    if count < _MIN_VALUES or len(second) != count:
        return RiskGap(RiskReason.INSUFFICIENT_HISTORY)
    with localcontext(CONTEXT):
        first_mean = _sum(first) / count
        second_mean = _sum(second) / count
        covariance = _sum(
            (one - first_mean) * (other - second_mean)
            for one, other in zip(first, second, strict=True)
        )
        first_squares = _sum((one - first_mean) * (one - first_mean) for one in first)
        second_squares = _sum(
            (other - second_mean) * (other - second_mean) for other in second
        )
        if first_squares == 0 or second_squares == 0:
            return RiskGap(RiskReason.NO_VARIATION)
        value = covariance / (
            CONTEXT.sqrt(first_squares) * CONTEXT.sqrt(second_squares)
        )
        return max(_MINUS_ONE, min(_ONE, value))


# Aligned dates and the window (research R4)


def _dates_of(series: Sequence[RiskSeries]) -> tuple[date, ...]:
    """The dates every series has a value on, ascending."""
    if not series:
        return ()
    common = set(series[0].values)
    for each in series[1:]:
        common &= set(each.values)
    return tuple(sorted(common))


def _returns_on(
    series: RiskSeries, dates: Sequence[date]
) -> tuple[Decimal, ...] | RiskGap:
    """The returns of one series between the given dates."""
    if series.gap is not None:
        return series.gap
    for day in dates:
        value = series.values.get(day)
        if value is None or value <= 0:
            return RiskGap(RiskReason.PRICE_MISSING, on=day)
    with localcontext(CONTEXT):
        return tuple(
            series.values[after] / series.values[before] - _ONE
            for before, after in zip(dates, dates[1:], strict=False)
        )


def _newest(returns: Sequence[Decimal], asked: int) -> tuple[Decimal, ...]:
    """The newest `asked` returns, or all there are."""
    used = min(len(returns), asked)
    return tuple(returns[len(returns) - used :]) if used else ()


def _window_of(
    dates: Sequence[date],
    returns: Sequence[object],
    asked: int,
    limited_by: Identity | None = None,
) -> Window:
    """The window of the returns used: their number, and the dates they run between."""
    used = min(len(returns), asked)
    if used == 0:
        return Window(0, asked, None, None, limited_by)
    return Window(used, asked, dates[len(returns) - used], dates[-1], limited_by)


# One holding


def _own(
    data: RiskInput, series: RiskSeries
) -> tuple[tuple[date, ...], tuple[Decimal, ...], Window, RiskGap | None]:
    """The holding's own dates, returns and window, and why they cannot be used."""
    dates = _dates_of((series,))
    returns = _returns_on(series, dates)
    if isinstance(returns, RiskGap):
        return dates, (), Window(0, data.window, None, None), returns
    window = _window_of(dates, returns, data.window)
    if len(returns) < data.min_history:
        return dates, returns, window, RiskGap(RiskReason.INSUFFICIENT_HISTORY)
    return dates, returns, window, None


def _benchmark_gap(gap: RiskGap) -> RiskGap:
    """Too little history of a benchmark is its own reason, so that it never reads as
    a problem with the holding's history (REQ-006)."""
    if gap.reason is RiskReason.INSUFFICIENT_HISTORY:
        return RiskGap(RiskReason.BENCHMARK_HISTORY, gap.on, gap.pair)
    return gap


def _holding_beta(data: RiskInput, series: RiskSeries) -> BenchmarkBeta:
    """The beta against the benchmark of the holding's exchange, on the dates both
    have."""
    exchange = series.instrument.mic
    benchmark = None if exchange is None else data.benchmarks.get(exchange)
    if benchmark is None:
        return BenchmarkBeta(exchange, RiskGap(RiskReason.NO_BENCHMARK), None)
    dates = _dates_of((series, benchmark))
    own = _returns_on(series, dates)
    against = _returns_on(benchmark, dates)
    if isinstance(against, RiskGap):
        against = _benchmark_gap(against)
    gaps = [each for each in (own, against) if isinstance(each, RiskGap)]
    if gaps:
        return BenchmarkBeta(exchange, first_gap(gaps), None)
    assert not isinstance(own, RiskGap) and not isinstance(against, RiskGap)
    window = _window_of(dates, own, data.window)
    if len(own) < data.min_history:
        return BenchmarkBeta(exchange, RiskGap(RiskReason.BENCHMARK_HISTORY), window)
    return BenchmarkBeta(
        exchange,
        beta(_newest(own, data.window), _newest(against, data.window)),
        window,
    )


def holding_risk(data: RiskInput, instrument: Identity) -> HoldingRisk:
    """Volatility, maximum drawdown, beta and the correlation to the rest for one
    listing. A listing whose own series cannot be used has that reason on every
    figure."""
    series = data.series.get(instrument)
    if series is None:
        gap = RiskGap(RiskReason.INSUFFICIENT_HISTORY)
        return HoldingRisk(
            instrument,
            None,
            gap,
            gap,
            BenchmarkBeta(instrument.mic, gap, None),
            gap,
            False,
        )
    _dates, returns, window, own_gap = _own(data, series)
    if own_gap is not None:
        return HoldingRisk(
            instrument,
            None if series.gap is not None else window,
            own_gap,
            own_gap,
            BenchmarkBeta(instrument.mic, own_gap, None),
            own_gap,
            series.stale,
        )
    used = _newest(returns, data.window)
    to_rest, to_rest_window = _to_rest(data, instrument)
    return HoldingRisk(
        instrument=instrument,
        window=window,
        volatility=volatility(used),
        max_drawdown=max_drawdown(used),
        beta=_holding_beta(data, series),
        to_rest=to_rest,
        stale=series.stale,
        to_rest_window=to_rest_window,
    )


def _group_key(identity: Identity) -> tuple[str, Identity | None]:
    """The economic position of a listing: its ISIN, or the listing itself."""
    return identity.isin, (identity if identity.isin is None else None)


def _to_rest(data: RiskInput, instrument: Identity) -> tuple[Figure, Window | None]:
    """The holding's correlation to the rest of the portfolio: the covered holdings of
    another ISIN at their weights rescaled to 1, on the dates they share with the
    holding (research R4, R5)."""
    series = data.series.get(instrument)
    if series is None:
        return RiskGap(RiskReason.INSUFFICIENT_HISTORY), None
    own_reason = _unusable(data, series)
    if own_reason is not None:
        return RiskGap(own_reason), None
    coverage = portfolio_coverage(data)
    rest = [
        each for each in coverage.covered if _group_key(each) != _group_key(instrument)
    ]
    total = _sum(coverage.weights[each] for each in rest)
    if not rest or total <= 0:
        return RiskGap(RiskReason.NO_OTHER_HOLDINGS), None
    members = [
        (CONTEXT.divide(coverage.weights[each], total), data.series[each].values)
        for each in rest
    ]
    dates = _dates_of([data.series[each] for each in rest] + [series])
    own = _returns_on(series, dates)
    others = _weighted_returns(members, dates)
    gaps = [each for each in (own, others) if isinstance(each, RiskGap)]
    if gaps:
        return first_gap(gaps), None
    assert not isinstance(own, RiskGap) and not isinstance(others, RiskGap)
    window = _window_of(
        dates,
        own,
        data.window,
        _limited_by(data.series, [*rest, instrument], len(own), data.window),
    )
    if len(own) < data.min_history:
        return RiskGap(RiskReason.INSUFFICIENT_HISTORY), window
    return (
        correlation(_newest(own, data.window), _newest(others, data.window)),
        window,
    )


def _ordered(identities: Iterable[Identity]) -> tuple[Identity, ...]:
    return tuple(sorted(identities, key=identity_key))


# Coverage and the portfolio series (research R5)


def _unusable(data: RiskInput, series: RiskSeries) -> RiskReason | None:
    """Why a listing's own series cannot be used in a figure, or None when it can."""
    if series.gap is not None:
        return series.gap.reason
    dates = _dates_of((series,))
    returns = _returns_on(series, dates)
    if isinstance(returns, RiskGap):
        return returns.reason
    if len(returns) < data.min_history:
        return RiskReason.INSUFFICIENT_HISTORY
    return None


def portfolio_coverage(data: RiskInput) -> PortfolioCoverage:
    """The covered listings at their weights rescaled to 1, and what is left out.

    A listing is covered when its own series has no gap and at least `min_history`
    returns, and when the valuation gave it a value. A listing with no value has an
    unknown weight, so it is left out with `no_portfolio_value` and the valuation's
    incomplete mark is kept by the caller.
    """
    covered: list[Identity] = []
    values: dict[Identity, Decimal] = {}
    reasons: dict[Identity, RiskReason] = {}
    left_out: list[LeftOut] = []
    valued_total = _ZERO
    uncovered = _ZERO
    for instrument in _ordered(data.series):
        reason = _unusable(data, data.series[instrument])
        weight = data.weights.get(instrument)
        if reason is None and weight is None:
            reason = RiskReason.NO_PORTFOLIO_VALUE
        if reason is not None:
            reasons[instrument] = reason
            left_out.append(LeftOut(instrument, reason))
            if weight is not None:
                valued_total = EXACT.add(valued_total, weight)
                uncovered = EXACT.add(uncovered, weight)
            continue
        assert weight is not None
        covered.append(instrument)
        values[instrument] = weight
        valued_total = EXACT.add(valued_total, weight)
    total = _sum(values.values())
    return PortfolioCoverage(
        covered=tuple(covered),
        weights=(
            {
                instrument: CONTEXT.divide(weight, total)
                for instrument, weight in values.items()
            }
            if total > 0
            else {}
        ),
        left_out=tuple(left_out),
        weight_left_out=(
            CONTEXT.divide(uncovered, valued_total) if valued_total > 0 else _ZERO
        ),
        reasons=reasons,
    )


def _weighted_returns(
    members: Sequence[tuple[Decimal, Mapping[date, Decimal]]],
    dates: Sequence[date],
) -> tuple[Decimal, ...] | RiskGap:
    """The return of each aligned date: the sum of weight times holding return."""
    for _weight, values in members:
        for day in dates:
            value = values.get(day)
            if value is None or value <= 0:
                return RiskGap(RiskReason.PRICE_MISSING, on=day)
    found: list[Decimal] = []
    with localcontext(CONTEXT):
        for before, after in zip(dates, dates[1:], strict=False):
            total = _ZERO
            for weight, values in members:
                change = values[after] / values[before] - _ONE
                total = EXACT.add(total, CONTEXT.multiply(weight, change))
            found.append(total)
    return tuple(found)


def _limited_by(
    series: Mapping[Identity, RiskSeries],
    members: Sequence[Identity],
    used: int,
    asked: int,
) -> Identity | None:
    """The member with the fewest returns, when the window is short."""
    if used >= asked or not members:
        return None
    counts = {each: len(series[each].values) - 1 for each in members}
    fewest = min(counts.values())
    if fewest >= asked:
        # Every member has a full window: only their dates differ, so none limits it
        return None
    return _ordered(each for each, count in counts.items() if count == fewest)[0]


def _portfolio_betas(
    data: RiskInput, coverage: PortfolioCoverage
) -> tuple[BenchmarkBeta, ...]:
    """The beta of the portfolio beside each benchmark of an exchange it holds, with no
    blend (REQ-006)."""
    members = [(coverage.weights[i], data.series[i].values) for i in coverage.covered]
    exchanges: list[str] = sorted(
        {
            mic
            for each in coverage.covered
            if (mic := data.series[each].instrument.mic) is not None
        }
    )
    if not exchanges:
        return (BenchmarkBeta(None, RiskGap(RiskReason.NO_BENCHMARK), None),)
    found = []
    for exchange in exchanges:
        benchmark = data.benchmarks.get(exchange)
        if benchmark is None:
            found.append(
                BenchmarkBeta(exchange, RiskGap(RiskReason.NO_BENCHMARK), None)
            )
            continue
        dates = _dates_of([data.series[i] for i in coverage.covered] + [benchmark])
        own = _weighted_returns(members, dates)
        against = _returns_on(benchmark, dates)
        if isinstance(against, RiskGap):
            against = _benchmark_gap(against)
        gaps = [each for each in (own, against) if isinstance(each, RiskGap)]
        if gaps:
            found.append(BenchmarkBeta(exchange, first_gap(gaps), None))
            continue
        assert not isinstance(own, RiskGap) and not isinstance(against, RiskGap)
        window = _window_of(dates, own, data.window)
        if len(own) < data.min_history:
            found.append(
                BenchmarkBeta(exchange, RiskGap(RiskReason.BENCHMARK_HISTORY), window)
            )
            continue
        found.append(
            BenchmarkBeta(
                exchange,
                beta(_newest(own, data.window), _newest(against, data.window)),
                window,
            )
        )
    return tuple(found)


def portfolio_risk(data: RiskInput) -> PortfolioRisk:
    """The portfolio series: the covered holdings at their weights rescaled to 1, on the
    dates they all have."""
    coverage = portfolio_coverage(data)
    stale = any(data.series[each].stale for each in coverage.covered)
    if not coverage.covered:
        gap = RiskGap(RiskReason.NO_COVERED_HOLDINGS)
        return PortfolioRisk(
            None,
            gap,
            gap,
            (BenchmarkBeta(None, gap, None),),
            coverage.weight_left_out,
            coverage.left_out,
            data.incomplete,
            data.omitted_count,
            stale,
        )
    betas = _portfolio_betas(data, coverage)
    if not coverage.weights:
        gap = RiskGap(RiskReason.NO_PORTFOLIO_VALUE)
        return PortfolioRisk(
            None,
            gap,
            gap,
            betas,
            coverage.weight_left_out,
            coverage.left_out,
            data.incomplete,
            data.omitted_count,
            stale,
        )
    members = [(coverage.weights[i], data.series[i].values) for i in coverage.covered]
    dates = _dates_of([data.series[i] for i in coverage.covered])
    returns = _weighted_returns(members, dates)
    if isinstance(returns, RiskGap):
        return PortfolioRisk(
            None,
            returns,
            returns,
            betas,
            coverage.weight_left_out,
            coverage.left_out,
            data.incomplete,
            data.omitted_count,
            stale,
        )
    window = _window_of(
        dates,
        returns,
        data.window,
        _limited_by(data.series, coverage.covered, len(returns), data.window),
    )
    if len(returns) < data.min_history:
        gap = RiskGap(RiskReason.INSUFFICIENT_HISTORY)
        return PortfolioRisk(
            window,
            gap,
            gap,
            betas,
            coverage.weight_left_out,
            coverage.left_out,
            data.incomplete,
            data.omitted_count,
            stale,
        )
    used = _newest(returns, data.window)
    return PortfolioRisk(
        window=window,
        volatility=volatility(used),
        max_drawdown=max_drawdown(used),
        betas=betas,
        weight_left_out=coverage.weight_left_out,
        left_out=coverage.left_out,
        incomplete=data.incomplete,
        omitted_count=data.omitted_count,
        stale=stale,
    )


# The correlation matrix (research R4)


def _pair(data: RiskInput, first: Identity, second: Identity) -> CorrelationCell:
    """The correlation of two listings on the dates both have."""
    own = data.series[first]
    other = data.series[second]
    gaps = [each.gap for each in (own, other) if each.gap is not None]
    if gaps:
        return CorrelationCell(first_gap(gaps), 0, None)
    dates = _dates_of((own, other))
    own_returns = _returns_on(own, dates)
    other_returns = _returns_on(other, dates)
    found = [each for each in (own_returns, other_returns) if isinstance(each, RiskGap)]
    if found:
        return CorrelationCell(first_gap(found), 0, None)
    assert not isinstance(own_returns, RiskGap)
    assert not isinstance(other_returns, RiskGap)
    window = _window_of(
        dates,
        own_returns,
        data.window,
        _limited_by(data.series, (first, second), len(own_returns), data.window),
    )
    used = _newest(own_returns, data.window)
    figure: Figure = (
        RiskGap(RiskReason.INSUFFICIENT_HISTORY)
        if len(own_returns) < data.min_history
        else correlation(used, _newest(other_returns, data.window))
    )
    return CorrelationCell(
        figure, len(used), window.limited_by, window.first, window.last
    )


def _diagonal(data: RiskInput, instrument: Identity) -> CorrelationCell:
    """A listing with itself: 1, with the returns of its own window, or why its
    series cannot be used."""
    series = data.series[instrument]
    reason = _unusable(data, series)
    if reason is not None:
        return CorrelationCell(RiskGap(reason), 0, None)
    dates = _dates_of((series,))
    returns = _returns_on(series, dates)
    assert not isinstance(returns, RiskGap)
    window = _window_of(dates, returns, data.window)
    return CorrelationCell(_ONE, window.returns_used, None, window.first, window.last)


def correlation_matrix(data: RiskInput) -> CorrelationMatrix:
    """The correlation of every pair of listings, each on its own aligned dates, with
    1.00 on the diagonal and the same cell for both orders of a pair."""
    instruments = _ordered(data.series)
    cells: dict[tuple[Identity, Identity], CorrelationCell] = {}
    for first in instruments:
        for second in instruments:
            cells[(first, second)] = (
                _diagonal(data, first)
                if first == second
                else _pair(data, first, second)
            )
    return CorrelationMatrix(instruments, cells, data.window)


def risk_result(data: RiskInput) -> RiskResult:
    """The portfolio, every listing and the matrix, from the same input."""
    return RiskResult(
        portfolio=portfolio_risk(data),
        holdings=tuple(holding_risk(data, each) for each in _ordered(data.series)),
        matrix=correlation_matrix(data),
    )


# The effect of a trade (REQ-012, research R6)


def _concentration_figure(data: RiskInput, n: int) -> tuple[Figure, Figure]:
    """The top-N weight and the effective number of holdings of the values, with the
    listings of one ISIN counted once."""
    values = {
        each: weight
        for each, weight in data.weights.items()
        if weight is not None and each in data.series
    }
    found = concentration_of(values, n)
    if isinstance(found, Missing):
        gap: Figure = RiskGap(RiskReason.NO_PORTFOLIO_VALUE)
        return gap, gap
    top: Figure = (
        RiskGap(RiskReason.NO_PORTFOLIO_VALUE)
        if isinstance(found.top_n_weight, Missing)
        else found.top_n_weight
    )
    effective: Figure = (
        RiskGap(RiskReason.NO_PORTFOLIO_VALUE)
        if isinstance(found.effective_holdings, Missing)
        else found.effective_holdings
    )
    return top, effective


def _side(
    data: RiskInput,
    coverage: PortfolioCoverage,
    dates: Sequence[date],
    own: Sequence[Decimal] | RiskGap,
    traded_reason: RiskReason | None,
    *,
    after: bool,
    window: int,
    min_history: int,
    top_n: int,
) -> TradeSide:
    """One side of the trade: the portfolio's volatility on the common dates, the traded
    listing's correlation to that whole portfolio, and the concentration."""
    stale = any(data.series[each].stale for each in coverage.covered)
    marks = (data.incomplete, data.omitted_count, stale)
    top, effective = _concentration_figure(data, top_n)
    if after and traded_reason is RiskReason.NO_PORTFOLIO_VALUE:
        # Without a value the trade cannot show in the weights either
        top = effective = RiskGap(traded_reason)
    if traded_reason is not None and after:
        # A trade in a listing that is not covered never looks as if it changed nothing
        gap: Figure = RiskGap(traded_reason)
        return TradeSide(gap, gap, top, effective, coverage.weight_left_out, *marks)
    if not coverage.covered or not coverage.weights:
        reason = (
            RiskReason.NO_COVERED_HOLDINGS
            if not coverage.covered
            else RiskReason.NO_PORTFOLIO_VALUE
        )
        gap = RiskGap(reason)
        return TradeSide(gap, gap, top, effective, coverage.weight_left_out, *marks)
    members = [(coverage.weights[i], data.series[i].values) for i in coverage.covered]
    portfolio = _weighted_returns(members, dates)
    if isinstance(portfolio, RiskGap):
        return TradeSide(
            portfolio, portfolio, top, effective, coverage.weight_left_out, *marks
        )
    if len(portfolio) < min_history:
        gap = RiskGap(RiskReason.INSUFFICIENT_HISTORY)
        return TradeSide(gap, gap, top, effective, coverage.weight_left_out, *marks)
    used = _newest(portfolio, window)
    compared: Figure
    if traded_reason is not None:
        compared = RiskGap(traded_reason)
    elif isinstance(own, RiskGap):
        compared = own
    else:
        compared = correlation(_newest(own, window), used)
    return TradeSide(
        volatility=volatility(used),
        to_portfolio=compared,
        top_n_weight=top,
        effective_holdings=effective,
        weight_left_out=coverage.weight_left_out,
        incomplete=data.incomplete,
        omitted_count=data.omitted_count,
        stale=stale,
    )


def trade_effect(
    before: RiskInput,
    after: RiskInput,
    instrument: Identity,
    top_n: int,
) -> TradeEffect:
    """The risk and the concentration before and after a trade in one listing.

    Both sides use one set of dates, the intersection over the covered series held
    before or after, so that a full sale or a new candidate does not move the window
    between the two figures and the difference comes from the trade alone. When the
    traded listing is not covered, the after volatility and both correlations are
    unavailable with its reason, so that a trade never looks as if it changed nothing.
    """
    before_coverage = portfolio_coverage(before)
    after_coverage = portfolio_coverage(after)
    series: dict[Identity, RiskSeries] = {}
    for each in _ordered(set(before_coverage.covered) | set(after_coverage.covered)):
        found = before.series.get(each) or after.series.get(each)
        if found is not None:
            series[each] = found
    dates = _dates_of([series[each] for each in _ordered(series)])
    traded = before.series.get(instrument) or after.series.get(instrument)
    traded_reason = (
        RiskReason.INSUFFICIENT_HISTORY if traded is None else _unusable(before, traded)
    )
    unvalued = any(
        instrument in side.weights and side.weights[instrument] is None
        for side in (before, after)
    )
    if traded_reason is None and unvalued:
        traded_reason = RiskReason.NO_PORTFOLIO_VALUE
    # A listing that is not covered has no returns on the common dates to compare
    own: Sequence[Decimal] | RiskGap = (
        RiskGap(RiskReason.INSUFFICIENT_HISTORY)
        if traded is None or traded_reason is not None
        else _returns_on(traded, dates)
    )
    used = max(len(dates) - 1, 0)
    window = _window_of(
        dates,
        dates[1:],
        before.window,
        _limited_by(series, _ordered(series), used, before.window),
    )
    return TradeEffect(
        instrument=instrument,
        window=window,
        before=_side(
            before,
            before_coverage,
            dates,
            own,
            traded_reason,
            after=False,
            window=before.window,
            min_history=before.min_history,
            top_n=top_n,
        ),
        after=_side(
            after,
            after_coverage,
            dates,
            own,
            traded_reason,
            after=True,
            window=before.window,
            min_history=before.min_history,
            top_n=top_n,
        ),
    )
