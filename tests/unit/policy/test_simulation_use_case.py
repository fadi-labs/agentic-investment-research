"""The simulation use cases on fakes (spec 035, US3-AS5 and AS7, US4; REQ-012,
REQ-013). Made-up ledger, prices and rates; every expected value is worked out by hand."""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.performance.valuation import InstrumentInfo
from agentic_investment_research.application.policy.simulation import (
    EffectFailed,
    SimulationSources,
    simulate_purchase_with_effect,
    simulate_sale_with_effect,
)
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.domain.performance.risk import TradeEffect
from agentic_investment_research.domain.performance.valuation import round_percent
from agentic_investment_research.domain.policy.investment_policy import PolicyRule
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import (
    Identity,
    ReferenceFields,
)
from agentic_investment_research.domain.portfolio.ledger import CONTEXT, LedgerEntry
from agentic_investment_research.infrastructure.clock import FrozenClock
from tests.support.brokers import loaded_mapping
from tests.support.ledger_helpers import A, C, D, entry
from tests.support.market_data_fakes import (
    FakeCalendars,
    FakePriceHistoryStore,
    FakeStore,
)
from tests.support.market_data_harness import settings_with
from tests.support.returns_app import CALENDARS, NOW, Reader, store_list

ON = date(2026, 12, 11)
DAYS = tuple(ON - timedelta(days=4 - n) for n in range(5))
# The newest close of each is the price the valuation uses: 100 and 200
PRICES = {
    A: ("90", "99", "89.1", "98.01", "100"),
    D: ("180", "198", "178.2", "196.02", "200"),
    C: ("40", "44", "39.6", "43.56", "50"),
}


@dataclass
class Positions:
    """A `PositionsReader` over one account's entries."""

    entries: tuple[LedgerEntry, ...]
    asked: list[str] = field(default_factory=list)

    def ledger_entries(self, broker: str) -> tuple[LedgerEntry, ...]:
        self.asked.append(broker)
        return self.entries

    def current_holdings(self, broker: str) -> None:
        return None

    def instrument_names(self) -> Mapping[Identity, str]:
        return {}


class Prices(Reader):
    """The returns' reader, which also answers the valuation's newest price and gives
    every instrument a type."""

    def instruments(self) -> Mapping[Identity, InstrumentInfo]:
        return {
            identity: InstrumentInfo(
                number,
                self.names.get(identity),
                identity.mic,
                ReferenceFields(type="stock"),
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


def rows() -> tuple[LedgerEntry, ...]:
    return (
        entry(
            "buy",
            "2026-11-02",
            "b1",
            instrument=A,
            quantity="10",
            price="100 DKK",
            amount="-1000 DKK",
        ),
        entry(
            "buy",
            "2026-11-02",
            "b2",
            instrument=D,
            quantity="5",
            price="200 DKK",
            amount="-1000 DKK",
        ),
    )


def sources(
    *,
    prices: Prices | None = None,
    history: FakePriceHistoryStore | None = None,
) -> SimulationSources:
    reader = prices or Prices()
    lists = history or FakePriceHistoryStore()
    for identity, values in PRICES.items():
        reader.add(identity, f"Synthetic {identity.isin}")
        for day, value in zip(DAYS, values, strict=True):
            reader.price(identity, day.isoformat(), value)
        store_list(lists, reader.ids[identity], "eodhd")
    return SimulationSources(
        positions=Positions(rows()),
        valuation=reader,
        market=FakeStore(),
        history=lists,
        calendars=FakeCalendars(CALENDARS),
        clock=FrozenClock(NOW),
    )


@pytest.fixture
def loaded(documented: dict[str, dict[str, Any]]) -> LoadedSettings[Settings]:
    return LoadedSettings(
        settings=settings_with(documented, analytics__min_history_days=4),
        profile="dev",
        broker_mappings=(loaded_mapping("nordnet"),),
    )


def shown(figure: Any) -> str:
    if not isinstance(figure, Decimal):
        return str(figure)
    return str(round_percent(figure))


def test_a_sale_gives_the_policy_results_before_and_after(
    loaded: LoadedSettings[Settings],
) -> None:
    found = simulate_sale_with_effect(loaded, sources(), A, Decimal("0.5"))

    assert found.policy.instrument == A
    assert found.policy.share == Decimal("0.5")
    assert found.policy.on == ON
    assert found.policy.before.results
    # A is 1,000 of 2,000 before and 500 of 1,500 after
    cap = next(
        result
        for result in found.policy.after.results
        if result.instrument == A and result.rule is PolicyRule.SINGLE_STOCK_CAP
    )
    assert cap.value == CONTEXT.divide(Decimal(500), Decimal(1500))
    assert found.policy.before_concentration is not None
    assert found.policy.after_concentration is not None


def test_a_sale_reads_stored_data_only_and_changes_nothing(
    loaded: LoadedSettings[Settings],
) -> None:
    held = sources()
    reader = held.valuation
    points = list(reader.points)  # type: ignore[attr-defined]
    entries = held.positions.entries  # type: ignore[attr-defined]

    first = simulate_sale_with_effect(loaded, held, A, Decimal("0.25"))
    second = simulate_sale_with_effect(loaded, held, A, Decimal("0.25"))

    assert first == second
    assert reader.points == points  # type: ignore[attr-defined]
    assert held.positions.entries == entries  # type: ignore[attr-defined]


@pytest.mark.parametrize("share", [Decimal(0), Decimal("-1"), Decimal("1.5")])
def test_a_bad_share_is_refused_before_anything_is_read(
    loaded: LoadedSettings[Settings], share: Decimal
) -> None:
    # US3-AS5
    held = sources()
    reader = held.valuation

    with pytest.raises(ValueError, match="share"):
        simulate_sale_with_effect(loaded, held, A, share)

    assert reader.asked_until == []  # type: ignore[attr-defined]
    assert held.positions.asked == []  # type: ignore[attr-defined]


def test_a_listing_that_is_not_held_is_refused(
    loaded: LoadedSettings[Settings],
) -> None:
    other = Identity(isin=A.isin, mic="XNYS", currency="USD")

    with pytest.raises(ValueError, match="held"):
        simulate_sale_with_effect(loaded, sources(), other, Decimal(1))


def test_a_sale_gives_the_effect_of_the_trade(
    loaded: LoadedSettings[Settings],
) -> None:
    found = simulate_sale_with_effect(loaded, sources(), A, Decimal("0.5"))

    assert isinstance(found.effect, TradeEffect)
    assert found.effect.instrument == A
    # 1,000 and 1,000 before; 500 and 1,000 after
    assert shown(found.effect.before.effective_holdings) == "2.00"
    assert shown(found.effect.after.effective_holdings) == "1.80"
    assert isinstance(found.effect.before.volatility, Decimal)
    assert isinstance(found.effect.after.volatility, Decimal)


def test_a_purchase_of_an_unheld_candidate_loads_its_series(
    loaded: LoadedSettings[Settings],
) -> None:
    found = simulate_purchase_with_effect(
        loaded, sources(), C, Amount(Decimal("1000"), "DKK")
    )

    assert found.policy.kind == "new_position"
    assert isinstance(found.effect, TradeEffect)
    assert found.effect.instrument == C
    assert isinstance(found.effect.after.volatility, Decimal)
    assert isinstance(found.effect.after.to_portfolio, Decimal)
    # 1,000 of A, 1,000 of D and 1,000 of C
    assert shown(found.effect.after.effective_holdings) == "3.00"


def test_a_failed_effect_keeps_the_policy_results(
    loaded: LoadedSettings[Settings], caplog: pytest.LogCaptureFixture
) -> None:
    class Failing(Prices):
        def price_points(self, instrument_ids: Sequence[int], until: date) -> Any:
            raise RuntimeError("synthetic")

    caplog.set_level(logging.ERROR)
    found = simulate_sale_with_effect(loaded, sources(prices=Failing()), A, Decimal(1))

    assert found.effect == EffectFailed()
    assert found.policy.after.results
    assert [record.getMessage() for record in caplog.records] == ["unexpected_error"]


def test_buying_more_of_a_held_listing_adds_to_its_value(
    loaded: LoadedSettings[Settings],
) -> None:
    found = simulate_purchase_with_effect(
        loaded, sources(), A, Amount(Decimal("1000"), "DKK")
    )

    assert isinstance(found.effect, TradeEffect)
    # 2,000 of A and 1,000 of D
    assert shown(found.effect.after.effective_holdings) == "1.80"
