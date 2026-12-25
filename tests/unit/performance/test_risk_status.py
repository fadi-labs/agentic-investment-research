"""The risk section of `status` (spec 035, US5-AS2 to AS4; REQ-016). Made-up data."""

import json
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.performance.risk import RiskStatus
from agentic_investment_research.application.performance.valuation import (
    ValuationConfig,
    ValuationStatus,
    valuation_status,
)
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import (
    LoggingSettings,
    Settings,
)
from agentic_investment_research.application.status import status_report
from agentic_investment_research.application.status.status import StatusReport
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.telemetry.logs import (
    silence,
    start_logging,
)
from agentic_investment_research.interfaces.cli.render.status import print_status
from tests.support.brokers import loaded_mapping
from tests.support.ledger_helpers import A, D, entry
from tests.support.market_data_fakes import (
    FakeCalendars,
    FakePriceHistoryStore,
    FakeStore,
)
from tests.support.market_data_harness import settings_with
from tests.support.returns_app import CALENDARS, NOW, Reader, account, store_list

RUN_ID = "0123456789abcdef0123456789abcdef"
STANDARD = {"timestamp", "level", "logger", "event", "run_id", "correlation_id"}


class Prices(Reader):
    """The returns' reader, which also answers the valuation's newest price."""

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
        ),
        entry(
            "buy",
            "2026-05-01",
            "b2",
            instrument=D,
            quantity="5",
            price="200 DKK",
            amount="-1000 DKK",
        ),
    ]


def reader() -> Prices:
    found = Prices()
    for identity, values in (
        (A, ("100", "110", "99", "108.9", "98.01")),
        (D, ("180", "198", "178.2", "196.02", "200")),
    ):
        found.add(identity, f"Synthetic {identity.isin}")
        for number, value in enumerate(values):
            found.price(identity, date(2026, 12, 7 + number).isoformat(), value)
    return found


def lists(source: Prices) -> FakePriceHistoryStore:
    history = FakePriceHistoryStore()
    for identity in source.ids:
        store_list(history, source.ids[identity], "eodhd")
    return history


@pytest.fixture
def loaded(documented: dict[str, dict[str, Any]]) -> LoadedSettings[Settings]:
    return LoadedSettings(
        settings=settings_with(documented, analytics__min_history_days=4),
        profile="dev",
        broker_mappings=(loaded_mapping("nordnet"),),
    )


def section(
    loaded: LoadedSettings[Settings],
    source: Prices,
    rebuilds: Any = None,
) -> RiskStatus:
    accounts = [account(rows())] if rebuilds is None else rebuilds
    valued = valuation_status(
        accounts,
        source,
        FakeCalendars(CALENDARS),
        ValuationConfig.from_settings(loaded.settings),
        FrozenClock(NOW),
        None,
        "synthetic-hash",
    )
    return status_report.risk_section(
        loaded,
        accounts,
        valued,
        source,
        lists(source),
        FakeStore(),
        FakeCalendars(CALENDARS),
        FrozenClock(NOW),
        {},
    )


def test_an_empty_database_has_nothing_to_measure(
    loaded: LoadedSettings[Settings], capsys: pytest.CaptureFixture[str]
) -> None:
    # US5-AS2
    found = section(loaded, reader(), rebuilds=[account([])])

    assert found.empty and not found.failed
    print_status(StatusReport((), 0, risk=found))
    assert "Risk\n  Nothing to measure.\n" in capsys.readouterr().out


class _Failing(Prices):
    def price_points(self, instrument_ids: Any, until: Any) -> Any:
        raise RuntimeError("synthetic")


def test_a_failure_says_so_and_every_other_section_is_still_shown(
    loaded: LoadedSettings[Settings], capsys: pytest.CaptureFixture[str]
) -> None:
    # US5-AS3
    source = _Failing()
    source.add(A, "Synthetic A")
    found = section(loaded, source)

    assert found.failed
    valuation = ValuationStatus(None, {}, {}, (), None, empty=True)
    print_status(StatusReport((), 0, valuation=valuation, risk=found))
    out = capsys.readouterr().out
    assert "Risk could not be worked out." in out
    assert "Imports" in out and "Portfolio valuation" in out


def test_a_failed_rebuild_fails_the_section(
    loaded: LoadedSettings[Settings],
) -> None:
    found = status_report.risk_section(
        loaded,
        None,
        ValuationStatus(None, {}, {}, (), None, empty=True),
        reader(),
        FakePriceHistoryStore(),
        FakeStore(),
        FakeCalendars(CALENDARS),
        FrozenClock(NOW),
        {},
    )

    assert found.failed


def test_two_runs_on_the_same_data_are_identical(
    loaded: LoadedSettings[Settings], capsys: pytest.CaptureFixture[str]
) -> None:
    first = section(loaded, reader())
    print_status(StatusReport((), 0, risk=first))
    shown = capsys.readouterr().out
    second = section(loaded, reader())
    print_status(StatusReport((), 0, risk=second))

    assert first == second
    assert capsys.readouterr().out == shown
    assert first.result is not None
    assert isinstance(first.result.portfolio.volatility, Decimal)


def test_the_log_holds_counts_and_reasons_only(
    loaded: LoadedSettings[Settings],
    documented: dict[str, dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # US5-AS4, REQ-016
    silence()
    start_logging(LoggingSettings.model_validate(documented["logging"]), RUN_ID)
    source = reader()
    # The second listing has no stored split list: it is left out with a reason
    found = section(loaded, source, rebuilds=[account(rows()[:1])])
    output = capsys.readouterr().err
    lines = [json.loads(line) for line in output.splitlines()]

    assert found.result is not None
    events = [line for line in lines if line.get("event") == "risk_computed"]
    totals = [line for line in events if "reason" not in line]
    by_reason = [line for line in events if "reason" in line]
    (total,) = totals
    assert set(total) - STANDARD == {"computed", "unavailable"}
    assert {name: total[name] for name in found.counts} == found.counts
    assert {line["reason"]: line["unavailable"] for line in by_reason} == {
        reason.value: count for reason, count in found.reasons.items()
    }
    values = [
        str(value)
        for line in lines
        for key, value in line.items()
        if key not in ("timestamp", "run_id", "correlation_id")
    ]
    for value in (*(identity.isin for identity in source.ids), "2026", "DKK"):
        assert not any(value in each for each in values)


def test_each_pair_is_counted_once_and_the_diagonal_not_at_all(
    loaded: LoadedSettings[Settings],
) -> None:
    found = section(loaded, reader())

    assert found.result is not None
    portfolio = found.result.portfolio
    figures = 2 + len(portfolio.betas) + 4 * len(found.result.holdings) + 1
    assert sum(found.counts.values()) == figures
