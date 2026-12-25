"""In-memory fakes of the market data ports, shared by the unit tests (spec 012).

They keep what they were asked, so a test can check the requests sent, the slots taken
and the waits made. Nothing here sleeps or reads the network.
"""

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from agentic_investment_research.application.market.market_data import (
    HOLDINGS_EXPORT,
    FetchAttempt,
    HistoryFetch,
    HoldingsPrice,
    StoredSymbol,
    TargetInput,
    window_end,
    window_start,
)
from agentic_investment_research.application.market.price_history import (
    IndicatorRow,
    SplitList,
    StoredHistory,
)
from agentic_investment_research.application.market.structure import StructureRow
from agentic_investment_research.application.settings.settings_models import RateLimit
from agentic_investment_research.application.transport import (
    ProviderRequest,
    Response,
)
from agentic_investment_research.domain.market.market_data import (
    FxRate,
    PricePoint,
    current_value,
)
from agentic_investment_research.domain.market.structure import structure_parameters_key
from agentic_investment_research.domain.market.technicals import (
    SplitEvent,
    split_list_key,
)
from agentic_investment_research.infrastructure.clock import FrozenClock

type Answer = Response | Exception


class FakeTransport:
    """Answers each request from a script, in order. A script per provider, or one list
    for all, or a function of the request."""

    def __init__(
        self,
        answers: Sequence[Answer] | Callable[[ProviderRequest], Answer] = (),
    ) -> None:
        self.sent: list[ProviderRequest] = []
        self._answers = answers
        self._position = 0

    def send(self, request: ProviderRequest) -> Response:
        self.sent.append(request)
        if callable(self._answers):
            answer = self._answers(request)
        else:
            answer = self._answers[min(self._position, len(self._answers) - 1)]
            self._position += 1
        if isinstance(answer, Exception):
            raise answer
        return answer


def ok(body: str = "{}") -> Response:
    return Response(200, {}, body)


def status(code: int, body: str = "") -> Response:
    return Response(code, {}, body)


class FakeBudget:
    """A `RequestBudget` in memory, with the windows of the real one."""

    def __init__(self) -> None:
        self.counts: dict[tuple[str, datetime], int] = defaultdict(int)
        self.taken: list[str] = []
        self.pruned: list[datetime] = []

    def take(self, provider: str, limit: RateLimit, now: datetime) -> bool:
        key = (provider, window_start(limit, now))
        if self.counts[key] >= limit.requests:
            return False
        self.counts[key] += 1
        self.taken.append(provider)
        return True

    def exhaust(self, provider: str, limit: RateLimit, now: datetime) -> None:
        key = (provider, window_start(limit, now))
        self.counts[key] = max(self.counts[key], limit.requests)

    def remaining(self, provider: str, limit: RateLimit, now: datetime) -> int:
        return max(
            0, limit.requests - self.counts[(provider, window_start(limit, now))]
        )

    def next_window(self, limit: RateLimit, now: datetime) -> datetime:
        return window_end(limit, now)

    def prune(self, now: datetime) -> None:
        self.pruned.append(now)

    def used(self, provider: str, limit: RateLimit, now: datetime) -> int:
        return self.counts[(provider, window_start(limit, now))]


class RecordingSleeper:
    """Never sleeps. It records the waits, and moves a frozen clock on by them."""

    def __init__(self, clock: FrozenClock | None = None) -> None:
        self.waits: list[float] = []
        self._clock = clock

    def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        if self._clock is not None:
            self._clock.advance(timedelta(seconds=seconds))


class FakeCalendars:
    """Weekdays are sessions, closing at a fixed UTC time per calendar name, with the
    holidays given. Names that are not given are unknown."""

    def __init__(
        self,
        closes: Mapping[str, tuple[int, int]] | None = None,
        holidays: Mapping[str, Sequence[date]] | None = None,
    ) -> None:
        self._closes = dict(closes or {})
        self._holidays = {name: set(days) for name, days in (holidays or {}).items()}

    def known(self, name: str) -> bool:
        return name in self._closes

    def is_session(self, name: str, day: date) -> bool:
        return day.weekday() < 5 and day not in self._holidays.get(name, set())

    def close(self, name: str, day: date) -> datetime | None:
        if not self.is_session(name, day):
            return None
        hour, minute = self._closes[name]
        return datetime(day.year, day.month, day.day, hour, minute, tzinfo=UTC)

    def closes_between(
        self, name: str, after: datetime, until: datetime
    ) -> tuple[datetime, ...]:
        found = []
        day = after.date() - timedelta(days=1)
        while day <= until.date() + timedelta(days=1):
            close = self.close(name, day)
            if close is not None and after < close <= until:
                found.append(close)
            day += timedelta(days=1)
        return tuple(found)

    def today(self, name: str, now: datetime) -> date:
        return now.date()

    def session_back(self, name: str, last: date, count: int) -> date | None:
        day, found = last, 0
        while day >= date(2000, 1, 1):
            if self.is_session(name, day):
                found += 1
                if found == count:
                    return day
            day -= timedelta(days=1)
        return None

    def sessions_between(self, name: str, first: date, last: date) -> tuple[date, ...]:
        days = (first + timedelta(days=n) for n in range((last - first).days + 1))
        return tuple(day for day in days if self.is_session(name, day))


class FakeStore:
    """A `MarketDataStore` in memory, with the rules of the real one."""

    def __init__(self, inputs: Sequence[TargetInput] = ()) -> None:
        self.inputs = list(inputs)
        self.past: list[TargetInput] = []  # sold, with `last_moved`
        self.prices: list[PricePoint] = []
        self.rates: list[FxRate] = []
        self.symbols: dict[tuple[int, str], StoredSymbol] = {}
        self.stored_attempts: dict[tuple[str, str], FetchAttempt] = {}
        self.holdings_prices: dict[int, HoldingsPrice] = {}
        self.saved_attempts: list[FetchAttempt] = []
        self.fetches: list[HistoryFetch] = []
        self.first_transaction: date | None = None

    def target_inputs(self) -> tuple[TargetInput, ...]:
        by_source: dict[int, dict[str, date]] = {}
        for point in self.prices:
            dates = by_source.setdefault(point.instrument_id, {})
            dates[point.source] = max(dates.get(point.source, point.as_of), point.as_of)
        return tuple(
            TargetInput(
                **{
                    **vars(each),
                    "current_as_of": max(by_source[each.instrument_id].values())
                    if each.instrument_id in by_source
                    else None,
                    "as_of_by_source": dict(by_source.get(each.instrument_id, {})),
                }
            )
            for each in self.inputs
        )

    def past_inputs(self) -> tuple[TargetInput, ...]:
        dates: dict[int, dict[str, date]] = {}
        for point in self.prices:
            found = dates.setdefault(point.instrument_id, {})
            found[point.source] = max(found.get(point.source, point.as_of), point.as_of)
        return tuple(
            replace(each, as_of_by_source=dates.get(each.instrument_id, {}))
            for each in self.past
        )

    def symbol(self, instrument_id: int, provider: str) -> StoredSymbol | None:
        return self.symbols.get((instrument_id, provider))

    def save_symbol(
        self,
        instrument_id: int,
        provider: str,
        symbol: str,
        listing_currency: str | None,
        origin: Literal["search", "override"],
        found_at: datetime,
    ) -> None:
        self.symbols[(instrument_id, provider)] = StoredSymbol(
            symbol, listing_currency, origin, found_at
        )

    def attempts(self) -> dict[tuple[str, str], FetchAttempt]:
        return dict(self.stored_attempts)

    def save_attempt(self, attempt: FetchAttempt) -> None:
        self.saved_attempts.append(attempt)
        key = (attempt.subject, attempt.source)
        old = self.stored_attempts.get(key)
        retrieved_at = attempt.retrieved_at
        if attempt.state.value in ("failed", "not_fetched") and old is not None:
            retrieved_at = old.retrieved_at
        self.stored_attempts[key] = FetchAttempt(
            subject=attempt.subject,
            source=attempt.source,
            attempted_at=attempt.attempted_at,
            state=attempt.state,
            reason=attempt.reason,
            retrieved_at=retrieved_at,
            overrides_hash=attempt.overrides_hash,
        )

    def add_price(self, point: PricePoint) -> bool:
        key = _price_key(point)
        if any(_price_key(each) == key for each in self.prices):
            return False
        self.prices.append(point)
        return True

    def add_bars(self, points: Sequence[PricePoint]) -> int:
        return sum(self.add_price(point) for point in points)

    def bars(
        self, instrument_id: int, source: str, since: date | None
    ) -> tuple[PricePoint, ...]:
        if source == HOLDINGS_EXPORT:
            return ()
        latest: dict[date, PricePoint] = {}
        for point in self.prices:
            if (
                point.instrument_id == instrument_id
                and point.source == source
                and (since is None or point.as_of >= since)
                and (
                    point.as_of not in latest
                    or point.retrieved_at >= latest[point.as_of].retrieved_at
                )
            ):
                latest[point.as_of] = point
        return tuple(latest[day] for day in sorted(latest))

    def add_rate(self, rate: FxRate) -> bool:
        key = (rate.base, rate.quote, rate.as_of, rate.source, rate.rate)
        if any((r.base, r.quote, r.as_of, r.source, r.rate) == key for r in self.rates):
            return False
        self.rates.append(rate)
        return True

    def history_fetches(self, source: str) -> tuple[HistoryFetch, ...]:
        return tuple(f for f in self.fetches if f.source == source)

    def first_transaction_date(self) -> date | None:
        return self.first_transaction

    def add_rate_history(self, rates: Sequence[FxRate], fetch: HistoryFetch) -> int:
        added = sum(self.add_rate(rate) for rate in rates)
        self.fetches.append(fetch)
        return added

    def holdings_export_price(self, instrument_id: int) -> HoldingsPrice | None:
        return self.holdings_prices.get(instrument_id)

    def current_prices(self, routed: Mapping[int, str]) -> dict[int, PricePoint]:
        by_instrument: dict[int, list[PricePoint]] = defaultdict(list)
        for point in self.prices:
            by_instrument[point.instrument_id].append(point)
        found = {
            key: current_value(points, routed.get(key, ""))
            for key, points in by_instrument.items()
        }
        return {key: point for key, point in found.items() if point is not None}

    def current_rates(self, routed: str) -> dict[tuple[str, str], FxRate]:
        by_pair: dict[tuple[str, str], list[FxRate]] = defaultdict(list)
        for rate in self.rates:
            by_pair[(rate.base, rate.quote)].append(rate)
        found = {pair: current_value(rates, routed) for pair, rates in by_pair.items()}
        return {pair: rate for pair, rate in found.items() if rate is not None}


def _price_key(point: PricePoint) -> tuple[object, ...]:
    return (
        point.instrument_id,
        point.as_of,
        point.source,
        point.close,
        point.volume,
        point.currency,
        point.adjusted,
        point.high,
        point.low,
        point.volume_adjusted,
    )


class FakePriceHistoryStore:
    """A `PriceHistoryStore` in memory, with the rules of the real one."""

    def __init__(self) -> None:
        self.states: dict[tuple[int, str], StoredHistory] = {}
        self.lists: dict[int, SplitList] = {}
        self._keys: dict[tuple[int, str, str], int] = {}
        self.indicators: list[IndicatorRow] = []

    def history_states(self) -> dict[tuple[int, str], StoredHistory]:
        return dict(self.states)

    def save_history_state(self, state: StoredHistory) -> None:
        self.states[(state.instrument_id, state.source)] = state

    def add_split_list(
        self,
        instrument_id: int,
        source: str,
        events: Sequence[SplitEvent],
        retrieved_at: datetime,
    ) -> int:
        key = (instrument_id, source, split_list_key(events))
        if key in self._keys:
            return self._keys[key]
        list_id = len(self.lists) + 1
        self._keys[key] = list_id
        self.lists[list_id] = SplitList(
            list_id,
            instrument_id,
            source,
            retrieved_at,
            tuple(sorted(events, key=lambda event: event.ex_date)),
        )
        return list_id

    def split_list(self, list_id: int) -> SplitList | None:
        return self.lists.get(list_id)

    def add_indicator_values(self, rows: Sequence[IndicatorRow]) -> int:
        stored = {_indicator_key(each) for each in self.indicators}
        added = 0
        for each in rows:
            key = _indicator_key(each)
            if key not in stored:
                stored.add(key)
                self.indicators.append(each)
                added += 1
        return added

    def current_indicators(self, *, adjusted: bool) -> tuple[IndicatorRow, ...]:
        newest: dict[tuple[object, ...], IndicatorRow] = {}
        for each in self.indicators:
            if (each.source_series.get("adjustment") != "none") is not adjusted:
                continue
            key = (
                each.instrument_id,
                each.result.name,
                each.result.component,
                each.result.parameters,
            )
            old = newest.get(key)
            if old is None or (each.as_of, each.computed_at) >= (
                old.as_of,
                old.computed_at,
            ):
                newest[key] = each
        return tuple(newest.values())


def _indicator_key(row: IndicatorRow) -> tuple[object, ...]:
    return (
        row.instrument_id,
        row.as_of,
        row.result.name,
        row.result.component,
        row.result.parameters,
        row.series_key,
    )


def dec(text: str) -> Decimal:
    return Decimal(text)


class OfflineTransport:
    """Stands in for the real HTTP transport in tests that run `import` end to end and
    do not care about market data: every request is refused as unauthorised, which is
    not retried and so needs no wait."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        pass

    def send(self, request: ProviderRequest) -> Response:
        return Response(401, {}, "")


class FakeStructureStore:
    """A `StructureStore` in memory, with the rules of the real one."""

    def __init__(self) -> None:
        self.results: list[StructureRow] = []

    def add_structure_results(self, rows: Sequence[StructureRow]) -> int:
        stored = {_structure_key(each) for each in self.results}
        added = 0
        for each in rows:
            key = _structure_key(each)
            if key not in stored:
                stored.add(key)
                self.results.append(each)
                added += 1
        return added

    def current_structure(
        self, *, adjusted: bool, parameters_key: str
    ) -> tuple[StructureRow, ...]:
        newest: dict[tuple[int, str], StructureRow] = {}
        for each in self.results:
            if (each.source_series.get("adjustment") != "none") is not adjusted:
                continue
            if structure_parameters_key(each.parameters) != parameters_key:
                continue
            key = (each.instrument_id, each.result.kind)
            old = newest.get(key)
            if old is None or (each.as_of, each.computed_at) >= (
                old.as_of,
                old.computed_at,
            ):
                newest[key] = each
        return tuple(newest.values())


def _structure_key(row: StructureRow) -> tuple[object, ...]:
    return (
        row.instrument_id,
        row.as_of,
        row.result.kind,
        structure_parameters_key(row.parameters),
        row.series_key,
    )
