"""The reference portfolio R of spec 019 in memory, for the assessor tool tests
(spec 036): 100,000 DKK, of which N is 16,000 and D is 10,000. Every name, price and
identifier is made up.

Every holding follows one pattern of daily moves, so they correlate fully. The candidate
C follows the same moves five times as wide, so that buying it raises volatility.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from agentic_investment_research.application.assessor.assessor_tools import (
    AssessorTools,
    ToolError,
    ToolResult,
)
from agentic_investment_research.application.performance.valuation import InstrumentInfo
from agentic_investment_research.application.policy.simulation import SimulationSources
from agentic_investment_research.application.research.research_reader import (
    InstrumentIdentity,
)
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    ReferenceFields,
)
from agentic_investment_research.domain.portfolio.ledger import LedgerEntry
from agentic_investment_research.infrastructure.clock import FrozenClock
from tests.support.brokers import loaded_mapping
from tests.support.ledger_helpers import entry
from tests.support.market_data_fakes import (
    FakeCalendars,
    FakePriceHistoryStore,
    FakeStore,
)
from tests.support.market_data_harness import make_isin, settings_with
from tests.support.returns_app import CALENDARS, NOW, Reader, moment, store_list


def _identity(body: str, mic: str = "XCSE") -> Identity:
    return Identity(isin=make_isin(body), mic=mic, currency="DKK")


S = _identity("DK000000001")
D = _identity("DK000000002")
B = _identity("DK000000003")
N = _identity("DK000000004")
O1 = _identity("DK000000005")
O2 = _identity("DK000000006")
C = _identity("DK000000007")  # a candidate that is not held
U = _identity("DK000000008")  # known, with no price at all
MARK = _identity("DK000000009")  # the benchmark of XCSE
D2 = Identity(isin=D.isin, mic="XNYS", currency="DKK")  # D's second listing

DAYS = tuple(date(2026, 12, day) for day in (2, 3, 4, 7, 8, 9, 10, 11))
# Each day's close as a share of the newest one, oldest first
MOVES = ("0.98", "1.01", "0.97", "1.02", "0.96", "1.00", "0.99", "1")
WIDE = ("0.90", "1.05", "0.85", "1.10", "0.80", "1.00", "0.95", "1")
MARKET = ("0.99", "1.00", "0.98", "1.02", "0.97", "1.01", "0.99", "1")

# identity: (type, etf kind, sector, newest close)
FACTS: Mapping[Identity, tuple[str, str | None, str | None, str]] = {
    S: ("stock", None, "Industrials", "80"),
    D: ("stock", None, "Financials", "80"),
    B: ("etf", "broad", None, "100"),
    N: ("etf", "narrow", "Technology", "100"),
    O1: ("stock", None, "Technology", "80"),
    O2: ("stock", None, "Health", "100"),
    C: ("stock", None, "Energy", "50"),
    U: ("stock", None, "Energy", "50"),
    MARK: ("etf", "broad", None, "100"),
    D2: ("stock", None, "Financials", "80"),
}
# identity: (quantity, average cost): the values add to 100,000
HELD: Mapping[Identity, tuple[int, int]] = {
    S: (100, 80),
    D: (125, 100),
    B: (480, 100),
    N: (160, 100),
    O1: (125, 100),
    O2: (80, 100),
}


@dataclass
class Positions:
    entries: tuple[LedgerEntry, ...]

    def ledger_entries(self, broker: str) -> tuple[LedgerEntry, ...]:
        return self.entries

    def current_holdings(self, broker: str) -> None:
        return None

    def instrument_names(self) -> Mapping[Identity, str]:
        return {}


@dataclass
class Store(Reader):
    """The stored instruments and prices, for the valuation, the returns and the
    listings by ISIN."""

    facts: dict[Identity, tuple[str, str | None, str | None, str]] = field(
        default_factory=dict
    )
    broken: bool = False  # the series cannot be read
    closed: bool = False  # nothing can be read

    def instruments(self) -> Mapping[Identity, InstrumentInfo]:
        if self.closed:
            raise RuntimeError("synthetic failure 4711.00")
        return {
            identity: InstrumentInfo(
                number,
                self.names.get(identity),
                identity.mic,
                ReferenceFields(
                    type=self.facts[identity][0],
                    etf_kind=self.facts[identity][1],
                    sector=self.facts[identity][2],
                    country="DK",
                ),
            )
            for identity, number in self.ids.items()
        }

    def stored_prices(
        self, instrument_ids: Sequence[int], on: date
    ) -> Mapping[int, tuple[Any, ...]]:
        found: dict[int, tuple[Any, ...]] = {}
        for number in instrument_ids:
            points = [
                each
                for each in self.points
                if each.instrument_id == number and each.as_of <= on
            ]
            if points:
                newest = max(each.as_of for each in points)
                found[number] = tuple(each for each in points if each.as_of == newest)
        return found

    def price_points(self, instrument_ids: Sequence[int], until: date) -> Any:
        if self.broken:
            raise RuntimeError("synthetic")
        return super().price_points(instrument_ids, until)

    def listings(self, isin: str) -> tuple[InstrumentIdentity, ...]:
        return tuple(
            InstrumentIdentity(
                instrument_id=number,
                isin=isin,
                name=self.names.get(identity),
                ticker=None,
                exchange=identity.mic,
                instrument_type=self.facts[identity][0],
                sector=self.facts[identity][2],
                country="DK",
                currency=identity.currency,
                updated_at=moment(DAYS[0]),
            )
            for identity, number in sorted(self.ids.items(), key=lambda each: each[1])
            if identity.isin == isin
        )


def _add(
    store: Store,
    history: FakePriceHistoryStore,
    identity: Identity,
    moves: Sequence[str],
    close: str,
) -> None:
    number = store.add(identity, f"Synthetic <{identity.isin}>")
    for day, move in zip(DAYS[len(DAYS) - len(moves) :], moves, strict=True):
        store.price(identity, day.isoformat(), str(Decimal(close) * Decimal(move)))
    if moves:
        store_list(history, number, "eodhd")


@dataclass
class Rig:
    tools: AssessorTools
    loaded: LoadedSettings[Settings]
    sources: SimulationSources
    store: Store

    def result(self, name: str, **arguments: Any) -> dict[str, Any]:
        found = self.tools.call(name, arguments)
        assert isinstance(found, ToolResult), found.payload
        return found.payload

    def error(self, name: object, arguments: object) -> ToolError:
        found = self.tools.call(name, arguments)
        assert isinstance(found, ToolError), found.payload
        return found


def build_rig(
    documented: Mapping[str, Mapping[str, Any]] | Settings,
    *,
    held: Mapping[Identity, tuple[int, int]] | None = None,
    candidate_days: int = len(DAYS),
    broken: bool = False,
    facts: Mapping[Identity, tuple[str, str | None, str | None, str]] = FACTS,
    **edits: Any,
) -> Rig:
    held = HELD if held is None else held
    edits.setdefault("analytics__min_history_days", 4)
    settings = settings_with(
        documented,
        portfolio__sleeve_rules={
            "broad_etf": "core",
            "narrow_etf": "core",
            "stock": "core_stock",
            O1.isin: "opportunity",
            O2.isin: "opportunity",
        },
        **edits,
    )
    loaded = LoadedSettings(
        settings=settings,
        profile="dev",
        broker_mappings=(loaded_mapping("nordnet"),),
    )
    store = Store(facts=dict(facts), broken=broken)
    history = FakePriceHistoryStore()
    for identity in dict.fromkeys([S, D, B, N, O1, O2, *held]):
        _add(store, history, identity, MOVES, facts[identity][3])
    _add(store, history, C, WIDE[len(WIDE) - candidate_days :], FACTS[C][3])
    _add(store, history, U, (), FACTS[U][3])
    _add(store, history, MARK, MARKET, FACTS[MARK][3])
    store.marks = {"XCSE": MARK}
    rows = tuple(
        entry(
            "buy",
            "2026-11-02",
            f"b{number}",
            instrument=identity,
            quantity=str(quantity),
            price=f"{cost} DKK",
            amount=f"-{quantity * cost} DKK",
        )
        for number, (identity, (quantity, cost)) in enumerate(held.items())
    )
    sources = SimulationSources(
        positions=Positions(rows),
        valuation=store,
        market=FakeStore(),
        history=history,
        calendars=FakeCalendars(CALENDARS),
        clock=FrozenClock(NOW),
    )
    return Rig(AssessorTools(loaded, sources, store), loaded, sources, store)
