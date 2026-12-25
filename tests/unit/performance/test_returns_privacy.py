"""Nothing private reaches a log line from the returns section (spec 034, US5-AS7,
REQ-018). The ledger, prices and names are seeded with distinctive made-up values."""

import json
from typing import Any

import pytest

from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import (
    LoggingSettings,
    Settings,
)
from agentic_investment_research.application.status import status_report
from agentic_investment_research.domain.performance.returns import Gap
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.telemetry.logs import (
    silence,
    start_logging,
)
from tests.support.brokers import loaded_mapping
from tests.support.ledger_helpers import entry
from tests.support.market_data_fakes import FakeCalendars, FakeStore
from tests.support.market_data_harness import make_isin, settings_with
from tests.support.returns_app import CALENDARS, NOW, Reader, account, with_lists

pytestmark = pytest.mark.usefixtures("restored_process")

RUN_ID = "0123456789abcdef0123456789abcdef"
BANK = Identity(isin=make_isin("DK000000075"), mic="XCSE", currency="DKK")
TECH = Identity(isin=make_isin("US000000076"), mic="XNAS", currency="USD")
SEEDED = ("Plantedname", "424242.5", "7771.123", "13.71337", "8887.654")
STANDARD = {"timestamp", "level", "logger", "event", "run_id", "correlation_id"}
FAILURE_TEXT = "Plantedfailure9988"


def reader(fail: bool = False) -> Reader:
    found = Reader()
    found.add(BANK, "Plantedname Holdings A/S")
    found.price(BANK, "2026-11-11", "7771.123")
    found.price(BANK, "2026-12-11", "8887.654")
    found.price(TECH, "2026-12-11", "611.5")
    found.rate("USD", "2026-12-11", "13.71337")
    if fail:

        def broken(*_: Any) -> Any:
            raise RuntimeError(FAILURE_TEXT)

        found.price_points = broken  # type: ignore[method-assign]
    return found


def rows() -> list[Any]:
    return [
        entry(
            "buy",
            "2026-04-01",
            "b1",
            instrument=BANK,
            quantity="424242.5",
            price="7000 DKK",
            amount="-2969697500 DKK",
        ),
        entry(
            "buy",
            "2026-12-01",
            "b2",
            instrument=TECH,
            quantity="3",
            price="500 USD",
            amount="-10000 DKK",
        ),
    ]


@pytest.fixture
def loaded(documented: dict[str, dict[str, Any]]) -> LoadedSettings[Settings]:
    return LoadedSettings(
        settings=settings_with(documented),
        profile="dev",
        broker_mappings=(loaded_mapping("nordnet"),),
    )


def logged(
    loaded: LoadedSettings[Settings],
    documented: dict[str, dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
    source: Reader,
) -> tuple[str, list[dict[str, Any]], Any]:
    silence()
    start_logging(LoggingSettings.model_validate(documented["logging"]), RUN_ID)
    found = status_report.returns_section(
        loaded,
        [account(rows())],
        source,
        with_lists(source),
        FakeStore(),
        FakeCalendars(CALENDARS),
        FrozenClock(NOW),
        None,
        {},
    )
    output = capsys.readouterr().err
    return output, [json.loads(line) for line in output.splitlines()], found


def test_the_log_holds_counts_reasons_and_periods_only(
    loaded: LoadedSettings[Settings],
    documented: dict[str, dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    output, lines, found = logged(loaded, documented, capsys, reader())

    assert any(isinstance(b.portfolio.twr, Gap) for b in found.blocks)
    events = [line for line in lines if line.get("event") == "returns_computed"]
    totals = [line for line in events if "reason" not in line]
    by_reason = [line for line in events if "reason" in line]
    (total,) = totals
    assert set(total) - STANDARD == {"computed", "unavailable", "periods"}
    assert {name: total[name] for name in found.counts} == found.counts
    assert {line["reason"]: line["unavailable"] for line in by_reason} == {
        reason.value: count for reason, count in found.reasons.items()
    }
    assert all(set(line) - STANDARD == {"reason", "unavailable"} for line in by_reason)
    values = [
        str(v)
        for line in lines
        for key, v in line.items()
        if key not in ("timestamp", "run_id", "correlation_id")
    ]
    for value in (*SEEDED, BANK.isin, TECH.isin, "2026", "DKK", "USD"):
        assert not any(value in each for each in values)


def test_a_failure_logs_the_error_type_and_not_its_text(
    loaded: LoadedSettings[Settings],
    documented: dict[str, dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    output, lines, found = logged(loaded, documented, capsys, reader(fail=True))

    assert found.failed
    assert FAILURE_TEXT not in output
    assert [line["event"] for line in lines] == ["unexpected_error"]
