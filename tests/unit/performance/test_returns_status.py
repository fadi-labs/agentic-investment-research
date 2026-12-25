"""The returns section of `status` (spec 034, US5-AS5, AS6 and AS8). Made-up data."""

from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.performance.returns import ReturnsStatus
from agentic_investment_research.application.performance.valuation import (
    ValuationStatus,
)
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import Settings
from agentic_investment_research.application.status import status_report
from agentic_investment_research.application.status.status import StatusReport
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.interfaces.cli.render.status import print_status
from tests.support.brokers import loaded_mapping
from tests.support.ledger_helpers import A, entry
from tests.support.market_data_fakes import (
    FakeCalendars,
    FakePriceHistoryStore,
    FakeStore,
)
from tests.support.market_data_harness import settings_with
from tests.support.returns_app import CALENDARS, NOW, Reader, account, with_lists


@pytest.fixture
def loaded(documented: dict[str, dict[str, Any]]) -> LoadedSettings[Settings]:
    return LoadedSettings(
        settings=settings_with(documented),
        profile="dev",
        broker_mappings=(loaded_mapping("nordnet"),),
    )


def rows() -> list[Any]:
    return [
        entry(
            "buy",
            "2026-05-01",
            "b1",
            instrument=A,
            quantity="10",
            price="100 DKK",
            amount="-1000 DKK",
        )
    ]


def reader() -> Reader:
    found = Reader()
    found.add(A, "Synthetic A")
    found.price(A, "2026-11-11", "100")
    found.price(A, "2026-12-11", "121")
    return found


def section(
    loaded: LoadedSettings[Settings],
    source: Reader,
    rebuilds: Any = None,
) -> ReturnsStatus:
    return status_report.returns_section(
        loaded,
        [account(rows())] if rebuilds is None else rebuilds,
        source,
        with_lists(source),
        FakeStore(),
        FakeCalendars(CALENDARS),
        FrozenClock(NOW),
        None,
        {},
    )


def test_an_empty_database_has_nothing_to_measure(
    loaded: LoadedSettings[Settings], capsys: pytest.CaptureFixture[str]
) -> None:
    # US5-AS5
    found = section(loaded, Reader(), rebuilds=[account([])])

    assert found.empty and not found.failed
    print_status(StatusReport((), 0, returns=found))
    assert "Returns\n  Nothing to measure yet.\n" in capsys.readouterr().out


class _Failing(Reader):
    def price_points(self, instrument_ids: Any, until: Any) -> Any:
        raise RuntimeError("synthetic")


def test_a_failure_says_so_and_every_other_section_is_still_shown(
    loaded: LoadedSettings[Settings], capsys: pytest.CaptureFixture[str]
) -> None:
    # US5-AS6
    source = _Failing()
    source.add(A)
    found = section(loaded, source)

    assert found.failed
    valuation = ValuationStatus(None, {}, {}, (), None, empty=True)
    print_status(StatusReport((), 0, valuation=valuation, returns=found))
    out = capsys.readouterr().out
    assert "Returns could not be computed." in out
    assert "Imports" in out and "Portfolio valuation" in out


def test_a_failed_rebuild_fails_the_section(
    loaded: LoadedSettings[Settings],
) -> None:
    found = status_report.returns_section(
        loaded,
        None,
        Reader(),
        FakePriceHistoryStore(),
        FakeStore(),
        FakeCalendars(CALENDARS),
        FrozenClock(NOW),
        None,
        {},
    )

    assert found.failed


def test_two_runs_on_the_same_data_are_identical(
    loaded: LoadedSettings[Settings], capsys: pytest.CaptureFixture[str]
) -> None:
    # US5-AS8
    first = section(loaded, reader())
    print_status(StatusReport((), 0, returns=first))
    shown = capsys.readouterr().out
    second = section(loaded, reader())
    print_status(StatusReport((), 0, returns=second))

    assert first == second
    assert capsys.readouterr().out == shown
    one = first.blocks[0].portfolio.twr
    assert isinstance(one, Decimal)
