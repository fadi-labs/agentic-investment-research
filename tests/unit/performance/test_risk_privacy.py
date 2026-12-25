"""Nothing private reaches a log line from the risk section or a simulation (spec 035,
US5-AS4, REQ-016). The ledger, prices and names are seeded with distinctive made-up
values. A simulation opens no span, and `status` adds none for its risk section."""

import json
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from agentic_investment_research.application.performance.valuation import (
    ValuationConfig,
    valuation_status,
)
from agentic_investment_research.application.policy.simulation import (
    EffectFailed,
    SimulationSources,
    simulate_purchase_with_effect,
    simulate_sale_with_effect,
)
from agentic_investment_research.application.settings.settings import LoadedSettings
from agentic_investment_research.application.settings.settings_models import (
    LoggingSettings,
    Settings,
)
from agentic_investment_research.application.status import status_report
from agentic_investment_research.domain.performance.risk import TradeEffect
from agentic_investment_research.domain.portfolio.broker_export import Amount
from agentic_investment_research.domain.portfolio.instruments import Identity
from agentic_investment_research.infrastructure.clock import FrozenClock
from agentic_investment_research.infrastructure.telemetry.logs import (
    silence,
    start_logging,
)
from tests.support.brokers import loaded_mapping
from tests.support.ledger_helpers import entry
from tests.support.market_data_fakes import (
    FakeCalendars,
    FakePriceHistoryStore,
    FakeStore,
)
from tests.support.market_data_harness import make_isin, settings_with
from tests.support.returns_app import CALENDARS, NOW, account, store_list
from tests.unit.policy.test_simulation_use_case import Positions, Prices

pytestmark = pytest.mark.usefixtures("restored_process")

RUN_ID = "0123456789abcdef0123456789abcdef"
BANK = Identity(isin=make_isin("DK000000075"), mic="XCSE", currency="DKK")
TECH = Identity(isin=make_isin("DK000000076"), mic="XCSE", currency="DKK")
CANDIDATE = Identity(isin=make_isin("DK000000077"), mic="XCSE", currency="DKK")
DAYS = tuple(date(2026, 12, n).isoformat() for n in (7, 8, 9, 10, 11))
PRICES = {
    BANK: ("7001.123", "7711.123", "7007.123", "7707.123", "8887.654"),
    TECH: ("611.51", "622.52", "611.53", "633.54", "611.55"),
    CANDIDATE: ("911.11", "922.22", "911.33", "933.44", "911.55"),
}
QUANTITY = "424242.5"
AMOUNT = Decimal("5550123.45")
SHARE = Decimal("0.375")
SEEDED = ("Plantedname", QUANTITY, "8887.654", "611.55", str(AMOUNT), str(SHARE))
STANDARD = {"timestamp", "level", "logger", "event", "run_id", "correlation_id"}
FAILURE_TEXT = "Plantedfailure9988"


def rows() -> tuple[Any, ...]:
    return tuple(
        entry(
            "buy",
            "2026-11-02",
            f"b{number}",
            instrument=identity,
            quantity=quantity,
            price="700 DKK",
            amount="-7000 DKK",
        )
        for number, (identity, quantity) in enumerate(
            ((BANK, QUANTITY), (TECH, "3")), start=1
        )
    )


class _Failing(Prices):
    def price_points(self, instrument_ids: Sequence[int], until: date) -> Any:
        raise RuntimeError(FAILURE_TEXT)


def sources(reader: Prices) -> SimulationSources:
    history = FakePriceHistoryStore()
    for identity, values in PRICES.items():
        reader.add(identity, f"Plantedname {identity.isin}")
        for day, value in zip(DAYS, values, strict=True):
            reader.price(identity, day, value)
        store_list(history, reader.ids[identity], "eodhd")
    return SimulationSources(
        positions=Positions(rows()),
        valuation=reader,
        market=FakeStore(),
        history=history,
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


def private(lines: list[dict[str, Any]]) -> list[str]:
    """The values of the log lines that hold anything seeded."""
    values = [
        str(value)
        for line in lines
        for key, value in line.items()
        if key not in ("timestamp", "run_id", "correlation_id")
    ]
    secrets = (*SEEDED, *(identity.isin for identity in PRICES), "DKK", "2026")
    return [each for each in values if any(secret in each for secret in secrets)]


def test_status_and_both_simulations_log_nothing_private(
    loaded: LoadedSettings[Settings],
    documented: dict[str, dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    silence()
    start_logging(LoggingSettings.model_validate(documented["logging"]), RUN_ID)
    held = sources(Prices())
    accounts = [account(rows())]
    valued = valuation_status(
        accounts,
        held.valuation,
        held.calendars,
        ValuationConfig.from_settings(loaded.settings),
        held.clock,
        None,
        "synthetic-hash",
    )

    section = status_report.risk_section(
        loaded,
        accounts,
        valued,
        held.valuation,
        held.history,
        held.market,
        held.calendars,
        held.clock,
        {},
    )
    sale = simulate_sale_with_effect(loaded, held, BANK, SHARE)
    purchase = simulate_purchase_with_effect(
        loaded, held, CANDIDATE, Amount(AMOUNT, "DKK")
    )
    output = capsys.readouterr().err
    lines = [json.loads(line) for line in output.splitlines()]

    assert not section.failed and section.result is not None
    assert isinstance(sale.effect, TradeEffect)
    assert isinstance(purchase.effect, TradeEffect)
    assert any(line.get("event") == "risk_computed" for line in lines)
    assert private(lines) == []


def test_a_failed_effect_logs_the_error_type_and_not_its_text(
    loaded: LoadedSettings[Settings],
    documented: dict[str, dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    silence()
    start_logging(LoggingSettings.model_validate(documented["logging"]), RUN_ID)

    found = simulate_sale_with_effect(loaded, sources(_Failing()), BANK, SHARE)
    output = capsys.readouterr().err
    lines = [json.loads(line) for line in output.splitlines()]

    assert found.effect == EffectFailed()
    assert FAILURE_TEXT not in output
    assert [line["event"] for line in lines] == ["unexpected_error"]
    assert private(lines) == []
