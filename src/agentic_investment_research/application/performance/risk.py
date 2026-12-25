"""Risk measures for `status` and the simulations (spec 035, research R3).

The arithmetic is pure domain code. This module reads the stored closes, split lists and
rates through ports, chooses a close and a rate for each date with the rules of the
valuation, and hands the values to the domain. It reads only, never calls a provider and
logs nothing: the caller logs counts only.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from agentic_investment_research.application.clock import Clock, local_date
from agentic_investment_research.application.market.market_data import (
    HOLDINGS_EXPORT,
    MarketCalendars,
    MarketDataStore,
    ProviderDescriptor,
    end_of_day,
    value_freshness,
)
from agentic_investment_research.application.market.price_history import (
    PriceHistoryStore,
)
from agentic_investment_research.application.market.split_lists import (
    SplitListRules,
    SplitLists,
    share_changes,
    split_lists,
)
from agentic_investment_research.application.performance.returns import ReturnsReader
from agentic_investment_research.application.performance.valuation import (
    ValuationConfig,
)
from agentic_investment_research.application.portfolio.positions import AccountRebuild
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.market.market_data import Freshness, PricePoint
from agentic_investment_research.domain.market.price_routing import current_source
from agentic_investment_research.domain.market.technicals import split_adjust
from agentic_investment_research.domain.performance.conversion import RateBook
from agentic_investment_research.domain.performance.figures import Missing, apply_rate
from agentic_investment_research.domain.performance.returns import (
    splits_pending,
    timelines,
)
from agentic_investment_research.domain.performance.risk import (
    RiskGap,
    RiskInput,
    RiskReason,
    RiskResult,
    RiskSeries,
    first_gap,
    risk_result,
)
from agentic_investment_research.domain.performance.valuation import Valuation
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import Identity


@dataclass(frozen=True)
class RiskConfig:
    """What the risk measures read from the settings, as values."""

    valuation: ValuationConfig
    window: int  # analytics.risk_window_days
    min_history: int  # analytics.min_history_days
    split_list_max_age: int  # providers.prices.split_list_max_age_days
    unsignalled: frozenset[str]  # the sources that cannot signal a split

    @classmethod
    def from_settings(
        cls, settings: Settings, providers: Mapping[str, ProviderDescriptor]
    ) -> "RiskConfig":
        return cls(
            valuation=ValuationConfig.from_settings(settings),
            window=settings.analytics.risk_window_days,
            min_history=settings.analytics.min_history_days,
            split_list_max_age=settings.providers.prices.split_list_max_age_days,
            unsignalled=frozenset(
                name
                for name, each in providers.items()
                if not each.volume_split_adjusted
            ),
        )


def _stale(
    calendars: MarketCalendars,
    calendar: str | None,
    as_of: date,
    day: date,
    clock: Clock,
    max_age: int,
) -> bool:
    """Whether a value dated `as_of` is older than the freshness limit at `day`."""
    until = min(end_of_day(day), clock.now())
    return (
        value_freshness(calendars, calendar, as_of, until, max_age) is Freshness.STALE
    )


def _bars(
    identity: Identity,
    number: int | None,
    points: Mapping[int, tuple[PricePoint, ...]],
    config: ValuationConfig,
) -> tuple[PricePoint, ...]:
    """The closes of the one source that serves the instrument now, one per date, oldest
    first. Holdings export prices are not history."""
    if number is None:
        return ()
    stored = [each for each in points.get(number, ()) if not each.adjusted]
    if not stored:
        return ()
    newest: dict[str, date] = {}
    for point in stored:
        newest[point.source] = max(point.as_of, newest.get(point.source, point.as_of))
    source = current_source(
        config.routing.get(identity.mic or "", config.routing["fallback"]), newest
    )
    if source == HOLDINGS_EXPORT:
        return ()
    latest: dict[date, PricePoint] = {}
    for point in stored:
        if point.source != source:
            continue
        known = latest.get(point.as_of)
        if known is None or point.retrieved_at >= known.retrieved_at:
            latest[point.as_of] = point
    return tuple(latest[day] for day in sorted(latest))


def _one_series(
    identity: Identity,
    number: int | None,
    points: Mapping[int, tuple[PricePoint, ...]],
    lists: SplitLists,
    changes: Mapping[Identity, set[date]],
    timeline: Sequence[tuple[date, Decimal]],
    book: RateBook,
    calendars: MarketCalendars,
    config: RiskConfig,
    clock: Clock,
    on: date,
) -> RiskSeries:
    """The daily values of one listing in the base currency, or why there are none
    (research R3).

    The series starts at the first date that has both a close and a rate. From there, a
    session of the listing's calendar without a close is `history_incomplete` and a date
    without a fresh rate is `fx_rate_missing`, both only inside the newest
    `risk_window_days` returns. The split-list rules of the returns apply to every date
    of that window.
    """
    valuation = config.valuation
    bars = _bars(identity, number, points, valuation)
    if not bars:
        return RiskSeries(identity, {}, gap=RiskGap(RiskReason.INSUFFICIENT_HISTORY))
    events = lists.events.get(number, ()) if number is not None else ()
    newest = max(each.as_of for each in bars)
    dates = tuple(each.as_of for each in bars)
    if number in lists.awaited:
        return RiskSeries(identity, {}, gap=RiskGap(RiskReason.SPLITS_PENDING))
    for day in dates[-(config.window + 1) :]:
        if not lists.usable(number, day, config.split_list_max_age) or splits_pending(
            events, changes.get(identity, ()), timeline, day, newest
        ):
            return RiskSeries(
                identity, {}, gap=RiskGap(RiskReason.SPLITS_PENDING, on=day)
            )

    values: dict[date, Decimal] = {}
    closes: dict[date, Decimal] = {}
    pair = f"{identity.currency}/{valuation.base}"
    for bar in split_adjust(bars, events):
        closes[bar.as_of] = bar.close
        if identity.currency == valuation.base:
            values[bar.as_of] = bar.close
            continue
        quote = book.rate(identity.currency, bar.as_of)
        if isinstance(quote, Missing) or _stale(
            calendars,
            valuation.fx_calendar,
            quote.as_of,
            bar.as_of,
            clock,
            valuation.max_age,
        ):
            continue
        values[bar.as_of] = apply_rate(bar.close, quote.stored, quote.direct)
    if not values:
        return RiskSeries(
            identity,
            {},
            gap=RiskGap(RiskReason.FX_RATE_MISSING, on=dates[0], pair=pair),
        )
    start = min(values)
    span = [day for day in dates if day >= start][-(config.window + 1) :]
    gaps = [
        RiskGap(RiskReason.FX_RATE_MISSING, on=day, pair=pair)
        for day in span
        if day not in values
    ]
    calendar = valuation.calendars.get(identity.mic) if identity.mic else None
    if calendar is not None and calendars.known(calendar):
        gaps += [
            RiskGap(RiskReason.HISTORY_INCOMPLETE, on=day)
            for day in calendars.sessions_between(calendar, span[0], span[-1])
            if day not in closes
        ]
    if gaps:
        return RiskSeries(identity, {}, gap=first_gap(gaps))
    return RiskSeries(
        identity,
        {day: values[day] for day in span},
        stale=_stale(calendars, calendar, newest, on, clock, valuation.max_age),
    )


def risk_series(
    rebuilds: Sequence[AccountRebuild],
    instruments: Sequence[Identity],
    reader: ReturnsReader,
    history: PriceHistoryStore,
    market: MarketDataStore,
    calendars: MarketCalendars,
    config: RiskConfig,
    clock: Clock,
) -> dict[Identity, RiskSeries]:
    """One series per instrument, in the base currency, from what is stored. Reads only,
    and never calls a provider."""
    valuation = config.valuation
    on = local_date(clock, valuation.zone)
    known = reader.instruments()
    ids = {identity: info.id for identity, info in known.items()}
    wanted = {each: ids[each] for each in instruments if each in ids}
    points = reader.price_points(sorted(set(wanted.values())), on) if wanted else {}
    lists = split_lists(
        wanted,
        points,
        history,
        market,
        SplitListRules(
            zone=valuation.zone,
            routing=valuation.routing,
            unsignalled=config.unsignalled,
        ),
    )
    changes = share_changes(rebuilds)
    held = timelines([each.rebuilt for each in rebuilds])
    book = RateBook.from_rates(
        valuation.base,
        valuation.currencies,
        valuation.fx_source,
        reader.base_rates(valuation.base, on),
    )
    return {
        identity: _one_series(
            identity,
            wanted.get(identity),
            points,
            lists,
            changes,
            held.get(identity, ()),
            book,
            calendars,
            config,
            clock,
            on,
        )
        for identity in instruments
    }


@dataclass(frozen=True)
class RiskStatus:
    """What `status` prints of the risk. It names instruments: never logged."""

    result: RiskResult | None
    names: Mapping[Identity, str]  # for the terminal only
    base: str
    empty: bool
    failed: bool = False

    def _figures(self) -> list[object]:
        found: list[object] = []
        if self.result is None:
            return found
        portfolio = self.result.portfolio
        found += [portfolio.volatility, portfolio.max_drawdown]
        found += [each.beta for each in portfolio.betas]
        for holding in self.result.holdings:
            found += [
                holding.volatility,
                holding.max_drawdown,
                holding.beta.beta,
                holding.to_rest,
            ]
        matrix = self.result.matrix
        for position, first in enumerate(matrix.instruments):
            found += [
                matrix.cells[(first, second)].figure
                for second in matrix.instruments[position + 1 :]
            ]
        return found

    @property
    def reasons(self) -> Counter[RiskReason]:
        return Counter(
            each.reason for each in self._figures() if isinstance(each, RiskGap)
        )

    @property
    def counts(self) -> dict[str, int]:
        """The fields of the log line: counts only (REQ-016)."""
        figures = self._figures()
        return {
            "computed": sum(isinstance(each, Decimal) for each in figures),
            "unavailable": sum(isinstance(each, RiskGap) for each in figures),
        }


def risk_status(
    rebuilds: Sequence[AccountRebuild],
    valuation: Valuation,
    reader: ReturnsReader,
    history: PriceHistoryStore,
    market: MarketDataStore,
    calendars: MarketCalendars,
    config: RiskConfig,
    clock: Clock,
) -> RiskStatus:
    """The risk of the portfolio and of each holding at the end of today in
    `markets.timezone`, from what is stored. Reads only, and never calls a provider."""
    known = reader.instruments()
    names = {
        identity: info.name for identity, info in known.items() if info.name is not None
    }
    if not valuation.holdings:
        return RiskStatus(None, names, config.valuation.base, empty=True)
    benchmarks = reader.benchmarks()
    held = [holding.instrument for holding in valuation.holdings]
    wanted = [*held, *benchmarks.values()]
    series = risk_series(
        rebuilds, wanted, reader, history, market, calendars, config, clock
    )
    result = risk_result(
        RiskInput(
            on=valuation.on,
            window=config.window,
            min_history=config.min_history,
            series={each: series[each] for each in held},
            weights={
                holding.instrument: (
                    holding.value_base.value
                    if isinstance(holding.value_base, Amount)
                    else None
                )
                for holding in valuation.holdings
            },
            benchmarks={
                exchange: series[identity]
                for exchange, identity in benchmarks.items()
                if identity in series
            },
            incomplete=valuation.portfolio.coverage.incomplete,
            omitted_count=valuation.portfolio.coverage.left_out,
        )
    )
    return RiskStatus(result, names, config.valuation.base, empty=False)
