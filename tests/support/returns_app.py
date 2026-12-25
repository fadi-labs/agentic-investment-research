"""The returns use case on fakes (spec 034): a made-up reader, price points, rates, split
lists and benchmarks. Weekdays are sessions of every calendar."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

from agentic_investment_research.application.market.price_history import StoredHistory
from agentic_investment_research.application.performance.returns import (
    ReturnsConfig,
    ReturnsStatus,
    returns_status,
)
from agentic_investment_research.application.performance.valuation import (
    InstrumentInfo,
    SnapshotPrice,
    ValuationConfig,
)
from agentic_investment_research.application.portfolio.positions import AccountRebuild
from agentic_investment_research.application.settings.settings_models import (
    AccountSettings,
)
from agentic_investment_research.domain.market.market_data import FxRate, PricePoint
from agentic_investment_research.domain.market.technicals import (
    HistoryState,
    SplitEvent,
)
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    ReferenceFields,
)
from agentic_investment_research.domain.portfolio.ledger import LedgerEntry
from agentic_investment_research.infrastructure.clock import FrozenClock
from tests.support.ledger_helpers import build, day
from tests.support.market_data_fakes import (
    FakeCalendars,
    FakePriceHistoryStore,
    FakeStore,
)

NOW = datetime(2026, 12, 11, 18, 0, tzinfo=UTC)  # a Friday, after every close
CALENDARS = {"XCSE": (16, 0), "XNAS": (21, 0), "XNYS": (21, 0), "ECB": (15, 0)}


def moment(on: date) -> datetime:
    return datetime.combine(on, time(12), tzinfo=UTC)


@dataclass
class Reader:
    """A `ReturnsReader` over values given per instrument."""

    ids: dict[Identity, int] = field(default_factory=dict)
    names: dict[Identity, str] = field(default_factory=dict)
    points: list[PricePoint] = field(default_factory=list)
    rates: list[FxRate] = field(default_factory=list)
    marks: dict[str, Identity] = field(default_factory=dict)
    snapshots: list[SnapshotPrice] = field(default_factory=list)
    asked_until: list[date] = field(default_factory=list)

    def add(self, identity: Identity, name: str | None = None) -> int:
        number = self.ids.setdefault(identity, len(self.ids) + 1)
        if name:
            self.names[identity] = name
        return number

    def price(
        self, identity: Identity, on: str, close: str, *, source: str = "eodhd"
    ) -> None:
        number = self.add(identity)
        self.points.append(
            PricePoint(
                instrument_id=number,
                as_of=day(on),
                close=Decimal(close),
                volume=None,
                currency=identity.currency,
                adjusted=False,
                source=source,
                retrieved_at=moment(day(on)),
                published_at=moment(day(on)),
            )
        )

    def rate(self, currency: str, on: str, value: str) -> None:
        self.rates.append(
            FxRate(
                base=currency,
                quote="DKK",
                as_of=day(on),
                rate=Decimal(value),
                source="frankfurter",
                retrieved_at=moment(day(on)),
                published_at=moment(day(on)),
            )
        )

    def instruments(self) -> Mapping[Identity, InstrumentInfo]:
        return {
            identity: InstrumentInfo(
                number, self.names.get(identity), identity.mic, ReferenceFields()
            )
            for identity, number in self.ids.items()
        }

    def stored_prices(
        self, instrument_ids: Sequence[int], on: date
    ) -> Mapping[int, tuple[PricePoint, ...]]:
        raise AssertionError("returns read the whole series")

    def price_points(
        self, instrument_ids: Sequence[int], until: date
    ) -> Mapping[int, tuple[PricePoint, ...]]:
        self.asked_until.append(until)
        return {
            number: tuple(
                p for p in self.points if p.instrument_id == number and p.as_of <= until
            )
            for number in instrument_ids
        }

    def benchmarks(self) -> Mapping[str, Identity]:
        return dict(self.marks)

    def snapshot_prices(self, broker: str) -> tuple[SnapshotPrice, ...]:
        return tuple(self.snapshots)

    def base_rates(self, base: str, on: date) -> tuple[FxRate, ...]:
        return tuple(r for r in self.rates if r.as_of <= on)


def config(
    periods: Sequence[str] = ("1m",),
    routing: Sequence[str] = ("eodhd",),
    max_age: int = 1,
) -> ReturnsConfig:
    return ReturnsConfig(
        valuation=ValuationConfig(
            base="DKK",
            currencies=("DKK", "USD", "EUR"),
            fx_source="frankfurter",
            fx_calendar="ECB",
            calendars={"XCSE": "XCSE", "XNAS": "XNAS", "XNYS": "XNYS"},
            routing={"fallback": tuple(routing)},
            max_age=3,
            top_n=5,
            zone=ZoneInfo("Europe/Copenhagen"),
        ),
        periods=tuple(periods),
        split_list_max_age=max_age,
        unsignalled=frozenset({"massive"}),
    )


def account(entries: Sequence[LedgerEntry]) -> AccountRebuild:
    settings = AccountSettings(id="main", broker="nordnet", type="x", label="Main")
    return AccountRebuild(settings, tuple(entries), build(entries, until=NOW.date()))


def store_list(
    history: FakePriceHistoryStore,
    number: int,
    source: str = "eodhd",
    events: Sequence[SplitEvent] = (),
    checked: datetime = NOW,
) -> None:
    """A split list that the source answered, with no split unless given."""
    list_id = history.add_split_list(number, source, events, NOW)
    history.save_history_state(
        StoredHistory(
            instrument_id=number,
            source=source,
            state=HistoryState.COMPLETE,
            reason=None,
            oldest=None,
            newest=None,
            sessions=0,
            asked_from=None,
            split_list_id=list_id,
            splits_checked_at=checked,
            updated_at=checked,
        )
    )


def with_lists(
    reader: Reader,
    history: FakePriceHistoryStore | None = None,
    without: Sequence[Identity] = (),
) -> FakePriceHistoryStore:
    """A stored list, with no splits, for every instrument and source that has a price
    and none yet, except the instruments in `without`."""
    history = history or FakePriceHistoryStore()
    left_out = {reader.ids.get(identity) for identity in without}
    for point in reader.points:
        key = (point.instrument_id, point.source)
        if key not in history.states and point.instrument_id not in left_out:
            store_list(history, *key)
    return history


def status(
    entries: Sequence[LedgerEntry],
    reader: Reader,
    *,
    periods: Sequence[str] = ("1m",),
    history: FakePriceHistoryStore | None = None,
    market: FakeStore | None = None,
    now: datetime = NOW,
    flagged: int | None = None,
    routing: Sequence[str] = ("eodhd",),
    unlisted: Sequence[Identity] = (),
    max_age: int = 1,
) -> ReturnsStatus:
    return returns_status(
        [account(entries)],
        reader,
        with_lists(reader, history, unlisted),
        market or FakeStore(),
        FakeCalendars(CALENDARS),
        config(periods, routing, max_age),
        FrozenClock(now),
        flagged,
    )
