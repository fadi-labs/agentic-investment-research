"""Returns for `status` (spec 034, research R4, R5).

The arithmetic is pure domain code. This module reads the stored prices, rates, split
lists and benchmarks through ports, chooses a price and a rate for each date with the
rules of the valuation, refuses stale ones, and hands the values to the domain. It reads
only, never calls a provider and logs nothing: the caller logs counts only (R9).
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Protocol

from agentic_investment_research.application.clock import Clock, local_date
from agentic_investment_research.application.market_data import (
    HOLDINGS_EXPORT,
    MarketCalendars,
    MarketDataStore,
    ProviderDescriptor,
    end_of_day,
    value_freshness,
)
from agentic_investment_research.application.positions import AccountRebuild
from agentic_investment_research.application.price_history import (
    PriceHistoryStore,
    subject_of_splits,
)
from agentic_investment_research.application.settings_models import Settings
from agentic_investment_research.application.valuation import (
    ValuationConfig,
    ValuationReader,
    price_candidates,
)
from agentic_investment_research.domain.broker_export import Amount, TransactionType
from agentic_investment_research.domain.conversion import (
    PriceCandidate,
    RateBook,
    choose_price,
)
from agentic_investment_research.domain.figures import Missing, apply_rate
from agentic_investment_research.domain.instruments import Identity
from agentic_investment_research.domain.market_data import (
    FetchState,
    Freshness,
    PricePoint,
)
from agentic_investment_research.domain.price_routing import current_source
from agentic_investment_research.domain.returns import (
    Blocked,
    Flow,
    Gap,
    PeriodBlock,
    PeriodReturn,
    ReturnReason,
    ReturnsInput,
    Xirr,
    build_flows,
    compute_returns,
    ledger_gaps,
    price_return,
    splits_pending,
    timelines,
)
from agentic_investment_research.domain.technicals import SplitEvent, split_adjust


class ReturnsReader(ValuationReader, Protocol):
    """What the returns need: the reads of the valuation, every stored price and the
    benchmarks. Reads only."""

    def price_points(
        self, instrument_ids: Sequence[int], until: date
    ) -> Mapping[int, tuple[PricePoint, ...]]:
        """Per instrument, every unadjusted point dated on or before `until`."""
        ...

    def benchmarks(self) -> Mapping[str, Identity]:
        """The benchmark instrument of each exchange that has one."""
        ...


@dataclass(frozen=True)
class ReturnsConfig:
    """What the returns read from the settings, as values."""

    valuation: ValuationConfig
    periods: tuple[str, ...]
    split_list_max_age: int  # providers.prices.split_list_max_age_days
    unsignalled: frozenset[str]  # the sources that cannot signal a split

    @classmethod
    def from_settings(
        cls, settings: Settings, providers: Mapping[str, ProviderDescriptor]
    ) -> "ReturnsConfig":
        return cls(
            valuation=ValuationConfig.from_settings(settings),
            periods=tuple(settings.analytics.return_periods),
            split_list_max_age=settings.providers.prices.split_list_max_age_days,
            unsignalled=frozenset(
                name
                for name, each in providers.items()
                if not each.volume_split_adjusted
            ),
        )


@dataclass(frozen=True)
class ReturnsStatus:
    """What `status` prints of the returns. It names instruments: never logged."""

    blocks: tuple[PeriodBlock, ...]
    names: Mapping[Identity, str]  # for the terminal only
    base: str
    # The reconciliation's flagged count, None when no account was reconciled
    flagged: int | None
    empty: bool
    failed: bool = False

    def _figures(self) -> list[object]:
        found: list[object] = []
        for block in self.blocks:
            lines: tuple[PeriodReturn, ...] = (block.portfolio, *block.holdings)
            for line in lines:
                found.append(line.twr)
                if line.xirr is not None:
                    found.append(line.xirr)
                found.extend(each.value for each in line.benchmarks)
        return found

    @property
    def reasons(self) -> Counter[ReturnReason]:
        return Counter(f.reason for f in self._figures() if isinstance(f, Gap))

    @property
    def counts(self) -> dict[str, int]:
        """The fields of the log line: counts only (research R9)."""
        figures = self._figures()
        return {
            "computed": sum(isinstance(f, (Decimal, Xirr)) for f in figures),
            "unavailable": sum(isinstance(f, Gap) for f in figures),
            "periods": len(self.blocks),
        }


@dataclass
class _Sources:
    """The stored values, read once, and the choice of one for a date."""

    config: ReturnsConfig
    calendars: MarketCalendars
    clock: Clock
    ids: Mapping[Identity, int]
    points: Mapping[int, tuple[PricePoint, ...]]
    book: RateBook
    rebuilds: Sequence[AccountRebuild]
    snapshots: Mapping[str, Sequence[tuple[Identity, PriceCandidate]]] = field(
        default_factory=dict
    )

    def price(
        self, identity: Identity, day: date, floor: date | None, *, holdings: bool
    ) -> PriceCandidate | None:
        """The price of `day` by the rule of the valuation, or None when there is none
        that is fresh. A price dated before `floor` is on another share basis."""
        config = self.config.valuation
        number = self.ids.get(identity)
        candidates = price_candidates(number, self.points, ())
        if holdings:
            candidates += self._holding_prices(identity, day)
        chosen = choose_price(
            [c for c in candidates if floor is None or c.as_of >= floor],
            day,
            identity.currency,
            config.primary(identity.mic),
        )
        if chosen is None:
            return None
        calendar = config.calendars.get(identity.mic) if identity.mic else None
        if calendar is None:
            # Its age cannot be judged: only a price of the day itself counts
            return chosen if chosen.as_of == day else None
        return None if self._stale(calendar, chosen.as_of, day) else chosen

    def newest_price(self, identity: Identity) -> date | None:
        """The date of the newest stored price, from a provider or a holdings export."""
        number = self.ids.get(identity)
        dates = [] if number is None else [p.as_of for p in self.points.get(number, ())]
        dates.extend(
            candidate.as_of
            for found in self.snapshots.values()
            for instrument, candidate in found
            if instrument == identity
        )
        return max(dates, default=None)

    def _holding_prices(self, identity: Identity, day: date) -> list[PriceCandidate]:
        """The snapshot prices of the accounts that held it on `day`."""
        found: list[PriceCandidate] = []
        for each in self.rebuilds:
            state = each.rebuilt.position_on(identity, day)
            if state is None or state.quantity <= 0:
                continue
            found.extend(
                candidate
                for instrument, candidate in self.snapshots.get(each.account.broker, ())
                if instrument == identity
            )
        return found

    def _stale(self, calendar: str, as_of: date, day: date) -> bool:
        until = min(end_of_day(day), self.clock.now())
        return (
            value_freshness(
                self.calendars,
                calendar,
                as_of,
                until,
                self.config.valuation.max_age,
            )
            is Freshness.STALE
        )

    def convert(self, amount: Amount, day: date) -> Decimal | Gap:
        config = self.config.valuation
        if amount.currency == config.base:
            return amount.value
        quote = self.book.rate(amount.currency, day)
        if isinstance(quote, Missing) or self._stale(
            config.fx_calendar, quote.as_of, day
        ):
            pair = f"{amount.currency}/{config.base}"
            return Gap(ReturnReason.FX_RATE_MISSING, day, pair)
        return apply_rate(amount.value, quote.stored, quote.direct)


def _split_lists(
    numbers: Mapping[Identity, int],
    points: Mapping[int, tuple[PricePoint, ...]],
    history: PriceHistoryStore,
    market: MarketDataStore,
    config: ReturnsConfig,
) -> tuple[dict[int, tuple[SplitEvent, ...]], dict[int, date | None], frozenset[int]]:
    """Per instrument the listed splits of its stored lists, one per ex-date; the
    instruments whose source, the one that serves them as the price history judges it,
    has a stored list, also one with no split, with the date it was retrieved when that
    source cannot signal a split and None when it can; and those where that source was
    asked for the list again and did not answer."""
    states = history.history_states()
    events: dict[int, dict[date, SplitEvent]] = {}
    stored: dict[tuple[int, str], date] = {}
    for (number, source), state in sorted(states.items()):
        if state.split_list_id is None:
            continue
        found = history.split_list(state.split_list_id)
        if found is None:
            continue
        # Also an unchanged answer is a new retrieval, which the state records
        checked = state.splits_checked_at or found.retrieved_at
        stored[(number, source)] = checked.astimezone(config.valuation.zone).date()
        for event in found.events:
            events.setdefault(number, {}).setdefault(event.ex_date, event)
    listed: dict[int, date | None] = {}
    awaited: set[int] = set()
    attempts = market.attempts()
    routing = config.valuation.routing
    for identity, number in numbers.items():
        newest: dict[str, date] = {}
        for point in points.get(number, ()):
            newest[point.source] = max(
                point.as_of, newest.get(point.source, point.as_of)
            )
        source = current_source(
            routing.get(identity.mic or "", routing["fallback"]), newest
        )
        # Prices from the holdings export only say nothing of splits
        if newest and (number, source) in stored:
            aged = source in config.unsignalled
            listed[number] = stored[(number, source)] if aged else None
        attempt = attempts.get((subject_of_splits(number), source))
        if attempt is not None and attempt.state in (
            FetchState.FAILED,
            FetchState.NOT_FETCHED,
        ):
            awaited.add(number)
    return (
        {number: tuple(found.values()) for number, found in events.items()},
        listed,
        frozenset(awaited),
    )


def _share_changes(rebuilds: Sequence[AccountRebuild]) -> dict[Identity, set[date]]:
    """The dates of the `split` rows and corporate events of each instrument."""
    found: dict[Identity, set[date]] = {}
    for each in rebuilds:
        moved = {move.source for move in each.rebuilt.moves}
        for entry in each.entries:
            row = entry.row
            if entry.instrument is None or row.dedup_key in each.rebuilt.cash_only:
                continue
            event = row.type in (
                TransactionType.TRANSFER_IN,
                TransactionType.TRANSFER_OUT,
            )
            if row.type is TransactionType.SPLIT or (
                event and row.amount.value == 0 and row.dedup_key not in moved
            ):
                found.setdefault(entry.instrument, set()).add(row.trade_date)
    return found


def returns_status(
    rebuilds: Sequence[AccountRebuild],
    reader: ReturnsReader,
    history: PriceHistoryStore,
    market: MarketDataStore,
    calendars: MarketCalendars,
    config: ReturnsConfig,
    clock: Clock,
    flagged: int | None,
) -> ReturnsStatus:
    """The returns of every configured period at the end of today in `markets.timezone`.
    Reads only, and never calls a provider."""
    valuation = config.valuation
    on = local_date(clock, valuation.zone)
    held = timelines([each.rebuilt for each in rebuilds])
    if not held:
        return ReturnsStatus((), {}, valuation.base, flagged, empty=True)

    known = reader.instruments()
    ids = {identity: info.id for identity, info in known.items()}
    benchmarks = reader.benchmarks()
    wanted = {i: ids[i] for i in (*held, *benchmarks.values()) if i in ids}
    snapshots = {
        each.account.broker: [
            (
                found.instrument,
                PriceCandidate(
                    found.as_of,
                    found.close,
                    found.currency,
                    HOLDINGS_EXPORT,
                    found.imported_at,
                ),
            )
            for found in reader.snapshot_prices(each.account.broker)
        ]
        for each in rebuilds
    }
    sources = _Sources(
        config=config,
        calendars=calendars,
        clock=clock,
        ids=ids,
        points=reader.price_points(sorted(set(wanted.values())), on),
        book=RateBook.from_rates(
            valuation.base,
            valuation.currencies,
            valuation.fx_source,
            reader.base_rates(valuation.base, on),
        ),
        rebuilds=rebuilds,
        snapshots=snapshots,
    )
    events, with_list, awaited = _split_lists(
        wanted, sources.points, history, market, config
    )
    changes = _share_changes(rebuilds)

    def unusable(number: int | None, priced: date) -> bool:
        """With no list, or one retrieved too long before `priced`, the date of the
        price used, a split would read as a price move. Each date of a figure is
        checked, so its newest price decides (REQ-014)."""
        if number is None or number not in with_list:
            return True
        retrieved = with_list[number]
        return (
            retrieved is not None
            and (priced - retrieved).days >= config.split_list_max_age
        )

    def unit_value(identity: Identity, day: date) -> Decimal | Gap:
        number = ids.get(identity)
        listed = events.get(number, ()) if number is not None else ()
        floor = max((e.ex_date for e in listed if e.ex_date <= day), default=None)
        chosen = sources.price(identity, day, floor, holdings=True)
        if number in awaited or splits_pending(
            listed,
            changes.get(identity, ()),
            held.get(identity, ()),
            day,
            sources.newest_price(identity),
        ):
            return Gap(ReturnReason.SPLITS_PENDING, day)
        if chosen is None:
            return Gap(ReturnReason.PRICE_MISSING, day)
        if unusable(number, chosen.as_of):
            return Gap(ReturnReason.SPLITS_PENDING, day)
        return sources.convert(Amount(chosen.close, chosen.currency), day)

    def benchmark_value(identity: Identity, day: date) -> Decimal | Gap:
        number = ids.get(identity)
        if number in awaited:
            return Gap(ReturnReason.SPLITS_PENDING, day)
        chosen = sources.price(identity, day, None, holdings=False)
        if number is None or chosen is None:
            return Gap(ReturnReason.BENCHMARK_HISTORY, day)
        if unusable(number, chosen.as_of):
            return Gap(ReturnReason.SPLITS_PENDING, day)
        close = chosen.close
        listed = events.get(number, ())
        if listed:
            point = PricePoint(
                instrument_id=number,
                as_of=chosen.as_of,
                close=close,
                volume=None,
                currency=chosen.currency,
                adjusted=False,
                source=chosen.source,
                retrieved_at=chosen.retrieved_at,
                published_at=chosen.retrieved_at,
            )
            close = split_adjust([point], listed)[0].close
        return sources.convert(Amount(close, chosen.currency), day)

    def benchmark(exchange: str, start: date, end: date) -> Decimal | Gap:
        identity = benchmarks[exchange]
        return price_return(
            benchmark_value(identity, start), benchmark_value(identity, end)
        )

    flows: list[Flow] = []
    blocked: list[Blocked] = []
    for each in rebuilds:
        flows.extend(
            build_flows(each.entries, each.rebuilt, unit_value, sources.convert)
        )
        blocked.extend(ledger_gaps(each.entries, each.rebuilt))
    blocks = compute_returns(
        ReturnsInput(
            on=on,
            periods=config.periods,
            timelines=held,
            flows=tuple(flows),
            blocked=tuple(blocked),
            unit_value=unit_value,
            benchmark=benchmark,
            benchmark_markets=frozenset(benchmarks),
        )
    )
    return ReturnsStatus(
        blocks=blocks,
        names={i: info.name for i, info in known.items() if info.name is not None},
        base=valuation.base,
        flagged=flagged,
        empty=not blocks,
    )
